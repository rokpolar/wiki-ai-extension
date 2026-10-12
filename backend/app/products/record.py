"""구조화 제품 기록의 검증과 인포박스 생성.

입력 기록 모양:
{
  "product_id": "case:formd:t1:v2.1", "category": "case", "manufacturer": "FormD",
  "model": "T1", "variant": null, "hardware_revision": "V2.1", "model_number": null,
  "aliases": ["폼디 T1"],
  "fields": {"volume": {"value": 9.95, "unit": "L", "source_ids": ["s1"]}, ...},
  "configurations": [{"name": "샌드위치", "cpu_cooler_max_height": {...}, ...}],
  "sources": [{"source_id": "s1", "url": "...", "checked_at": "2026-10-03",
               "locator": "Specs 표", "applies_to": {"model": "T1", "hardware_revision": "V2.1"},
               "kind": "official"}]
}
주요 사실은 출처 ID가 있어야 한다. 출처의 리비전이 기록과 다르면 합치지 않고 충돌로 낸다.
"""

from __future__ import annotations

import hashlib
import json
from copy import deepcopy

from app.plugin.diagnostics import PRODUCT_SCHEMA_VERSION
from app.products.contract import shape_errors, source_errors
from app.products.derivation import check_derivation
from app.products.schema import CATEGORIES, IDENTITY
from app.products.values import UNKNOWN, ValueProblem, number_text, render, wiki_safe

_TOP_LEVEL = set(IDENTITY) | {
    "fields",
    "configurations",
    "sources",
    "notes",
    "skus",
    "schema_version",
}
_SOURCE_KEYS = ("source_id", "url", "checked_at", "locator", "applies_to", "kind")
_VOLUME_METHOD = {
    "external_box": "외형 기준",
    "internal": "내부 기준",
    "manufacturer_stated": "제조사 표기",
}
# 하나만으로 모델을 확정할 수 없는 별칭 (여러 제품을 가리킨다)
AMBIGUOUS_ALIASES = frozenset({"통구리", "폼디", "엣지", "엣지와이파이", "트리니티"})


def _issue(code: str, message: str, **extra) -> dict:
    return {"code": code, "message": message, **extra}


def _is_unknown(value) -> bool:
    return value is None or (isinstance(value, dict) and value.get("state") == UNKNOWN)


def _check_sources(record: dict) -> tuple[dict, list[dict]]:
    errors, sources = [], {}
    for index, source in enumerate(record.get("sources", [])):
        path = f"$.sources[{index}]"
        errors.extend(source_errors(source, path))
        if source["source_id"] in sources:
            errors.append(
                _issue(
                    "duplicate_source",
                    "출처 ID가 중복됩니다.",
                    path=path + ".source_id",
                    expected="unique source_id",
                )
            )
        else:
            sources[source["source_id"]] = source
    return sources, errors


def _check_fact(name: str, spec: dict, value, sources: dict, record: dict) -> list[dict]:
    if _is_unknown(value):
        return []
    path = "$" + (name if name.startswith("[") else "." + name)
    ids = value.get("source_ids", [])
    if spec.get("major") and not ids:
        return [
            _issue(
                "missing_source",
                f"'{name}'에 출처 ID가 없음",
                field=name,
                path=path + ".source_ids",
                expected="non-empty source_ids",
            )
        ]
    problems = []
    from app.products.normalize import identity_key

    for source_id in ids:
        source = sources.get(source_id)
        if source is None:
            problems.append(
                _issue(
                    "unknown_source",
                    f"출처 {source_id}가 sources에 없음",
                    field=name,
                    path=path + ".source_ids",
                    expected="existing source_id",
                )
            )
            continue
        target = source["applies_to"]
        if identity_key(target["model"]) != identity_key(record["model"]):
            problems.append(
                _issue(
                    "model_conflict",
                    "출처의 적용 모델이 기록과 다릅니다.",
                    path=path,
                    expected=record["model"],
                    source_id=source_id,
                )
            )
        for key in ("hardware_revision", "variant"):
            if target.get(key) and identity_key(target[key]) != identity_key(record.get(key) or ""):
                problems.append(
                    _issue(
                        "revision_conflict",
                        "출처의 제품 버전/변형이 기록과 다릅니다.",
                        path=path,
                        expected=record.get(key),
                        source_id=source_id,
                        field=name,
                    )
                )
        if source.get("read_status") == "failed":
            problems.append(
                _issue(
                    "source_read_failed",
                    "실패한 조회를 사실 근거로 사용할 수 없습니다.",
                    path=path,
                    expected="observed or client_reported source",
                )
            )
    if spec["kind"] == "list":
        for index, item in enumerate(value.get("items", [])):
            if isinstance(item, dict):
                problems.extend(
                    _check_fact(
                        f"{name}.items[{index}]",
                        spec["item"],
                        {"source_ids": ids, **item},
                        sources,
                        record,
                    )
                )
    return problems


def _gpu_size(fields: dict) -> str | None:
    parts = []
    for key, label in (("length", "길이"), ("height", "높이"), ("thickness", "두께")):
        value = fields.get(key)
        if isinstance(value, dict) and "value" in value:
            parts.append(f"{label} {render({'kind':'quantity','unit':'mm'},value)}")
    slot = fields.get("slot_width")
    if isinstance(slot, dict) and "value" in slot:
        parts.append(render({"kind": "quantity", "unit": "슬롯"}, slot).replace(" 슬롯", "슬롯", 1))
    return ", ".join(parts) or None


def _configuration_text(configs: list[dict], keys: tuple[str, ...], labels: dict) -> str | None:
    rows = []
    for config in configs:
        values = [
            f"{labels[key]} {render({'kind':'quantity','unit':config[key]['unit']}, config[key])}"
            for key in keys
            if isinstance(config.get(key), dict) and "value" in config[key]
        ]
        if values:
            context = f" ({config['condition']})" if config.get("condition") else ""
            rows.append(f"{config['name']}{context}: {', '.join(values)}")
    return "; ".join(rows) or None


def _special_params(category: str, fields: dict, configs: list[dict]) -> dict[str, str]:
    out: dict[str, str] = {}
    if category == "case":
        if isinstance(fields.get("volume"), dict) and "value" in fields["volume"]:
            method = (fields.get("volume_method") or {}).get("value")
            text = render({"kind": "quantity", "unit": "L"}, fields["volume"])
            out["부피"] = f"{text} ({_VOLUME_METHOD[method]})" if method in _VOLUME_METHOD else text
        if cpu := _configuration_text(
            configs, ("cpu_cooler_max_height",), {"cpu_cooler_max_height": "최대"}
        ):
            out["CPU 높이"] = cpu
        gpu = _configuration_text(
            configs,
            ("gpu_max_length", "gpu_max_thickness"),
            {"gpu_max_length": "길이", "gpu_max_thickness": "두께"},
        )
        if gpu:
            out["GPU 크기"] = gpu
    if category == "gpu":
        if size := _gpu_size(fields):
            out["크기"] = size
        memory = [
            f"{number_text(fields['memory_size']['value'])} GB"
            if isinstance(fields.get("memory_size"), dict) and "value" in fields["memory_size"]
            else "",
            fields["memory_type"]["value"]
            if isinstance(fields.get("memory_type"), dict) and "value" in fields["memory_type"]
            else "",
        ]
        if any(memory):
            out["메모리"] = " ".join(part for part in memory if part)
        if isinstance(fields.get("board_power"), dict) and "value" in fields["board_power"]:
            out["TDP"] = "보드 전력 " + render(
                {"kind": "quantity", "unit": "W"}, fields["board_power"]
            )
        elif isinstance(fields.get("chip_tdp"), dict) and "value" in fields["chip_tdp"]:
            out["TDP"] = "칩 TDP " + render({"kind": "quantity", "unit": "W"}, fields["chip_tdp"])
    if (
        category == "cpu_cooler"
        and isinstance(fields.get("total_height"), dict)
        and "value" in fields["total_height"]
    ):
        out["높이"] = "전체 " + render({"kind": "quantity", "unit": "mm"}, fields["total_height"])
    return out


def normalize_record(record: dict) -> dict:
    """Shape errors are data, never unhandled exceptions. Unknown facts are retained."""
    original = deepcopy(record)
    category = record.get("category") if isinstance(record, dict) else None
    result = {
        "product_id": record.get("product_id") if isinstance(record, dict) else None,
        "category": category,
        "template": None,
        "ok": False,
        "infobox_fields": {},
        "errors": [],
        "warnings": [],
        "missing_fields": [],
        "unsupported_fields": [],
        "unmapped_facts": [],
        "normalization_changes": [],
        "normalized_record": original,
    }
    if not isinstance(category, str) or category not in CATEGORIES:
        nested = isinstance(record, dict) and "identity" in record
        result["errors"] = [
            _issue(
                "invalid_category",
                "category는 최상위에 필요합니다. identity 하위 객체를 사용하지 마세요."
                if nested
                else "category가 누락되었거나 지원하지 않는 값입니다.",
                path="$.category",
                expected=list(CATEGORIES),
                actual=category,
            )
        ]
        return result
    result["template"] = CATEGORIES[category]["template"]
    result["unsupported_fields"] = sorted(k for k in record if k not in _TOP_LEVEL)
    if isinstance(record.get("fields"), dict):
        result["unsupported_fields"] += sorted(
            "fields." + k for k in record["fields"] if k not in CATEGORIES[category]["fields"]
        )
    result["errors"] = shape_errors(record, category)
    if result["errors"]:
        return result
    record = deepcopy(record)
    for key, default in {
        "fields": {},
        "configurations": [],
        "sources": [],
        "aliases": [],
        "skus": [],
        "variant": None,
        "hardware_revision": None,
        "model_number": None,
    }.items():
        record.setdefault(key, default)
    record.setdefault("schema_version", PRODUCT_SCHEMA_VERSION)
    result["normalized_record"] = record
    schema = CATEGORIES[category]
    fields, configs = record["fields"], record["configurations"]

    # Canonicalize default units for all supported inputs before checking derivations.
    def unit_defaults(value, spec):
        if not isinstance(value, dict) or value.get("state"):
            return
        if spec.get("unit"):
            value.setdefault("unit", spec["unit"])
        if spec["kind"] == "list":
            for item in value.get("items", []):
                unit_defaults(item, spec["item"])

    for name, spec in schema["fields"].items():
        unit_defaults(fields.get(name), spec)
    for config in configs:
        for name, spec in schema.get("configurations", {}).items():
            unit_defaults(config.get(name), spec)
    sources, errors = _check_sources(record)
    warnings, changes, unmapped, infobox = [], [], [], {}
    unsupported = sorted(key for key in record if key not in _TOP_LEVEL)
    unsupported += sorted(f"fields.{key}" for key in fields if key not in schema["fields"])
    for index, config in enumerate(configs):
        unsupported += [
            f"configurations[{index}].{key}"
            for key in config
            if key not in {"name", "condition", *schema.get("configurations", {})}
        ]
    warnings.extend(
        _issue(
            "unsupported_field",
            "지원되지 않는 사실을 원문과 함께 보존했습니다.",
            path="$." + key,
            field=key,
        )
        for key in unsupported
    )
    for alias in record["aliases"]:
        if alias.strip() in AMBIGUOUS_ALIASES:
            warnings.append(
                _issue("ambiguous_alias", f"'{alias}'만으로는 모델을 확정할 수 없음", alias=alias)
            )
    infobox["이름"] = wiki_safe(
        " ".join(
            p
            for p in (
                record["manufacturer"],
                record["model"],
                record["hardware_revision"],
                record["variant"],
            )
            if p
        )
    )
    if "제조사" in _template_params(category):
        infobox["제조사"] = wiki_safe(record["manufacturer"])
    valid_fields, valid_configs = {}, []

    def render_fact(name, spec, value):
        if value is None:
            return None
        if spec.get("unit") and "state" not in value and "unit" not in value:
            value["unit"] = spec["unit"]
        if spec["kind"] == "list":
            for item in value.get("items", []):
                if isinstance(item, dict) and spec["item"].get("unit") and "state" not in item:
                    item.setdefault("unit", spec["item"]["unit"])
        errors.extend(_check_fact(name, spec, value, sources, record))
        try:
            text = render(spec, value)
            for number_key in ("size", "max_thickness") if spec["kind"] == "mount" else ():
                if number_key in value:
                    number_text(value[number_key])
            issue = check_derivation(
                record, value, "/" + name.replace(".", "/").replace("[", "/").replace("]", "")
            )
            if issue:
                errors.append(issue)
            return text
        except (ValueProblem, KeyError, TypeError, ArithmeticError) as exc:
            errors.append(
                _issue("bad_value", str(exc), field=name, path="$." + name, expected=spec)
            )
            return None

    for name, spec in schema["fields"].items():
        value = fields.get(name)
        text = render_fact("fields." + name, spec, value)
        if text is None:
            continue
        valid_fields[name] = value
        if not spec.get("param"):
            unmapped.append({"field": name, "rendered": text, "reason": "틀에 해당 칸이 없음"})
        else:
            safe = wiki_safe(text)
            infobox[spec["param"]] = safe
            if safe != text:
                changes.append(
                    {
                        "field": name,
                        "change": "위키 문법 문자 이스케이프",
                        "before": text,
                        "after": safe,
                    }
                )
    for index, config in enumerate(configs):
        valid = {"name": config["name"], "condition": config.get("condition", "")}
        for key, spec in schema.get("configurations", {}).items():
            text = render_fact(f"configurations[{index}].{key}", spec, config.get(key))
            if text is not None:
                valid[key] = config[key]
                if not spec.get("param"):
                    unmapped.append(
                        {
                            "field": f"configurations[{index}].{key}",
                            "rendered": text,
                            "reason": "틀에 해당 칸이 없음",
                        }
                    )
        valid_configs.append(valid)
    for index, sku in enumerate(record["skus"]):
        errors.extend(
            _check_fact(f"skus[{index}]", {"major": True, "kind": "text"}, sku, sources, record)
        )
    for param, text in _special_params(category, valid_fields, valid_configs).items():
        infobox[param] = wiki_safe(text)
    result.update(
        ok=not errors,
        infobox_fields=infobox,
        errors=errors,
        warnings=warnings,
        unsupported_fields=unsupported,
        unmapped_facts=unmapped,
        normalization_changes=changes,
        missing_fields=[p for p in _template_params(category) if p not in infobox and p != "사진"],
        infobox_hash=infobox_hash(infobox),
    )
    return result


def _template_params(category: str) -> list[str]:
    schema = CATEGORIES[category]
    params = ["이름", "사진"]
    for spec in schema["fields"].values():
        if spec.get("param") and spec["param"] not in params:
            params.append(spec["param"])
    for spec in schema.get("configurations", {}).values():
        if spec.get("param") and spec["param"] not in params:
            params.append(spec["param"])
    if category in {"case", "gpu", "cpu_cooler", "fan", "psu"}:
        params.insert(2, "제조사")
    return params


def infobox_hash(fields: dict[str, str]) -> str:
    return hashlib.sha256(
        json.dumps(fields, ensure_ascii=False, sort_keys=True).encode()
    ).hexdigest()[:16]


def resolve_alias(alias: str, products: list[dict]) -> dict:
    """별칭이 가리키는 후보. 여러 개이거나 모호한 별칭이면 확정하지 않는다."""
    text = alias.strip().casefold()
    candidates = [
        product["product_id"]
        for product in products
        if text in {a.strip().casefold() for a in product.get("aliases") or []}
    ]
    if alias.strip() in AMBIGUOUS_ALIASES or len(candidates) != 1:
        return {"resolved": None, "candidates": candidates, "status": "needs_review"}
    return {"resolved": candidates[0], "candidates": candidates, "status": "resolved"}

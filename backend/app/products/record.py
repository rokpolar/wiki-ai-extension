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

from app.products.schema import CATEGORIES, IDENTITY, SOURCE_KINDS
from app.products.values import UNKNOWN, ValueProblem, number_text, render, wiki_safe

_TOP_LEVEL = set(IDENTITY) | {"fields", "configurations", "sources", "notes"}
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
    errors = []
    sources = {}
    for source in record.get("sources") or []:
        missing = [key for key in _SOURCE_KEYS if not source.get(key)]
        if missing:
            errors.append(
                _issue(
                    "bad_source",
                    f"출처에 {', '.join(missing)}가 없음",
                    source_id=source.get("source_id"),
                )
            )
            continue
        if source["kind"] not in SOURCE_KINDS:
            errors.append(
                _issue(
                    "bad_source",
                    f"출처 종류가 잘못됨: {source['kind']}",
                    source_id=source["source_id"],
                )
            )
            continue
        sources[source["source_id"]] = source
    return sources, errors


def _check_fact(name: str, spec: dict, value, sources: dict, record: dict) -> list[dict]:
    if _is_unknown(value) or not spec.get("major"):
        return []
    ids = value.get("source_ids") if isinstance(value, dict) else None
    if not ids:
        return [_issue("missing_source", f"'{name}'에 출처 ID가 없음", field=name)]
    problems = []
    for source_id in ids:
        source = sources.get(source_id)
        if source is None:
            problems.append(
                _issue(
                    "unknown_source", f"'{name}'의 출처 {source_id}가 sources에 없음", field=name
                )
            )
            continue
        target = source["applies_to"].get("hardware_revision")
        if target and record.get("hardware_revision") and target != record["hardware_revision"]:
            problems.append(
                _issue(
                    "revision_conflict",
                    f"'{name}' 출처는 {target}용인데 기록은 {record['hardware_revision']}",
                    field=name,
                    source_id=source_id,
                )
            )
    return problems


def _gpu_size(fields: dict) -> str | None:
    parts = []
    for key, label in (("length", "길이"), ("height", "높이"), ("thickness", "두께")):
        value = fields.get(key)
        if not _is_unknown(value):
            parts.append(f"{label} {number_text(value['value'])} mm")
    slot = fields.get("slot_width")
    if not _is_unknown(slot):
        parts.append(f"{number_text(slot['value'])}슬롯")
    return ", ".join(parts) or None


def _configuration_text(configs: list[dict], keys: tuple[str, ...], labels: dict) -> str | None:
    rows = []
    for config in configs:
        values = [
            f"{labels[key]} {number_text(config[key]['value'])} {config[key]['unit']}"
            for key in keys
            if not _is_unknown(config.get(key))
        ]
        if values:
            rows.append(f"{config['name']}: {', '.join(values)}")
    return "; ".join(rows) or None


def _special_params(category: str, fields: dict, configs: list[dict]) -> dict[str, str]:
    out: dict[str, str] = {}
    if category == "case":
        if not _is_unknown(fields.get("volume")):
            method = (fields.get("volume_method") or {}).get("value")
            text = f"{number_text(fields['volume']['value'])} L"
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
            if not _is_unknown(fields.get("memory_size"))
            else "",
            fields["memory_type"]["value"] if not _is_unknown(fields.get("memory_type")) else "",
        ]
        if any(memory):
            out["메모리"] = " ".join(part for part in memory if part)
        if not _is_unknown(fields.get("board_power")):
            out["TDP"] = f"보드 전력 {number_text(fields['board_power']['value'])} W"
        elif not _is_unknown(fields.get("chip_tdp")):
            out["TDP"] = f"칩 TDP {number_text(fields['chip_tdp']['value'])} W"
    if category == "cpu_cooler" and not _is_unknown(fields.get("total_height")):
        out["높이"] = f"전체 {number_text(fields['total_height']['value'])} mm"
    return out


def normalize_record(record: dict) -> dict:
    """기록을 검증하고 인포박스 칸 값을 만든다. 저장하지 않는다."""
    category = record.get("category")
    if category not in CATEGORIES:
        raise ValueError(f"지원하지 않는 범주: {category!r}. 지원: {', '.join(CATEGORIES)}")
    schema = CATEGORIES[category]
    errors: list[dict] = []
    warnings: list[dict] = []
    changes: list[dict] = []
    unsupported = sorted(key for key in record if key not in _TOP_LEVEL)
    fields = record.get("fields") or {}
    unsupported += sorted(f"fields.{key}" for key in fields if key not in schema["fields"])
    configs = record.get("configurations") or []
    sources, source_errors = _check_sources(record)
    errors.extend(source_errors)

    for alias in record.get("aliases") or []:
        if alias.strip() in AMBIGUOUS_ALIASES:
            warnings.append(
                _issue("ambiguous_alias", f"'{alias}'만으로는 모델을 확정할 수 없음", alias=alias)
            )

    infobox: dict[str, str] = {
        "이름": wiki_safe(
            " ".join(
                p
                for p in (
                    record.get("manufacturer"),
                    record.get("model"),
                    record.get("hardware_revision"),
                    record.get("variant"),
                )
                if p
            )
        )
    }
    if record.get("manufacturer") and "제조사" in _template_params(category):
        infobox["제조사"] = wiki_safe(record["manufacturer"])
    unmapped: list[dict] = []
    for name, spec in schema["fields"].items():
        value = fields.get(name)
        if value is None:
            continue
        errors.extend(_check_fact(name, spec, value, sources, record))
        try:
            text = render(spec, value)
        except ValueProblem as exc:
            errors.append(_issue("bad_value", f"'{name}': {exc}", field=name))
            continue
        if text is None:
            continue
        if not spec.get("param"):
            unmapped.append({"field": name, "rendered": text, "reason": "틀에 해당 칸이 없음"})
            continue
        safe = wiki_safe(text)
        if safe != text:
            changes.append(
                {
                    "field": name,
                    "change": "위키 문법 문자 이스케이프",
                    "before": text,
                    "after": safe,
                }
            )
        infobox[spec["param"]] = safe
    config_specs = schema.get("configurations", {})
    for config in configs:
        if not config.get("name"):
            errors.append(_issue("bad_configuration", "configuration에 name이 없음"))
        for key, spec in config_specs.items():
            if key in config:
                errors.extend(
                    _check_fact(
                        f"configurations.{config.get('name')}.{key}",
                        spec,
                        config[key],
                        sources,
                        record,
                    )
                )
    for param, text in _special_params(category, fields, configs).items():
        infobox[param] = wiki_safe(text)

    params = _template_params(category)
    missing = [param for param in params if param not in infobox and param != "사진"]
    return {
        "product_id": record.get("product_id"),
        "category": category,
        "template": schema["template"],
        "ok": not errors,
        "infobox_fields": infobox,
        "errors": errors,
        "warnings": warnings,
        "missing_fields": missing,
        "unsupported_fields": unsupported,
        "unmapped_facts": unmapped,
        "normalization_changes": changes,
        "infobox_hash": infobox_hash(infobox),
    }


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

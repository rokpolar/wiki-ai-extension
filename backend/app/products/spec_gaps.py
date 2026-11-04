"""Current infobox gaps are separate from a draft's stored validation snapshot.

Revalidation does not fill specifications. Wikitext of an existing page is never touched here. Optional gaps are not publication errors.
unknown, not_applicable, false, and 0 stay distinct, and independent RAM arrays are not zipped.
"""

from __future__ import annotations

from copy import deepcopy

from app.products.infobox import NON_SPEC_PARAMS, research_targets
from app.products.schema import CATEGORIES
from app.products.values import NOT_APPLICABLE, UNKNOWN

_GAPS = {"source_unobtained", "extraction_failed", "mapping_missing"}


def diagnose_specs(record: dict, infobox: dict[str, str], observations: list | None = None) -> dict:
    """Classify every research target. Stored validation.missing_fields is not an input."""
    record = record if isinstance(record, dict) else {}
    category = record.get("category")
    targets = list(research_targets(category)) if category in CATEGORIES else []
    if category == "ram" and not any(item["param"] == "SKU 사양" for item in targets):
        targets.append(
            {
                "param": "SKU 사양",
                "record_paths": [
                    "skus[].capacity_gb",
                    "skus[].speed_mts",
                    "skus[].timings",
                    "skus[].voltage_v",
                ],
            }
        )
    raw_sources = record.get("sources")
    sources = (
        [s for s in raw_sources if isinstance(s, dict)] if isinstance(raw_sources, list) else []
    )
    failed = [_failed(source) for source in sources]
    fields = []
    for target in targets:
        param = target["param"]
        if param in NON_SPEC_PARAMS and param != "SKU 사양":
            continue
        fields.append(_field(record, infobox, target, observations or [], sources, failed))
    current = [item["param"] for item in fields if item["reason"] in _GAPS]
    return {
        "kind": "current_spec_diagnosis",
        "specification_updated": False,
        "blocks_publication": False,
        "current_missing_fields": current,
        "fields": fields,
        "note": (
            "현재 Record와 인포박스를 다시 읽은 진단이다. "
            "저장된 validation.missing_fields와 다르며, 재검증만으로 사양이 채워지지 않는다."
        ),
    }


def apply_confirmed_specs(
    record: dict, confirmed: list, observations: list | None = None
) -> tuple[dict, dict]:
    """Fill only gap fields whose confirmed value cites a source. Do not zip RAM arrays."""
    from app.products.record import normalize_record

    updated = deepcopy(record)
    current = normalize_record(updated)
    diagnosis = current.get("spec_diagnosis") or diagnose_specs(
        updated, current.get("infobox_fields") or {}
    )
    by_param = {item["param"]: item for item in diagnosis["fields"]}
    applied, rejected = [], []
    for item in confirmed or []:
        if not isinstance(item, dict) or not item.get("param"):
            rejected.append({"code": "unconfirmed_spec", "message": "param이 없습니다."})
            continue
        param = item["param"]
        gap = by_param.get(param)
        if gap is None or gap["reason"] not in _GAPS:
            rejected.append(
                {
                    "param": param,
                    "code": "not_a_current_gap",
                    "reason": None if gap is None else gap["reason"],
                }
            )
            continue
        if item.get("zip_independent_arrays"):
            rejected.append({"param": param, "code": "sku_combination_not_inferred"})
            continue
        observation = _observation(observations, param)
        if observation and not _same_observation(observation, item):
            rejected.append({"param": param, "code": "observation_conflict"})
            continue
        source_ids = _source_ids(item)
        known = {source.get("source_id") for source in updated.get("sources") or []}
        if not source_ids or any(source_id not in known for source_id in source_ids):
            rejected.append({"param": param, "code": "missing_source"})
            continue
        if param == "SKU 사양":
            rows = item.get("skus")
            if not isinstance(rows, list) or not rows or updated.get("skus"):
                rejected.append({"param": param, "code": "explicit_sku_rows_required"})
                continue
            if any(
                not isinstance(row, dict) or not str(row.get("sku") or "").strip() for row in rows
            ):
                rejected.append({"param": param, "code": "explicit_sku_rows_required"})
                continue
            updated["skus"] = deepcopy(rows)
            applied.append(param)
            continue
        name = _field_name(updated.get("category"), param, item.get("value"))
        value = item.get("value")
        if not name or not isinstance(value, dict):
            rejected.append({"param": param, "code": "unconfirmed_spec"})
            continue
        existing = (updated.get("fields") or {}).get(name)
        if isinstance(existing, dict) and (
            existing.get("state")
            or "value" in existing
            or "items" in existing
            or "amount" in existing
        ):
            rejected.append({"param": param, "code": "already_present"})
            continue
        updated.setdefault("fields", {})[name] = deepcopy(value)
        applied.append(param)
    report = {
        "applied": applied,
        "rejected": rejected,
        "diagnosis": diagnosis,
        "specification_updated": bool(applied),
    }
    return updated, report


def _field(record, infobox, target, observations, sources, failed) -> dict:
    param = target["param"]
    text = (infobox.get(param) or "").strip()
    states = [_state(value) for value in _at(record, target["record_paths"]) if _state(value)]
    if text == "해당 없음" or (NOT_APPLICABLE in states and not text):
        return _item(param, "not_applicable", False, "explicit")
    if text:
        kind = "false" if text == "아니요" else "zero" if _zero(text) else "present"
        return _item(param, "present", False, kind)
    if UNKNOWN in states:
        return _item(param, "unknown", False, "unknown")
    observation = _observation(observations, param)
    if observation:
        reason = "mapping_missing"
    elif sources and all(failed):
        reason = "extraction_failed"
    else:
        reason = "source_unobtained"
    return _item(param, reason, True, None)


def _item(param, reason, gap, value_state) -> dict:
    return {
        "param": param,
        "reason": reason,
        "gap": gap,
        "blocking": False,
        "value_state": value_state,
    }


def _at(record, paths):
    fields = record.get("fields")
    fields = fields if isinstance(fields, dict) else {}
    skus = record.get("skus") if isinstance(record.get("skus"), list) else []
    configs = record.get("configurations") if isinstance(record.get("configurations"), list) else []
    values = []
    for path in paths:
        if path.startswith("fields."):
            values.append(fields.get(path.split(".", 1)[1]))
        elif path.startswith("skus[]."):
            key = path.split(".", 1)[1]
            values.extend(sku.get(key) for sku in skus if isinstance(sku, dict))
        elif path.startswith("configurations[]."):
            key = path.split(".", 1)[1]
            values.extend(config.get(key) for config in configs if isinstance(config, dict))
    return values


def _state(value):
    if isinstance(value, dict) and value.get("state") in {UNKNOWN, NOT_APPLICABLE}:
        return value["state"]
    return None


def _zero(text: str) -> bool:
    number = text.split(" ", 1)[0].replace(",", "")
    return number in {"0", "0.0"}


def _failed(source: dict) -> bool:
    alternate = source.get("alternate_read") or {}
    if source.get("read_status") == "failed" and not str(alternate.get("evidence") or "").strip():
        return True
    return source.get("extraction_status") in {"unusable", "empty_body", "blocked_page"}


def _observation(observations, param):
    for item in observations or []:
        if (
            isinstance(item, dict)
            and item.get("param") == param
            and str(item.get("value") or "").strip()
        ):
            return item
    return None


def _source_ids(item) -> list[str]:
    value = item.get("value") if isinstance(item.get("value"), dict) else {}
    raw = item.get("source_ids") or value.get("source_ids") or []
    if item.get("skus"):
        raw = [
            source
            for row in item["skus"]
            if isinstance(row, dict)
            for source in row.get("source_ids") or []
        ]
    return [source for source in raw if isinstance(source, str) and source]


def _same_observation(observation, item) -> bool:
    expected = str(observation.get("value") or "").strip()
    value = item.get("value")
    if isinstance(value, dict) and "value" in value:
        actual = str(value["value"]).strip()
        if not actual or actual == "0":
            return expected == actual
        head = expected.split(" ", 1)[0]
        return head in {actual, f"{actual}GB", f"{actual}MT/s", f"{actual}V"}
    if item.get("skus"):
        return all(
            isinstance(row, dict) and str(row.get("sku") or "") and str(row["sku"]) in expected
            for row in item["skus"]
        )
    return False


def _field_name(category, param, value) -> str | None:
    paths = [
        path.split(".", 1)[1]
        for target in research_targets(category)
        if target["param"] == param
        for path in target["record_paths"]
        if path.startswith("fields.")
    ]
    if not paths or not isinstance(value, dict):
        return None
    if "items" in value:
        return next(
            (name for name in paths if name in {"capacity_gb", "speed_mts", "overclock_profiles"}),
            paths[-1],
        )
    return next((name for name in paths if name not in {"capacity_gb", "speed_mts"}), paths[0])

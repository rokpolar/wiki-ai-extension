"""RAM family summaries and explicit SKU combinations shared with the public filter."""

import json
import re

from app.products.values import number_text

SKU_PARAM = "SKU 사양"
SKU_KEYS = ("sku", "capacity_gb", "speed_mts", "timings", "voltage_v")


def load_sku_rows(raw) -> list[dict] | None:
    """Read the SKU JSON written in the infobox. Blank is no rows; anything other than a list
    of objects is None, so every reader rejects the same malformed values.
    """
    text = re.sub(r"</?nowiki>", "", str(raw or ""), flags=re.I).strip()
    if not text:
        return []
    try:
        rows = json.loads(text)
    except (ValueError, TypeError):
        return None
    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        return None
    return rows


def sku_rows(record: dict) -> list[dict]:
    """Never zip independent family arrays into invented SKU combinations."""
    rows = []
    for sku in record.get("skus", []):
        if any(key in sku for key in SKU_KEYS[1:]):
            row = {key: sku[key] for key in SKU_KEYS if key in sku}
            if isinstance(row.get("speed_mts"), list):
                row["speed_mts"] = sorted(row["speed_mts"])
            rows.append(row)
    return rows


def infobox_fields(record: dict) -> dict[str, str]:
    rows = sku_rows(record)
    fields = record.get("fields", {})
    result = {}
    for param, scalar, multiple, sku_key, unit in (
        ("용량", "capacity", "capacity_gb", "capacity_gb", "GB"),
        ("동작 클럭", "speed", "speed_mts", "speed_mts", "MT/s"),
        ("동작 전압", "voltage", None, "voltage_v", "V"),
    ):
        if not any(row.get(sku_key) is not None for row in rows):
            continue
        values = []
        fact = fields.get(scalar) or {}
        if "value" in fact:
            values.append(float(fact["value"]))
        fact = (fields.get(multiple) or {}) if multiple else {}
        values.extend(fact.get("items", []))
        for row in rows:
            value = row.get(sku_key)
            if value is not None:
                values.extend(value if isinstance(value, list) else [value])
        if values:
            result[param] = " / ".join(number_text(v) for v in sorted(set(values))) + f" {unit}"
    timings = {row["timings"] for row in rows if row.get("timings")}
    if timings:
        common = (fields.get("timings") or {}).get("value")
        if common:
            timings.add(common)
        result["램 타이밍"] = " / ".join(sorted(timings))
    if rows:
        # Flat JSON rows keep SKU tuples intact across the wiki/filter boundary.
        # Escapes prevent template delimiters or HTML from changing the stored data.
        result[SKU_PARAM] = (
            json.dumps(rows, ensure_ascii=False, separators=(",", ":"))
            .replace("{{", r"\u007b\u007b")
            .replace("}}", r"\u007d\u007d")
            .replace("|", r"\u007c")
            .replace("<", r"\u003c")
            .replace(">", r"\u003e")
        )
    return result

"""RAM family summaries and explicit SKU combinations shared with the public filter."""

import json
import re

from app.products.values import number_text

SKU_PARAM = "SKU 사양"
SKU_KEYS = ("sku", "capacity_gb", "speed_mts", "timings", "voltage_v")
# The facts one SKU row states, by category. RAM SKUs are memory kits; SSD SKUs are one
# capacity (and heatsink option) of a drive family.
SKU_KEYS_BY_CATEGORY = {
    "ram": SKU_KEYS,
    "ssd": (
        "sku",
        "capacity_gb",
        "read_mbs",
        "write_mbs",
        "endurance_tbw",
        "heatsink",
        "price_amount",
        "price_currency",
        "price_region",
        "price_as_of",
    ),
}
SKU_CATEGORIES = frozenset(SKU_KEYS_BY_CATEGORY)
# The record field a row of SKU facts fills, so a spec every SKU states counts as stated.
SKU_FIELD_KEYS = {
    "ssd": {
        "capacity": "capacity_gb",
        "capacity_gb": "capacity_gb",
        "read_speed": "read_mbs",
        "write_speed": "write_mbs",
        "endurance": "endurance_tbw",
        "heatsink": "heatsink",
        "price": "price_amount",
    },
}


def stated_by_skus(category: str, skus) -> set[str]:
    """Record fields every SKU of a family states, through its own SKU facts."""
    rows = [s for s in skus or [] if isinstance(s, dict)]
    if not rows:
        return set()
    return {
        field
        for field, key in SKU_FIELD_KEYS.get(category, {}).items()
        if all(row.get(key) is not None for row in rows)
    }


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


def sku_rows(record: dict, category: str | None = None) -> list[dict]:
    """Never zip independent family arrays into invented SKU combinations."""
    keys = SKU_KEYS_BY_CATEGORY.get(category or record.get("category") or "ram", SKU_KEYS)
    rows = []
    for sku in record.get("skus", []):
        if any(key in sku for key in keys[1:]):
            row = {key: sku[key] for key in keys if key in sku}
            if isinstance(row.get("speed_mts"), list):
                row["speed_mts"] = sorted(row["speed_mts"])
            rows.append(row)
    return rows


def _sku_param(rows: list[dict]) -> str:
    # Flat JSON rows keep SKU tuples intact across the wiki/filter boundary.
    # Escapes prevent template delimiters or HTML from changing the stored data.
    return (
        json.dumps(rows, ensure_ascii=False, separators=(",", ":"))
        .replace("{{", r"\u007b\u007b")
        .replace("}}", r"\u007d\u007d")
        .replace("|", r"\u007c")
        .replace("<", r"\u003c")
        .replace(">", r"\u003e")
    )


def _number_list(values, unit: str) -> str:
    return " / ".join(number_text(v) for v in sorted(set(values))) + f" {unit}"


def ssd_infobox_fields(record: dict) -> dict[str, str]:
    """The rows an SSD family's SKUs fill: each capacity, speed and endurance a SKU states,
    the heatsink when every SKU agrees, and the SKU rows themselves.
    """
    rows = sku_rows(record, "ssd")
    if not rows:
        return {}
    result = {}
    for param, key, unit in (("용량", "capacity_gb", "GB"), ("내구성", "endurance_tbw", "TBW")):
        values = [row[key] for row in rows if row.get(key) is not None]
        if values:
            result[param] = _number_list(values, unit)
    speeds = [
        f"{label} {_number_list(values, 'MB/s')}"
        for label, key in (("읽기", "read_mbs"), ("쓰기", "write_mbs"))
        if (values := [row[key] for row in rows if row.get(key) is not None])
    ]
    if speeds:
        result["읽기/쓰기 속도"] = " / ".join(speeds)
    heatsinks = {row.get("heatsink") for row in rows}
    if len(heatsinks) == 1 and None not in heatsinks:
        result["방열판 여부"] = "예" if heatsinks.pop() else "아니요"
    result[SKU_PARAM] = _sku_param(rows)
    return result


def infobox_fields(record: dict) -> dict[str, str]:
    if record.get("category") == "ssd":
        return ssd_infobox_fields(record)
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
        result[SKU_PARAM] = _sku_param(rows)
    return result

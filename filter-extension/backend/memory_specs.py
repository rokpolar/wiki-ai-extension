"""RAM number sets and explicit SKU tuples; independent lists never imply a product."""

import json
import math
import re

from normalize import clean_text

SKU_FIELD = "SKU 사양"
SKU_FIELDS = ("용량", "동작 클럭", "램 타이밍", "동작 전압")
NUMBERS = {
    "용량": ("capacity_gb", "GB"),
    "동작 클럭": ("speed_mts", "MT/s"),
    "동작 전압": ("voltage_v", "V"),
}


def _kit(part):
    match = re.fullmatch(
        r"(\d+(?:\.\d+)?)\s*\(\s*(\d+(?:\.\d+)?)\s*[×x*]\s*(\d+)\s*\)",
        part,
        re.I,
    )
    if not match:
        return None
    total, per, count = float(match[1]), float(match[2]), int(match[3])
    if total != per * count or total <= 0 or per <= 0 or count <= 0:
        return False
    return {
        "kit_gb": int(total) if total.is_integer() else total,
        "module_gb": int(per) if per.is_integer() else per,
        "module_count": count,
    }


def capacity_scopes(raw):
    """Kit totals stay searchable. Module size is scope, not another kit capacity."""
    text = clean_text(raw)
    text = re.sub(r"GB", "", text, flags=re.I)
    text = re.sub(r"(?<=\d),(?=\d{3}(?:\D|$))", "", text)
    scopes = []
    for part in [item.strip() for item in text.split("/") if item.strip()]:
        kit = _kit(part)
        if kit is False:
            return None
        if kit:
            scopes.append(kit)
        elif re.fullmatch(r"\d+(?:\.\d+)?", part):
            value = float(part)
            scopes.append(
                {
                    "kit_gb": int(value) if value.is_integer() else value,
                    "module_gb": None,
                    "module_count": None,
                }
            )
        else:
            return None
    return scopes or None


def number_set(raw, unit):
    text = clean_text(raw)
    # MHz is a clock frequency; do not silently relabel it as a transfer rate.
    if unit == "MT/s" and re.search(r"[MG]Hz", text, re.I):
        return []
    text = re.sub(re.escape(unit), "", text, flags=re.I)
    text = re.sub(r"(?<=\d),(?=\d{3}(?:\D|$))", "", text)
    parts = [part.strip() for part in text.split("/") if part.strip()]
    if not parts:
        return []
    values = []
    for part in parts:
        if unit == "GB":
            kit = _kit(part)
            if kit is False:
                return []
            if kit:
                values.append(kit["kit_gb"])
                continue
        if not re.fullmatch(r"\d+(?:\.\d+)?", part):
            return []
        value = float(part)
        if (
            not math.isfinite(value)
            or value <= 0
            or unit == "MT/s"
            and not value.is_integer()
        ):
            return []
        values.append(int(value) if value.is_integer() else value)
    return sorted(set(values))


def _positive(value, integer=False):
    return (
        type(value) in (int, float)
        and math.isfinite(value)
        and value > 0
        and (not integer or type(value) is int)
    )


def read_skus(raw):
    if not raw:
        return [], "legacy"
    try:
        rows = json.loads(raw)
        if not isinstance(rows, list) or not 1 <= len(rows) <= 500:
            raise ValueError
        for row in rows:
            if (
                not isinstance(row, dict)
                or not isinstance(row.get("sku"), str)
                or not row["sku"].strip()
            ):
                raise ValueError
            if not any(
                key in row
                for key in ("capacity_gb", "speed_mts", "timings", "voltage_v")
            ):
                raise ValueError
            for key in ("capacity_gb", "voltage_v"):
                if key in row and not _positive(row[key]):
                    raise ValueError
            if "speed_mts" in row and (
                not isinstance(row["speed_mts"], list)
                or not row["speed_mts"]
                or any(not _positive(n, True) for n in row["speed_mts"])
            ):
                raise ValueError
            if "timings" in row and (
                not isinstance(row["timings"], str)
                or not row["timings"].strip()
                or "/" in row["timings"]
            ):
                raise ValueError
        return rows, "explicit"
    except (ValueError, TypeError, OverflowError):
        return [], "invalid"


def number_string(value):
    return str(int(value)) if float(value).is_integer() else str(value)


def attributes(fields):
    values = {
        field: number_set(fields.get(field, ""), unit)
        for field, (_, unit) in NUMBERS.items()
    }
    timings = [
        v.strip()
        for v in clean_text(fields.get("램 타이밍", "")).split("/")
        if v.strip()
    ]
    return {
        "values": values,
        "tags": {
            **{key: [number_string(n) for n in nums] for key, nums in values.items()},
            "램 타이밍": timings,
        },
        "num": {key: max(nums) for key, nums in values.items() if nums},
    }


def sku_attributes(fields):
    rows, status = read_skus(fields.get(SKU_FIELD, ""))
    common = attributes(fields)
    result = []
    for row in rows:
        values, tags = {}, {}
        for field, (key, _) in NUMBERS.items():
            if key in row:
                values[field] = row[key] if isinstance(row[key], list) else [row[key]]
            elif len(common["values"][field]) == 1:
                values[field] = common["values"][field]
            if field in values:
                tags[field] = [number_string(n) for n in values[field]]
        if row.get("timings"):
            tags["램 타이밍"] = [row["timings"]]
        elif len(common["tags"]["램 타이밍"]) == 1:
            tags["램 타이밍"] = common["tags"]["램 타이밍"]
        item = {"sku": row["sku"], "values": values, "tags": tags}
        for key in ("hardware_revision", "variant"):
            if isinstance(row.get(key), str) and row[key].strip():
                item[key] = row[key].strip()
        result.append(item)
    return result, status


def enrich_fields(fields):
    result = dict(fields)
    rows, _ = sku_attributes(fields)
    if not rows:
        return result
    for field, (_, unit) in NUMBERS.items():
        values = sorted({n for row in rows for n in row["values"].get(field, [])})
        if values:
            result[field] = " / ".join(number_string(n) for n in values) + " " + unit
    timings = sorted({t for row in rows for t in row["tags"].get("램 타이밍", [])})
    if timings:
        result["램 타이밍"] = " / ".join(timings)
    return result

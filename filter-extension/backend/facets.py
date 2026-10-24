"""TemplateData + 관측값으로 패싯(필터)을 자동 도출하고 override로 정교화한다."""

from __future__ import annotations

import re
from collections import Counter

from normalize import clean_text, distinct_values, numeric_ratio, parse_number
from memory_specs import number_set
from projection import (
    HIDDEN_FIELDS,
    read_projection,
    typed_numbers,
    numeric_definitions,
    canonical_tags,
    price_fact,
    legacy_quantity,
    legacy_dimensions,
)

TAG_MAX = 30  # tag 패싯으로 만들 최대 distinct 수
NUMERIC_THRESHOLD = 0.6  # 수치 비율 임계
MIN_FACET_COVERAGE = 2  # 자동 패싯이 되려면 최소 이만큼의 제품에 값이 있어야 함
IMAGE_PARAMS = {
    "사진",
    "대표사진",
    "대표 사진",
    "image",
    "photo",
    "썸네일",
    "thumbnail",
}
NAME_PARAMS = {"이름", "name", "제목"}
_MULTI_SPLIT_RE = re.compile(r"\s*[,/·;、]\s*")


def find_image_field(td: dict | None, observed: set[str]) -> str | None:
    """대표 이미지 필드명을 찾는다."""
    candidates = list((td or {}).get("params", {}).keys()) + list(observed)
    for name in candidates:
        if name in IMAGE_PARAMS:
            return name
    for name in candidates:
        low = name.casefold()
        if "사진" in name or low in {"image", "photo", "thumbnail"}:
            return name
    return None


def _split_multi(value: str) -> list[str]:
    parts = [clean_text(p) for p in _MULTI_SPLIT_RE.split(value)]
    return [p for p in parts if p]


def _candidate_fields(td: dict | None, items: list[dict]) -> list[str]:
    """패싯 후보 필드 순서(TemplateData 우선, 그다음 관측 신규 필드)."""
    order: list[str] = []
    if td:
        order.extend(td.get("param_order") or list(td.get("params", {}).keys()))
    for item in items:
        for key in item.get("fields", {}):
            if key not in order:
                order.append(key)
    return order


def _values_for(field: str, items: list[dict]) -> list[str]:
    return [item.get("fields", {}).get(field, "") for item in items]


def build_field_plan(
    td: dict | None, items: list[dict], override: dict | None
) -> list[dict]:
    """필드별 위젯/라벨/단위 계획을 만든다.

    각 항목: {field, widget, label, unit, multi}
    widget ∈ {range, tags, dimensions, search, hidden}
    """
    override = override or {}
    ov_fields = override.get("fields", {})
    td_params = (td or {}).get("params", {})
    observed = {k for it in items for k in it.get("fields", {})}
    image_field = find_image_field(td, observed)

    plan: list[dict] = []
    for field in _candidate_fields(td, items):
        if field == image_field or field in NAME_PARAMS or field in HIDDEN_FIELDS:
            continue

        ov = ov_fields.get(field, {})
        label = ov.get("label") or td_params.get(field, {}).get("label") or field
        unit = ov.get("unit")
        widget = ov.get("widget")

        values = _values_for(field, items)
        non_empty = [v for v in values if v and v.strip()]
        # override로 명시한 필드는 항상 유지. 자동 필드는 비교 가치를 위해
        # 최소 MIN_FACET_COVERAGE개 제품에 값이 있어야 패싯이 된다(영문 중복/잡값 노이즈 제거).
        if not ov and len(non_empty) < MIN_FACET_COVERAGE:
            continue

        if not widget:
            td_type = td_params.get(field, {}).get("type", "unknown")
            if any(canonical_tags(field, clean_text(value)) for value in non_empty):
                widget = "tags"
            elif td_type == "number" or numeric_ratio(values) >= NUMERIC_THRESHOLD:
                widget = "range"
            else:
                distinct = distinct_values(values)
                widget = "tags" if 0 < len(distinct) <= TAG_MAX else "search"

        if widget == "hidden":
            continue  # override로 명시적으로 숨긴 필드(패싯/표시/검색 모두 제외)

        multi = (
            bool(ov["multi"])
            if "multi" in ov
            else widget == "tags" and _looks_multi(non_empty)
        )
        plan.append(
            {
                "field": field,
                "widget": widget,
                "label": label,
                "unit": unit,
                "multi": multi,
                "number_set": bool(ov.get("number_set")),
            }
        )
    # Price axes are currency-specific. The original display field stays intact.
    expanded = []
    for spec in plan:
        field = spec["field"]
        if "가격" in field or "price" in field.casefold():
            axes = sorted(
                {
                    (p["currency"], p["price_kind"])
                    for item in items
                    if (p := price_fact(item.get("fields", {}), field))
                    and p["currency"] != "UNKNOWN"
                }
            )
            for currency, kind in axes:
                expanded.append(
                    {
                        **spec,
                        "field": field + "." + currency + "." + kind,
                        "source_field": field,
                        "widget": "range",
                        "currency": currency,
                        "price_kind": kind,
                        "unit": currency,
                        "label": spec["label"]
                        + " ("
                        + currency
                        + ", "
                        + {
                            "launch": "출시가",
                            "retail": "판매가",
                            "street": "시중가",
                            "msrp": "권장가",
                            "unspecified": "종류 미상",
                        }.get(kind, kind)
                        + ")",
                    }
                )
        elif spec["widget"] == "dimensions":
            axes = sorted(
                {
                    axis
                    for raw in _values_for(field, items)
                    for axis in legacy_dimensions(raw)
                }
            )
            for item in items:
                data = read_projection(item.get("fields", {}))
                axes += [
                    key[len(field) + 1 :]
                    for key in numeric_definitions(data)
                    if key.startswith(field + ".")
                ]
            for axis in dict.fromkeys(axes):
                expanded.append(
                    {
                        **spec,
                        "field": field + "." + axis,
                        "source_field": field,
                        "widget": "range",
                        "axis": axis,
                        "label": spec["label"] + " " + axis,
                    }
                )
        else:
            expanded.append(spec)
    existing = {s["field"] for s in expanded}
    # Fields absent from legacy TemplateData (GPU thickness, conditional limits)
    # are still discoverable when typed facts supply them.
    for item in items:
        data = read_projection(item.get("fields", {}))
        common, configs = typed_numbers(data)
        observed_numbers = {
            **common,
            **{key: value for row in configs for key, value in row["num"].items()},
        }
        for field, definition in numeric_definitions(data).items():
            if field not in existing and field in observed_numbers:
                expanded.append(
                    {
                        "field": field,
                        "widget": "range",
                        "multi": False,
                        "number_set": False,
                        **definition,
                    }
                )
                existing.add(field)
    return expanded


def _looks_multi(values: list[str]) -> bool:
    """값들이 콤마/슬래시 등으로 여러 값을 담는 경향인지."""
    multi = sum(1 for v in values if len(_split_multi(v)) > 1)
    return multi >= max(2, len(values) // 5)


def item_attributes(plan: list[dict], fields: dict) -> dict:
    """Separate useful display text from typed comparable facts."""
    display = {
        key: clean_text(raw)
        for key, raw in fields.items()
        if key not in HIDDEN_FIELDS and raw and raw.strip()
    }
    num, tags, values, money = {}, {}, {}, {}
    for field in fields:
        if "가격" in field or "price" in field.casefold():
            if price := price_fact(fields, field):
                money[field] = price
    data = read_projection(fields)
    typed, configurations = typed_numbers(data)
    for spec in plan:
        field = spec["field"]
        source = spec.get("source_field", field)
        raw = fields.get(source, "")
        if raw and raw.strip():
            display[source] = clean_text(raw)
        if spec.get("currency"):
            price = price_fact(fields, source)
            if price:
                money[source] = price
                if (
                    price["currency"] == spec["currency"]
                    and price["price_kind"] == spec["price_kind"]
                ):
                    num[field] = price["amount"]
            continue
        candidates = [
            row["num"][field] for row in configurations if field in row["num"]
        ]
        if field in typed:
            candidates.append(typed[field])
        if candidates:
            values[field] = sorted(set(candidates))
            # Conditional facts stay in their rows; no synthetic common maximum.
            if field in typed:
                num[field] = typed[field]
        elif data and field in numeric_definitions(data):
            # Typed unknowns may not be replaced by a number guessed from text.
            continue
        elif spec.get("axis"):
            n = legacy_dimensions(raw).get(spec["axis"])
            if n is not None:
                num[field] = n
        elif spec.get("number_set"):
            values[field] = number_set(raw, spec["unit"])
            tags[field] = [str(n) for n in values[field]]
            if values[field]:
                num[field] = max(values[field])
        elif spec["widget"] in ("range", "dimensions"):
            n = legacy_quantity(raw, spec.get("unit"))
            if n is not None:
                num[field] = n
        elif spec["widget"] == "tags" and raw.strip():
            text = clean_text(raw)
            tags[field] = canonical_tags(field, text) or (
                _split_multi(raw) if spec.get("multi") else [text]
            )
    return {
        "display": display,
        "num": num,
        "tags": tags,
        "values": values,
        "money": money,
        "configurations": configurations,
    }


def compute_facets(plan: list[dict], items: list[dict]) -> list[dict]:
    """계획 + 항목으로 최종 패싯(옵션/범위 포함) 목록을 만든다."""
    facets: list[dict] = []
    attrs = [item_attributes(plan, it.get("fields", {})) for it in items]
    for spec in plan:
        field = spec["field"]
        widget = spec["widget"]
        if widget in ("search", "hidden"):
            continue
        facet = {
            "field": field,
            "label": spec["label"],
            "widget": widget,
            "unit": spec.get("unit"),
            "number_set": spec.get("number_set", False),
            **(
                {"currency": spec["currency"], "price_kind": spec["price_kind"]}
                if spec.get("currency")
                else {}
            ),
        }
        if widget in ("range", "dimensions"):
            nums = [
                n
                for a in attrs
                for n in a["values"].get(
                    field, [a["num"][field]] if field in a["num"] else []
                )
            ]
            if not nums:
                continue
            facet["min"] = min(nums)
            facet["max"] = max(nums)
            if not facet["unit"]:
                units = [
                    u
                    for u in (
                        parse_number(it.get("fields", {}).get(field))[1] for it in items
                    )
                    if u
                ]
                facet["unit"] = Counter(units).most_common(1)[0][0] if units else None
        elif widget == "tags":
            counter: Counter = Counter()
            for a in attrs:
                for tag in set(a["tags"].get(field, [])):
                    counter[tag] += 1
            if not counter:
                continue
            facet["options"] = [
                {"value": v, "count": c}
                for v, c in (
                    sorted(counter.items(), key=lambda entry: float(entry[0]))
                    if spec.get("number_set")
                    else counter.most_common()
                )
            ]
        facets.append(facet)
    return facets

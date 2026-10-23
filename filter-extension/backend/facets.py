"""TemplateData + 관측값으로 패싯(필터)을 자동 도출하고 override로 정교화한다."""

from __future__ import annotations

import re
from collections import Counter

from normalize import clean_text, distinct_values, numeric_ratio, parse_number
from memory_specs import number_set
from product_specs import MEMORY_FIELDS, BOARD_FIELDS, PRICE_FIELDS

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
    td: dict | None, items: list[dict], override: dict | None, *, template=""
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
        if field == image_field or field in NAME_PARAMS:
            continue

        ov = ov_fields.get(field, {})
        label = ov.get("label") or td_params.get(field, {}).get("label") or field
        unit = ov.get("unit")
        widget = ov.get("widget")
        if widget == "hidden":
            continue
        if field == "메모리 모듈 규격":
            widget, ov = "tags", {"widget": "tags"}
        if (
            field in PRICE_FIELDS
            or field == "사이즈"
            and template == "Case"
            or field == "크기"
            and template == "GPU"
        ):
            widget = "search"
            ov = {**ov, "widget": widget}
        if field.startswith("price:"):
            _, price_field, currency, basis = field.split(":")
            label = f"{price_field} · {currency} · { {'launch':'출시', 'msrp':'권장 소비자가', 'retail':'판매가', 'unknown':'기준 미확인'}[basis]}"
            unit, widget, ov = currency, "range", {"widget": "range"}
        if field in MEMORY_FIELDS | BOARD_FIELDS | {
            "제조사",
            "칩셋제조사",
            "칩셋 제조사",
        }:
            widget = "tags"

        values = _values_for(field, items)
        non_empty = [v for v in values if v and v.strip()]
        # override로 명시한 필드는 항상 유지. 자동 필드는 비교 가치를 위해
        # 최소 MIN_FACET_COVERAGE개 제품에 값이 있어야 패싯이 된다(영문 중복/잡값 노이즈 제거).
        if not ov and len(non_empty) < MIN_FACET_COVERAGE:
            continue

        if not widget:
            td_type = td_params.get(field, {}).get("type", "unknown")
            if td_type == "number" or numeric_ratio(values) >= NUMERIC_THRESHOLD:
                widget = "range"
            else:
                distinct = distinct_values(values)
                widget = "tags" if 0 < len(distinct) <= TAG_MAX else "search"

        if widget == "hidden":
            continue  # override로 명시적으로 숨긴 필드(패싯/표시/검색 모두 제외)

        multi = bool(ov.get("multi")) or widget == "tags" and _looks_multi(non_empty)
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
    return plan


def _looks_multi(values: list[str]) -> bool:
    """값들이 콤마/슬래시 등으로 여러 값을 담는 경향인지."""
    multi = sum(1 for v in values if len(_split_multi(v)) > 1)
    return multi >= max(2, len(values) // 5)


def item_attributes(plan: list[dict], fields: dict, normalized=None) -> dict:
    """한 제품의 표시문자열/수치/태그를 계획에 따라 계산한다."""
    display: dict[str, str] = {}
    num: dict[str, float] = {}
    tags: dict[str, list[str]] = {}
    values = {}
    for spec in plan:
        field = spec["field"]
        raw = fields.get(field, "")
        if not raw or not raw.strip():
            continue
        text = clean_text(raw)
        display[field] = text
        widget = spec["widget"]
        if spec.get("number_set"):
            values[field] = number_set(raw, spec["unit"])
            tags[field] = [str(n) for n in values[field]]
            if values[field]:
                num[field] = max(values[field])
        elif widget in ("range", "dimensions"):
            n, _ = parse_number(raw)
            if n is not None:
                num[field] = n
        elif widget == "tags":
            tags[field] = _split_multi(raw) if spec.get("multi") else [text]
    if normalized:
        num.update(normalized["num"])
        tags.update(normalized["tags"])
        values.update(normalized["values"])
        display.update(normalized["display"])
        for field in normalized["values"]:
            if not normalized["values"][field]:
                num.pop(field, None)
    return {"display": display, "num": num, "tags": tags, "values": values}


def compute_facets(plan: list[dict], items: list[dict]) -> list[dict]:
    """계획 + 항목으로 최종 패싯(옵션/범위 포함) 목록을 만든다."""
    facets: list[dict] = []
    attrs = [
        item_attributes(plan, it.get("fields", {}), it.get("normalized"))
        for it in items
    ]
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
        }
        if widget in ("range", "dimensions"):
            nums = [
                value
                for a in attrs
                for value in a["values"].get(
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

"""제품 사실 값의 자료형과 결정적 렌더링.

값은 dict로 받는다. kind로 자료형을 고른다.
- quantity: {"value": 306.8, "unit": "mm", "tolerance": "±10%", "condition": "Silent 모드"}
- dimensions: {"axes": {"W": 225, "D": 400, "H": 110}, "unit": "mm"} (축 순서는 스키마가 정한다)
- integer, text, enum, bool, list(items), date({"value": "2024-05"}, 정밀도는 값 길이로 정한다)
- state: {"state": "unknown"} 또는 {"state": "not_applicable"}

unknown은 렌더링하지 않는다(칸을 비운다). not_applicable은 "해당 없음", false는 "아니요",
0은 "0 단위"로 쓴다. 넷을 서로 바꾸지 않는다. 조건과 허용 오차는 숫자 옆에 그대로 남긴다.
"""

from __future__ import annotations

import re
from datetime import date
from decimal import Decimal, InvalidOperation

UNKNOWN = "unknown"
NOT_APPLICABLE = "not_applicable"
_DATE_RE = re.compile(r"^(\d{4})(?:-(\d{2}))?(?:-(\d{2}))?$")


class ValueProblem(ValueError):
    pass


def number_text(value) -> str:
    """소수점 끝의 0을 지운 일정한 숫자 표기."""
    try:
        number = Decimal(str(value))
    except InvalidOperation as exc:
        raise ValueProblem(f"숫자가 아닙니다: {value!r}") from exc
    if isinstance(value, bool) or not number.is_finite():
        raise ValueProblem("유한한 숫자가 필요합니다 (boolean 제외).")
    text = format(number.normalize(), "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def wiki_safe(text: str) -> str:
    """틀 인자 값 안에서 칸 구분자와 틀 문법으로 읽히지 않게 한다."""
    text = text.replace("{{", "<nowiki>{{</nowiki>").replace("}}", "<nowiki>}}</nowiki>")
    return text.replace("|", "{{!}}")


def _suffix(value: dict) -> str:
    parts = []
    if value.get("tolerance"):
        parts.append(str(value["tolerance"]).strip())
    text = " ".join(parts)
    if value.get("condition"):
        text = f"{text} ({str(value['condition']).strip()})".strip()
    return f" {text}" if text else ""


def render_date(value: str) -> str:
    match = _DATE_RE.match(value or "")
    if not match:
        raise ValueProblem(f"날짜는 YYYY, YYYY-MM, YYYY-MM-DD 중 하나여야 합니다: {value!r}")
    year, month, day = match.groups()
    try:
        date(int(year), int(month or 1), int(day or 1))
    except ValueError as exc:
        raise ValueProblem("유효한 달력 날짜가 필요합니다.") from exc
    out = f"{year}년"
    if month:
        out += f" {int(month)}월"
    if day:
        out += f" {int(day)}일"
    return out


def render(spec: dict, value) -> str | None:
    """스키마 필드 정의와 값으로 인포박스 문자열을 만든다. unknown이면 None."""
    if value is None:
        return None
    if not isinstance(value, dict):
        raise ValueProblem("필드 값은 객체여야 합니다.")
    if isinstance(value, dict) and value.get("state") == UNKNOWN:
        return None
    if isinstance(value, dict) and value.get("state") == NOT_APPLICABLE:
        return "해당 없음"
    kind = spec["kind"]
    if kind == "quantity":
        unit = value.get("unit") or spec.get("unit") or ""
        if spec.get("unit") and unit != spec["unit"]:
            raise ValueProblem(f"단위가 {spec['unit']}이어야 합니다: {unit}")
        return f"{number_text(value['value'])} {unit}".strip() + _suffix(value)
    if kind == "number_set":
        items = value["items"]
        if not items or any(
            isinstance(v, bool) or not isinstance(v, (int, float)) or v <= 0 for v in items
        ):
            raise ValueProblem("양수 숫자 배열이 필요합니다.")
        if spec.get("integer") and any(type(v) is not int for v in items):
            raise ValueProblem("정수 배열이 필요합니다.")
        return (
            " / ".join(number_text(v) for v in sorted(set(items)))
            + f" {spec['unit']}"
            + _suffix(value)
        )
    if kind == "integer":
        if type(value.get("value")) is not int:
            raise ValueProblem("정수가 필요합니다.")
        unit = spec.get("unit") or ""
        return f"{value['value']} {unit}".strip() + _suffix(value)
    if kind == "dimensions":
        axes = value.get("axes") or {}
        order = spec["axes"]
        missing = [axis for axis in order if axis not in axes]
        if missing:
            raise ValueProblem(f"치수 축이 빠졌습니다: {', '.join(missing)}")
        unit = value.get("unit") or spec.get("unit")
        if unit != spec.get("unit"):
            raise ValueProblem("치수 단위가 스키마와 다릅니다.")
        body = " × ".join(number_text(axes[axis]) for axis in order)
        return f"{body} {unit} ({'×'.join(order)})" + _suffix(value)
    if kind == "bool":
        if not isinstance(value.get("value"), bool):
            raise ValueProblem("참/거짓 값이 필요합니다.")
        return "예" if value["value"] else "아니요"
    if kind == "enum":
        if value.get("value") not in spec["choices"]:
            raise ValueProblem(f"허용 값이 아닙니다: {value.get('value')!r}")
        return spec.get("labels", {}).get(value["value"], value["value"]) + _suffix(value)
    if kind == "date":
        return render_date(str(value.get("value") or "")) + _suffix(value)
    if kind == "text":
        text = str(value.get("value") or "").strip()
        return text + _suffix(value)
    if kind == "price":
        for key in ("amount", "currency", "region", "as_of"):
            if value.get(key) in (None, ""):
                raise ValueProblem(f"가격에는 {key}가 필요합니다 (지역·시점을 지우지 않는다).")
        context = f"{value['region']}, {render_date(value['as_of'])}"
        if value.get("condition"):
            context += f", {value['condition']}"
        amount = Decimal(number_text(value["amount"]))
        return f"{amount:,f} {value['currency']} ({context})"
    if kind == "warranty":
        if value.get("years") in (None, ""):
            raise ValueProblem("보증에는 years가 필요합니다.")
        context = ", ".join(str(value[k]) for k in ("region", "condition") if value.get(k))
        return f"{number_text(value['years'])}년" + (f" ({context})" if context else "")
    if kind == "mount":
        return (
            f"{value['position']}: {number_text(value['size'])} mm × {value['count']}"
            + (
                f", 최대 두께 {number_text(value['max_thickness'])} mm"
                if "max_thickness" in value
                else ""
            )
            + _suffix(value)
        )
    if kind == "list":
        items = value.get("items") or []
        return ", ".join(render(spec["item"], item) or "" for item in items if item is not None)
    raise ValueProblem(f"알 수 없는 자료형: {kind}")

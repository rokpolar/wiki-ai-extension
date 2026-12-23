"""Product fact types and deterministic rendering. Values are dictionaries selected by kind:
quantity (value, unit, tolerance, condition), dimensions (axes and unit; schema sets axis
order), integer, text, enum, bool, list(items), date(value; length sets precision), or
state. Render unknown as an empty field, not_applicable as the Korean not-applicable label,
false as the Korean no label, and zero with its unit. Keep these states distinct and retain
conditions and tolerances beside numbers.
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


_OPEN = {"(": ")", "[": "]", "（": "）"}
_CLOSE = set(_OPEN.values())


def split_list(parts, separators: str = ",") -> list[str]:
    """Split a list at separators outside brackets. `parts` is a string or a sequence of
    (text, splittable) pieces; a piece that is not splittable, such as a link, stays whole.
    An unmatched bracket is refused, since the item boundaries would be a guess.
    """
    pieces = [(parts, True)] if isinstance(parts, str) else parts
    items, current, stack = [], "", []
    for text, splittable in pieces:
        if not splittable:
            current += text
            continue
        for char in text:
            if char in _OPEN:
                stack.append(_OPEN[char])
            elif char in _CLOSE:
                if not stack or stack.pop() != char:
                    raise ValueProblem("괄호 짝이 맞지 않아 목록 항목을 나눌 수 없습니다.")
            if char in separators and not stack:
                items.append(current)
                current = ""
            else:
                current += char
    if stack:
        raise ValueProblem("괄호 짝이 맞지 않아 목록 항목을 나눌 수 없습니다.")
    return [item.strip() for item in [*items, current] if item.strip()]


def number_text(value) -> str:
    """Format numbers consistently without trailing fractional zeros."""
    try:
        number = Decimal(str(value))
    except InvalidOperation as exc:
        raise ValueProblem(f"숫자가 아닙니다: {value!r}") from exc
    if isinstance(value, bool) or not number.is_finite():
        raise ValueProblem("유한한 숫자가 필요합니다 (boolean 제외).")
    text = format(number.normalize(), "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def wiki_safe(text: str) -> str:
    """Escape separators and template syntax inside template argument values."""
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


def _shown_in_larger(value, factor) -> bool:
    """A value of at least one larger unit that it divides into in at most three decimals
    (1500 GB is 1.5 TB; 1234.5 GB stays GB).
    """
    try:
        number = Decimal(str(value))
    except InvalidOperation:
        return False
    if not number.is_finite() or number < factor:
        return False
    return (number / Decimal(factor)).as_tuple().exponent >= -3


def render(spec: dict, value) -> str | None:
    """Render an infobox value from its schema field; return None for unknown."""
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
        larger = spec.get("larger_unit")
        if larger and unit == spec.get("unit") and _shown_in_larger(value["value"], larger[1]):
            # 18000 GB is shown as 18 TB; the stored value stays GB.
            shown = Decimal(str(value["value"])) / Decimal(larger[1])
            return f"{number_text(shown)} {larger[0]}" + _suffix(value)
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
                raise ValueProblem(f"가격에는 {key}가 필요합니다 (지역, 시점을 지우지 않는다).")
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


_NUMBER = r"[+-]?(?:(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?|\.\d+)"
# In a list, a comma between digits may group thousands (1,000 W), mark a decimal (2,5")
# or separate items (600,800 RPM). Such a value is refused, not guessed.
AMBIGUOUS_LIST_COMMA = re.compile(r"\d,\d")
AMBIGUOUS_LIST_COMMA_MESSAGE = (
    "숫자 사이 쉼표가 천 단위, 소수점, 목록 구분 중 무엇인지 알 수 없습니다. "
    '예: 1000 W, 2.5", 600 RPM, 800 RPM'
)
_UNIT_ALIAS = {"nit": "cd/m²", "nits": "cd/m²"}


def _core(value: dict) -> dict:
    if not isinstance(value, dict):
        return {}
    if value.get("state"):
        return {"state": value["state"]}
    return {
        key: value[key]
        for key in (
            "value",
            "unit",
            "axes",
            "items",
            "amount",
            "currency",
            "region",
            "as_of",
            "years",
            "condition",
            "tolerance",
        )
        if key in value and value[key] not in ("", None, [])
    }


def _condition(text: str) -> tuple[str, str]:
    match = re.fullmatch(r"(.*?)\s+\(([^()]*)\)\s*", text.strip())
    if not match:
        return text.strip(), ""
    return match.group(1).strip(), match.group(2).strip()


def parse_date(text: str) -> str:
    text = text.strip()
    iso = _DATE_RE.fullmatch(text)
    if iso:
        render_date(text)
        return text
    match = re.fullmatch(r"(\d{4})년(?:\s*(\d{1,2})월(?:\s*(\d{1,2})일)?)?", text)
    if not match:
        raise ValueProblem(f"날짜를 확인하지 못했습니다: {text!r}")
    year, month, day = match.groups()
    value = year
    if month:
        value += f"-{int(month):02d}"
    if day:
        value += f"-{int(day):02d}"
    render_date(value)
    return value


def parse(spec: dict, text: str) -> dict:
    """Loose display text to a structured fact. Unknown units and extra numbers stay errors."""
    raw = " ".join(str(text or "").split())
    if raw in {"", "미상", "알 수 없음", "unknown"}:
        return {"state": UNKNOWN}
    if raw == "해당 없음":
        return {"state": NOT_APPLICABLE}
    kind = spec["kind"]
    if kind == "bool":
        token = raw.casefold()
        if token in {"예", "yes", "true"} or raw == "1":
            return {"value": True}
        if token in {"아니요", "아니오", "no", "false"} or raw == "0":
            return {"value": False}
        raise ValueProblem(
            "예, 아니요, 해당 없음만 참/거짓으로 읽습니다. 0과 거짓을 수치로 바꾸지 않습니다."
        )
    if kind == "date":
        body, condition = _condition(raw)
        result = {"value": parse_date(body)}
        if condition:
            result["condition"] = condition
        return result
    if kind == "text":
        body, condition = _condition(raw)
        result = {"value": body}
        if condition:
            result["condition"] = condition
        return result
    if kind == "enum":
        body, condition = _condition(raw)
        labels = {label.casefold(): key for key, label in spec.get("labels", {}).items()}
        found = labels.get(body.casefold())
        if found is None:
            found = next(
                (choice for choice in spec["choices"] if choice.casefold() == body.casefold()), None
            )
        if found is None:
            raise ValueProblem(f"허용 값이 아닙니다: {body!r}")
        result = {"value": found}
        if condition:
            result["condition"] = condition
        return result
    if kind in {"quantity", "integer"}:
        body, condition = _condition(raw)
        unit = spec.get("unit") or ""
        # The schema's own unit first, so a unit with a digit in it (mmH2O) reads as itself.
        unit_pattern = rf"{re.escape(unit)}|[^\d\s]+" if unit else r"[^\d\s]+"
        match = re.fullmatch(rf"({_NUMBER})\s*({unit_pattern})?", body)
        if not match:
            raise ValueProblem(f"값과 단위를 확인하세요: {raw!r}")
        number, given = match.group(1).replace(",", ""), match.group(2) or ""
        given = _UNIT_ALIAS.get(given.casefold(), given)
        larger = spec.get("larger_unit") if kind == "quantity" else None
        if larger and given.casefold() == larger[0].casefold():
            # An exact, maker-defined scale (1 TB = 1000 GB), never an estimate.
            scaled = Decimal(number) * Decimal(larger[1])
            number, given = format(scaled.normalize(), "f"), unit
        if unit and given and given != unit:
            raise ValueProblem(f"단위를 변환하지 않습니다: {given} -> {unit}")
        if unit and not given:
            given = unit
        if kind == "integer" and "." in number:
            raise ValueProblem("정수가 필요합니다.")
        result = {"value": int(number)} if kind == "integer" else {}
        if kind == "quantity":
            result = {
                "value": float(number) if "." in number else int(number),
                "unit": given or unit,
            }
        elif unit:
            result["unit"] = unit
        if condition:
            result["condition"] = condition
        render(spec, result)
        return result
    if kind == "number_set":
        body, condition = _condition(raw)
        match = re.fullmatch(rf"(.+?)\s*{re.escape(spec['unit'])}", body)
        if not match:
            raise ValueProblem("목록과 단위가 필요합니다.")
        items = []
        for part in re.split(r"\s*/\s*", match.group(1)):
            if not re.fullmatch(_NUMBER, part):
                raise ValueProblem("목록의 값을 하나로 합치지 않습니다.")
            number = part.replace(",", "")
            items.append(int(float(number)) if float(number).is_integer() else float(number))
        # Display order is numeric. This does not pair the list with another field.
        items = sorted(set(items), key=lambda number: Decimal(str(number)))
        result = {"items": items, "unit": spec["unit"]}
        if condition:
            result["condition"] = condition
        render(spec, result)
        return result
    if kind == "dimensions":
        match = re.fullmatch(
            rf"(.+?)\s*{re.escape(spec['unit'])}\s*\(([^()]+)\)(?:\s*\(([^()]*)\))?",
            raw,
        )
        if not match or tuple(part.strip() for part in match.group(2).split("×")) != tuple(
            spec["axes"]
        ):
            raise ValueProblem(
                "치수는 축 순서를 명시한 형식만 읽습니다. 예: 135 × 335 × 220 mm (W×D×H)"
            )
        numbers = [part.strip() for part in re.split(r"\s*[×xX]\s*", match.group(1))]
        if len(numbers) != len(spec["axes"]) or any(not re.fullmatch(_NUMBER, n) for n in numbers):
            raise ValueProblem("각 축의 값이 필요합니다.")
        result = {
            "axes": {
                axis: float(n) if "." in n else int(n)
                for axis, n in zip(spec["axes"], numbers, strict=True)
            },
            "unit": spec["unit"],
        }
        if match.group(3):
            # The renderer writes a condition after the axes; read it back.
            result["condition"] = " ".join(match.group(3).split())
        return result
    if kind == "price":
        match = re.fullmatch(
            rf"({_NUMBER})\s+([A-Z]{{3}})\s+\(([^,]+),\s*([^,)]+)(?:,\s*([^)]+))?\)",
            raw,
        )
        if not match:
            raise ValueProblem("가격은 금액, 통화, 지역, 시점을 함께 적어야 합니다.")
        amount, currency, region, as_of, condition = match.groups()
        result = {
            "amount": float(amount.replace(",", "")),
            "currency": currency,
            "region": region.strip(),
            "as_of": parse_date(as_of.strip()),
        }
        if condition:
            result["condition"] = condition.strip()
        render(spec, result)
        return result
    if kind == "warranty":
        match = re.fullmatch(r"([0-9]+(?:\.[0-9]+)?)년(?:\s*\(([^)]+)\))?", raw)
        if not match:
            raise ValueProblem("보증 기간을 확인하세요.")
        result = {"years": float(match.group(1)) if "." in match.group(1) else int(match.group(1))}
        if match.group(2):
            result["condition"] = match.group(2).strip()
        render(spec, result)
        return result
    if kind == "list":
        items = [parse(spec["item"], part) for part in split_list(raw)]
        return {"items": items}
    raise ValueProblem(f"이 자료형은 표시 문자열에서 자동 정규화하지 않습니다: {kind}")


def facts_equal(left: dict, right: dict) -> bool:
    left, right = _core(left), _core(right)
    for key in set(left) | set(right):
        a, b = left.get(key), right.get(key)
        if isinstance(a, bool) or isinstance(b, bool):
            if a != b:
                return False
        elif isinstance(a, (int, float)) and isinstance(b, (int, float)):
            if Decimal(str(a)) != Decimal(str(b)):
                return False
        elif isinstance(a, dict) and isinstance(b, dict):
            if set(a) != set(b) or any(Decimal(str(a[k])) != Decimal(str(b[k])) for k in a):
                return False
        elif isinstance(a, list) and isinstance(b, list):
            if len(a) != len(b):
                return False
            for item_a, item_b in zip(a, b, strict=True):
                if isinstance(item_a, dict) or isinstance(item_b, dict):
                    item_a = item_a if isinstance(item_a, dict) else {}
                    item_b = item_b if isinstance(item_b, dict) else {}
                    if not facts_equal(item_a, item_b):
                        return False
                elif Decimal(str(item_a)) != Decimal(str(item_b)):
                    return False
        elif a != b:
            return False
    return True


def canonical_text(spec: dict, text: str) -> str:
    """Return the shared display form when the structured meaning survives a render round-trip."""
    parsed = parse(spec, text)
    if parsed.get("state") == UNKNOWN:
        raise ValueProblem("알 수 없는 값을 빈 칸으로 지우지 않습니다.")
    shown = render(spec, parsed)
    if not shown:
        raise ValueProblem("표시값을 만들지 못했습니다.")
    if not facts_equal(parse(spec, shown), parsed):
        raise ValueProblem("정규화 결과가 원래 의미와 다릅니다.")
    return shown


# Plain numbers only: a thousands separator (7,450) is not a written speed, as before.
_SPEED_NUMBER = r"(?:\d+(?:\.\d+)?|\.\d+)"
_SPEED_SET = rf"{_SPEED_NUMBER}(?:\s*/\s*{_SPEED_NUMBER})*"


def ssd_speed_sets(text: str) -> tuple[list, list] | None:
    """An SSD speed row as (read speeds, write speeds): one or several MB/s values each, as a
    family's SKUs give them. Either part alone is a row whose other part is unknown.
    """

    def numbers(group):
        if not group:
            return []
        out = sorted({float(n) for n in re.split(r"\s*/\s*", group)})
        return [int(n) if n.is_integer() else n for n in out]

    both = re.fullmatch(rf"읽기\s+({_SPEED_SET})\s*MB/s\s*/\s*쓰기\s+({_SPEED_SET})\s*MB/s", text)
    if both:
        return numbers(both[1]), numbers(both[2])
    alone = re.fullmatch(rf"(읽기|쓰기)\s+({_SPEED_SET})\s*MB/s", text)
    if alone:
        return (numbers(alone[2]), []) if alone[1] == "읽기" else ([], numbers(alone[2]))
    return None

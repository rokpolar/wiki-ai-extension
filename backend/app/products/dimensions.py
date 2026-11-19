"""Read a displayed W×D×H value and test it against form factors with fixed axes."""

import re

import mwparserfromhell

AXIS_ORDER = ("W", "D", "H")
_NUMBER = r"(\d+(?:\.\d+)?)"
_SEPARATOR = r"\s*(?:mm)?\s*(?:\(?([WDH])\)?)?\s*[×xX*]\s*"
_TRIPLE = re.compile(
    rf"^\s*{_NUMBER}{_SEPARATOR}{_NUMBER}{_SEPARATOR}{_NUMBER}\s*(?:mm)?\s*(?:\(?([WDH])\)?)?\s*"
    r"(?:\(\s*([WDH])\s*[×xX*]\s*([WDH])\s*[×xX*]\s*([WDH])\s*\))?\s*$",
    re.IGNORECASE,
)
# SFX and SFX-L share the same face; only the depth differs.
_FIXED_AXES = {"sfx": {"W": 125.0, "H": 63.5}, "sfx-l": {"W": 125.0, "H": 63.5}}
_TOLERANCE_MM = 3.0


def parse_display(text):
    """Return {axes, order, labelled} for one W×D×H value, or None for composite text."""
    match = _TRIPLE.match(text or "")
    if not match:
        return None
    first, axis1, second, axis2, third, axis3, *suffix = match.groups()
    inline = [axis1, axis2, axis3]
    labels = suffix if all(suffix) else inline if all(inline) else None
    order = tuple(label.upper() for label in labels) if labels else AXIS_ORDER
    if sorted(order) != sorted(AXIS_ORDER):
        return None
    values = (float(first), float(second), float(third))
    return {"axes": dict(zip(order, values, strict=True)), "order": order, "labelled": bool(labels)}


def _shown(text):
    """The visible text without references, as the fact parser reads it."""
    code = mwparserfromhell.parse(text or "")
    # Innermost first, so removing an outer reference never detaches an inner one.
    for tag in reversed(code.filter_tags()):
        if str(tag.tag).strip().casefold() == "ref":
            code.remove(tag)
    return code.strip_code().strip()


def axis_problem(category, params):
    """Return a problem for a displayed size, or None. Unreadable text is not a problem here."""
    text = params.get("크기") or ""
    # References and a note after the axes, e.g. "(W×D×H) (enclosure)", do not exempt it.
    shown = _shown(text)
    parsed = parse_display(shown) or parse_display(re.sub(r"\s*\([^()]*\)\s*$", "", shown))
    if not parsed:
        return None
    if category == "psu":
        fixed = _FIXED_AXES.get(str(params.get("폼팩터") or "").strip().casefold())
        if fixed and any(
            abs(parsed["axes"][axis] - expected) > _TOLERANCE_MM for axis, expected in fixed.items()
        ):
            return {
                "kind": "fixed_axis",
                "value": text,
                "message": "SFX 규격은 W 125 mm, H 63.5 mm입니다. 축 순서를 확인하세요.",
            }
    if parsed["order"] != AXIS_ORDER:
        return {
            "kind": "order",
            "value": text,
            "message": "크기는 W×D×H 순서로 적습니다.",
        }
    return None

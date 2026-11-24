"""Which specs a product is expected to state: core and recommended fields, minus those that
cannot apply to it. Validation and the audit share these rules so a field that does not apply
is never reported as missing by one and accepted by the other.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from typing import Any

from app.products.infobox import research_targets
from app.products.memory import stated_by_skus
from app.products.record import CORE_FIELDS
from app.products.schema import CATEGORIES

# A PSU's recommended specs are those a buyer compares; its core specs come from CORE_FIELDS.
PSU_RECOMMENDED = ("dimensions", "efficiency", "modularity", "connectors", "fan", "warranty")


def recommended_fields(category: str) -> tuple[str, ...]:
    if category == "psu":
        return PSU_RECOMMENDED
    return tuple(k for k, s in CATEGORIES[category]["fields"].items() if s.get("major"))


def _value(fields: Mapping[str, Any], key: str) -> str:
    fact = fields.get(key)
    if isinstance(fact, dict) and isinstance(fact.get("value"), str):
        return fact["value"]
    return ""


# A 2.5-inch drive bay size, not a 2.5 mm thickness inside an M.2 form factor.
_TWO_AND_A_HALF_INCH = re.compile(r"(?<![\d.])2\.5\s*(?:인치|형|inch|in\b|\"|″)", re.IGNORECASE)

# (category, field) -> predicate on the record's facts that is True when the field cannot
# apply. A deciding fact that is missing never rules a field out.
_NOT_APPLICABLE: dict[tuple[str, str], Callable[[Mapping[str, Any]], bool]] = {
    # An air cooler has no radiator.
    ("cpu_cooler", "radiator_size"): lambda f: _value(f, "cooling_type") == "air",
    # NVMe protocol versions do not describe a SATA drive.
    ("ssd", "protocol"): lambda f: "sata" in _value(f, "interface").casefold(),
    # A 2.5-inch drive is not sold with an M.2 heatsink.
    ("ssd", "heatsink"): lambda f: bool(_TWO_AND_A_HALF_INCH.search(_value(f, "form_factor"))),
}


def views(record: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The facts of each infobox a record shows: the common facts plus each revision's own,
    or the common facts alone. Malformed parts read as empty.
    """
    common = record.get("fields")
    common = dict(common) if isinstance(common, dict) else {}
    revisions = record.get("revisions")
    revisions = [r for r in revisions if isinstance(r, dict)] if isinstance(revisions, list) else []
    out = []
    for revision in revisions:
        own = revision.get("fields")
        out.append({**common, **(own if isinstance(own, dict) else {})})
    return out or [common]


def applies(category: str, key: str, fields: Mapping[str, Any]) -> bool:
    """Whether a product with these facts is expected to state `key`."""
    rule = _NOT_APPLICABLE.get((category, key))
    return not (rule and rule(fields))


def applies_to_any(category: str, key: str, facts: list[Mapping[str, Any]]) -> bool:
    """Whether `key` applies to any infobox of a page: one revision that needs it is enough."""
    return any(applies(category, key, f) for f in facts) if facts else True


def missing(
    category: str, facts: list[Mapping[str, Any]], stated: set[str]
) -> dict[str, list[str]]:
    """Core and recommended fields that apply to the product but are not in `stated`."""
    core = CORE_FIELDS.get(category, set())

    def gaps(keys):
        return [k for k in keys if k not in stated and applies_to_any(category, k, facts)]

    return {
        "core": gaps(sorted(core)),
        "recommended": gaps(k for k in recommended_fields(category) if k not in core),
    }


def _stated(fact: Any) -> bool:
    """A fact counts as stated unless it is absent or an explicit unknown; 해당 없음 counts."""
    return isinstance(fact, dict) and fact.get("state") != "unknown"


def coverage(record: Mapping[str, Any]) -> dict[str, list[str]]:
    """The applicable core and recommended infobox rows a product record leaves empty, named
    by the row a writer fills. On a page with one infobox per revision a spec counts when
    it is common or stated for every revision. A row holding several facts (코어/스레드)
    counts as filled when any of them is stated, as the audit reads the row.
    """
    category = record["category"]
    fields = record.get("fields") if isinstance(record.get("fields"), dict) else {}
    stated = {k for k, v in fields.items() if _stated(v)}
    revisions = [r for r in record.get("revisions") or [] if isinstance(r, dict)]
    if revisions:
        per = [
            {k for k, v in (r.get("fields") or {}).items() if _stated(v)}
            for r in revisions
            if isinstance(r.get("fields") or {}, dict)
        ]
        if per:
            stated |= set.intersection(*per)
    rows: dict[str, str] = {}
    for target in research_targets(category):
        for path in target["record_paths"]:
            if path.startswith("fields."):
                rows.setdefault(path.removeprefix("fields."), target["param"])
    row_keys: dict[str, set[str]] = {}
    for key, param in rows.items():
        row_keys.setdefault(param, set()).add(key)
    stated |= stated_by_skus(category, record.get("skus"))
    gaps = missing(category, views(record), stated)
    out: dict[str, list[str]] = {}
    for kind, keys in gaps.items():
        names = []
        for key in keys:
            row = rows.get(key, key)
            if row_keys.get(row, {key}) & stated:
                continue
            names.append(row)
        out[kind] = list(dict.fromkeys(names))
    return out

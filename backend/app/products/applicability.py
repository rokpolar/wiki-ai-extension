"""Which specs a product is expected to state: core and recommended fields, minus those that
cannot apply to it. Validation and the audit share these rules so a field that does not apply
is never reported as missing by one and accepted by the other.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from typing import Any

from app.products.infobox import research_targets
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


# (category, field) -> predicate on the record's facts that is True when the field cannot
# apply. A deciding fact that is missing never rules a field out.
_NOT_APPLICABLE: dict[tuple[str, str], Callable[[Mapping[str, Any]], bool]] = {
    # An air cooler has no radiator.
    ("cpu_cooler", "radiator_size"): lambda f: _value(f, "cooling_type") == "air",
    # NVMe protocol versions do not describe a SATA drive.
    ("ssd", "protocol"): lambda f: "sata" in _value(f, "interface").casefold(),
    # A 2.5-inch drive is not sold with an M.2 heatsink.
    ("ssd", "heatsink"): lambda f: "2.5" in _value(f, "form_factor"),
}


def applies(category: str, key: str, fields: Mapping[str, Any]) -> bool:
    """Whether a product with these facts is expected to state `key`."""
    rule = _NOT_APPLICABLE.get((category, key))
    return not (rule and rule(fields))


def missing(category: str, fields: Mapping[str, Any], stated: set[str]) -> dict[str, list[str]]:
    """Core and recommended fields that apply to the product but are not in `stated`."""
    core = CORE_FIELDS.get(category, set())

    def gaps(keys):
        return [k for k in keys if k not in stated and applies(category, k, fields)]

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
    it is common or stated for every revision.
    """
    category = record["category"]
    fields = record.get("fields") or {}
    stated = {k for k, v in fields.items() if _stated(v)}
    revisions = [r for r in record.get("revisions") or [] if isinstance(r, dict)]
    if revisions:
        per = [{k for k, v in (r.get("fields") or {}).items() if _stated(v)} for r in revisions]
        stated |= set.intersection(*per)
    rows = {}
    for target in research_targets(category):
        for path in target["record_paths"]:
            if path.startswith("fields."):
                rows.setdefault(path.removeprefix("fields."), target["param"])
    gaps = missing(category, fields, stated)
    return {
        kind: list(dict.fromkeys(rows.get(key, key) for key in keys)) for kind, keys in gaps.items()
    }

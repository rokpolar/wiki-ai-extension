"""One display-format contract for product infoboxes.

Schema kinds stay in schema.py. This module only decides which visible strings
can be rewritten and how TemplateData/Page Forms should ask for them.
"""

from __future__ import annotations

from app.products.infobox import template_params
from app.products.schema import CATEGORIES
from app.products.values import ValueProblem, canonical_text

# New device templates are edited with the same forms, but Cargo indexing stays
# manual until a compatibility review. Existing part templates are unchanged.
CARGO_DEFERRED = frozenset({"laptop", "minipc", "monitor", "tablet_pc"})


def specs_for_param(category: str, param: str) -> list[dict]:
    schema = CATEGORIES[category]
    found = []
    for section in ("fields", "configurations"):
        for spec in schema.get(section, {}).values():
            if spec.get("param") == param:
                found.append(spec)
    return found


def rewrite_normalizable(node, category: str) -> list[dict]:
    """Replace only strings whose structured meaning survives a render round-trip.

    Ambiguous parameters, references, and values the parser cannot read stay as written.
    """
    changes = []
    for param in template_params(category):
        specs = specs_for_param(category, param)
        if len(specs) != 1 or not node.has(param):
            continue
        raw = str(node.get(param).value).strip()
        if not raw or "<ref" in raw.casefold() or "[[" in raw:
            continue
        try:
            shown = canonical_text(specs[0], raw)
        except (ValueProblem, KeyError, TypeError):
            continue
        if shown == raw:
            continue
        node.get(param).value = shown
        changes.append({"param": param, "before": raw, "after": shown, "status": "format_only"})
    return changes


def templatedata_type(spec: dict) -> str:
    # Unit-bearing and Korean date strings are not MediaWiki number/date/boolean values.
    if spec.get("unit") or spec["kind"] in {
        "quantity",
        "integer",
        "number_set",
        "dimensions",
        "date",
        "price",
        "warranty",
        "bool",
        "enum",
    }:
        return "line"
    return "line"


def suggested_values(spec: dict) -> list[str]:
    if spec["kind"] == "bool":
        return ["예", "아니요", "해당 없음"]
    if spec["kind"] == "enum":
        return [spec.get("labels", {}).get(choice, choice) for choice in spec["choices"]]
    return []


def form_input(category: str, param: str) -> str:
    if param in {"정규화 사양", "문서 상태"}:
        return "hidden"
    if param == "SKU 사양":
        return "textarea"
    specs = specs_for_param(category, param)
    if len(specs) != 1:
        return "text"
    spec = specs[0]
    if spec["kind"] == "enum":
        values = ",".join(suggested_values(spec))
        return f"dropdown|values={values}"
    if spec["kind"] == "bool":
        return "dropdown|values=예,아니요,해당 없음"
    return "text"


def classify_display(category: str, param: str, raw: str) -> dict:
    specs = specs_for_param(category, param)
    row = {"param": param, "before": raw, "after": raw, "status": "preserved"}
    if len(specs) != 1:
        row["status"] = "composite_or_identity"
        return row
    if "<ref" in raw.casefold() or "[[" in raw:
        row["status"] = "preserved_reference"
        return row
    try:
        shown = canonical_text(specs[0], raw)
    except (ValueProblem, KeyError, TypeError) as exc:
        row["status"] = "unresolved"
        row["message"] = str(exc)
        return row
    if shown != raw.strip():
        row.update(after=shown, status="format_only")
    else:
        row["status"] = "already_standard"
    return row

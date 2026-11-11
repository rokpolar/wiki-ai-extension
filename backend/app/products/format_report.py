"""Read-only infobox formatting reports."""

import mwparserfromhell

from app.products.format_contract import classify_display
from app.products.infobox import category_for_template


def report_wikitext(title: str, wikitext: str, revision_id: int | None = None) -> dict:
    code = mwparserfromhell.parse(wikitext or "")
    templates = code.filter_templates(recursive=False)
    chosen = None
    category = None
    for template in templates:
        name = str(template.name).strip().split(":")[-1]
        category = category_for_template(name)
        if category:
            chosen = template
            break
    if chosen is None:
        return {
            "page_title": title,
            "revision_id": revision_id,
            "category": None,
            "changes": [],
            "writes": "none",
            "apply": "not_a_product_infobox",
        }
    changes = []
    for param in chosen.params:
        key = str(param.name).strip()
        if key in {"정규화 사양", "문서 상태"}:
            continue
        changes.append(classify_display(category, key, str(param.value).strip()))
    counts: dict[str, int] = {}
    for row in changes:
        counts[row["status"]] = counts.get(row["status"], 0) + 1
    return {
        "page_title": title,
        "revision_id": revision_id,
        "category": category,
        "changes": changes,
        "counts": counts,
        "writes": "none",
        "resume": "rerun the same input; format-only rows are idempotent",
        "apply": "approval_required",
    }

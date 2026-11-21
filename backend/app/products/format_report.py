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
        category = category_for_template(str(template.name))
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
    # A page with one infobox per hardware revision has every infobox checked; rows of an
    # infobox with a `버전` name it.
    boxes = [t for t in templates if category_for_template(str(t.name)) == category]
    for index, template in enumerate(boxes):
        label = str(template.get("버전").value).strip() if template.has("버전") else ""
        for param in template.params:
            key = str(param.name).strip()
            if key in {"정규화 사양", "문서 상태"}:
                continue
            row = classify_display(category, key, str(param.value).strip())
            if len(boxes) > 1:
                # Each row names the infobox it is in, so a fix reaches that infobox only.
                row = {**row, "box": index, **({"param": f"{key}@{label}"} if label else {})}
            changes.append(row)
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

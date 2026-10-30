"""Dry-run infobox display normalization. Does not edit the wiki.

Production apply is intentionally unavailable. Review the report, then approve a
separate edit that uses the existing revision-checked publication path.
"""

import argparse
import json
import sys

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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pages", type=argparse.FileType("r"), nargs="?", default=sys.stdin)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    if args.apply:
        raise SystemExit(
            "운영 위키 일괄 수정은 이 명령에 없습니다. Dry Run 보고서를 검토한 뒤 승인된 범위만 기존 게시 경로로 적용하세요."
        )
    payload = json.load(args.pages)
    pages = payload if isinstance(payload, list) else [payload]
    reports = [
        report_wikitext(page.get("title", ""), page.get("wikitext", ""), page.get("revision_id"))
        for page in pages
    ]
    json.dump({"writes": "none", "pages": reports}, sys.stdout, ensure_ascii=False, indent=2)
    sys.stdout.write("\n")


if __name__ == "__main__":
    main()

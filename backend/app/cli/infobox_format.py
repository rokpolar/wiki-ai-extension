"""Plan infobox display normalization. Live wiki writes stay behind an explicit approval.

The default command only reports changes. Applying requires the caller to pass
the current revision of each approved title and a writer. This module does not
log into the production wiki.
"""

import argparse
import json
import sys

import mwparserfromhell

from app.products.format_contract import classify_display
from app.products.infobox import category_for_template


class RevisionConflict(RuntimeError):
    pass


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


def _with_format(wikitext: str, changes: list[dict]) -> str:
    code = mwparserfromhell.parse(wikitext or "")
    chosen = None
    for template in code.filter_templates(recursive=False):
        if category_for_template(str(template.name).strip().split(":")[-1]):
            chosen = template
            break
    if chosen is None:
        return wikitext
    for change in changes:
        if change["status"] == "format_only" and chosen.has(change["param"]):
            chosen.get(change["param"]).value = change["after"]
    return str(code)


def migration_plan(pages: list[dict], live_revisions: dict[str, int]) -> list[dict]:
    """Compare each saved revision with the live revision. Do not invent edits."""
    planned = []
    for page in pages:
        report = report_wikitext(
            page.get("title", ""), page.get("wikitext", ""), page.get("revision_id")
        )
        title = report["page_title"]
        live = live_revisions.get(title)
        report["live_revision_id"] = live
        if live is None or live != report["revision_id"]:
            report["status"] = "revision_conflict"
            report["editable"] = False
            report["new_wikitext"] = None
        else:
            report["new_wikitext"] = _with_format(page.get("wikitext", ""), report["changes"])
            report["editable"] = report["new_wikitext"] != page.get("wikitext", "")
            report["status"] = "ready" if report["editable"] else "no_format_change"
        planned.append(report)
    return planned


def apply_approved(
    plans: list[dict], live_revisions: dict[str, int], approved_titles: set[str], writer
) -> list[dict]:
    """Write only approved format-only edits whose base revision is still current."""
    if not approved_titles:
        raise ValueError("approval_required")
    applied = []
    for plan in plans:
        title = plan["page_title"]
        if title not in approved_titles:
            continue
        if (
            plan.get("status") == "revision_conflict"
            or live_revisions.get(title) != plan["revision_id"]
        ):
            raise RevisionConflict(title)
        if not plan.get("editable"):
            continue
        new_revision = writer(title, plan["new_wikitext"], plan["revision_id"])
        applied.append(
            {
                "page_title": title,
                "base_revision_id": plan["revision_id"],
                "new_revision_id": new_revision,
            }
        )
        live_revisions[title] = new_revision
    return applied


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pages", type=argparse.FileType("r"), nargs="?", default=sys.stdin)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument(
        "--approve", action="append", default=[], help="Title approved for a format-only edit"
    )
    args = parser.parse_args()
    if args.apply:
        raise SystemExit(
            "이 명령은 운영 위키에 로그인하지 않습니다. "
            "migration_plan과 apply_approved에 현재 revision과 승인된 제목을 넘겨 기존 게시 경로로 저장하세요."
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

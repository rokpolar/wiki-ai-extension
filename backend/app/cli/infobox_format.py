"""Plan infobox display normalization. Live wiki writes stay behind an explicit approval.

The default command only reports changes. Applying requires the caller to pass
the current revision of each approved title and a writer. This module does not
log into the production wiki.
"""

import argparse
import json
import sys

import mwparserfromhell

from app.core.errors import AppError
from app.products.format_report import report_wikitext
from app.products.infobox import category_for_template


class RevisionConflict(RuntimeError):
    pass


def _with_format(wikitext: str, changes: list[dict]) -> str:
    code = mwparserfromhell.parse(wikitext or "")
    products = [
        (t, category)
        for t in code.filter_templates(recursive=False)
        if (category := category_for_template(str(t.name)))
    ]
    if not products:
        return wikitext
    # Rows name infoboxes as the report counts them: those of the first one's category.
    boxes = [t for t, category in products if category == products[0][1]]
    for change in changes:
        if change["status"] != "format_only":
            continue
        # A row of a page with several infoboxes names the infobox it is in.
        param = change["param"].partition("@")[0] if "box" in change else change["param"]
        index = change.get("box", 0)
        target = boxes[index] if index < len(boxes) else None
        if target is not None and target.has(param):
            target.get(param).value = change["after"]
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
        raise AppError("approval_required")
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

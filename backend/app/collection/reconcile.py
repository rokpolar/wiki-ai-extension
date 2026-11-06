"""Compare Work items and private drafts with the wiki, and retire proven leftovers.

Matching text is never publication evidence: only a ledger revision counts. Retiring
removes a Work item and its unpublished draft after keeping both in work_item_recoveries.
"""

import json
import time

from app.integrations.mediawiki.errors import WikiApiError, WikiUnavailableError
from app.integrations.mediawiki.revisions import get_page_snapshot
from app.plugin import drafts as draft_rules
from app.storage.pipeline import connect, read_connection

_DRAFT_TABLES = ("draft_products", "draft_completions", "draft_fingerprints")
_DRAFT_HISTORY = (
    ("publications", "draft_id"),
    ("draft_approvals", "draft_id"),
    ("draft_publish_attempts", "draft_id"),
    ("draft_versions", "draft_id"),
    ("draft_versions", "parent_draft_id"),
)
RETIRED_STATE = "retired"


def _ledger_revision(conn, product_key):
    row = conn.execute(
        "SELECT MAX(revision_id) AS revision_id FROM document_publications "
        "WHERE product_id=? AND revision_id>0",
        (product_key,),
    ).fetchone()
    return row["revision_id"]


def _history(conn, draft_id):
    return [
        f"{table}.{column}"
        for table, column in _DRAFT_HISTORY
        if conn.execute(f"SELECT 1 FROM {table} WHERE {column}=? LIMIT 1", (draft_id,)).fetchone()
    ]


def _own_publication(conn, draft_id):
    row = conn.execute(
        "SELECT revision_id FROM publications WHERE draft_id=? AND revision_id>0", (draft_id,)
    ).fetchone()
    return row["revision_id"] if row else None


def _target_title(conn, item, draft):
    """A settled item may have lost its draft, so the ledgers also name the page."""
    if draft:
        return draft["page_title"]
    row = (
        conn.execute(
            "SELECT page_title FROM publications WHERE draft_id=? AND revision_id>0",
            (item["draft_id"],),
        ).fetchone()
        or conn.execute(
            "SELECT page_title FROM document_publications WHERE product_id=? AND revision_id>0 "
            "ORDER BY revision_id DESC LIMIT 1",
            (item["product_key"],),
        ).fetchone()
    )
    return row["page_title"] if row else item["product_key"].removeprefix("wiki:")


def _blockers(conn, item, draft, page, ledger_revision, now):
    """Why this item may not be retired. An empty list is the only way to retire it."""
    blockers = []
    if item["workflow"] != "gallery":
        blockers.append("workflow_not_gallery")
    if item["state"] != "awaiting_approval":
        blockers.append("state_not_awaiting_approval")
    if (item["lease_expires_at"] or 0) > now:
        blockers.append("lease_active")
    if not draft:
        blockers.append("draft_missing")
    else:
        if draft["mode"] != "new":
            blockers.append("draft_not_new")
        if draft["status"] == "published" or draft["owner"] != item["owner"]:
            blockers.append("draft_not_retirable")
        blockers.extend(f"history:{name}" for name in _history(conn, draft["draft_id"]))
    if not ledger_revision:
        blockers.append("no_publication_ledger")
    if not page or not page.exists:
        blockers.append("page_missing")
    elif ledger_revision and (page.revision_id or 0) < ledger_revision:
        blockers.append("page_older_than_ledger")
    return blockers


def _classify(item, draft, page, own_revision, ledger_revision, blockers):
    if page is None:
        return "not_checked"
    if own_revision and page.exists:
        return "ledger_published"
    if not blockers:
        return "published_elsewhere"
    if not page.exists and not ledger_revision:
        return "open"
    return "needs_review"


def _snapshot(title, read):
    try:
        return read(title)
    except (WikiApiError, WikiUnavailableError):
        return None


def _row(conn, item, read, now):
    draft = None
    if item["draft_id"]:
        draft = conn.execute(
            "SELECT * FROM drafts WHERE draft_id=?", (item["draft_id"],)
        ).fetchone()
    title = _target_title(conn, item, draft)
    page = _snapshot(title, read)
    ledger_revision = _ledger_revision(conn, item["product_key"])
    own_revision = _own_publication(conn, item["draft_id"]) if item["draft_id"] else None
    blockers = _blockers(conn, item, draft, page, ledger_revision, now)
    return {
        "item_id": item["item_id"],
        "product_key": item["product_key"],
        "state": item["state"],
        "workflow": item["workflow"],
        "draft_id": item["draft_id"],
        "page_title": title,
        "page_exists": page.exists if page else None,
        "current_revision_id": page.revision_id if page else None,
        "own_publication_revision": own_revision,
        "ledger_revision": ledger_revision,
        "stale_reasons": draft_rules.stale_reasons(dict(draft), page) if draft and page else None,
        "classification": _classify(item, draft, page, own_revision, ledger_revision, blockers),
        "blockers": blockers,
    }


def _unlinked_drafts(conn, read):
    rows = conn.execute(
        "SELECT * FROM drafts WHERE draft_id NOT IN "
        "(SELECT draft_id FROM work_items WHERE draft_id IS NOT NULL) ORDER BY draft_id"
    ).fetchall()
    result = []
    for draft in rows:
        page = _snapshot(draft["page_title"], read)
        result.append(
            {
                "draft_id": draft["draft_id"],
                "page_title": draft["page_title"],
                "status": draft["status"],
                "stale_reasons": draft_rules.stale_reasons(dict(draft), page) if page else None,
                "classification": "not_checked" if page is None else "needs_review",
            }
        )
    return result


def report(*, read=None, now=None):
    """Read-only comparison of the current ledger with the current wiki."""
    read = read or get_page_snapshot
    current = time.time() if now is None else now
    with read_connection() as conn:
        if conn is None:
            return {"writes": "none", "items": [], "unlinked_drafts": [], "counts": {}}
        items = conn.execute("SELECT * FROM work_items ORDER BY updated_at,item_id").fetchall()
        rows = [_row(conn, item, read, current) for item in items]
        unlinked = _unlinked_drafts(conn, read)
    counts = {}
    for row in rows:
        counts[row["classification"]] = counts.get(row["classification"], 0) + 1
    return {"writes": "none", "items": rows, "unlinked_drafts": unlinked, "counts": counts}


def _bundle(conn, item, draft):
    bundle = {"work_item": dict(item), "draft": dict(draft)}
    for table in _DRAFT_TABLES:
        bundle[table] = [
            dict(row)
            for row in conn.execute(
                f"SELECT * FROM {table} WHERE draft_id=?", (draft["draft_id"],)
            ).fetchall()
        ]
    return bundle


def apply(*, operator, reason, item_ids=None, read=None, now=None):
    """Retire eligible items. Every condition is rechecked under the write lock."""
    if not operator.strip() or not reason.strip():
        raise ValueError("operator_and_reason_required")
    read = read or get_page_snapshot
    current = time.time() if now is None else now
    candidates = [
        row
        for row in report(read=read, now=current)["items"]
        if row["classification"] == "published_elsewhere"
        and (not item_ids or row["item_id"] in item_ids)
    ]
    retired, skipped = [], []
    for row in candidates:
        page = _snapshot(row["page_title"], read)
        with connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            item = conn.execute(
                "SELECT * FROM work_items WHERE item_id=?", (row["item_id"],)
            ).fetchone()
            draft = conn.execute(
                "SELECT * FROM drafts WHERE draft_id=?", (row["draft_id"],)
            ).fetchone()
            ledger = _ledger_revision(conn, row["product_key"])
            blockers = (
                _blockers(conn, item, draft, page, ledger, current) if item else ["item_missing"]
            )
            if blockers or page is None:
                skipped.append({"item_id": row["item_id"], "blockers": blockers})
                continue
            conn.execute(
                "INSERT INTO work_item_recoveries"
                "(item_id,operator,reason,previous_json,to_state,created_at) VALUES (?,?,?,?,?,?)",
                (
                    item["item_id"],
                    operator.strip(),
                    reason.strip(),
                    json.dumps(_bundle(conn, item, draft), ensure_ascii=False),
                    RETIRED_STATE,
                    current,
                ),
            )
            for table in _DRAFT_TABLES:
                conn.execute(f"DELETE FROM {table} WHERE draft_id=?", (draft["draft_id"],))
            conn.execute("DELETE FROM drafts WHERE draft_id=?", (draft["draft_id"],))
            conn.execute("DELETE FROM work_items WHERE item_id=?", (item["item_id"],))
            retired.append(item["item_id"])
    return {"retired": retired, "skipped": skipped}

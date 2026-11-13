"""Test fixture for a settled publication. Production writes go through publication_store."""

import time

import app.storage.db as db
import app.storage.draft_rows as draft_rows
import app.storage.requests as requests_store
from app.storage.legacy import remember


def record_publication(draft: dict, revision_id: int, approval_source: str) -> dict:
    row = {
        "publication_id": requests_store.new_id("pub"),
        "draft_id": draft["draft_id"],
        "owner": draft["owner"],
        "page_title": draft["page_title"],
        "content_hash": draft["content_hash"],
        "revision_id": revision_id,
        "approval_source": approval_source,
        "published_at": time.time(),
    }
    with db.connect() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO publications VALUES (:publication_id, :draft_id, :owner, "
            ":page_title, :content_hash, :revision_id, :approval_source, :published_at)",
            row,
        )
        link = conn.execute(
            "SELECT product_id,record_hash FROM draft_products WHERE draft_id=? AND owner=?",
            (draft["draft_id"], draft["owner"]),
        ).fetchone()
        remember(conn, draft["draft_id"], draft["owner"], dict(link) if link else {}, revision_id)
        conn.execute(
            "UPDATE drafts SET status='published', published_revision_id=?, updated_at=? "
            "WHERE draft_id=?",
            (revision_id, time.time(), draft["draft_id"]),
        )
    return draft_rows.get_publication(draft["draft_id"]) or row


async def publish_draft(draft_id: str, content_hash: str, approve: bool = False) -> dict:
    """Exercise the shared publication engine; approve=True first records a web approval."""
    from app.drafts import publish as publication
    from app.mcp_server import context as tools

    session = tools._write_session()
    principal = tools._draft_principal(session)
    if approve:
        approve_on_web(principal, draft_id)
    return await publication.publish(principal, draft_id, content_hash, session.wiki_cookies)


def approve_on_web(principal, draft_id: str) -> dict:
    """The human approval the web workspace records before a draft may be published."""
    import app.storage.draft_rows as draft_rows
    from app.publication import approvals

    draft = draft_rows.get_draft(draft_id, principal.username)
    request = approvals.issue_request(draft, principal, "web", "test-web-approval")
    return approvals.decide(request["approval_id"], draft, principal, True)

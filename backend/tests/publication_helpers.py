"""Test fixture for a settled publication. Production writes go through publication_store."""

import time

from app.plugin import store
from app.plugin.publication_history import remember


def record_publication(draft: dict, revision_id: int, approval_source: str) -> dict:
    row = {
        "publication_id": store.new_id("pub"),
        "draft_id": draft["draft_id"],
        "owner": draft["owner"],
        "page_title": draft["page_title"],
        "content_hash": draft["content_hash"],
        "revision_id": revision_id,
        "approval_source": approval_source,
        "published_at": time.time(),
    }
    with store.connect() as conn:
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
    return store.get_publication(draft["draft_id"]) or row


async def publish_draft(draft_id: str, content_hash: str, ctx=None) -> dict:
    """Exercise the shared publication engine after removal of its MCP wrapper."""
    from app.plugin import publication, tools

    session = tools._write_session()
    return await publication.publish(
        tools._draft_principal(session), draft_id, content_hash, session.wiki_cookies, ctx=ctx
    )

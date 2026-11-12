"""Atomic target claims shared by document and draft publication."""

import json

from app.core.errors import AppError
from app.core.titles import title_key


def claim_target(conn, wiki_id, title, subject_id):
    key = title_key(title)
    # Include attempts created by pre-upgrade releases before this target table existed.
    active = conn.execute(
        "SELECT draft_id,binding_json FROM draft_publish_attempts "
        "WHERE status IN ('publishing','uncertain')"
    ).fetchall()
    for row in active:
        bound = json.loads(row["binding_json"])
        if (
            bound.get("wiki_id") == wiki_id
            and title_key(bound["page_title"]) == key
            and row["draft_id"] != subject_id
        ):
            raise AppError("publication_in_progress")
    conn.execute(
        "INSERT OR IGNORE INTO publication_targets VALUES (?,?,?)", (wiki_id, key, subject_id)
    )
    row = conn.execute(
        "SELECT subject_id FROM publication_targets WHERE wiki_id=? AND title_key=?", (wiki_id, key)
    ).fetchone()
    if row[0] != subject_id:
        raise AppError("publication_in_progress")


def release_target(conn, subject_id):
    conn.execute("DELETE FROM publication_targets WHERE subject_id=?", (subject_id,))

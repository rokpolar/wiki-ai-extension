"""Raw private draft and publication rows."""

import json

from app.storage.db import connect


def get_draft(draft_id: str, owner: str) -> dict | None:
    with connect() as conn:
        found = conn.execute(
            "SELECT * FROM drafts WHERE draft_id = ? AND owner = ?", (draft_id, owner)
        ).fetchone()
    if not found:
        return None
    row = dict(found)
    row["validation"] = json.loads(row.pop("validation_json"))
    row["refs"] = json.loads(row.pop("refs_json"))
    return row


def get_publication(draft_id: str) -> dict | None:
    with connect() as conn:
        found = conn.execute(
            "SELECT * FROM publications WHERE draft_id = ?", (draft_id,)
        ).fetchone()
    return dict(found) if found else None


def draft_product(draft_id, owner):
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM draft_products WHERE draft_id=? AND owner=?", (draft_id, owner)
        ).fetchone()
    return dict(row) if row else None

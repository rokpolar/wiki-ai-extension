"""Read frozen product records and their history."""

import json

from app.storage.db import connect
from app.storage.legacy import _stored_hash


def get_product_record(product_id: str, owner: str) -> dict | None:
    with connect() as conn:
        found = conn.execute(
            "SELECT * FROM product_records WHERE product_id = ? AND owner = ?", (product_id, owner)
        ).fetchone()
    if not found:
        return None
    row = dict(found)
    row["record_hash"] = _stored_hash(row)
    row["record"] = json.loads(row.pop("record_json"))
    return row


def record_history(product_id, owner):
    with connect() as conn:
        rows = conn.execute(
            "SELECT record_hash,snapshot_json,created_at FROM product_record_history WHERE product_id=? AND owner=? ORDER BY created_at",
            (product_id, owner),
        ).fetchall()
    return [{**dict(row), "snapshot": json.loads(row["snapshot_json"])} for row in rows]


def product_ids_for_title(title, owner):
    title = title.replace("_", " ").strip()
    with connect() as conn:
        rows = conn.execute(
            "SELECT product_id FROM product_records WHERE replace(wiki_title,'_',' ')=? COLLATE NOCASE AND owner=? UNION SELECT p.product_id FROM draft_products p JOIN drafts d ON p.draft_id=d.draft_id WHERE replace(d.page_title,'_',' ')=? COLLATE NOCASE AND p.owner=?",
            (title, owner, title, owner),
        ).fetchall()
    return [r["product_id"] for r in rows]

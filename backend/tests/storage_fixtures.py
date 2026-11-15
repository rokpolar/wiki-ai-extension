"""Seed frozen historical rows and inspect upload records only in test databases."""

import json
import time

import app.storage.db as db
import app.storage.legacy as legacy_records


def seed_record(
    owner,
    record,
    *,
    wiki_title,
    wiki_revision_id,
    infobox_hash,
):
    """Insert a historical snapshot; this fixture is not an application write API."""
    with db.connect() as conn:
        current = conn.execute(
            "SELECT * FROM product_records WHERE owner=? AND product_id=?",
            (owner, record["product_id"]),
        ).fetchone()
        if current and wiki_title is None:
            wiki_title, wiki_revision_id, infobox_hash = (
                current["wiki_title"],
                current["wiki_revision_id"],
                current["infobox_hash"],
            )
        row = (
            record["product_id"],
            owner,
            json.dumps(record, ensure_ascii=False),
            wiki_title,
            wiki_revision_id,
            infobox_hash,
            time.time(),
        )
        if current:
            legacy_records._remember_record(conn, current)
        conn.execute("INSERT OR REPLACE INTO product_records VALUES (?,?,?,?,?,?,?)", row)
        saved = conn.execute(
            "SELECT * FROM product_records WHERE owner=? AND product_id=?",
            (owner, record["product_id"]),
        ).fetchone()
        legacy_records._remember_record(conn, saved)
    return {
        "saved": True,
        "product_id": record["product_id"],
        "record_hash": legacy_records.stored_record_hash(saved),
        "wiki_revision_id": wiki_revision_id,
    }


def orphan_rows(owner):
    with db.connect() as conn:
        rows = conn.execute(
            "SELECT * FROM orphan_uploads WHERE owner=? ORDER BY created_at DESC", (owner,)
        ).fetchall()
    return [{**dict(row), "filenames": json.loads(row["filenames_json"])} for row in rows]


def record_history(product_id, owner):
    """Rows of the frozen Record history table; only tests read it."""
    import json as _json

    with db.connect() as conn:
        rows = conn.execute(
            "SELECT record_hash,snapshot_json,created_at FROM product_record_history "
            "WHERE product_id=? AND owner=? ORDER BY created_at",
            (product_id, owner),
        ).fetchall()
    return [{**dict(row), "snapshot": _json.loads(row["snapshot_json"])} for row in rows]

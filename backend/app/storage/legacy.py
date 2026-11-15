"""Existing SQLite data upgrades and frozen-record hashes. No plugin dependency."""

import json

from app.core.hashing import digest


def product_record_hash(
    record: dict, wiki_title=None, wiki_revision_id=None, infobox_hash=None
) -> str:
    return digest(
        {
            "record": record,
            "wiki_title": wiki_title,
            "wiki_revision_id": wiki_revision_id,
            "infobox_hash": infobox_hash,
        }
    )


def stored_record_hash(row):
    return product_record_hash(
        json.loads(row["record_json"]),
        row["wiki_title"],
        row["wiki_revision_id"],
        row["infobox_hash"],
    )


def _remember_record(conn, row):
    conn.execute(
        "INSERT OR IGNORE INTO product_record_history VALUES (?,?,?,?,?)",
        (
            row["owner"],
            row["product_id"],
            stored_record_hash(row),
            json.dumps(dict(row), ensure_ascii=False),
            row["updated_at"],
        ),
    )


def _migrate_pipeline(conn):
    if conn.execute("SELECT 1 FROM pipeline_migrations WHERE name='single-product-v1'").fetchone():
        return
    for row in conn.execute("SELECT * FROM product_records").fetchall():
        _remember_record(conn, row)
    # Title establishes the product link only; legacy provenance is not retroactively verified.
    for row in conn.execute("SELECT draft_id,owner,page_title FROM drafts").fetchall():
        candidates = conn.execute(
            "SELECT product_id FROM product_records WHERE owner=? AND wiki_title=?",
            (row["owner"], row["page_title"]),
        ).fetchall()
        if len(candidates) == 1:
            conn.execute(
                "INSERT OR IGNORE INTO draft_products VALUES (?,?,?,NULL)",
                (row["draft_id"], row["owner"], candidates[0]["product_id"]),
            )
    conn.execute("INSERT INTO pipeline_migrations VALUES ('single-product-v1')")


def remember(conn, draft_id, owner, bound, revision_id, *, settled_hash=None):
    product_id, record_hash = bound.get("product_id"), bound.get("record_hash")
    if not product_id or not record_hash:
        return
    if settled_hash is None:
        current = conn.execute(
            "SELECT * FROM product_records WHERE owner=? AND product_id=?", (owner, product_id)
        ).fetchone()
        if current:
            current_hash = stored_record_hash(current)
            if current_hash == record_hash:
                settled_hash = current_hash
            elif current["wiki_revision_id"] == revision_id:
                old = conn.execute(
                    "SELECT snapshot_json FROM product_record_history WHERE owner=? AND product_id=? AND record_hash=?",
                    (owner, product_id, record_hash),
                ).fetchone()
                if old and json.loads(json.loads(old[0])["record_json"]) == json.loads(
                    current["record_json"]
                ):
                    settled_hash = current_hash
    conn.execute(
        "INSERT OR IGNORE INTO publication_products VALUES (?,?,?,?,?,?,?)",
        (
            draft_id,
            owner,
            product_id,
            record_hash,
            settled_hash,
            bound.get("account_id"),
            bound.get("wiki_id"),
        ),
    )


def backfill_publication_history(conn):
    # Only exact draft links or confirmed, matching publication bindings establish identity.
    for row in conn.execute(
        "SELECT p.*,a.binding_json FROM publications p LEFT JOIN publication_products i "
        "ON i.draft_id=p.draft_id LEFT JOIN draft_publish_attempts a ON a.draft_id=p.draft_id "
        "AND a.owner=p.owner AND a.status='confirmed' AND a.revision_id=p.revision_id "
        "WHERE i.draft_id IS NULL AND p.revision_id>0"
    ).fetchall():
        bound = json.loads(row["binding_json"]) if row["binding_json"] else None
        if bound and (
            bound.get("draft_id") != row["draft_id"]
            or bound.get("page_title") != row["page_title"]
            or bound.get("content_hash") != row["content_hash"]
        ):
            continue
        if not bound:
            link = conn.execute(
                "SELECT product_id,record_hash FROM draft_products WHERE draft_id=? AND owner=?",
                (row["draft_id"], row["owner"]),
            ).fetchone()
            bound = dict(link) if link else {}
        remember(conn, row["draft_id"], row["owner"], bound, row["revision_id"])

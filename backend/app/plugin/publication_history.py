"""Publication identity and delivery receipts survive removal of draft bodies."""

import hashlib
import hmac
import json

from app.plugin import identity_aliases, store


def initialize(conn):
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS publication_products (
            draft_id TEXT PRIMARY KEY, owner TEXT NOT NULL, product_id TEXT NOT NULL,
            record_hash TEXT NOT NULL, settled_record_hash TEXT,
            account_id TEXT, wiki_id TEXT
        );
        CREATE INDEX IF NOT EXISTS publication_product_owner
            ON publication_products(owner, product_id);
        CREATE TABLE IF NOT EXISTS published_submission_receipts (
            preparation_id TEXT NOT NULL, request_key TEXT NOT NULL,
            owner TEXT NOT NULL, account_id TEXT NOT NULL, token_hash TEXT NOT NULL,
            result_json TEXT NOT NULL, PRIMARY KEY(preparation_id, request_key)
        );
    """)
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
    for row in conn.execute(
        "SELECT p.payload_json,s.request_key,s.result_json FROM product_submissions s "
        "JOIN product_preparations p ON p.preparation_id=s.preparation_id "
        "LEFT JOIN published_submission_receipts r ON r.preparation_id=s.preparation_id "
        "AND r.request_key=s.request_key WHERE r.preparation_id IS NULL AND s.result_json IS NOT NULL"
    ).fetchall():
        archive_receipt(
            conn,
            json.loads(row["payload_json"]),
            row["request_key"],
            json.loads(row["result_json"]),
        )


def remember(conn, draft_id, owner, bound, revision_id, *, settled_hash=None):
    product_id, record_hash = bound.get("product_id"), bound.get("record_hash")
    if not product_id or not record_hash:
        return
    if settled_hash is None:
        current = conn.execute(
            "SELECT * FROM product_records WHERE owner=? AND product_id=?", (owner, product_id)
        ).fetchone()
        if current:
            current_hash = store._stored_hash(current)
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


def for_product(owner, product_id, *, include_aliases=False):
    """Keep each receipt's original ID, optionally loading the complete lineage."""
    with store.connect() as conn:
        ids = (
            identity_aliases.lineage_ids(conn, owner, product_id)
            if include_aliases
            else [product_id]
        )
        marks = ",".join("?" for _ in ids)
        rows = conn.execute(
            "SELECT p.*,i.product_id,i.record_hash,i.settled_record_hash,i.account_id,i.wiki_id "
            "FROM publications p JOIN publication_products i ON i.draft_id=p.draft_id "
            "AND i.owner=p.owner WHERE p.owner=? AND i.product_id IN ("
            + marks
            + ") AND p.revision_id>0 ORDER BY p.published_at DESC,p.publication_id DESC",
            (owner, *ids),
        ).fetchall()
        web = conn.execute(
            "SELECT * FROM document_publications "
            "WHERE owner=? AND product_id IN (" + marks + ") AND revision_id>0",
            (owner, *ids),
        ).fetchall()
    results = [dict(row, published_revision_id=row["revision_id"]) for row in rows]
    results.extend(
        dict(
            row,
            published_revision_id=row["revision_id"],
            draft_id=None,
            record_hash=None,
            settled_record_hash=None,
            source="web_document",
        )
        for row in web
    )
    return sorted(results, key=lambda row: row["published_at"], reverse=True)


def archive_receipt(conn, prepared, request_key, result):
    receipt = result.get("receipt") or {}
    revision = receipt.get("revision_id")
    if result.get("published") is not True or type(revision) is not int or revision <= 0:
        return
    minimal = {
        k: result[k]
        for k in (
            "receipt",
            "outcome",
            "published",
            "revision_id",
            "published_revision_id",
            "draft_id",
            "already",
            "data_saved",
            "content_action",
            "content_hash",
            "record_hash",
            "url",
            "photo",
        )
        if k in result
    }
    conn.execute(
        "INSERT OR IGNORE INTO published_submission_receipts VALUES (?,?,?,?,?,?)",
        (
            prepared["preparation_id"],
            request_key,
            receipt["username"],
            prepared["account_id"],
            hashlib.sha256(prepared["receipt_token"].encode()).hexdigest()
            if prepared.get("receipt_token")
            else "",
            json.dumps(minimal, ensure_ascii=False),
        ),
    )


def receipt_for(conn, preparation_id, request_key, *, owner=None, account_id=None, token=None):
    row = conn.execute(
        "SELECT * FROM published_submission_receipts WHERE preparation_id=? AND request_key=?",
        (preparation_id, request_key),
    ).fetchone()
    if not row:
        return None
    if token is not None:
        if not row["token_hash"] or not hmac.compare_digest(
            row["token_hash"], hashlib.sha256(token.encode()).hexdigest()
        ):
            return None
    elif row["owner"] != owner or row["account_id"] != account_id:
        return None
    return json.loads(row["result_json"])

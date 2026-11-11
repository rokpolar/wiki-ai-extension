"""Publication identity and delivery receipts survive removal of draft bodies."""

from app.products import identity_aliases
from app.storage.legacy import backfill_publication_history
from app.storage.legacy import remember as remember
from app.storage.schema import initialize_group


def initialize(conn):
    initialize_group(conn, "publication_history")
    backfill_publication_history(conn)


def for_product(owner, product_id, *, include_aliases=False):
    """Read historical receipts without initializing or updating the database."""
    from app.storage.db import read_connection

    with read_connection() as conn:
        return (
            read_for_product(conn, owner, product_id, include_aliases=include_aliases)
            if conn
            else []
        )


def read_for_product(conn, owner, product_id, *, include_aliases=False):
    """Keep each receipt's original ID, optionally loading the complete lineage."""
    ids = identity_aliases.lineage_ids(conn, owner, product_id) if include_aliases else [product_id]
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

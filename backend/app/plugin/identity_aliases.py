"""Owner-scoped Product ID aliases. Historical publication IDs are never rewritten."""

from __future__ import annotations

import time


def ensure(conn):
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS product_identity_aliases (
            owner TEXT NOT NULL,
            legacy_id TEXT NOT NULL,
            canonical_id TEXT NOT NULL,
            wiki_title TEXT NOT NULL,
            created_at REAL NOT NULL,
            PRIMARY KEY(owner, legacy_id),
            CHECK(legacy_id <> canonical_id)
        );
        CREATE INDEX IF NOT EXISTS identity_alias_canonical
            ON product_identity_aliases(owner, canonical_id);
        CREATE TABLE IF NOT EXISTS product_identity_migrations (
            owner TEXT NOT NULL,
            canonical_id TEXT NOT NULL,
            wiki_title TEXT NOT NULL,
            source_record_id TEXT NOT NULL,
            source_record_hash TEXT NOT NULL,
            publication_id TEXT NOT NULL,
            submission_id TEXT NOT NULL,
            publication_revision INTEGER NOT NULL,
            migrated_record_hash TEXT NOT NULL,
            original_record_json TEXT NOT NULL,
            migrated_record_json TEXT NOT NULL,
            created_at REAL NOT NULL,
            PRIMARY KEY(owner, canonical_id)
        );
        """
    )


def resolve(conn, owner: str, product_id: str) -> str:
    """Resolve a single legacy alias; only the guarded migrator can write aliases."""
    if not product_id:
        return product_id
    row = conn.execute(
        "SELECT canonical_id FROM product_identity_aliases " "WHERE owner=? AND legacy_id=?",
        (owner, product_id),
    ).fetchone()
    return row["canonical_id"] if row else product_id


def lineage_ids(conn, owner: str, product_id: str) -> list[str]:
    """Include old receipt IDs without changing their original identity."""
    canonical_id = resolve(conn, owner, product_id)
    rows = conn.execute(
        "SELECT legacy_id FROM product_identity_aliases "
        "WHERE owner=? AND canonical_id=? ORDER BY legacy_id",
        (owner, canonical_id),
    ).fetchall()
    return [canonical_id, *(row["legacy_id"] for row in rows)]


def same_product(conn, owner: str, first: str, second: str) -> bool:
    """Compare identities within an already authenticated owner/account/wiki scope."""
    return bool(first and second and resolve(conn, owner, first) == resolve(conn, owner, second))


def register(conn, owner: str, legacy_id: str, canonical_id: str, title: str) -> None:
    """Register one immutable alias within the caller's transaction."""
    if not legacy_id or not canonical_id or not title:
        raise ValueError("identity_alias_required")
    if legacy_id == canonical_id:
        return
    if resolve(conn, owner, canonical_id) != canonical_id:
        raise ValueError("canonical_id_is_legacy_alias")
    existing = conn.execute(
        "SELECT canonical_id,wiki_title FROM product_identity_aliases "
        "WHERE owner=? AND legacy_id=?",
        (owner, legacy_id),
    ).fetchone()
    if existing:
        if (existing["canonical_id"], existing["wiki_title"]) != (canonical_id, title):
            raise ValueError("identity_alias_conflict")
        return
    # Prevent transitive chains; one hop is intentional and auditable.
    if conn.execute(
        "SELECT 1 FROM product_identity_aliases " "WHERE owner=? AND canonical_id=?",
        (owner, legacy_id),
    ).fetchone():
        raise ValueError("identity_alias_chain_forbidden")
    conn.execute(
        "INSERT INTO product_identity_aliases VALUES (?,?,?,?,?)",
        (owner, legacy_id, canonical_id, title, time.time()),
    )

"""Owner-scoped Product ID aliases. Historical publication IDs are never rewritten."""

from __future__ import annotations

import time

from app.core.errors import AppError
from app.storage.schema import initialize_group


def ensure(conn):
    initialize_group(conn, "identity")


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
        raise AppError("identity_alias_required")
    if legacy_id == canonical_id:
        return
    if resolve(conn, owner, canonical_id) != canonical_id:
        raise AppError("canonical_id_is_legacy_alias")
    existing = conn.execute(
        "SELECT canonical_id,wiki_title FROM product_identity_aliases "
        "WHERE owner=? AND legacy_id=?",
        (owner, legacy_id),
    ).fetchone()
    if existing:
        if (existing["canonical_id"], existing["wiki_title"]) != (canonical_id, title):
            raise AppError("identity_alias_conflict")
        return
    # Prevent transitive chains; one hop is intentional and auditable.
    if conn.execute(
        "SELECT 1 FROM product_identity_aliases " "WHERE owner=? AND canonical_id=?",
        (owner, legacy_id),
    ).fetchone():
        raise AppError("identity_alias_chain_forbidden")
    conn.execute(
        "INSERT INTO product_identity_aliases VALUES (?,?,?,?,?)",
        (owner, legacy_id, canonical_id, title, time.time()),
    )

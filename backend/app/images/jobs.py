"""Shared image helpers; domain adapters never need a reverse import."""

from app.core.hashing import canonical_json as _json
from app.core.hashing import digest as _digest
from app.core.jsonutil import loads as _loads
from app.core.timeutil import now as _now
from app.storage.schema import initialize_group


def ensure(conn):
    initialize_group(conn, "photos")


def append_event(
    conn,
    *,
    source_ref,
    kind,
    owner,
    payload,
    job_id="",
    account_id="",
    wiki_id="",
    product_id="",
    title="",
    page_id=None,
    base_revision_id=None,
    result_revision_id=None,
):
    event_id = "imgevt_" + _digest([source_ref, kind])[:32]
    conn.execute(
        "INSERT OR IGNORE INTO image_events VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            event_id,
            source_ref,
            job_id or None,
            owner,
            account_id,
            wiki_id,
            product_id,
            title,
            page_id,
            base_revision_id,
            result_revision_id,
            kind,
            _json(payload),
            _now(),
        ),
    )
    row = conn.execute(
        "SELECT event_id FROM image_events WHERE source_ref=?", (source_ref,)
    ).fetchone()
    if not row:
        raise RuntimeError("image_event_not_durable")
    return row[0]


def record_outcome_event(conn, owner, product_id, outcome_id, photo, result):
    ensure(conn)
    append_event(
        conn,
        source_ref=f"outcome:{outcome_id}",
        kind="dataset_outcome",
        owner=owner,
        product_id=product_id,
        payload={"photo": photo, "publication_verified": result.get("publication_verified")},
        result_revision_id=result.get("revision_id") or result.get("published_revision_id"),
    )


def locked_product_ids(conn, owner):
    now = _now()
    found = set()
    for row in conn.execute("SELECT product_id, lock_json FROM image_jobs WHERE owner=?", (owner,)):
        lock = _loads(row["lock_json"], {})
        if lock.get("until") and lock["until"] > now and row["product_id"]:
            found.add(row["product_id"])
    return found

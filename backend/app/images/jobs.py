"""Shared image helpers; domain adapters never need a reverse import."""

import app.images.judgment as _image_judgment
import app.images.views as _image_views
from app.core.errors import AppError
from app.core.hashing import canonical_json as _json
from app.core.hashing import digest as _digest
from app.core.jsonutil import loads as _loads
from app.core.timeutil import now as _now
from app.products import identity_aliases
from app.storage.db import connect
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


def target_key(*, page_id=None, title="", product_id=""):
    if type(page_id) is int and page_id > 0:
        return f"page:{page_id}"
    if title and title.strip():
        return "title:" + title.replace("_", " ").strip().casefold()
    if product_id:
        return "product:" + product_id
    raise AppError("image_target_required")


def job_id_for(account_id, wiki_id, owner, key):
    return "imgjob_" + _digest([account_id, wiki_id, owner, key])[:32]


def insert_job_row(
    conn, *, account_id, wiki_id, owner, key, product_id, title, page_id, review, created_at
):
    jid = job_id_for(account_id, wiki_id, owner, key)
    conn.execute(
        """INSERT OR IGNORE INTO image_jobs VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            jid,
            account_id,
            wiki_id,
            owner,
            key,
            product_id or "",
            title or "",
            page_id,
            None,
            None,
            _json(_image_views.empty_stages()),
            "needs_review",
            "needs_review",
            "",
            "",
            "",
            _json({"candidates": []}),
            "",
            "search_not_performed",
            0,
            None,
            "{}",
            0,
            review,
            None,
            created_at,
            created_at,
        ),
    )
    return jid


def fetch_job_row(conn, job_id):
    row = conn.execute("SELECT * FROM image_jobs WHERE job_id=?", (job_id,)).fetchone()
    if not row:
        raise AppError("image_job_not_found")
    return row


def require_image_job(job_id, owner, account_id, wiki_id, product_id="", page_title=""):
    """The authenticated account, wiki, product and page must match the stored job."""
    if not account_id or not wiki_id:
        raise AppError("image_job_not_owned")
    with connect() as conn:
        ensure(conn)
        row = conn.execute("SELECT * FROM image_jobs WHERE job_id=?", (job_id,)).fetchone()
        product_matches = bool(
            row and identity_aliases.same_product(conn, owner, row["product_id"], product_id)
        )
    if (
        not row
        or row["owner"] != owner
        or row["account_id"] != account_id
        or row["wiki_id"] != wiki_id
    ):
        raise AppError("image_job_not_owned")
    if product_id and not product_matches:
        raise AppError("image_job_not_owned")
    if (
        page_title
        and row["page_title"]
        and page_title.replace("_", " ").strip() != row["page_title"].replace("_", " ").strip()
    ):
        raise AppError("image_job_not_owned")
    return row


def job_identity(job_id, owner, account_id="", wiki_id="", product_id=""):
    """Server-stored product identity for a job owned by this account and wiki."""
    row = require_image_job(job_id, owner, account_id, wiki_id, product_id)
    selected = _loads(row["selected_json"], {})
    identity = selected.get("identity") if isinstance(selected.get("identity"), dict) else {}
    return identity or _image_judgment.identity_from({}, row["page_title"])


def selection_for_hash(job_id):
    """Read the server selection. An empty selection is stable and stores nothing."""
    if not job_id:
        return {"filename": "", "evidence_digest": ""}
    with connect() as conn:
        ensure(conn)
        row = conn.execute("SELECT * FROM image_jobs WHERE job_id=?", (job_id,)).fetchone()
    if not row or row["match_status"] != "verified" or row["rights_status"] != "verified":
        return {
            "filename": "",
            "evidence_digest": _image_views.selection_digest(row) if row else "",
        }
    if not row["wiki_filename"] or row["file_status"] not in {"verified", "ready"}:
        return {"filename": "", "evidence_digest": _image_views.selection_digest(row)}
    return {
        "filename": row["wiki_filename"],
        "evidence_digest": _image_views.selection_digest(row),
    }


def record_intent(principal, prepared, submission_id, candidate):
    """Persist the image intent before a wiki write. Failure must abort the write."""
    job_id = prepared.get("image_job_id") or ""
    with connect() as conn:
        ensure(conn)
        image = {"filename": "", "evidence_digest": ""}
        if job_id:
            row = conn.execute("SELECT * FROM image_jobs WHERE job_id=?", (job_id,)).fetchone()
            if row and row["match_status"] == "verified" and row["rights_status"] == "verified":
                image = {
                    "filename": row["wiki_filename"],
                    "evidence_digest": _image_views.selection_digest(row),
                }
            elif row:
                image = {"filename": "", "evidence_digest": _image_views.selection_digest(row)}
        append_event(
            conn,
            source_ref=f"intent:{submission_id}",
            kind="write_intent",
            owner=principal.username,
            job_id=job_id,
            account_id=principal.account_id,
            wiki_id=principal.wiki_id,
            product_id=str((prepared.get("product") or {}).get("product_id") or ""),
            title=prepared.get("page_title") or "",
            base_revision_id=prepared.get("base_revision_id"),
            payload={
                "candidate_hash": candidate.get("candidate_hash"),
                "content_hash": candidate.get("content_hash"),
                "image": image,
            },
        )


def note_direct(owner, title, filename, reports, *, account_id="", wiki_id=""):
    review = 0 if account_id and wiki_id else 1
    with connect() as conn:
        ensure(conn)
        jid = insert_job_row(
            conn,
            account_id=account_id,
            wiki_id=wiki_id,
            owner=owner,
            key=target_key(title=title),
            product_id="",
            title=title,
            page_id=None,
            review=review,
            created_at=_now(),
        )
        append_event(
            conn,
            source_ref=f"direct:{jid}:{_digest(filename or title)[:12]}",
            kind="direct_intent",
            owner=owner,
            job_id=jid,
            account_id=account_id,
            wiki_id=wiki_id,
            title=title,
            payload={
                "filename": filename or "",
                "search_complete": False,
                "failure_reason": "search_not_performed" if not filename else "",
                "images": [
                    {
                        key: value
                        for key, value in report.items()
                        if key in {"source", "status", "error_code", "filename"}
                    }
                    for report in reports
                    if isinstance(report, dict)
                ],
            },
        )

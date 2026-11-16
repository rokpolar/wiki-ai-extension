"""Missing-photo queue and legacy review views."""

from __future__ import annotations

import re

import app.images.extract as _image_extract
import app.images.jobs as _image_jobs
import app.images.judgment as _image_judgment
import app.images.views as _image_views
from app.core.errors import AppError
from app.core.hashing import canonical_json as _json
from app.core.hashing import digest as _digest
from app.core.jsonutil import loads as _loads
from app.core.timeutil import now as _now
from app.storage.db import connect, query_only_connection


def _candidate_disposition(row, jobs, account_id, wiki_id):
    """Decide whether a stored candidate may be attached. Never promotes rights."""
    data = dict(row)
    bound_account = str(data.get("account_id") or "")
    bound_wiki = str(data.get("wiki_id") or "")
    if not bound_account or not bound_wiki:
        return "migration_review", None
    if bound_account != account_id or bound_wiki != wiki_id:
        return "rejected", None
    matches = [
        job for job in jobs if job["product_id"] and job["product_id"] == data.get("product_id")
    ]
    if len(matches) != 1:
        return ("rejected" if data.get("product_id") else "unresolved"), None
    if (
        data.get("rights_status") != "verified"
        or data.get("match_status") != "verified"
        or not data.get("sha256")
        or not data.get("license_url")
        or data.get("reuse_basis_type") in (None, "", "unknown")
    ):
        return "unresolved", None
    job = matches[0]
    identity = _loads(job["selected_json"], {}).get("identity") or {}
    evidence = " ".join(
        str(data.get(key) or "") for key in ("match_evidence", "server_match_evidence")
    )
    model = str(identity.get("model_number") or identity.get("model") or "")
    revision = str(identity.get("hardware_revision") or "")
    if model and _image_extract.compact_url_text(model) not in _image_extract.compact_url_text(
        evidence
    ):
        return "unresolved", None
    if revision and revision.casefold() not in evidence.casefold():
        found = re.search(r"rev(?:ision)?\s*[a-z0-9.]+", evidence, re.I)
        return ("rejected" if found else "unresolved"), None
    if model and _image_judgment.judgment_conflicts(
        f"{model} {revision} {identity.get('output') or ''}", evidence
    ):
        return "rejected", None
    return "linked", job


def _attach_verified_candidate(conn, row, job):
    selected = _loads(job["selected_json"], {"candidates": []})
    candidates = list(selected.get("candidates") or [])
    data = dict(row)
    refreshed = {
        "candidate_id": data.get("candidate_id"),
        "image_url": data.get("image_url") or "",
        "source_page_url": data.get("source_page_url") or "",
        "sha256": data.get("sha256") or "",
        "rights_status": data.get("rights_status") or "needs_review",
        "match_status": data.get("match_status") or "needs_review",
        "rights_holder": data.get("rights_holder") or "",
        "reuse_basis": data.get("reuse_basis") or "",
        "reuse_basis_type": data.get("reuse_basis_type") or "",
        "license_name": data.get("license_name") or "",
        "license_url": data.get("license_url") or "",
        "attribution_text": data.get("attribution_text") or "",
        "wiki_scoped": True,
        "migration_review": False,
        "reused": True,
        "account_id": data.get("account_id"),
        "wiki_id": data.get("wiki_id"),
    }
    retained = []
    replaced = False
    for item in candidates:
        if isinstance(item, dict) and (
            item.get("candidate_id") == data.get("candidate_id")
            or item.get("sha256") == data.get("sha256")
        ):
            if not replaced:
                retained.append(refreshed)
                replaced = True
        else:
            retained.append(item)
    if not replaced:
        retained.append(refreshed)
    if retained == candidates:
        return
    candidates = retained
    selected["candidates"] = candidates
    encoded = _json(selected)
    conn.execute(
        "UPDATE image_jobs SET selected_json=?, updated_at=? WHERE job_id=?",
        (encoded, _now(), job["job_id"]),
    )
    return encoded


def review_legacy_image_candidates(owner, account_id, wiki_id, *, dry_run=False):
    """Classify stored candidates without deleting them or assigning a wiki."""
    if not owner or not account_id or not wiki_id:
        raise AppError("image_queue_scope_required")
    counts = {"linked": 0, "migration_review": 0, "rejected": 0, "unresolved": 0}
    with query_only_connection() if dry_run else connect() as conn:
        if conn is None:
            return {**counts, "total": 0}
        if not dry_run:
            _image_jobs.ensure(conn)
        tables = {
            item[0] for item in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        if "image_candidates" not in tables:
            return {**counts, "total": 0}
        jobs = (
            [
                dict(row)
                for row in conn.execute(
                    "SELECT * FROM image_jobs WHERE owner=? AND account_id=? AND wiki_id=?",
                    (owner, account_id, wiki_id),
                )
            ]
            if "image_jobs" in tables
            else []
        )
        rows = conn.execute(
            "SELECT * FROM image_candidates WHERE owner=?",
            (owner,),
        ).fetchall()
        for row in rows:
            outcome, job = _candidate_disposition(row, jobs, account_id, wiki_id)
            if outcome == "linked" and job is not None and not dry_run:
                updated = _attach_verified_candidate(conn, row, job)
                if updated:
                    job["selected_json"] = updated
            counts[outcome] += 1
    return {**counts, "total": sum(counts.values())}


def unwritten_document_jobs(conn, tables):
    """Jobs from a Web preparation that never published: no article exists to need a photo."""
    if not {"document_preparations", "document_submissions"} <= tables:
        return set()
    return {
        row[0]
        for row in conn.execute(
            """SELECT json_extract(p.payload_json,'$.image_job_id') FROM document_preparations p
               WHERE NOT EXISTS (SELECT 1 FROM document_submissions s
                   WHERE s.preparation_id=p.preparation_id AND s.state='published')"""
        )
        if row[0]
    }


def _legacy_matches_job(row, detail, job):
    checked = detail.get("checked_revision_id")
    completed = job["result_revision_id"]
    if (
        job["reflect_status"] == "verified"
        and detail.get("absence_verified") is True
        and type(checked) is int
        and type(completed) is int
        and checked > completed
    ):
        return False
    if detail.get("page_id") and job["page_id"]:
        return detail["page_id"] == job["page_id"]
    if detail.get("page_title") and job["page_title"]:
        return (
            detail["page_title"].replace("_", " ").strip().casefold()
            == job["page_title"].replace("_", " ").strip().casefold()
        )
    return bool(row["product_id"] and row["product_id"] == job["product_id"])


def list_missing_photo_tasks(owner, account_id, wiki_id, *, limit=20, offset=0):
    """Read current wiki image jobs alongside unbound legacy projection entries.

    Pagination is applied AFTER combining both sources. Legacy entries remain
    migration_review and cannot authorize a wiki write or candidate reuse.
    """
    if not account_id or not wiki_id:
        raise AppError("image_queue_scope_required")
    with query_only_connection() as conn:
        tables = _image_views.table_names(conn) if conn is not None else set()
        scoped_jobs = (
            conn.execute(
                """SELECT * FROM image_jobs
               WHERE owner=? AND account_id=? AND wiki_id=?
                 AND merged_into IS NULL
               ORDER BY updated_at, job_id""",
                (owner, account_id, wiki_id),
            ).fetchall()
            if "image_jobs" in tables
            else []
        )
        unwritten = unwritten_document_jobs(conn, tables)
        jobs = [
            job
            for job in scoped_jobs
            if job["reflect_status"] != "verified"
            and not (job["page_id"] is None and job["job_id"] in unwritten)
        ]
        candidate_columns = (
            {row[1] for row in conn.execute("PRAGMA table_info(image_candidates)")}
            if "image_candidates" in tables
            else set()
        )
        visible_candidates = (
            {
                row["candidate_id"]: row["product_id"]
                for row in conn.execute(
                    "SELECT candidate_id,product_id FROM image_candidates WHERE owner=? AND account_id=? AND wiki_id=?",
                    (owner, account_id, wiki_id),
                )
            }
            if {"account_id", "wiki_id"} <= candidate_columns
            else {}
        )
        legacy = (
            conn.execute(
                """SELECT * FROM photo_backfill
               WHERE owner=? AND status='pending'
               ORDER BY updated_at, product_id""",
                (owner,),
            ).fetchall()
            if "photo_backfill" in tables
            else []
        )

    entries = []
    for job in jobs:
        item = _image_views.public_view(job)

        # Old jobs can retain snapshots of foreign or unbound candidates. Filter at read
        # time as well as ingestion; a stored wiki_scoped flag is not identity evidence.
        def visible(candidate, product_id=job["product_id"], scoped_job_id=job["job_id"]):
            if not isinstance(candidate, dict):
                return False
            if str(candidate.get("candidate_id") or "").startswith("discovered_"):
                expected = (
                    "discovered_"
                    + _digest(
                        [
                            scoped_job_id,
                            candidate.get("source_page_url") or "",
                            candidate.get("image_url") or "",
                        ]
                    )[:24]
                )
                return (
                    candidate["candidate_id"] == expected
                    and candidate.get("product_id") == product_id
                )
            if candidate.get("candidate_id"):
                return (
                    bool(product_id)
                    and visible_candidates.get(candidate["candidate_id"]) == product_id
                )
            return (
                not candidate.get("migration_review") and candidate.get("wiki_scoped") is not False
            )

        item["candidates"] = [candidate for candidate in item["candidates"] if visible(candidate)]
        if item["selected"] and not visible(item["selected"]):
            item["selected"] = None
        entries.append(
            {
                **item,
                "source": "image_jobs",
                "status": "pending",
                "reason": item["failure_reason"] or "representative_photo_unavailable",
                "snapshot_id": None,
                "created_at": job["created_at"],
                "updated_at": job["updated_at"],
                "detail": {},
            }
        )

    for row in legacy:
        detail = _loads(row["detail_json"], {})
        # Never expose a historical row explicitly bound to a different account/wiki.
        if detail.get("account_id") not in (None, "", account_id):
            continue
        if detail.get("wiki_id") not in (None, "", wiki_id):
            continue
        if any(_legacy_matches_job(row, detail, job) for job in scoped_jobs):
            continue
        scoped = (
            detail.get("account_id") == account_id
            and detail.get("wiki_id") == wiki_id
            and (detail.get("page_id") or detail.get("page_title"))
        )
        # Expose only minimal legacy metadata; do not treat this as verified evidence.
        entries.append(
            {
                **dict(row),
                "detail_json": "{}",
                "source": "legacy_photo_backfill",
                "migration_review": not scoped,
                "detail": {},
                "job_id": None,
                "page_title": str(detail.get("page_title") or ""),
                "search": _image_views.search_view(_image_views.empty_stages(), False),
                "candidates": [],
                "failure_reason": row["reason"] or "search_not_performed",
                "match_status": "needs_review",
                "rights_status": "needs_review",
                "attempts": 0,
                "next_retry_at": None,
                "locked": False,
                "wiki_filename": "",
                "file_status": "",
                "upload_status": "",
                "reflect_status": "",
            }
        )
    entries.sort(
        key=lambda item: (
            item["updated_at"],
            item["page_title"] or item["product_id"] or "",
            item.get("job_id") or "",
        )
    )
    counts = {
        "image_jobs": sum(item["source"] == "image_jobs" for item in entries),
        "legacy_photo_backfill": sum(item["source"] == "legacy_photo_backfill" for item in entries),
    }
    return {
        "items": entries[offset:] if limit is None else entries[offset : offset + limit],
        "total": len(entries),
        "offset": offset,
        "limit": limit,
        "source_counts": counts,
    }

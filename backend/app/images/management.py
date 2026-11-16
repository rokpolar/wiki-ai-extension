"""Read-only, account-scoped operational views. No database initialization on reads."""

from __future__ import annotations

import time
from collections import Counter, defaultdict

from app.core.errors import AppError
from app.core.hashing import digest as _digest
from app.core.jsonutil import loads as _loads
from app.images.authority import REVIEWED_EVIDENCE, review_lookup
from app.images.backfill_view import list_missing_photo_tasks, unwritten_document_jobs
from app.images.runtime import retry_policy, state_view
from app.images.views import public_view
from app.storage.db import query_only_connection

FILTERS = {
    "manufacturer",
    "product_name",
    "status",
    "quality_status",
    "match_status",
    "rights_status",
    "failure_reason",
    "verified_after",
    "verified_before",
    "retryable",
}


def _all(principal, job_id=None):
    if not principal.username or not principal.account_id or not principal.wiki_id:
        raise AppError("image_queue_scope_required")
    with query_only_connection() as conn:
        if conn is None:
            return []
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "image_jobs" not in tables:
            return []
        scope = (principal.username, principal.account_id, principal.wiki_id)
        only_job = " AND job_id=?" if job_id else ""
        rows = conn.execute(
            f"SELECT * FROM image_jobs WHERE owner=? AND account_id=? AND wiki_id=? AND merged_into IS NULL{only_job} ORDER BY updated_at,job_id",
            (*scope, job_id) if job_id else scope,
        ).fetchall()
        if not job_id:
            unwritten = unwritten_document_jobs(conn, tables)
            rows = [r for r in rows if not (r["page_id"] is None and r["job_id"] in unwritten)]
        columns = (
            {r[1] for r in conn.execute("PRAGMA table_info(image_candidates)")}
            if "image_candidates" in tables
            else set()
        )
        registered = (
            {
                r["candidate_id"]: dict(r)
                for r in conn.execute(
                    "SELECT * FROM image_candidates WHERE owner=? AND account_id=? AND wiki_id=?",
                    scope,
                )
            }
            if {"account_id", "wiki_id"} <= columns
            else {}
        )
        runs = defaultdict(list)
        if "image_job_runs" in tables:
            for row in conn.execute(
                "SELECT job_id,started_at,finished_at,outcome,error_code,request_count,elapsed_seconds FROM image_job_runs WHERE owner=? AND account_id=? AND wiki_id=? ORDER BY started_at",
                scope,
            ):
                runs[row["job_id"]].append(dict(row))
        reviews = defaultdict(list)
        if "image_authority_events" in tables:
            for row in conn.execute(
                "SELECT candidate_id,event_id,decision,evidence_id,reviewer,reason,created_at FROM image_authority_events WHERE owner=? AND account_id=? AND wiki_id=? ORDER BY sequence",
                scope,
            ):
                reviews[row["candidate_id"]].append(dict(row))
        review = (
            review_lookup(conn, principal, registered)
            if "image_authority_events" in tables
            else lambda candidate: None
        )
    jobs = []
    for row in rows:
        job = public_view(row)
        identity = _loads(row["selected_json"], {}).get("identity") or {}
        visible = []
        for candidate in job["candidates"]:
            cid = candidate.get("candidate_id") or ""
            if cid.startswith("discovered_"):
                expected = (
                    "discovered_"
                    + _digest(
                        [
                            job["job_id"],
                            candidate.get("source_page_url") or "",
                            candidate.get("image_url") or "",
                        ]
                    )[:24]
                )
                if cid != expected or candidate.get("product_id") != job["product_id"]:
                    continue
            if cid and (not cid.startswith("discovered_") or cid in registered):
                stored = registered.get(cid)
                if not stored or stored["product_id"] != job["product_id"]:
                    continue
                candidate = {
                    **candidate,
                    "match_status": stored.get("match_status") or "needs_review",
                    "rights_status": stored.get("rights_status") or "needs_review",
                    "file_validation": _loads(stored.get("file_validation_json"), {}),
                }
            elif not cid and (
                candidate.get("migration_review") or candidate.get("wiki_scoped") is False
            ):
                continue
            candidate = {**candidate, "reviews": reviews.get(cid, [])}
            visible.append(candidate)
        seen = {candidate.get("candidate_id") for candidate in visible}
        for candidate in registered.values():
            if (
                candidate.get("acquisition_job_id") == job["job_id"]
                and candidate.get("product_id") == job["product_id"]
                and candidate["candidate_id"] not in seen
            ):
                visible.append(
                    {
                        **candidate,
                        "file_validation": _loads(candidate.get("file_validation_json"), {}),
                        "reviews": reviews.get(candidate["candidate_id"], []),
                    }
                )
        for candidate in visible:
            candidate["administrator_approved"] = bool(review(candidate))
            source = registered.get(candidate.get("candidate_id")) or candidate
            if not candidate["administrator_approved"] and str(
                source.get("rights_evidence") or ""
            ).startswith(REVIEWED_EVIDENCE):
                # Expiry has no event, and old job snapshots predate any revocation.
                candidate["rights_status"] = "needs_review"
            recheck = _loads(source.get("product_recheck_json"), {})
            if recheck:
                candidate["product_recheck"] = recheck
                # An outage proves nothing; a completed recheck replaces the older judgment.
                if recheck.get("match_status") in {"rejected", "needs_review"}:
                    candidate["match_status"] = recheck["match_status"]
            if not candidate.get("file_status"):
                candidate["file_status"] = (
                    "ready"
                    if candidate.get("file_validation", {}).get("result") == "valid_image"
                    and candidate.get("status") in {"validated", "verified"}
                    else "quality_review"
                )
        job["candidates"] = visible
        selected = job.get("selected") or {}
        job["selected"] = next(
            (
                c
                for c in visible
                if c.get("image_url") == selected.get("image_url")
                and c.get("sha256") == selected.get("sha256")
            ),
            None,
        )
        approved = bool(review(job.get("selected") or {})) or any(
            c["administrator_approved"] for c in visible
        )
        if not job["selected"] and visible:
            best = next((c for c in visible if c.get("match_status") == "verified"), visible[0])
            job.update(
                match_status=best.get("match_status") or "needs_review",
                rights_status=best.get("rights_status") or "needs_review",
                file_status=best.get("file_status") or "",
            )
        elif job["selected"]:
            job["rights_status"] = job["selected"].get("rights_status") or "needs_review"
        history = runs[job["job_id"]]
        error = next(
            (r["error_code"] for r in reversed(history) if r["error_code"]),
            job["last_failure_reason"],
        )
        policy = retry_policy(error, job["attempts"])
        retryable = bool(
            policy["retryable"]
            and job["next_retry_at"]
            and job["next_retry_at"] <= time.time()
            and not job["locked"]
        )
        job.update(
            identity=identity,
            manufacturer=identity.get("manufacturer") or "",
            administrator_approved=approved,
            processing_status=state_view(job, approved=approved),
            execution_history=history,
            last_failure_reason=error,
            retry={**policy, "retryable": retryable, "next_retry_at": job["next_retry_at"]},
            last_verified_at=max(
                (c.get("file_validation", {}).get("checked_at") or 0 for c in visible), default=0
            )
            or None,
        )
        jobs.append(job)
    return jobs


def list_jobs(principal, *, filters=None, limit=20, offset=0, view="all"):
    filters = filters or {}
    if (
        set(filters) - FILTERS
        or not 1 <= limit <= 100
        or offset < 0
        or view not in {"all", "backfill"}
    ):
        raise AppError("image_job_filters_or_pagination_invalid")
    all_jobs = _all(principal)
    entries = all_jobs
    if view == "backfill":
        queue = list_missing_photo_tasks(
            principal.username, principal.account_id, principal.wiki_id, limit=None
        )
        current = {job["job_id"]: job for job in all_jobs}
        entries = [{**item, **current.get(item.get("job_id"), {})} for item in queue["items"]]

    def matches(job):
        values = {
            "manufacturer": job.get("manufacturer", ""),
            "product_name": job["page_title"],
            "status": job.get("processing_status", job.get("status", "")),
            "match_status": job["match_status"],
            "rights_status": job["rights_status"],
            "failure_reason": job.get("last_failure_reason", job.get("failure_reason", "")),
        }
        for key, value in filters.items():
            if key in values and str(value).casefold() not in str(values[key]).casefold():
                return False
            if key == "quality_status" and value not in {
                c.get("file_validation", {}).get("result") for c in job["candidates"]
            }:
                return False
            if key == "retryable" and job.get("retry", {}).get("retryable", False) is not value:
                return False
            if key == "verified_after" and (
                job.get("last_verified_at") is None or job["last_verified_at"] < float(value)
            ):
                return False
            if key == "verified_before" and (
                job.get("last_verified_at") is None or job["last_verified_at"] > float(value)
            ):
                return False
        return True

    jobs = [job for job in entries if matches(job)]
    return {
        "items": jobs[offset : offset + limit],
        "total": len(jobs),
        "limit": limit,
        "offset": offset,
        "metrics": _metrics(all_jobs),
    }


def job_detail(principal, job_id):
    job = next(iter(_all(principal, job_id=job_id)), None)
    if job is None:
        raise AppError("image_job_not_found_in_scope")
    return job


def pipeline_metrics(principal):
    return _metrics(_all(principal))


def _metrics(jobs):
    candidates = [c for job in jobs for c in job["candidates"] if c.get("image_url")]
    runs = [run for job in jobs for run in job["execution_history"]]
    hashes = [c["sha256"] for c in candidates if c.get("sha256")]

    def ratio(count, total):
        return {"count": count, "total": total, "rate": count / total if total else None}

    manufacturers = {}
    for name in {job["manufacturer"] for job in jobs}:
        subset = [j for j in jobs if j["manufacturer"] == name]
        manufacturers[name] = ratio(
            sum(bool(j["last_failure_reason"]) for j in subset), len(subset)
        )
    measured = [r for r in runs if r["finished_at"] is not None]
    return {
        "total_jobs": len(jobs),
        "candidate_discovery": ratio(sum(bool(j["candidates"]) for j in jobs), len(jobs)),
        "valid_files": ratio(
            sum(c.get("file_validation", {}).get("result") == "valid_image" for c in candidates),
            len(candidates),
        ),
        "model_match": ratio(
            sum(c.get("match_status") == "verified" for c in candidates), len(candidates)
        ),
        "rights_verified": ratio(
            sum(c.get("rights_status") == "verified" for c in candidates), len(candidates)
        ),
        "uploads": ratio(
            sum(j["upload_status"] in {"uploaded", "recovered", "verified"} for j in jobs),
            len(jobs),
        ),
        "reflections": ratio(sum(j["reflect_status"] == "verified" for j in jobs), len(jobs)),
        "manufacturer_errors": manufacturers,
        "average_acquisition_requests": sum(r["request_count"] for r in measured) / len(measured)
        if measured
        else None,
        "average_processing_seconds": sum(r["elapsed_seconds"] or 0 for r in measured)
        / len(measured)
        if measured
        else None,
        "retry_ratio": ratio(sum(max(0, len(j["execution_history"]) - 1) for j in jobs), len(runs)),
        "duplicate_candidates": ratio(len(hashes) - len(set(hashes)), len(hashes)),
        "processing_statuses": dict(Counter(j["processing_status"] for j in jobs)),
        "measurement_scope": "Current account/wiki; request counts cover instrumented acquisition only. Legacy runs and MediaWiki calls are unmeasured.",
    }

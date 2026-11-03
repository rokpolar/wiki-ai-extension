"""Bounded acquisition leases and retry policies. Approval data is never modified."""

from __future__ import annotations

import hashlib
import json
import secrets
import time
from contextvars import ContextVar

from app.core.config import settings
from app.storage.pipeline import connect, read_connection

ACTIVE_LEASE = ContextVar("active_image_job_lease", default=None)


def ensure(conn):
    conn.execute("""CREATE TABLE IF NOT EXISTS image_job_runs (
        run_id TEXT PRIMARY KEY, job_id TEXT NOT NULL, owner TEXT NOT NULL,
        account_id TEXT NOT NULL, wiki_id TEXT NOT NULL, started_at REAL NOT NULL,
        finished_at REAL, outcome TEXT NOT NULL, error_code TEXT NOT NULL DEFAULT '',
        request_count INTEGER NOT NULL DEFAULT 0, elapsed_seconds REAL
    )""")


def retry_policy(error, attempts, *, now=None):
    now = time.time() if now is None else now
    if error in {"rights_unverified", "rights_review_required", "image_admin_approval_required"}:
        return {"retryable": False, "next_retry_at": None, "action": "wait_for_rights_evidence"}
    if error in {"model_mismatch", "product_match_needs_review"}:
        return {"retryable": False, "next_retry_at": None, "action": "research_exact_model"}
    if error in {
        "http_not_found",
        "invalid_image",
        "placeholder_image",
        "low_resolution",
        "file_corrupted",
        "candidate_invalid",
    }:
        return {"retryable": False, "next_retry_at": None, "action": "find_alternative_candidate"}
    if error in {"upload_outcome_unknown", "upload_failed"}:
        action = "recover_wiki_file_first"
    else:
        action = "retry_download"
    transient = error in {
        "download_failed",
        "download_timeout",
        "source_unavailable",
        "upload_failed",
        "upload_outcome_unknown",
    }
    retryable = transient and attempts < settings.PHOTO_MAX_ATTEMPTS
    delay = min(
        settings.PHOTO_BACKFILL_RETRY_SEC * 2 ** max(0, min(attempts - 1, 20)),
        settings.PHOTO_MAX_RETRY_SEC,
    )
    return {
        "retryable": retryable,
        "next_retry_at": now + delay if retryable else None,
        "action": action if transient else "no_retry",
    }


def state_view(job, *, approved=False):
    if job.get("reflect_status") == "verified":
        return "completed"
    if job.get("reflect_status") in {"pending", "failed"} and job.get("wiki_filename"):
        return "reflect_pending"
    if job.get("upload_status") in {"uploaded", "recovered"}:
        return "uploaded"
    if job.get("upload_recovery_required") or job.get("upload_status") in {
        "pending",
        "upload_outcome_unknown",
    }:
        return "upload_pending"
    if job.get("migration_review"):
        return "blocked"
    selected = job.get("selected") or {}
    candidates = job.get("candidates") or []
    if not candidates:
        return "search_pending"
    if not selected and all(
        c.get("file_status") in {"invalid", "quality_review"} for c in candidates
    ):
        return "candidate_invalid"
    if job.get("match_status") != "verified":
        return "model_review"
    if job.get("rights_status") != "verified" or not approved:
        return "rights_review"
    if job.get("file_status") not in {"ready", "verified"}:
        return "candidate_invalid"
    return "ready_to_upload"


def begin(job_id):
    from app.plugin.photo_acquisition import _job, _loads, append_event

    now, token = time.time(), secrets.token_hex(24)
    run_id = "imgrun_" + secrets.token_hex(16)
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = _job(conn, job_id)
        lock = _loads(row["lock_json"], {})
        if lock.get("until", 0) > now:
            raise ValueError("image_job_already_running")
        if row["reflect_status"] == "verified":
            raise ValueError("image_job_already_completed")
        # Expired attempts remain visible as interrupted and can be recovered.
        conn.execute(
            "UPDATE image_job_runs SET outcome='interrupted', finished_at=? WHERE job_id=? AND finished_at IS NULL",
            (now, job_id),
        )
        lease = {"token_hash": hashlib.sha256(token.encode()).hexdigest(), "until": now + 300}
        conn.execute(
            "UPDATE image_jobs SET lock_json=?, attempts=attempts+1 WHERE job_id=?",
            (json.dumps(lease), job_id),
        )
        conn.execute(
            "INSERT INTO image_job_runs (run_id,job_id,owner,account_id,wiki_id,started_at,outcome) VALUES (?,?,?,?,?,?,?)",
            (run_id, job_id, row["owner"], row["account_id"], row["wiki_id"], now, "running"),
        )
        append_event(
            conn,
            source_ref=run_id + ":started",
            kind="acquisition_started",
            owner=row["owner"],
            job_id=job_id,
            account_id=row["account_id"],
            wiki_id=row["wiki_id"],
            payload={
                "previous_failure_reason": row["failure_reason"],
                "attempt": row["attempts"] + 1,
            },
        )
    return run_id, token


def assert_active_lease():
    lease = ACTIVE_LEASE.get()
    if lease is None:
        return
    job_id, token = lease
    with read_connection() as conn:
        row = conn.execute("SELECT lock_json FROM image_jobs WHERE job_id=?", (job_id,)).fetchone()
    lock = json.loads(row[0]) if row else {}
    if (
        lock.get("token_hash") != hashlib.sha256(token.encode()).hexdigest()
        or lock.get("until", 0) <= time.time()
    ):
        raise ValueError("image_job_lease_lost")


def finish(job_id, run_id, token, result=None, error=""):
    from app.plugin.photo_acquisition import _job, _loads

    now = time.time()
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = _job(conn, job_id)
        lock = _loads(row["lock_json"], {})
        if lock.get("token_hash") != hashlib.sha256(token.encode()).hexdigest():
            raise ValueError("image_job_lease_lost")
        if result and not result.get("selected"):
            failures = [
                c.get("file_validation", {}).get("result") for c in result.get("candidates", [])
            ]
            error = (
                next(
                    (
                        v
                        for v in failures
                        if v
                        in {
                            "http_not_found",
                            "download_failed",
                            "file_corrupted",
                            "placeholder_image",
                            "low_resolution",
                        }
                    ),
                    "",
                )
                or result.get("failure_reason")
                or error
            )
        if result and not result.get("selected") and not error:
            queries = [
                stage.get("queries", [])[-1:]
                for stage in result.get("search", {}).get("stages", {}).values()
            ]
            if any(
                query.get("result") == "source_unavailable" or (query.get("status") or 0) >= 500
                for group in queries
                for query in group
            ):
                error = "source_unavailable"
        policy = retry_policy(error, row["attempts"], now=now)
        conn.execute(
            "UPDATE image_jobs SET lock_json='{}', next_retry_at=? WHERE job_id=?",
            (policy["next_retry_at"], job_id),
        )
        requests = (result or {}).get("operation_requests", 0)
        conn.execute(
            "UPDATE image_job_runs SET finished_at=?, outcome=?, error_code=?, request_count=?, elapsed_seconds=?-started_at WHERE run_id=?",
            (now, "failed" if error else "finished", error, requests, now, run_id),
        )


def run_history(principal, job_id):
    with read_connection() as conn:
        if (
            conn is None
            or not conn.execute(
                "SELECT 1 FROM sqlite_master WHERE name='image_job_runs'"
            ).fetchone()
        ):
            return []
        return [
            dict(row)
            for row in conn.execute(
                """SELECT run_id,started_at,finished_at,outcome,error_code,request_count,elapsed_seconds
            FROM image_job_runs WHERE job_id=? AND owner=? AND account_id=? AND wiki_id=? ORDER BY started_at""",
                (job_id, principal.username, principal.account_id, principal.wiki_id),
            )
        ]


def retry_job(principal, job_id):
    """Retry failed acquisition only. Upload uncertainty uses existing manifest recovery."""
    from app.plugin import photo_acquisition as photos

    row = photos.require_image_job(
        job_id, principal.username, principal.account_id, principal.wiki_id
    )
    history = run_history(principal, job_id)
    if not history or history[-1]["outcome"] != "failed":
        raise ValueError("image_job_not_failed")
    policy = retry_policy(history[-1]["error_code"], row["attempts"])
    if policy["action"] == "recover_wiki_file_first":
        raise ValueError("use_photo_backfill_resume_for_upload_recovery")
    if not policy["retryable"] or not row["next_retry_at"] or row["next_retry_at"] > time.time():
        raise ValueError("image_job_retry_not_due_or_evidence_required")
    job = photos.public_job(job_id)
    sources = []
    for kind, stage in job["search"]["stages"].items():
        for query in stage.get("queries", []):
            if query.get("url") and {"url": query["url"], "kind": kind} not in sources:
                sources.append({"url": query["url"], "kind": kind})
    identity = photos.job_identity(
        job_id, principal.username, principal.account_id, principal.wiki_id
    )
    return photos.acquire(
        job_id, sources, fetcher=photos.default_html_fetcher, identity=identity, upload=False
    )

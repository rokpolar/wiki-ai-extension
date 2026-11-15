"""Shared image helpers; domain adapters never need a reverse import."""

import app.images.authority as _image_authority
import app.images.jobs as _image_jobs
import app.images.runtime as _image_runtime
from app.core.hashing import digest as _digest
from app.core.jsonutil import loads as _loads
from app.core.principal import DraftPrincipal
from app.core.timeutil import now as _now
from app.storage.db import connect, query_only_connection

STAGES = ("wiki_file", "official_page", "official_media", "commons_external")


def empty_stages():
    return {name: {"performed": False, "limited": False, "queries": []} for name in STAGES}


def search_progress(stages, complete):
    """Distinguish a never-started search from incomplete exploration."""
    if complete:
        return "complete"
    if any(
        isinstance(stage, dict)
        and (stage.get("performed") or stage.get("limited") or stage.get("queries"))
        for stage in stages.values()
    ):
        return "partial"
    return "not_started"


def latest_queries(stage):
    """The newest attempt per requested URL; an older failure stops counting once retried."""
    latest = {}
    for query in stage.get("queries") or []:
        if isinstance(query, dict) and query.get("url"):
            latest[query.get("source_url") or query["url"]] = query
    return latest


def _query_failure(query):
    """Reason a query did not finish, or "". 404 and 410 are final answers, not failures."""
    status = query.get("status") or 0
    if query.get("result"):
        return query["result"]
    return f"http_{status}" if status == 429 or status >= 500 else ""


def stage_done(stage):
    if not stage.get("performed") or stage.get("limited"):
        return False
    return not any(_query_failure(query) for query in latest_queries(stage).values())


def _stage_failures(stage):
    return [
        {"url": url, "reason": reason}
        for url, query in latest_queries(stage).items()
        if (reason := _query_failure(query))
    ]


def search_view(stages, complete):
    stages = stages if isinstance(stages, dict) else {}
    pending = []
    urls = []
    limited = False
    failures = {}
    for name in STAGES:
        stage = stages.get(name) if isinstance(stages.get(name), dict) else {}
        if stage.get("limited"):
            limited = True
        if not stage_done(stage):
            pending.append(name)
        if failed := _stage_failures(stage):
            failures[name] = failed
        for query in stage.get("queries") or []:
            if isinstance(query, dict) and query.get("url"):
                urls.append(str(query["url"]))
    return {
        "complete": bool(complete),
        "progress": search_progress(stages, bool(complete)),
        "stages": stages,
        "pending_stages": pending,
        "stage_failures": failures,
        "executed_urls": urls,
        "limited": limited,
    }


def public_view(row):
    selected = _loads(row["selected_json"], {})
    lock = _loads(row["lock_json"], {})
    stages = _loads(row["stages_json"], {})
    # The stored default stays until a later step rewrites it, even after a search ran.
    reason = (
        ""
        if row["failure_reason"] == "search_not_performed"
        and search_progress(stages, row["search_complete"]) != "not_started"
        else row["failure_reason"]
    )
    return {
        "job_id": row["job_id"],
        "account_id": row["account_id"],
        "wiki_id": row["wiki_id"],
        "owner": row["owner"],
        "product_id": row["product_id"],
        "page_title": row["page_title"],
        "page_id": row["page_id"],
        "target_key": row["target_key"],
        "base_revision_id": row["base_revision_id"],
        "result_revision_id": row["result_revision_id"],
        "search": search_view(stages, row["search_complete"]),
        "candidates": list(selected.get("candidates") or []),
        "selected": selected.get("selected"),
        "wiki_filename": row["wiki_filename"],
        "match_status": row["match_status"],
        "rights_status": row["rights_status"],
        "file_status": row["file_status"],
        "upload_status": row["upload_status"],
        "upload_recovery_required": bool(
            selected.get("upload_intent") and row["upload_status"] == "failed"
        ),
        "reflect_status": row["reflect_status"],
        "failure_reason": reason,
        "last_failure_reason": reason,
        "attempts": row["attempts"],
        "next_retry_at": row["next_retry_at"],
        "locked": bool(lock.get("until") and lock["until"] > _now()),
        "migration_review": bool(row["migration_review"]),
        "merged_into": row["merged_into"],
        "evidence_digest": selection_digest(row),
    }


def selection_digest(row):
    selected = _loads(row["selected_json"], {}).get("selected") or {}
    return _digest(
        {
            "filename": row["wiki_filename"],
            "match_status": row["match_status"],
            "rights_status": row["rights_status"],
            "sha256": selected.get("sha256") or "",
            "evidence": selected.get("evidence") or "",
        }
    )


def table_names(conn):
    return {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def overlay(owner, rows):
    keys = (
        "search",
        "candidates",
        "failure_reason",
        "match_status",
        "rights_status",
        "attempts",
        "next_retry_at",
        "locked",
        "wiki_filename",
        "file_status",
        "upload_status",
        "reflect_status",
    )
    with query_only_connection() as conn:
        jobs = (
            conn.execute("SELECT * FROM image_jobs WHERE owner=?", (owner,)).fetchall()
            if conn is not None and "image_jobs" in table_names(conn)
            else []
        )
    by_product = {row["product_id"]: row for row in jobs if row["product_id"]}
    enriched = []
    for row in rows:
        if job := by_product.get(row["product_id"]):
            extra = public_view(job)
        else:
            extra = {
                "search": search_view(empty_stages(), False),
                "candidates": [],
                "failure_reason": row.get("reason") or "search_not_performed",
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
        enriched.append({**row, **{key: extra.get(key) for key in keys}})
    return enriched


def assessment(job, *, approved=False):
    """Each question answered apart; passing one never implies another."""
    selected = job.get("selected") or {}
    validation = selected.get("file_validation") or {}
    return {
        "file_exists": job.get("file_status") in {"verified", "ready"},
        "model_match": job.get("match_status"),
        "quality": validation.get("status") or "not_evaluated",
        "license": {
            "status": job.get("rights_status"),
            "holder": selected.get("rights_holder") or "",
            "name": selected.get("license_name") or "",
        },
        "upload_permission": "approved" if approved else "not_granted",
        "attribution": selected.get("attribution_text") or "",
    }


def public_job(job_id):
    with connect() as conn:
        _image_jobs.ensure(conn)
        job = public_view(_image_jobs.fetch_job_row(conn, job_id))
    principal = DraftPrincipal(job["owner"], job["wiki_id"], 0, job["account_id"])
    approved = bool(_image_authority.current_review(principal, job.get("selected") or {}))
    history = _image_runtime.run_history(principal, job_id)
    return {
        **job,
        "processing_status": _image_runtime.state_view(job, approved=approved),
        "administrator_approved": approved,
        "assessment": assessment(job, approved=approved),
        "last_run_at": history[-1]["started_at"] if history else None,
        "last_failure_reason": history[-1]["error_code"]
        if history and history[-1]["error_code"]
        else job["last_failure_reason"],
    }

"""Durable, account-scoped extraction jobs; public evidence only, no wiki writes."""

import hashlib
import json
import time
import uuid

from app.integrations.http import validate_public_url
from app.sources.readable import source_url
from app.storage.pipeline import connect


def start(owner, url, *, page_start=1, render=False, idempotency_key=""):
    target = source_url(url)
    validate_public_url(target)
    if isinstance(page_start, bool) or not 1 <= page_start <= 10000:
        raise ValueError("invalid_page_start")
    payload = {"url": target, "page_start": page_start, "render": render}
    fingerprint = hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
    request_key = idempotency_key or uuid.uuid4().hex
    if len(request_key) > 160:
        raise ValueError("idempotency_key_too_long")
    now, jid = time.time(), "src_" + uuid.uuid4().hex
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        old = conn.execute(
            "SELECT * FROM source_extractions WHERE owner=? AND request_key=?", (owner, request_key)
        ).fetchone()
        if old:
            if old["fingerprint"] != fingerprint:
                raise ValueError("idempotency_conflict")
            return get(owner, old["job_id"])
        conn.execute(
            "INSERT INTO source_extractions VALUES (?,?,?,?,?,?,?,?,?,?)",
            (
                jid,
                owner,
                request_key,
                fingerprint,
                json.dumps(payload),
                "queued",
                None,
                None,
                now,
                now,
            ),
        )
    try:
        from app.sources.tasks import extract_source

        extract_source.apply_async(args=[jid], queue="sources", task_id=jid)
    except Exception:
        with connect() as conn:
            conn.execute(
                "UPDATE source_extractions SET status='failed',error='dispatch_failed',updated_at=? WHERE job_id=?",
                (time.time(), jid),
            )
        raise
    return get(owner, jid)


def get(owner, job_id):
    with connect() as conn:
        row = conn.execute(
            "SELECT * FROM source_extractions WHERE owner=? AND job_id=?", (owner, job_id)
        ).fetchone()
    if not row:
        raise ValueError("source_extraction_not_found")
    expired = row["status"] == "running" and time.time() - row["updated_at"] > 135
    return {
        "job_id": job_id,
        "status": "failed" if expired else row["status"],
        "error_code": "worker_timeout" if expired else row["error"],
        "result": json.loads(row["result_json"]) if row["result_json"] else None,
        "updated_at": row["updated_at"],
    }

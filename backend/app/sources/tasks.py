"""Source worker consumes only the sources queue. No periodic collection."""

import json
import time

from app.celery_app import celery_app
from app.sources.engines import extract
from app.storage.pipeline import connect


@celery_app.task(name="sources.extract", soft_time_limit=110, time_limit=120)
def extract_source(job_id):
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT * FROM source_extractions WHERE job_id=?", (job_id,)).fetchone()
        if not row or row["status"] != "queued":
            return
        conn.execute(
            "UPDATE source_extractions SET status='running',updated_at=? WHERE job_id=?",
            (time.time(), job_id),
        )
    try:
        result = extract(**json.loads(row["input_json"]))
        status = "partial" if result.get("next_page") or result.get("truncated") else "completed"
        with connect() as conn:
            conn.execute(
                "UPDATE source_extractions SET status=?,result_json=?,updated_at=? WHERE job_id=?",
                (status, json.dumps(result, ensure_ascii=False), time.time(), job_id),
            )
    except Exception as exc:
        with connect() as conn:
            conn.execute(
                "UPDATE source_extractions SET status='failed',error=?,updated_at=? WHERE job_id=?",
                (getattr(exc, "code", type(exc).__name__), time.time(), job_id),
            )

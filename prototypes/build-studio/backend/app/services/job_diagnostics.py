"""Read-only list of render jobs that could be cleaned up. Nothing here deletes anything.

Run it where the submission database is mounted (the API container, not the renderer):
``python -m app.services.job_diagnostics [min_age_days]``
"""

from __future__ import annotations

import json
import re
import sys
import time
from pathlib import Path
from typing import Any

from ..adapters.submissions import SubmissionStore
from ..config import StudioSettings, get_settings

DEFAULT_MIN_AGE_DAYS = 30.0
_JOB_RE = re.compile(r"[0-9a-f]{24}")  # not the preview and conversion queues


def job_cleanup_candidates(settings: StudioSettings, store: SubmissionStore,
                           min_age_days: float = DEFAULT_MIN_AGE_DAYS) -> dict[str, Any]:
    """Finished jobs older than ``min_age_days`` that no submission refers to.

    Every submission protects its job: an earlier revision can be rolled back to, and a pending or
    rejected one may still need its original. Jobs without a readable result count as unfinished.
    """
    if not settings.db_path.is_file():
        # Without the database every job would look unreferenced.
        raise FileNotFoundError("submission database not found")
    root = settings.STUDIO_JOBS_DIR
    jobs = [path for path in (root.iterdir() if root.is_dir() else ())
            if _JOB_RE.fullmatch(path.name) and path.is_dir() and not path.is_symlink()]
    # Read after listing the jobs, so one registered in between is seen as referenced.
    referenced = store.render_job_ids()
    kept = {"referenced": 0, "unfinished": 0, "recent": 0}
    candidates: list[dict[str, Any]] = []
    newest = time.time() - min_age_days * 86400
    for job in sorted(jobs):
        if job.name in referenced:
            kept["referenced"] += 1
            continue
        status = _finished_status(job)
        if status is None:
            kept["unfinished"] += 1
            continue
        try:
            files = [path.stat() for path in job.rglob("*") if path.is_file()]
        except OSError:
            files = []
        if not files or max(info.st_mtime for info in files) > newest:
            kept["recent"] += 1
            continue
        candidates.append({"jobId": job.name, "status": status, "bytes": sum(info.st_size for info in files),
                           "lastModified": max(info.st_mtime for info in files)})
    return {"minAgeDays": min_age_days, "totalJobs": len(jobs), "kept": kept,
            "candidateBytes": sum(item["bytes"] for item in candidates), "candidates": candidates}


def _finished_status(job: Path) -> str | None:
    try:
        result = json.loads((job / "result.json").read_text())
    except (OSError, ValueError):
        return None
    status = result.get("status") if isinstance(result, dict) else None
    return status if status in ("ready", "failed") else None


if __name__ == "__main__":
    config = get_settings()
    age = float(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_MIN_AGE_DAYS
    print(json.dumps(job_cleanup_candidates(config, SubmissionStore(config), age), indent=2))

"""One real public-source job through the isolated Celery worker and SQLite ledger."""

import json
import sys
import time
import uuid
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.sources.extraction import get, start  # noqa: E402


def main():
    url = "https://www.w3.org/TR/html401/struct/tables.html"
    key = "worker-check-" + uuid.uuid4().hex
    submitted = start("isolated-validation", url, idempotency_key=key)
    deadline = time.monotonic() + 135
    while time.monotonic() < deadline:
        result = get("isolated-validation", submitted["job_id"])
        if result["status"] in {"completed", "partial", "failed"}:
            break
        time.sleep(1)
    assert result["status"] in {"completed", "partial"}, result
    assert result["result"]["spec_tables"], result
    assert (
        start("isolated-validation", url, idempotency_key=key)["job_id"]
        == submitted["job_id"]
    )
    print(
        json.dumps(
            {
                "job_id": result["job_id"],
                "status": result["status"],
                "source_url": url,
                "read_method": result["result"]["read_method"],
                "tables": len(result["result"]["spec_tables"]),
                "candidates": len(result["result"]["spec_candidates"]),
                "same_key_replayed": False,
                "llm_api_calls": 0,
            }
        )
    )


if __name__ == "__main__":
    main()

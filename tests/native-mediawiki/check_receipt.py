"""Exercise the real read-only HTTP receipt route without logging its capability."""

import json
import sys
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
from app.storage.pipeline import connect  # noqa: E402

with connect() as conn:
    row = conn.execute(
        "SELECT p.payload_json,s.request_key,s.result_json FROM product_preparations p JOIN product_submissions s USING(preparation_id) WHERE s.result_json IS NOT NULL ORDER BY p.created_at DESC LIMIT 1"
    ).fetchone()
assert row
prepared, expected = json.loads(row[0]), json.loads(row[2])
url = "http://checks:8001/automation/submission-receipt"
params = {"preparation_id": prepared["preparation_id"], "idempotency_key": row[1]}
assert requests.get(url, params=params, timeout=10).status_code == 404
assert (
    requests.get(
        url, params=params, headers={"Authorization": "Bearer incorrect"}, timeout=10
    ).status_code
    == 404
)
response = requests.get(
    url,
    params=params,
    headers={"Authorization": "Bearer " + prepared["receipt_token"]},
    timeout=10,
)
response.raise_for_status()
actual = response.json()
assert actual["receipt"] == expected["receipt"]
assert actual["published"] and actual["revision_id"] == expected["revision_id"]
assert "wikitext" not in actual and "preview" not in actual and "sources" not in actual
print(
    json.dumps(
        {
            "http_receipt_confirmed": True,
            "revision_id": actual["revision_id"],
            "unauthorized_denied": True,
            "article_text_excluded": True,
        }
    )
)

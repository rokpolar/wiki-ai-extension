import hashlib
import json
import sqlite3
from pathlib import Path

root = Path(__file__).resolve().parents[3]
base = Path(__file__).parent
db = sqlite3.connect(
    (root / "outputs/rag/index.sqlite").as_uri() + "?mode=ro", uri=True
)
version = db.execute("SELECT version FROM manifest").fetchone()[0]
raw = json.loads((base / "results.json").read_text())
assert raw["index_version"] == version


def source(row):
    found = db.execute(
        "SELECT title,revision,locator FROM evidence WHERE id=?", (row["id"],)
    ).fetchone()
    assert found == tuple(row[k] for k in ("title", "revision", "locator"))


for case in raw["cases"]:
    for ranking in case["rankings"].values():
        for row in ranking["rows"]:
            source(row)
ranked = json.loads((base / "rerank.json").read_text())
for case in ranked["cases"]:
    for ranking in case["rerank"].values():
        assert len(ranking["rows"]) <= 5
        for row in ranking["rows"]:
            source(row)
        step = next(t for t in ranking["trace"] if t["action"] == "rerank")
        assert set(step["ids"]) <= set(step["candidate_ids"])
replay = json.loads((base / "replay65.json").read_text())
assert len(replay) == 65
for case in replay:
    result = case["output"]
    assert result["index_version"] == version
    for row in result["evidence"]:
        source(row)
        assert (
            row["text"]
            == db.execute(
                "SELECT body FROM evidence WHERE id=?", (row["id"],)
            ).fetchone()[0]
        )
    for step in result["trace"]:
        if step["action"] == "evaluate_constraints":
            for item in step["checks"]:
                assert item["margin"] == round(item["limit"] - item["actual"], 6)
                assert item["satisfied"] == (item["margin"] >= 0)
for path, digest in json.loads((base / "code-hashes.json").read_text()).items():
    assert hashlib.sha256((root / path).read_bytes()).hexdigest() == digest
print("20 retrieval cases, reranking IDs, 65 responses and code hashes verified")

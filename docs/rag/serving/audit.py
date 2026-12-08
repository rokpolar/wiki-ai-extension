"""Check serving experiment records; this does not grade answer semantics."""

import argparse
import hashlib
import json
import sqlite3
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
HERE = Path(__file__).resolve().parent


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read(name):
    return json.loads((HERE / name).read_text())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--current",
        action="store_true",
        help="Also compare recorded code hashes with the current worktree",
    )
    args = parser.parse_args()
    fault = read("operational-final.json")
    assert fault["code_unchanged"]
    assert fault["provider_state"] == {
        "mode": "reply",
        "calls": 3,
        "started": 2,
        "active": 0,
        "peak": 2,
        "disconnected": 2,
    }
    assert [r["status"] for r in fault["slow_queries"]] == [504, 504]
    assert fault["overload"]["status"] == 429
    assert fault["call_budget"]["status"] == 503
    for result in [*fault["slow_queries"], fault["overload"], fault["call_budget"]]:
        assert result["body"]["request_id"] == result["request_id_header"]
    assert fault["call_budget"]["body"]["limits"]["reserved_provider_calls"] == 1
    assert fault["call_budget"]["body"]["limits"]["reported_chat_tokens"] == 11
    for result in fault["slow_queries"]:
        assert result["body"]["code"] == "query_deadline_exceeded"
        assert result["body"]["limits"]["unknown_usage_calls"] == 1
    frozen = read("live-freeze.json")
    assert frozen["unchanged"] and frozen["before"] == frozen["after"]
    assert sha(HERE / "live-cases.json") == frozen["cases_sha256"]
    assert sha(HERE / "live-smoke.json") == frozen["responses_sha256"]
    assert sha(HERE / "live-embedding.json") == frozen["embedding_sha256"]
    index = ROOT / "outputs/rag/index.sqlite"
    assert sha(index) == frozen["before"]["outputs/rag/index.sqlite"]
    ids = set()
    with closing(
        sqlite3.connect(index.resolve().as_uri() + "?mode=ro", uri=True)
    ) as db:
        for run in read("live-smoke.json"):
            assert run["http_status"] == 200
            data = run["response"]
            assert (
                data["request_id"] == run["request_id_header"]
                and data["request_id"] not in ids
            )
            ids.add(data["request_id"])
            calls = [
                event for event in data["trace"] if event["action"] == "model_call"
            ]
            assert (
                len(calls)
                == data["metrics"]["model_calls"]
                == data["limits"]["reserved_provider_calls"]
            )
            assert len(calls) <= data["limits"]["max_provider_calls"]
            assert all(event["usage_reported"] for event in calls)
            assert data["limits"]["reported_chat_tokens"] == sum(
                event["tokens"]["total_tokens"] for event in calls
            )
            assert data["limits"]["unknown_usage_calls"] == 0
            for evidence in data["evidence"]:
                row = db.execute(
                    "SELECT title,revision,locator,body FROM evidence WHERE id=?",
                    (evidence["id"],),
                ).fetchone()
                assert row == tuple(
                    evidence[key] for key in ["title", "revision", "locator", "text"]
                )
    embedding = read("live-embedding.json")
    assert (
        embedding["returned_vectors"] == 1
        and embedding["vector_bytes"] == 4 * embedding["dimensions"]
    )
    assert embedding["limits"]["reserved_provider_calls"] == 1
    assert embedding["limits"]["unknown_usage_calls"] == 0
    rollout = read("rollout.json")
    assert rollout["health"]["status"] == "ready" and rollout["http_status"] == 200
    assert rollout["response"]["request_id"] == rollout["request_id_header"]
    if args.current:
        current = {
            str(p.relative_to(ROOT)): sha(p)
            for p in sorted((ROOT / "backend/sffwiki_rag").glob("*.py"))
        }
        assert current == fault["code_hashes"]
        for path, digest in frozen["before"].items():
            assert sha(ROOT / path) == digest, path
    print(
        "fault bounds, cancellation, call reservations, usage, citations, record hashes: OK"
    )


if __name__ == "__main__":
    main()

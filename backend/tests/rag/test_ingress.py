import asyncio
import json
import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from sffwiki_rag.ingress import BODY_BYTES, IntakeRejected, RequestLimiter, receive_body
from sffwiki_rag.main import create_app
from sffwiki_rag.serving import (
    ClientQueryCapacityExceeded,
    QueryRuntime,
    ServingSettings,
)


def test_shared_rate_admission_is_atomic_and_minute_counters_expire(tmp_path):
    moment = [90]
    path = tmp_path / "rate.db"
    stores = [
        RequestLimiter(path, 3, 1, clock=lambda: moment[0]),
        RequestLimiter(path, 3, 1, clock=lambda: moment[0]),
    ]

    def try_query(number):
        try:
            stores[number % 2].consume("query", "192.0.2.10")
        except IntakeRejected as exc:
            assert exc.code == "request_rate_limited"
            assert exc.retry_after == 30
            return False
        return True

    with ThreadPoolExecutor(max_workers=8) as workers:
        assert sum(workers.map(try_query, range(16))) == 3
    with pytest.raises(IntakeRejected, match="request_rate_limited"):
        stores[1].consume("query", "::ffff:192.0.2.10")
    stores[0].consume("query", "192.0.2.11")
    stores[1].consume("session", "192.0.2.10")
    stores[0].consume("session", "2001:db8:0:1::1")
    with pytest.raises(IntakeRejected, match="request_rate_limited"):
        stores[1].consume("session", "2001:db8:0:1::2")
    assert b"192.0.2.10" not in path.read_bytes()

    moment[0] = 120
    stores[1].prune()
    with sqlite3.connect(path) as db:
        assert db.execute("SELECT count(*) FROM counters").fetchone()[0] == 0
    stores[1].consume("query", "192.0.2.10")


def test_http_rate_checks_apply_before_parsing_or_running_query(tmp_path, monkeypatch):
    path = tmp_path / "rate.db"
    limiter = RequestLimiter(path, 1, 1, clock=lambda: 90)
    monkeypatch.setattr(RequestLimiter, "from_env", lambda: limiter)
    monkeypatch.setenv("RAG_SESSION_DB", str(tmp_path / "sessions.db"))

    def no_query(*args, **kwargs):
        pytest.fail("denied requests must not reach a query worker")

    monkeypatch.setattr("sffwiki_rag.main.answer", no_query)
    with TestClient(create_app()) as client:
        assert client.post("/v1/queries", json={}).status_code == 422
        denied = client.post(
            "/v1/queries",
            json={"question": "example"},
            headers={"X-Forwarded-For": "192.0.2.20", "X-Real-IP": "192.0.2.30"},
        )
        assert (
            denied.status_code == 429
            and denied.json()["code"] == "request_rate_limited"
        )
        assert 1 <= int(denied.headers["Retry-After"]) <= 60
        assert denied.headers["Cache-Control"] == "no-store"
        assert denied.headers["X-Request-ID"] == denied.json()["request_id"]
        assert client.post("/v1/sessions").status_code == 201
        assert client.post("/v1/sessions").status_code == 429
        path.unlink()
        unavailable = client.post("/v1/queries", json={"question": "example"})
        assert unavailable.status_code == 503
        assert unavailable.json()["code"] == "request_rate_limit_unavailable"
        assert client.get("/health").status_code == 503


def test_http_intake_caps_bytes_before_semantic_validation(monkeypatch):
    def mock_query(*args, **kwargs):
        return {"status": "test"}

    monkeypatch.setattr("sffwiki_rag.main.answer", mock_query)
    longest = json.dumps(
        {"question": "🐟" * 500, "previous_question": "🍵" * 500, "product": "🛠" * 160}
    )
    with TestClient(create_app()) as client:
        assert (
            client.post(
                "/v1/queries",
                content=longest,
                headers={"Content-Type": "application/json"},
            ).status_code
            == 200
        )
        denied = client.post("/v1/queries", content=b" " * (BODY_BYTES + 1))
        assert (
            denied.status_code == 413
            and denied.json()["code"] == "request_body_too_large"
        )
        assert (
            client.post("/v1/sessions", content=b" " * (BODY_BYTES + 1)).status_code
            == 413
        )


def test_streamed_intake_rejects_chunked_overflow_and_stalled_body(monkeypatch):
    async def exercise():
        chunks = iter(
            [
                {"type": "http.request", "body": b"x" * BODY_BYTES, "more_body": True},
                {"type": "http.request", "body": b"x", "more_body": False},
            ]
        )

        async def receive():
            return next(chunks)

        with pytest.raises(IntakeRejected, match="request_body_too_large"):
            await receive_body({"headers": []}, receive)

        async def stalled():
            return await asyncio.Future()

        monkeypatch.setattr("sffwiki_rag.ingress.BODY_SECONDS", 0.01)
        with pytest.raises(IntakeRejected, match="request_body_timeout"):
            await receive_body({"headers": []}, stalled)

        async def disconnected():
            return {"type": "http.disconnect"}

        assert await receive_body({"headers": []}, disconnected) is None

    asyncio.run(exercise())


def test_client_concurrency_leaves_a_slot_for_a_second_client():
    runtime = QueryRuntime(
        ServingSettings(max_concurrent_queries=2, max_queries_per_client=1)
    )
    release = threading.Event()
    settled = threading.Event()
    try:
        _, first = runtime.submit("first-client", release.wait, client=b"a")
        first.add_done_callback(lambda _future: settled.set())
        with pytest.raises(ClientQueryCapacityExceeded):
            runtime.submit("first-client", lambda: "not run", client=b"a")
        _, second = runtime.submit("second-client", lambda: "ran", client=b"b")
        assert second.result(timeout=1) == "ran"
        release.set()
        assert settled.wait(timeout=1)
        _, resumed = runtime.submit("first-client", lambda: "ran", client=b"a")
        assert resumed.result(timeout=1) == "ran"
    finally:
        release.set()
        runtime.close()

import sqlite3
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from test_serving import CountingTransport, model

from sffwiki_rag.budget import current_budget
from sffwiki_rag.dense import embed
from sffwiki_rag.main import create_app
from sffwiki_rag.usage import UsageLedger, UsageRejected, token_reservation


def test_parallel_writers_cannot_admit_more_than_daily_limit(tmp_path):
    path = tmp_path / "usage.sqlite"
    first, second = (UsageLedger(path, 3, None) for _ in range(2))
    start = threading.Barrier(12)

    def attempt(i):
        start.wait(timeout=5)
        try:
            return (first, second)[i % 2].reserve(100)
        except UsageRejected as exc:
            assert exc.code == "provider_daily_calls_exhausted"
            assert exc.retry_after > 0
            return None

    with ThreadPoolExecutor(max_workers=12) as executor:
        admitted = {ticket for ticket in executor.map(attempt, range(12)) if ticket is not None}
    assert len(admitted) == 3
    assert UsageLedger(path, 3, None).summary()["day"]["unsettled_calls"] == 3


def test_reservation_settlement_and_restart_keep_unknown_allowance(tmp_path):
    path = tmp_path / "usage.sqlite"
    original = UsageLedger(path, None, 100)
    unknown = original.reserve(40)
    reported = original.reserve(50)
    original.settle(unknown, None)
    original.settle(reported, 20)
    # Settlement can be retried without counting another call or changing the known usage.
    original.settle(reported, 999)
    restarted = UsageLedger(path, None, 100)
    day = restarted.summary()["day"]
    assert (day["reserved_calls"], day["accounted_tokens"], day["reported_tokens"]) == (2, 60, 20)
    assert (day["unknown_calls"], day["unsettled_calls"]) == (1, 0)
    with pytest.raises(UsageRejected, match="provider_monthly_tokens_exhausted"):
        restarted.reserve(41)
    pending = restarted.reserve(40)
    assert restarted.summary()["month"]["unsettled_calls"] == 1
    restarted.settle(pending, 70)
    month = restarted.summary()["month"]
    assert (month["accounted_tokens"], month["estimate_overruns"]) == (130, 1)
    with pytest.raises(UsageRejected, match="provider_monthly_tokens_exhausted"):
        restarted.reserve(1)


def test_utc_month_and_day_rollover_settle_original_window(tmp_path):
    now = datetime(2026, 12, 31, 23, 59, 59, tzinfo=UTC)
    store = UsageLedger(tmp_path / "usage.sqlite", 1, 50, clock=lambda: now)
    first = store.reserve(50)
    with pytest.raises(UsageRejected) as denied:
        store.reserve(10)
    assert denied.value.retry_after == 1
    now += timedelta(seconds=1)
    second = store.reserve(50)
    store.settle(first, 9)
    store.settle(second, 17)
    report = store.summary()
    assert report["day"]["utc"] == "2027-01-01" and report["month"]["utc"] == "2027-01"
    assert report["month"]["reported_tokens"] == 17


def test_chat_and_embedding_use_one_budget_across_http_runtime_restarts(tmp_path, monkeypatch):
    path = tmp_path / "usage.sqlite"
    monkeypatch.setenv("RAG_USAGE_DB", str(path))
    monkeypatch.setenv("RAG_DAILY_PROVIDER_CALLS", "2")
    monkeypatch.delenv("RAG_MONTHLY_PROVIDER_TOKENS", raising=False)
    transport = CountingTransport()

    def run(*args, **kwargs):
        trace = []
        embed(["private-input"], "test", 2, "private-key", trace=trace)
        model(trace)
        return {"request_id": current_budget().request_id}

    monkeypatch.setattr("sffwiki_rag.main.answer", run)
    with TestClient(create_app(transport=transport)) as client:
        first = client.post("/v1/queries", json={"question": "private-question"})
        assert first.status_code == 200
    with TestClient(create_app(transport=transport)) as restarted:
        denied = restarted.post("/v1/queries", json={"question": "private-question"})
        assert denied.status_code == 429
        assert denied.json()["code"] == "provider_daily_calls_exhausted"
        assert int(denied.headers["Retry-After"]) >= 1
        assert denied.json()["limits"]["reserved_provider_calls"] == 0
    assert len(transport.calls) == 2
    day = UsageLedger(path, 2, None).summary()["day"]
    assert (day["reported_tokens"], day["accounted_tokens"]) == (14, 14)
    assert not any(
        value in path.read_bytes()
        for value in (b"private-input", b"private-key", b"private-question")
    )


def test_ledger_loss_fails_closed_before_provider(tmp_path, monkeypatch):
    path = tmp_path / "usage.sqlite"
    monkeypatch.setenv("RAG_USAGE_DB", str(path))
    transport = CountingTransport()

    def run(*args, **kwargs):
        model([])
        pytest.fail("call must be blocked")

    monkeypatch.setattr("sffwiki_rag.main.answer", run)
    with TestClient(create_app(transport=transport)) as client:
        path.unlink()
        response = client.post("/v1/queries", json={"question": "q"})
    assert response.status_code == 503 and response.json()["code"] == "provider_usage_unavailable"
    assert transport.calls == [] and not path.exists()


def test_does_not_take_over_unrelated_database(tmp_path):
    path = tmp_path / "other.sqlite"
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE unrelated(id)")
    original = path.read_bytes()
    with pytest.raises(ValueError, match="not an empty database"):
        UsageLedger(path, 1, 10)
    assert path.read_bytes() == original


def test_oversized_appointment_is_explicit_and_creates_no_reservation(tmp_path):
    store = UsageLedger(tmp_path / "usage.sqlite", 2, 100)
    estimate = token_reservation({"messages": ["한국어"], "max_completion_tokens": 60})
    with pytest.raises(UsageRejected) as denied:
        store.reserve(estimate)
    assert denied.value.code == "provider_request_exceeds_monthly_budget"
    assert denied.value.retry_after is None
    assert store.summary()["month"]["reserved_calls"] == 0


def test_inspection_never_initializes_a_missing_ledger(tmp_path, monkeypatch):
    path = tmp_path / "missing.sqlite"
    monkeypatch.setenv("RAG_USAGE_DB", str(path))
    with pytest.raises(UsageRejected, match="provider_usage_unavailable"):
        UsageLedger.from_env(initialize=False).summary()
    assert not path.exists()

import asyncio
import json
import threading
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from sffwiki_rag.budget import BudgetExceeded, QueryBudget, budget_scope, current_budget
from sffwiki_rag.main import create_app
from sffwiki_rag.provider import request_model, usage_metrics
from sffwiki_rag.serving import ServingSettings
from sffwiki_rag.transport import BudgetTransport


class Reply:
    status_code = 200

    def __init__(self, embedding=False):
        self.embedding = embedding

    def raise_for_status(self):
        pass

    def json(self):
        if self.embedding:
            return {"data": [{"index": 0, "embedding": [1, 0]}], "usage": {"total_tokens": 3}}
        return {
            "model": "test",
            "usage": {"prompt_tokens": 10, "completion_tokens": 1, "total_tokens": 11},
            "choices": [{"finish_reason": "stop", "message": {"content": "private-answer"}}],
        }


class CountingTransport:
    def __init__(self):
        self.calls = []

    def post(self, endpoint, payload, headers, budget):
        self.calls.append(budget.request_id)
        return Reply("input" in payload)

    def close(self):
        pass


def model(trace):
    return request_model(
        "https://provider.invalid",
        {"model": "test", "messages": ["private-question"]},
        {"Authorization": "private-key"},
        trace,
        stage="review",
    )


def test_call_budget_is_terminal_and_does_not_count_denied_call(monkeypatch):
    transport = CountingTransport()
    trace = []

    def run(*args, **kwargs):
        model(trace)
        model(trace)
        raise AssertionError("must not reach answer")

    monkeypatch.setattr("sffwiki_rag.main.answer", run)
    with TestClient(create_app(ServingSettings(max_provider_calls=1), transport)) as client:
        response = client.post("/v1/queries", json={"question": "private-question"})
    data = response.json()
    assert response.status_code == 503 and data["code"] == "provider_call_budget_exhausted"
    assert data["request_id"] == response.headers["X-Request-ID"] == transport.calls[0]
    assert len(transport.calls) == usage_metrics(trace)["model_calls"] == 1
    assert trace[-1]["action"] == "budget_rejected"
    assert data["limits"]["reserved_provider_calls"] == 1
    assert data["limits"]["reported_chat_tokens"] == 11
    assert data["limits"]["unknown_usage_calls"] == 0
    assert all(
        value not in json.dumps(trace) + response.text
        for value in ["private-key", "private-question", "private-answer"]
    )


def test_embedding_and_chat_share_the_same_budget(monkeypatch):
    from sffwiki_rag.dense import embed

    transport = CountingTransport()

    def run(*args, **kwargs):
        embed(["text"], "test", 2, "private-key", [])
        model([])

    monkeypatch.setattr("sffwiki_rag.main.answer", run)
    with TestClient(create_app(ServingSettings(max_provider_calls=1), transport)) as client:
        response = client.post("/v1/queries", json={"question": "compare"})
    assert response.status_code == 503
    assert len(transport.calls) == 1
    assert response.json()["limits"]["reported_embedding_tokens"] == 3


def test_concurrent_requests_have_separate_budgets_and_ids(monkeypatch):
    transport = CountingTransport()
    barrier = threading.Barrier(2)

    def run(*args, **kwargs):
        trace = []
        model(trace)
        barrier.wait(timeout=2)
        return {"request_id": current_budget().request_id, "metrics": usage_metrics(trace)}

    monkeypatch.setattr("sffwiki_rag.main.answer", run)
    app = create_app(ServingSettings(max_provider_calls=1, max_concurrent_queries=2), transport)

    async def scenario():
        try:
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app), base_url="http://test"
            ) as client:
                responses = await asyncio.gather(
                    *(client.post("/v1/queries", json={"question": "q"}) for _ in range(2))
                )
            assert all(response.status_code == 200 for response in responses)
            assert len({response.json()["request_id"] for response in responses}) == 2
            assert set(transport.calls) == {
                response.headers["X-Request-ID"] for response in responses
            }
        finally:
            app.state.runtime.close()

    asyncio.run(scenario())
    assert current_budget() is None


def test_timeout_keeps_capacity_until_the_worker_really_finishes(monkeypatch):
    started, release = threading.Event(), threading.Event()
    active, high_water = 0, 0
    lock = threading.Lock()

    def run(*args, **kwargs):
        nonlocal active, high_water
        with lock:
            active += 1
            high_water = max(high_water, active)
        try:
            started.set()
            assert release.wait(timeout=2)
            return {"request_id": current_budget().request_id}
        finally:
            with lock:
                active -= 1

    monkeypatch.setattr("sffwiki_rag.main.answer", run)
    app = create_app(
        ServingSettings(timeout_seconds=0.04, max_concurrent_queries=1), CountingTransport()
    )

    async def scenario():
        try:
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app), base_url="http://test"
            ) as client:
                first = asyncio.create_task(client.post("/v1/queries", json={"question": "first"}))
                assert await asyncio.to_thread(started.wait, 1)
                response = await asyncio.wait_for(first, timeout=1)
                assert response.status_code == 504
                second = await client.post("/v1/queries", json={"question": "second"})
                assert second.status_code == 429 and second.headers["Retry-After"] == "1"
                release.set()
                deadline = time.monotonic() + 1
                while time.monotonic() < deadline:
                    await asyncio.sleep(0.005)
                    final = await client.post("/v1/queries", json={"question": "after release"})
                    if final.status_code != 429:
                        break
                assert final.status_code == 200
        finally:
            release.set()
            app.state.runtime.close()

    asyncio.run(scenario())
    assert high_water == 1


class Drip(httpx.AsyncByteStream):
    def __init__(self, started, closed):
        self.started, self.closed = started, closed

    async def __aiter__(self):
        self.started.set()
        try:
            for _ in range(100):
                await asyncio.sleep(0.01)
                yield b" "
        finally:
            self.closed.set()

    async def aclose(self):
        self.closed.set()


def drip_transport(started, closed):
    async def handler(request):
        return httpx.Response(200, stream=Drip(started, closed))

    return BudgetTransport(1, lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler)))


def test_whole_body_deadline_cancels_dripping_response_and_reports_unknown_usage():
    started, closed = threading.Event(), threading.Event()
    transport = drip_transport(started, closed)
    budget = QueryBudget("id", 0.08, 2, transport)
    trace = []
    beginning = time.monotonic()
    try:
        with budget_scope(budget), pytest.raises(BudgetExceeded, match="query_deadline_exceeded"):
            model(trace)
        assert time.monotonic() - beginning < 1
        assert started.is_set() and closed.wait(timeout=1)
        assert budget.snapshot()["unknown_usage_calls"] == 1
        assert usage_metrics(trace)["tokens"]["total_tokens"] is None
    finally:
        transport.close()
    assert not transport._thread.is_alive()


def test_asgi_disconnect_cancels_in_flight_provider_request(monkeypatch):
    started, closed = threading.Event(), threading.Event()
    transport = drip_transport(started, closed)
    monkeypatch.setattr("sffwiki_rag.main.answer", lambda *args, **kwargs: model([]))
    app = create_app(ServingSettings(timeout_seconds=2), transport)

    async def scenario():
        disconnect = asyncio.Event()
        messages = []
        body_sent = False

        async def receive():
            nonlocal body_sent
            if not body_sent:
                body_sent = True
                return {"type": "http.request", "body": b'{"question":"q"}', "more_body": False}
            await disconnect.wait()
            return {"type": "http.disconnect"}

        async def send(message):
            messages.append(message)

        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "scheme": "http",
            "method": "POST",
            "path": "/v1/queries",
            "raw_path": b"/v1/queries",
            "query_string": b"",
            "headers": [(b"content-type", b"application/json")],
            "server": ("test", 80),
            "client": ("test", 1),
        }
        task = asyncio.create_task(app(scope, receive, send))
        try:
            assert await asyncio.to_thread(started.wait, 1)
            disconnect.set()
            await asyncio.wait_for(task, timeout=1)
            assert await asyncio.to_thread(closed.wait, 1)
            body = json.loads(
                next(
                    message["body"]
                    for message in messages
                    if message["type"] == "http.response.body"
                )
            )
            assert body["code"] == "query_cancelled"
        finally:
            if not task.done():
                task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            app.state.runtime.close()

    asyncio.run(scenario())


def test_transport_reuses_client_and_closes_it():
    created = []

    def factory():
        client = httpx.AsyncClient(
            transport=httpx.MockTransport(lambda request: httpx.Response(200, json=Reply().json()))
        )
        created.append(client)
        return client

    transport = BudgetTransport(2, factory)
    try:
        for request_id in ["first", "second"]:
            with budget_scope(QueryBudget(request_id, 2, 1, transport)):
                model([])
        assert len(created) == 1 and not created[0].is_closed
    finally:
        transport.close()
    assert created[0].is_closed and not transport._thread.is_alive()


@pytest.mark.parametrize("value", [0, -1, float("nan"), float("inf"), True])
def test_invalid_timeout_is_rejected(value):
    with pytest.raises(ValueError):
        ServingSettings(timeout_seconds=value)


@pytest.mark.parametrize("field", ["max_provider_calls", "max_concurrent_queries"])
def test_invalid_integer_limit_is_rejected(field):
    with pytest.raises(ValueError):
        ServingSettings(**{field: 0})


def test_budget_exception_cannot_turn_into_generation_or_verification_fallback(monkeypatch):
    from sffwiki_rag.query import extract_with_model, verify_answer

    def deny(*args, **kwargs):
        raise BudgetExceeded("provider_call_budget_exhausted")

    monkeypatch.setattr("sffwiki_rag.query.request_model", deny)
    monkeypatch.setattr("sffwiki_rag.query.openai_key", lambda: "test-only")
    monkeypatch.delenv("RAG_LLM_URL", raising=False)
    rows = [{"id": 1, "title": "Example", "body": "source"}]
    with pytest.raises(BudgetExceeded):
        extract_with_model("q", rows, {})
    with pytest.raises(BudgetExceeded):
        verify_answer("q", "answer", rows)


def test_cancelled_http_task_aborts_provider_io(monkeypatch):
    started, closed = threading.Event(), threading.Event()
    transport = drip_transport(started, closed)
    monkeypatch.setattr("sffwiki_rag.main.answer", lambda *args, **kwargs: model([]))
    app = create_app(ServingSettings(timeout_seconds=2), transport)

    async def scenario():
        try:
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app), base_url="http://test"
            ) as client:
                task = asyncio.create_task(client.post("/v1/queries", json={"question": "q"}))
                assert await asyncio.to_thread(started.wait, 1)
                task.cancel()
                with pytest.raises(asyncio.CancelledError):
                    await task
                assert await asyncio.to_thread(closed.wait, 1)
        finally:
            app.state.runtime.close()

    asyncio.run(scenario())


def test_budget_denial_cannot_be_hidden_by_retrieval_fallback(monkeypatch):
    from sffwiki_rag.query import semantic_candidates

    def deny(*args, **kwargs):
        raise BudgetExceeded("provider_call_budget_exhausted")

    monkeypatch.setenv("RAG_RETRIEVAL_MODE", "lexical_rerank")
    monkeypatch.setattr("sffwiki_rag.query.find", lambda *args, **kwargs: [{"id": 1}])
    monkeypatch.setattr("sffwiki_rag.query.openai_key", lambda: "test-only")
    monkeypatch.setattr("sffwiki_rag.query.rerank", deny)
    trace = []
    with pytest.raises(BudgetExceeded):
        semantic_candidates(None, "q", trace)
    assert not any(event["action"] == "retrieval_fallback" for event in trace)


def test_budget_usage_is_recorded_without_a_trace_buffer():
    transport = CountingTransport()
    budget = QueryBudget("id", 1, 1, transport)
    with budget_scope(budget):
        model(None)
    assert budget.snapshot()["reported_chat_tokens"] == 11
    assert budget.snapshot()["unknown_usage_calls"] == 0

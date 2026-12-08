import json
import threading
import time

from fastapi.testclient import TestClient

from sffwiki_rag.budget import current_budget
from sffwiki_rag.main import create_app
from sffwiki_rag.serving import ServingSettings


def configure_metrics(tmp_path, monkeypatch):
    path = tmp_path / "metrics.token"
    token = "sample-credential-with-32-characters"
    path.write_text(token + "\n")
    monkeypatch.setenv("RAG_METRICS_TOKEN_FILE", str(path))
    return {"Authorization": f"Bearer {token}"}


def fake_provider_call():
    current_budget().record_call(
        {
            "action": "model_call",
            "stage": "generation",
            "tokens": {"total_tokens": 64},
            "usage_reported": True,
            "http_status": 200,
            "latency_ms": 12.0,
        }
    )


def test_private_metrics_counts_requests_and_live_calls_without_replay_duplication(
    tmp_path, monkeypatch
):
    headers = configure_metrics(tmp_path, monkeypatch)
    monkeypatch.setenv("RAG_SESSION_DB", str(tmp_path / "sessions.sqlite"))
    monkeypatch.setattr(
        "sffwiki_rag.main.read_index_version", lambda *args: "fixture-index"
    )

    def answer(*args, **kwargs):
        fake_provider_call()
        return {
            "request_id": current_budget().request_id,
            "index_version": "fixture-index",
            "status": "answered",
            "answer": "private-answer",
            "trace": [{"action": "retrieve_product_details", "added_ids": [1234]}],
        }

    monkeypatch.setattr("sffwiki_rag.main.answer", answer)
    with TestClient(create_app()) as client:
        assert client.get("/internal/metrics").status_code == 401
        session = client.post("/v1/sessions").json()
        request = {"session_id": session["session_id"], "question": "private-question"}
        signed = {
            "Authorization": "Bearer " + session["access_token"],
            "Idempotency-Key": "same",
        }
        assert (
            client.post("/v1/queries", json=request, headers=signed).status_code == 200
        )
        replay = client.post("/v1/queries", json=request, headers=signed)
        assert replay.headers["Idempotency-Replayed"] == "true"
        assert client.post("/v1/queries", content=b" " * 17000).status_code == 413
        response = client.get("/internal/metrics", headers=headers)
        assert response.headers["Cache-Control"] == "no-store"
        snapshot = response.json()

    assert snapshot["queries"] == {
        "answered": 2,
        "replayed": 1,
        "retrieval_retries": 1,
        "retrieval_retries_with_new_evidence": 1,
    }
    assert snapshot["errors"] == {"query/request_body_too_large": 1}
    assert sum(snapshot["http"]["query/200"]["counts"]) == 2
    assert sum(snapshot["http"]["query/413"]["counts"]) == 1
    assert sum(snapshot["http"]["session/201"]["counts"]) == 1
    provider = snapshot["provider"]["generation"]
    assert provider["counters"] == {
        "http_success": 1,
        "reported_tokens": 64,
        "unreported_usage": 0,
    }
    serialized = json.dumps(snapshot)
    for private in (
        "fixture-index",
        "private-answer",
        "private-question",
        "1234",
        headers["Authorization"],
    ):
        assert private not in serialized


def test_metrics_exposes_completed_provider_work_after_http_timeout(
    tmp_path, monkeypatch
):
    headers = configure_metrics(tmp_path, monkeypatch)
    release = threading.Event()

    def answer(*args, **kwargs):
        assert release.wait(5)
        fake_provider_call()
        return {"status": "answered"}

    monkeypatch.setattr("sffwiki_rag.main.answer", answer)
    with TestClient(create_app(ServingSettings(timeout_seconds=0.05))) as client:
        try:
            denied = client.post("/v1/queries", json={"question": "stalled"})
            assert denied.status_code == 504
            active = client.get("/internal/metrics", headers=headers).json()
            assert active["runtime"]["active_queries"] == 1 and not active["provider"]
        finally:
            release.set()
        for _ in range(100):
            snapshot = client.get("/internal/metrics", headers=headers).json()
            if not snapshot["runtime"]["active_queries"]:
                break
            time.sleep(0.01)
    assert snapshot["runtime"]["active_queries"] == 0
    assert snapshot["provider"]["generation"]["counters"]["reported_tokens"] == 64
    assert snapshot["errors"] == {"query/query_deadline_exceeded": 1}
    assert snapshot["queries"] == {}


def test_metrics_route_requires_configured_credential(tmp_path, monkeypatch):
    monkeypatch.delenv("RAG_METRICS_TOKEN_FILE", raising=False)
    with TestClient(create_app()) as client:
        assert client.get("/internal/metrics").status_code == 404
        monkeypatch.setenv("RAG_METRICS_TOKEN_FILE", str(tmp_path / "missing"))
        assert client.get("/internal/metrics").status_code == 503

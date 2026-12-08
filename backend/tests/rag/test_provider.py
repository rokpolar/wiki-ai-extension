import json

import pytest
import requests

from sffwiki_rag.provider import request_model, usage_metrics


def test_usage_is_reported_without_prompt_or_credential(monkeypatch):
    class Response:
        status_code = 200

        def json(self):
            return {
                "usage": {"prompt_tokens": 100, "completion_tokens": 20, "total_tokens": 120},
                "choices": [{"finish_reason": "stop", "message": {"content": "private-answer"}}],
            }

    monkeypatch.setattr("sffwiki_rag.provider.requests.post", lambda *a, **kw: Response())
    trace = []
    request_model(
        "https://example.invalid",
        {"model": "test", "messages": ["private-question"]},
        {"Authorization": "private-key"},
        trace,
        stage="generation",
    )
    metrics = usage_metrics(trace)
    assert metrics["tokens"]["total_tokens"] == 120
    assert metrics["model_calls"] == 1 and metrics["usage_complete"]
    assert all(
        s not in json.dumps(trace) for s in ["private-question", "private-answer", "private-key"]
    )


def test_timeout_records_type_and_unknown_usage(monkeypatch):
    def fail(*args, **kwargs):
        raise requests.Timeout("private-provider-error")

    monkeypatch.setattr("sffwiki_rag.provider.requests.post", fail)
    trace = []
    with pytest.raises(requests.Timeout):
        request_model("https://example.invalid", {}, {}, trace, stage="review")
    assert trace[0]["error"] == "Timeout"
    assert "private-provider-error" not in json.dumps(trace)
    metrics = usage_metrics(trace)
    assert not metrics["usage_complete"]
    assert metrics["tokens"]["total_tokens"] is None


def test_no_model_call_has_known_zero_tokens():
    assert usage_metrics([])["tokens"]["total_tokens"] == 0


def test_valid_sources_are_attached_when_inline_citation_is_missing(monkeypatch):
    from sffwiki_rag.query import extract_with_model

    output = {
        "answer": "팬은 30 mm입니다.",
        "status": "answered",
        "quotes": [{"id": "1"}],
        "claims": [],
        "differences": [],
    }

    class Response:
        status_code = 200

        def raise_for_status(self):
            pass

        def json(self):
            return {"choices": [{"message": {"content": json.dumps(output)}}]}

    monkeypatch.setattr("sffwiki_rag.query.openai_key", lambda: "test-only")
    monkeypatch.setattr("sffwiki_rag.query.requests.post", lambda *a, **kw: Response())
    monkeypatch.delenv("RAG_LLM_URL", raising=False)
    trace = []
    quotes, composed, generation = extract_with_model(
        "팬 두께?", [{"id": 1, "body": "팬 두께 30 mm", "title": "Fan"}], {}, trace
    )
    assert generation == "grounded_answer" and composed[1].endswith("[1]")
    assert any(t["action"] == "attach_citations" for t in trace)
    output["quotes"] = [{"id": "999"}]
    assert (
        extract_with_model("팬 두께?", [{"id": 1, "body": "30 mm", "title": "Fan"}], {}, [])[1]
        is None
    )

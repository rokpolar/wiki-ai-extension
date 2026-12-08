import json

import pytest
from fastapi.testclient import TestClient

from app.products.projection import PARAMETER, infobox_projection
from sffwiki_rag.index import build
from sffwiki_rag.main import app
from sffwiki_rag.query import EXAMPLE, answer


def case(title, revision, modes):
    configs = [
        {
            "name": f"{slots}슬롯 GPU 구성",
            "condition": f"트레이 {slots}슬롯 모드, {scope}",
            "cpu_cooler_max_height": {"value": height, "unit": "mm"},
            "gpu_max_length": {"value": length, "unit": "mm"},
        }
        for slots, scope, height, length in modes
    ]
    display = {
        "CPU 높이": ", ".join(
            f"{c['name']} {c['cpu_cooler_max_height']['value']} mm" for c in configs
        )
    }
    projection = infobox_projection("case", {}, configs, display)
    raw = (
        "{{Case\n|이름="
        + title
        + "\n|CPU 높이="
        + display["CPU 높이"]
        + "\n|"
        + PARAMETER
        + "="
        + projection
        + "\n}}\n== 설명 ==\n부품 사양을 공개한다."
    )
    return {
        "title": title,
        "pageid": revision,
        "ns": 0,
        "revisions": [{"revid": revision, "slots": {"main": {"content": raw}}}],
    }


def snapshot(*pages):
    return json.dumps({"query": {"pages": pages}}).encode()


@pytest.fixture
def index(tmp_path, monkeypatch):
    path = tmp_path / "index.db"
    build(
        snapshot(case("Maker Box", 21, [(3, "배플 미포함", 70, 330), (4, "배플 미포함", 50, 335)])),
        path,
    )
    monkeypatch.setenv("RAG_INDEX", str(path))
    monkeypatch.delenv("RAG_LLM_URL", raising=False)
    monkeypatch.delenv("RAG_OPENAI_CREDENTIALS_FILE", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("RAG_LLM_MODEL", raising=False)
    return path


def test_search_and_fit_via_http(index):
    client = TestClient(app)
    assert client.get("/").status_code == 200
    result = client.post("/v1/queries", json={"question": EXAMPLE}).json()
    assert result["status"] == "answered"
    assert len(result["trace"]) == 1
    assert [e["revision"] for e in result["evidence"]] == [21, 21]
    question = "Box에 길이 334 mm GPU와 높이 50 mm 쿨러를 같이 넣을 수 있어? 배플 미포함"
    fitting = client.post("/v1/queries", json={"question": question}).json()
    assert "4슬롯 GPU 구성 · 두 치수 조건 충족" in fitting["answer"]
    assert "GPU 길이 4 mm 초과" in fitting["answer"]
    assert "50 mm" in answer(index, "그럼 쿨러만 바꾸면?", previous_question=question)["answer"]
    assert answer(index, "그럼 쿨러만 바꾸면?")["status"] == "needs_clarification"
    assert client.post("/v1/queries", json={"question": " "}).status_code == 422


def test_missing_row_recovery_and_scope(index):
    # Initial lexical search hits 3-slot only; the typed sibling lookup recovers 4-slot.
    r = answer(index, "3슬롯", mode="slot_example")
    assert r["status"] == "answered"
    assert len(r["trace"]) == 2
    other = snapshot(
        case("Maker Box", 21, [(3, "배플 미포함", 70, 330), (4, "배플 포함", 50, 335)]),
        case("Other Box", 22, [(4, "배플 미포함", 50, 335)]),
    )
    build(other, index)
    r = answer(index, EXAMPLE)
    assert r["status"] == "partial"
    assert len(r["trace"]) == 2
    assert answer(index, EXAMPLE, product="Box")["status"] == "needs_clarification"


def test_invalid_build_preserves_previous_index(index):
    before = index.read_bytes()
    with pytest.raises(ValueError):
        build(snapshot(), index)
    assert index.read_bytes() == before


def test_model_excerpt_validation(index, monkeypatch):
    result = answer(index, "부품 사양")
    assert result["generation"] == "disabled"
    row = result["evidence"][0]
    monkeypatch.setenv("RAG_LLM_URL", "http://localhost/model")
    monkeypatch.setenv("RAG_LLM_MODEL", "demo")
    quote = {"id": str(row["id"]), "text": "부품 사양을 공개한다."}

    class Response:
        def raise_for_status(self):
            pass

        def json(self):
            return {"choices": [{"message": {"content": json.dumps({"quotes": [quote]})}}]}

    monkeypatch.setattr("sffwiki_rag.query.requests.post", lambda *a, **kw: Response())
    assert answer(index, "부품 사양")["generation"] == "verified_excerpts"
    quote["text"] = "지원하지 않는 수치"
    assert answer(index, "부품 사양")["generation"] == "unavailable_or_invalid"


def test_openai_auth_only_on_official_endpoint(index, tmp_path, monkeypatch):
    credential = tmp_path / "credentials.json"
    credential.write_text(json.dumps({"api_key": "unit-test-key"}))
    monkeypatch.setenv("RAG_OPENAI_CREDENTIALS_FILE", str(credential))
    requests_seen = []

    class Response:
        status_code = 200

        def raise_for_status(self):
            pass

        def json(self):
            return {"choices": [{"message": {"content": '{"quotes":[]}'}}]}

    def send(url, **kwargs):
        requests_seen.append((url, kwargs))
        return Response()

    monkeypatch.setattr("sffwiki_rag.query.requests.post", send)
    assert answer(index, "부품 사양")["generation"] == "abstained"
    url, opts = requests_seen[-1]
    assert url == "https://api.openai.com/v1/chat/completions"
    assert opts["headers"] == {"Authorization": "Bearer unit-test-key"}
    assert opts["allow_redirects"] is False
    assert opts["json"]["store"] is False
    assert opts["json"]["model"] == "gpt-6-luna"
    assert opts["json"]["reasoning_effort"] == "none"
    assert opts["json"]["response_format"]["type"] == "json_schema"
    assert opts["json"]["response_format"]["json_schema"]["strict"] is True
    Response.status_code = 401
    assert answer(index, "부품 사양")["generation"] == "openai_auth_error"
    Response.status_code = 200
    monkeypatch.setenv("RAG_LLM_URL", "http://localhost/local")
    monkeypatch.setenv("RAG_LLM_MODEL", "local")
    assert answer(index, "부품 사양")["generation"] == "abstained"
    assert "Authorization" not in requests_seen[-1][1]["headers"]

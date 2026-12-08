import json

from sffwiki_rag.query import extract_with_model, grounded_query


def test_structured_schema_only_offers_existing_evidence_and_fact_ids(monkeypatch):
    seen = []
    output = {
        "answer": "제공된 원문을 확인하세요. [1]",
        "status": "partial",
        "quotes": [{"id": "1"}],
        "claims": [],
        "differences": [],
        "decision_mode": "explanation",
        "checks": [],
    }

    class Response:
        status_code = 200

        def raise_for_status(self):
            pass

        def json(self):
            return {"choices": [{"message": {"content": json.dumps(output)}}]}

    def send(endpoint, **kwargs):
        seen.append(kwargs["json"]["response_format"]["json_schema"]["schema"]["properties"])
        return Response()

    monkeypatch.setattr("sffwiki_rag.query.requests.post", send)
    monkeypatch.setattr("sffwiki_rag.query.openai_key", lambda: "test-only")
    monkeypatch.delenv("RAG_LLM_URL", raising=False)
    rows = [{"id": 1, "body": "Source text", "title": "Example"}]
    facts = {
        "case_limit": {"field": "configurations.0.gpu_max_length", "value": 300, "unit": "mm"},
        "card_length": {"field": "length", "value": 290, "unit": "mm"},
        "noise": {"field": "max_noise", "value": 20, "unit": "dBA"},
    }
    assert extract_with_model("조건을 설명해 줘", rows, facts)[2] == "grounded_answer"
    props = seen[0]
    assert props["quotes"]["items"]["properties"]["id"]["enum"] == ["1"]
    checks = props["checks"]["items"]["properties"]
    assert checks["limit_fact_id"]["enum"] == ["case_limit"]
    assert checks["actual_fact_id"]["enum"] == [None, "card_length"]
    assert props["claims"]["items"]["properties"]["fact_id"]["enum"] == list(facts)
    extract_with_model("조건을 설명해 줘", rows, {})
    assert seen[1]["decision_mode"]["enum"] == ["explanation"]
    assert seen[1]["checks"]["items"]["properties"]["actual_fact_id"]["enum"] == [None]


def test_unavailable_typed_axis_retries_as_source_explanation(monkeypatch):
    row = {"id": 1, "revision": 1, "body": "Source", "title": "Example"}
    monkeypatch.setattr("sffwiki_rag.query.product_evidence", lambda *args, **kw: [row])
    monkeypatch.setattr("sffwiki_rag.query.field_facts", lambda *args: {})
    modes = []

    def generate(question, rows, facts, trace, context, required_mode):
        modes.append(required_mode)
        if len(modes) == 1:
            trace.append({"action": "model_contract_error", "reason": "unsupported_limit_field"})
            return [], None, "unavailable_or_invalid"
        return (
            [(1, "Source")],
            ("partial", "정확한 두께 한계가 없어 판정할 수 없습니다. [1]"),
            "grounded_answer",
        )

    monkeypatch.setattr("sffwiki_rag.query.extract_with_model", generate)
    monkeypatch.setattr(
        "sffwiki_rag.query.verify_answer",
        lambda *args: {"supported": True, "complete": True, "issues": []},
    )
    result = grounded_query(None, "Example 장착 여부는?", None, None, lambda *args: args, [], {})
    assert modes == [None, "explanation"]
    assert result[0] == "partial"
    assert "두께 한계" in result[1]


def test_only_requested_valid_dimension_limits_are_offered():
    from sffwiki_rag.constraints import comparable_limit_ids

    facts = {
        "cooler": {"field": "cpu_cooler_max_height", "value": 60, "unit": "mm"},
        "gpu": {"field": "configurations.0.gpu_max_length", "value": 300, "unit": "mm"},
        "invalid": {"field": "gpu_max_length", "value": float("nan"), "unit": "mm"},
        "wrong_unit": {"field": "gpu_max_length", "value": 30, "unit": "cm"},
        "bool": {"field": "gpu_max_length", "value": True, "unit": "mm"},
    }
    assert comparable_limit_ids(facts, "GPU 길이 320 mm면?") == ["gpu"]
    assert comparable_limit_ids({"cooler": facts["cooler"]}, "카드 길이와 두께는?") == []
    assert comparable_limit_ids(facts, "쿨러 높이는?") == ["cooler"]
    assert comparable_limit_ids(facts, "치수를 비교해 줘") == ["cooler", "gpu"]


def test_model_cannot_bind_an_explicit_thickness_input_to_length(monkeypatch):
    from sffwiki_rag.constraints import question_measurements

    question = "카드 길이 305 mm, 두께 50 mm야. 각각 얼마나 남아?"
    inputs = question_measurements(question)
    source = next(key for key, value in inputs.items() if value["value_mm"] == 50)
    assert inputs[source]["dimension"] == "thickness"
    output = {
        "decision_mode": "dimensions",
        "checks": [{"limit_fact_id": "length", "actual_fact_id": None, "actual_input_id": source}],
    }

    class Response:
        status_code = 200

        def raise_for_status(self):
            pass

        def json(self):
            return {"choices": [{"message": {"content": json.dumps(output)}}]}

    monkeypatch.setattr("sffwiki_rag.query.requests.post", lambda *args, **kwargs: Response())
    monkeypatch.setattr("sffwiki_rag.query.openai_key", lambda: "test-only")
    monkeypatch.delenv("RAG_LLM_URL", raising=False)
    rows = [{"id": 1, "title": "Example Box", "body": "GPU 길이 300 mm"}]
    facts = {"length": {"field": "configurations.0.gpu_max_length", "unit": "mm", "value": 300}}
    trace = []
    assert extract_with_model(question, rows, facts, trace)[1] is None
    assert trace[-1]["reason"] == "measurement_axis_mismatch"

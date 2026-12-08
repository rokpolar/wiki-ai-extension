import pytest

from sffwiki_rag.constraints import evaluate_checks, measurement, render_checks


def test_omitted_unit_requires_a_unit_from_the_actual_question():
    question = "길이 318짜리 그래픽카드에서 각각 몇 mm 남아?"
    assert measurement("318", question, "mm") == 318
    with pytest.raises(ValueError, match="unit_missing"):
        measurement("318", "길이 318짜리 카드가 들어갈까?", "mm")
    with pytest.raises(ValueError, match="unit_missing"):
        measurement("318", question, "cm")
    with pytest.raises(ValueError, match="number_missing"):
        measurement("318", "길이 1318짜리 카드에서 몇 mm 남아?", "mm")
    assert measurement("31.8", "길이 31.8짜리의 남는 공간을 cm로 비교", "cm") == 318


def test_case_ranking_uses_computed_margins():
    facts = {
        "a": {
            "id": "a",
            "evidence_id": 1,
            "product": "Case A",
            "condition": "default",
            "field": "configurations.0.gpu_max_length",
            "value": 330,
            "unit": "mm",
        },
        "b": {
            "id": "b",
            "evidence_id": 2,
            "product": "Case B",
            "condition": "default",
            "field": "configurations.0.gpu_max_length",
            "value": 325,
            "unit": "mm",
        },
    }
    checks = [
        {"limit_fact_id": key, "actual_fact_id": None, "actual_span": "323", "unit_span": "mm"}
        for key in facts
    ]
    results = evaluate_checks(checks, facts, "323짜리 글카의 여유가 몇 mm야?")
    assert [x["margin"] for x in results] == [7, 2]
    assert all(x["satisfied"] for x in results)
    text = render_checks(results)
    assert "2 mm 여유" in text and "초과" not in text
    assert "가장 큰 제품은 Case A" in text


def test_required_comparison_cannot_fall_back_to_unchecked_prose(monkeypatch):
    import json

    from sffwiki_rag.query import extract_with_model

    seen = []
    output = {
        "decision_mode": "explanation",
        "answer": "2 mm 초과입니다.[1]",
        "status": "answered",
        "quotes": [{"id": "1"}],
        "claims": [],
        "checks": [],
        "differences": [],
    }

    class Response:
        status_code = 200

        def raise_for_status(self):
            pass

        def json(self):
            return {"choices": [{"message": {"content": json.dumps(output)}}]}

    def post(*args, **kwargs):
        seen.append(kwargs["json"])
        return Response()

    monkeypatch.setattr("sffwiki_rag.query.openai_key", lambda: "test-only")
    monkeypatch.setattr("sffwiki_rag.query.requests.post", post)
    monkeypatch.delenv("RAG_LLM_URL", raising=False)
    facts = {"a": {"field": "configurations.0.gpu_max_length", "value": 325, "unit": "mm"}}
    trace = []
    result = extract_with_model(
        "323짜리는 몇 mm 여유?",
        [{"id": 1, "body": "325 mm", "title": "Box"}],
        facts,
        trace,
        required_mode="dimensions",
    )
    assert result[1] is None
    schema = seen[0]["response_format"]["json_schema"]["schema"]
    assert schema["properties"]["decision_mode"]["enum"] == ["dimensions"]
    assert trace[-1]["reason"] == "comparison_mode_required"


def test_measurement_choices_preserve_question_roles_and_units():
    from sffwiki_rag.constraints import question_measurements

    choices = question_measurements("카드 길이는 cm로 31.8이야. 몇 mm 남아?", "GPU 길이 323 mm")
    current = [q for q in choices.values() if q["role"] == "current"]
    previous = [q for q in choices.values() if q["role"] == "previous"]
    assert len(current) == len(previous) == 1
    assert current[0]["value_mm"] == 318
    assert current[0]["unit_span"] == "cm"
    assert previous[0]["value_mm"] == 323
    assert not question_measurements("길이 323짜리, 단위는 지워져 있어.")

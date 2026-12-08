import pytest

from sffwiki_rag.constraints import dimension_verdicts, evaluate_checks, render_checks


def fact(id, field, value, condition, unit="mm"):
    return {
        "id": id,
        "evidence_id": 1,
        "product": "Example Case",
        "field": field,
        "value": value,
        "unit": unit,
        "condition": condition,
    }


def test_modes_never_mix_limits_and_boundary_is_inclusive():
    facts = {
        "a": fact("a", "configurations.0.gpu_max_length", 310, "mode A"),
        "b": fact("b", "configurations.0.cpu_cooler_max_height", 80, "mode A"),
        "c": fact("c", "configurations.1.gpu_max_length", 330, "mode B"),
        "d": fact("d", "configurations.1.cpu_cooler_max_height", 60, "mode B"),
    }
    checks = [
        {"limit_fact_id": k, "actual_fact_id": None, "actual_span": v}
        for k, v in [("a", "320 mm"), ("b", "70 mm"), ("c", "320 mm"), ("d", "70 mm")]
    ]
    results = evaluate_checks(checks, facts, "GPU 320 mm, 쿨러 70 mm")
    assert [r["satisfied"] for r in results] == [False, True, True, False]
    text = render_checks(results)
    assert text.count("함께 충족하지 못합니다") == 2
    checks[0]["actual_span"] = "310 mm"
    assert evaluate_checks(checks[:1], facts, "길이 310 mm")[0]["margin"] == 0


def test_checks_reject_invented_measurements_and_cross_axis_facts():
    facts = {
        "a": fact("a", "configurations.0.gpu_max_length", 310, "mode A"),
        "cpu": fact("cpu", "total_height", 37, ""),
    }
    check = {"limit_fact_id": "a", "actual_fact_id": None, "actual_span": "300 mm"}
    with pytest.raises(ValueError, match="span_missing"):
        evaluate_checks([check], facts, "GPU 301 mm")
    with pytest.raises(ValueError, match="actual_field"):
        evaluate_checks([{**check, "actual_fact_id": "cpu"}], facts, "GPU 300 mm")
    result = evaluate_checks([{**check, "actual_span": "30 cm"}], facts, "GPU 30 cm")
    assert result[0]["margin"] == 10
    with pytest.raises(ValueError, match="limit_unit"):
        evaluate_checks(
            [check], {"a": fact("a", "gpu_max_length", 310, "mode A", "슬롯")}, "GPU 300 mm"
        )


@pytest.mark.parametrize("reference,expected", [("56", ["pass"]), ("57", ["unknown", "unknown"])])
def test_split_rows_require_matching_reciprocal_limits(reference, expected):
    facts = {
        "cpu": fact("cpu", "configurations.0.cpu_cooler_max_height", 63, f"Position 2 / GPU 두께 최대 {reference} mm"),
        "gpu": fact("gpu", "configurations.2.gpu_max_thickness", 56, "Position 2 / CPU 쿨러 최대 63 mm"),
    }
    checks = [
        {"limit_fact_id": "cpu", "actual_fact_id": None, "actual_span": "57 mm"},
        {"limit_fact_id": "gpu", "actual_fact_id": None, "actual_span": "50 mm"},
    ]
    question = "쿨러 높이 57 mm와 GPU 두께 50 mm가 함께 맞아?"
    actual = evaluate_checks(checks, facts, question)
    verdicts = dimension_verdicts(actual, question)
    assert [v["decision"] for v in verdicts] == expected
    assert ("모두 충족합니다" in render_checks(actual, verdicts)) == (reference == "56")


def test_missing_requested_length_prevents_passing_a_thickness_only_plan():
    facts = {"thickness": fact("thickness", "configurations.0.gpu_max_thickness", 55, "mode")}
    question = "50 mm인 GPU가 앞뒤 공간과 두께 조건에 들어가?"
    checks = evaluate_checks([
        {"limit_fact_id": "thickness", "actual_fact_id": None, "actual_span": "50 mm"}
    ], facts, question)
    verdicts = dimension_verdicts(checks, question)
    assert verdicts[0]["decision"] == "unknown"
    assert verdicts[0]["missing_axes"] == ["GPU 길이"]
    assert "모두 충족" not in render_checks(checks, verdicts)


def test_model_positive_prose_is_replaced_by_failed_constraint_result(monkeypatch):
    import json

    from sffwiki_rag.query import extract_with_model

    facts = {"limit": fact("limit", "configurations.0.gpu_max_length", 300, "mode A")}
    output = {
        "decision_mode": "dimensions",
        "answer": "모두 장착 가능합니다.",
        "status": "answered",
        "quotes": [],
        "claims": [],
        "differences": [],
        "checks": [{"limit_fact_id": "limit", "actual_fact_id": None, "actual_span": "301 mm"}],
    }

    class Response:
        status_code = 200

        def raise_for_status(self):
            pass

        def json(self):
            return {"choices": [{"message": {"content": json.dumps(output)}}]}

    monkeypatch.setattr("sffwiki_rag.query.openai_key", lambda: "test-only")
    monkeypatch.setattr("sffwiki_rag.query.requests.post", lambda *args, **kwargs: Response())
    monkeypatch.delenv("RAG_LLM_URL", raising=False)
    row = {"id": 1, "title": "Example Case", "body": "GPU max length 300 mm"}
    trace = []
    _, composed, state = extract_with_model("GPU 301 mm를 넣으면?", [row], facts, trace)
    assert state == "verified_constraints"
    assert "1 mm 초과" in composed[1]
    assert "함께 충족하지 못합니다" in composed[1]
    assert "모두 장착 가능합니다" not in composed[1]

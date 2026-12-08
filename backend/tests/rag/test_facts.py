import pytest

from sffwiki_rag.facts import validate_claims


def test_claim_must_match_value_unit_and_cited_source():
    facts = {"8:thickness": {"value": 15, "unit": "mm", "evidence_id": 8}}
    claim = {"fact_id": "8:thickness", "value": 15, "unit": "mm"}
    assert validate_claims([claim], facts, {8})
    assert not validate_claims([{**claim, "value": 120}], facts, {8})
    assert not validate_claims([{**claim, "unit": "cm"}], facts, {8})
    assert not validate_claims([claim], facts, {9})
    assert not validate_claims([{**claim, "fact_id": "9:thickness"}], facts, {8})


def test_capacity_and_kit_facts_keep_sku_context():
    import sqlite3

    from sffwiki_rag.facts import field_facts

    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    row = {
        "id": 3,
        "revision": 1,
        "title": "Memory",
        "locator": "sku/2",
        "body": '{"sku":"ABCD1234-64","capacity_gb":64,"option":"2×32 GB"}',
    }
    facts = field_facts(db, [row])
    assert facts["3:module_capacity"]["value"] == 32
    count = facts["3:module_count"]
    assert count["value"] == 2 and count["unit"] == "개"
    for unit in ("개", "장", "個"):
        assert validate_claims(
            [{"fact_id": count["id"], "value": 2, "unit": unit}], facts, {3}
        )
    assert not validate_claims(
        [{"fact_id": count["id"], "value": 2, "unit": "GB"}], facts, {3}
    )
    assert "ABCD1234-64" in facts["3:module_capacity"]["condition"]


@pytest.mark.parametrize("separator", ["-", "/", "_"])
def test_unknown_sku_never_answers_with_nearby_capacity(separator):
    import sqlite3

    from sffwiki_rag.query import grounded_query

    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    db.execute("CREATE TABLE evidence(id, locator, body)")
    db.execute(
        "INSERT INTO evidence VALUES(1,'sku/0',?)",
        ('{"sku":"ABCD1234' + separator + '64","capacity_gb":64}',),
    )
    trace = []
    result = grounded_query(
        db,
        f"ABCD1234{separator}999는 몇 기가야?",
        None,
        None,
        lambda *args: args,
        trace,
        {},
    )
    assert result[0] == "needs_clarification"
    assert trace[0]["action"] == "unknown_sku"


def test_binding_attaches_original_source_even_when_prose_cites_sibling(monkeypatch):
    import json

    from sffwiki_rag.query import extract_with_model

    rows = [
        {"id": 5, "revision": 1, "title": "Cooler", "body": "height 37 mm"},
        {"id": 6, "revision": 1, "title": "Cooler", "body": "37 mm tall"},
    ]
    facts = {"5:height": {"evidence_id": 5, "value": 37, "unit": "mm"}}
    output = {
        "answer": "37 mm입니다.[6]",
        "status": "answered",
        "quotes": [{"id": "6"}],
        "differences": [],
        "claims": [{"fact_id": "5:height", "value": 37, "unit": "mm"}],
    }

    class Response:
        status_code = 200

        def raise_for_status(self):
            pass

        def json(self):
            return {"choices": [{"message": {"content": json.dumps(output)}}]}

    monkeypatch.setattr("sffwiki_rag.query.openai_key", lambda: "test-only")
    monkeypatch.setattr(
        "sffwiki_rag.query.requests.post", lambda *args, **kwargs: Response()
    )
    monkeypatch.delenv("RAG_LLM_URL", raising=False)
    trace = []
    quotes, composed, state = extract_with_model("Cooler 높이는?", rows, facts, trace)
    assert state == "grounded_answer" and composed[0] == "answered"
    assert {i for i, _ in quotes} == {5, 6}
    output["answer"] = "37 mm입니다.[5, 6]"
    assert extract_with_model("Cooler 높이는?", rows, facts, [])[2] == "grounded_answer"
    output["answer"] = "37 mm입니다.[6]"
    rows[1]["revision"] = 2
    assert (
        extract_with_model("Cooler 높이는?", rows, facts, [])[2]
        == "unlinked_field_claims"
    )
    rows[1]["revision"] = 1
    output["claims"] = []
    rows[1]["body"] = "heat pipes"
    output["quotes"].append({"id": "5"})
    assert (
        extract_with_model(
            "Cooler 높이는? 검토 피드백에 37 mm",
            rows,
            facts,
            [],
            request_context="Cooler 높이는?",
        )[2]
        == "unverified_numbers"
    )
    output["answer"] = "37 mm입니다.[5]"
    output["claims"] = [{"fact_id": "5:height", "value": 120, "unit": "mm"}]
    assert (
        extract_with_model("Cooler 높이는?", rows, facts, [])[2]
        == "invalid_field_claims"
    )


def test_package_count_can_only_be_used_with_its_source(monkeypatch):
    import json
    import sqlite3

    from sffwiki_rag.query import extract_with_model, field_facts

    rows = [
        {
            "id": id,
            "revision": 1,
            "title": "Example Fan",
            "locator": f"sku/{id}",
            "body": json.dumps({"option": option}, ensure_ascii=False),
        }
        for id, option in enumerate(("단품", "3팩", "나사 4개 동봉"), 1)
    ]
    with sqlite3.connect(":memory:") as db:
        facts = field_facts(db, rows)
    assert {key: fact["value"] for key, fact in facts.items()} == {
        "1:package_count": 1,
        "2:package_count": 3,
    }
    output = {
        "answer": "팬이 1개 들어 있습니다.[2]",
        "status": "answered",
        "quotes": [{"id": "1"}, {"id": "2"}],
        "differences": [],
        "claims": [],
    }

    class Response:
        status_code = 200

        def raise_for_status(self):
            pass

        def json(self):
            return {"choices": [{"message": {"content": json.dumps(output)}}]}

    monkeypatch.setattr("sffwiki_rag.query.openai_key", lambda: "test-only")
    monkeypatch.setattr(
        "sffwiki_rag.query.requests.post", lambda *args, **kwargs: Response()
    )
    monkeypatch.delenv("RAG_LLM_URL", raising=False)
    assert (
        extract_with_model("기본 포장에 팬이 몇 개야?", rows, facts)[2]
        == "unverified_numbers"
    )
    output["answer"] = "팬이 1개 들어 있습니다.[1]"
    assert (
        extract_with_model("기본 포장에 팬이 몇 개야?", rows, facts)[2]
        == "grounded_answer"
    )

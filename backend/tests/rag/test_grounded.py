import sqlite3

import pytest

from sffwiki_rag.query import grounded_query, product_evidence


def test_followup_search_keeps_previous_subject_and_rejects_wrong_answer(monkeypatch):
    monkeypatch.setattr("sffwiki_rag.query.field_facts", lambda *args: {})
    seen = []
    row = {"id": 7, "revision": 2, "title": "Example Box", "body": "height 155 mm"}

    def search(db, question, **kwargs):
        seen.append(question)
        return [row]

    monkeypatch.setattr("sffwiki_rag.query.product_evidence", search)
    monkeypatch.setattr(
        "sffwiki_rag.query.extract_with_model",
        lambda q, r, *args: (
            [(7, "height 155 mm")],
            ("answered", "75 mm"),
            "grounded_answer",
        ),
    )
    monkeypatch.setattr(
        "sffwiki_rag.query.verify_answer",
        lambda q, a, r, *args: {
            "supported": False,
            "complete": False,
            "issues": ["wrong value"],
        },
    )

    class DB:
        def execute(self, *args):
            return [row]

    trace = []
    result = grounded_query(
        DB(),
        "그대로 두면 높이는?",
        "Example Box 가로 장착",
        None,
        lambda *a: a,
        trace,
        {},
    )
    assert "Example Box 가로 장착" in seen[0]
    assert result[0] == "partial"
    assert len([x for x in trace if x["action"] == "verify_answer"]) == 2


def test_model_suffix_resolves_only_unique_product():
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    db.execute("CREATE TABLE catalog(revision,names)")
    db.execute("CREATE TABLE evidence(id,revision,locator,title,body)")
    db.execute("CREATE VIRTUAL TABLE search USING fts5(title,body)")
    db.execute("INSERT INTO catalog VALUES(1,'[\"AMD Ryzen 7 7800X3D\"]')")
    db.execute("INSERT INTO evidence VALUES(1,1,'infobox','AMD Ryzen 7 7800X3D','AM5')")
    rows = product_evidence(db, "7800X3D와 쿨러 규격")
    assert rows[0]["title"] == "AMD Ryzen 7 7800X3D"


def test_missing_gpu_axis_cannot_reuse_cpu_height(monkeypatch):
    row = {
        "id": 1,
        "revision": 1,
        "title": "Example Box",
        "locator": "infobox",
        "body": "CPU 높이: 58 mm, GPU: 3슬롯",
    }
    monkeypatch.setattr(
        "sffwiki_rag.query.product_evidence", lambda *args, **kwargs: [row]
    )
    db = sqlite3.connect(":memory:")
    db.row_factory = sqlite3.Row
    db.execute("CREATE TABLE catalog(revision,category,facts)")
    db.execute("""INSERT INTO catalog VALUES(1,'case',
    '{"configurations":[{"cpu_cooler_max_height":{"value":58,"unit":"mm"}}]}')""")
    trace = []
    result = grounded_query(
        db,
        "Example Box에 GPU 두께 59 mm면 들어가?",
        None,
        None,
        lambda *args: args,
        trace,
        {},
    )
    assert result[0] == "partial"
    assert trace[-1]["action"] == "missing_axis"
    assert trace[-1]["field"] == "gpu_max_thickness"


def test_review_only_gets_sources_linked_in_prose(monkeypatch):
    rows = [
        {
            "id": 1,
            "revision": 1,
            "title": "Example Fan",
            "body": "Fan noise is 24 dBA.",
        },
        {"id": 2, "revision": 2, "title": "Other Fan", "body": "Fan noise is 31 dBA."},
    ]
    monkeypatch.setattr(
        "sffwiki_rag.query.product_evidence", lambda *args, **kwargs: rows
    )
    monkeypatch.setattr("sffwiki_rag.query.field_facts", lambda *args: {})
    drafts = iter(
        ["두 제품의 소음은 24 dBA와 31 dBA입니다. [1]", "24 dBA와 31 dBA입니다. [1, 2]"]
    )
    monkeypatch.setattr(
        "sffwiki_rag.query.extract_with_model",
        lambda *args: (
            [(r["id"], r["body"]) for r in rows],
            ("answered", next(drafts)),
            "grounded_answer",
        ),
    )
    reviewed = []
    repair_candidates = []

    def review(question, prose, evidence, trace, available=()):
        reviewed.append([row["id"] for row in evidence])
        repair_candidates.append([row["id"] for row in available])
        complete = len(evidence) == 2
        return {
            "supported": complete,
            "complete": complete,
            "issues": [] if complete else ["missing source"],
        }

    monkeypatch.setattr("sffwiki_rag.query.verify_answer", review)

    class DB:
        def execute(self, *args):
            return rows

    trace = []
    result = grounded_query(
        DB(), "두 팬의 소음은?", None, None, lambda *a: a, trace, {}
    )
    assert result[0] == "answered"
    assert reviewed == [[1], [1, 2]]
    assert repair_candidates == [[2], []]
    assert [
        event["evidence_ids"] for event in trace if event["action"] == "verify_answer"
    ] == reviewed


@pytest.mark.parametrize("gap", ["missing_evidence", "rewrite"])
def test_rejected_dimension_scope_without_new_sources_retries_as_explanation(monkeypatch, gap):
    row = {"id": 1, "body": "310 mm with bracket removed"}
    monkeypatch.setattr("sffwiki_rag.query.product_evidence", lambda *args, **kwargs: [row])
    monkeypatch.setattr("sffwiki_rag.query.field_facts", lambda *args: {})
    monkeypatch.setattr("sffwiki_rag.query.recover_evidence", lambda db, question, rows, *args: rows)
    modes = []
    check = {"field": "gpu_max_length", "limit": 310}

    def generate(question, rows, facts, trace, context, mode):
        modes.append(mode)
        if mode is None:
            trace.append({"action": "evaluate_constraints", "checks": [check]})
            return [(1, row["body"])], ("answered", "310 mm 한도 [1]"), "verified_constraints"
        return [(1, row["body"])], ("partial", "브래킷 유지 시 한도를 확인할 수 없습니다. [1]"), "grounded_answer"

    def review(question, prose, sources, trace, available, checks=()):
        if checks:
            assert checks == [check] and sources == [row]
            return {"supported": False, "complete": False, "issues": [], "gap": gap}
        return {"supported": True, "complete": True, "issues": [], "gap": "none"}

    monkeypatch.setattr("sffwiki_rag.query.extract_with_model", generate)
    monkeypatch.setattr("sffwiki_rag.query.verify_answer", review)
    result = grounded_query(
        None, "브래킷을 유지하면 GPU 길이 300 mm가 들어가?", None, None,
        lambda *args: args, [], {},
    )
    assert modes == [None, "explanation"]
    assert result[0] == "partial" and "브래킷 유지" in result[1]

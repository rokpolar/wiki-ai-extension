import json

import pytest
from test_entities import catalog

from sffwiki_rag.query import grounded_query, recover_evidence, verify_answer


def evidence_row(db, id):
    return db.execute("SELECT * FROM evidence WHERE id=?", (id,)).fetchone()


def article(db, id, revision, title, body):
    db.execute(
        "INSERT INTO evidence VALUES(?,?,'section/3',?,?)", (id, revision, title, body)
    )
    db.execute("INSERT INTO search(rowid,title,body) VALUES(?,?,?)", (id, title, body))


def gap(target="", aspect="height"):
    return {"gap": "missing_evidence", "target": target, "aspect": aspect}


def test_known_gap_adds_missing_named_revision_without_repeating_existing_rows():
    db = catalog([(1, ["Example Case Q73"]), (2, ["Second Cooler H40"])])
    article(db, 20, 2, "Second Cooler H40", "CPU cooler height 40 mm")
    initial = [evidence_row(db, 1)]
    trace = []
    rows = recover_evidence(
        db,
        "Example Case Q73와 Second Cooler H40의 높이?",
        initial,
        gap("Second Cooler H40"),
        trace,
    )
    assert [row["id"] for row in rows] == [1, 2, 20]
    assert trace[0]["scope"] == "catalog_revision"
    assert trace[0]["added_ids"] == [2, 20]


def test_lexical_gap_requires_question_anchor_and_searches_unresolved_subject():
    db = catalog([(1, ["First Case"]), (2, ["Second Cooler"]), (3, ["Third Cooler"])])
    article(db, 20, 2, "Second Cooler", "amber bracket height 40 mm")
    article(db, 30, 3, "Third Cooler", "height 60 mm")
    rows = [evidence_row(db, 1)]
    trace = []
    rows = recover_evidence(db, "amber 모델과 비교?", rows, gap("amber"), trace)
    assert [row["id"] for row in rows] == [1, 20]
    assert trace[0]["scope"] == "question_anchor"


@pytest.mark.parametrize(
    ("context", "target", "reason"),
    [
        ("Case Q73X의 높이", "Q73", "unanchored_target"),
        ("Q73의 높이", "Q73", "ambiguous_target"),
    ],
)
def test_unanchored_or_ambiguous_product_cannot_drive_search(context, target, reason):
    db = catalog([(1, ["Example Q73"]), (2, ["Other Q73"])])
    initial = [evidence_row(db, 1)]
    trace = []
    assert recover_evidence(db, context, initial, gap(target), trace) is initial
    assert trace == [{"action": "recovery_skipped", "reason": reason}]


def test_scoped_gap_can_add_a_bounded_number_of_sections_when_terms_do_not_match():
    db = catalog([(1, ["Example Q73"])])
    for id in range(10, 30):
        article(db, id, 1, "Example Q73", f"Line number {id}.")
    initial = [evidence_row(db, 1)]
    trace = []
    rows = recover_evidence(
        db, "Q73의 고정 방식?", initial, gap("Q73", "mounting"), trace
    )
    assert 1 < len(rows) <= 9
    assert trace[0]["added_ids"] == list(range(10, 18))


def test_failed_retry_keeps_a_verified_partial_answer(monkeypatch):
    row = {"id": 7, "revision": 2, "title": "Example", "body": "supports AM4"}
    results = iter(
        [
            (
                [(7, row["body"])],
                ("answered", "AM4를 지원합니다.[7]"),
                "grounded_answer",
            ),
            ([], None, "invalid_field_claims"),
        ]
    )
    monkeypatch.setattr("sffwiki_rag.query.field_facts", lambda *args: {})
    monkeypatch.setattr(
        "sffwiki_rag.query.product_evidence", lambda *args, **kwargs: [row]
    )
    monkeypatch.setattr(
        "sffwiki_rag.query.extract_with_model", lambda *args: next(results)
    )
    monkeypatch.setattr(
        "sffwiki_rag.query.verify_answer",
        lambda *args: {
            "supported": True,
            "complete": False,
            "issues": ["정확한 높이 조건 확인"],
            "gap": "missing_user_input",
        },
    )
    trace = []
    result = grounded_query(
        None, "Example의 소켓과 설치 높이는?", None, None, lambda *a: a, trace, {}
    )
    assert result == ("partial", "AM4를 지원합니다.[7]", [row])
    assert [event["action"] for event in trace][-3:] == [
        "retry_answer",
        "generation_rejected",
        "keep_verified_partial",
    ]
    assert not any(event["action"] == "retrieve_product_details" for event in trace)


def test_malformed_review_is_not_promoted_or_used_as_a_search_instruction(monkeypatch):
    review = {
        "supported": True,
        "complete": True,
        "issues": ["bad type below"],
        "gap": "run_search",
        "target": "",
        "aspect": "",
    }
    seen = []

    class Response:
        def raise_for_status(self):
            pass

        def json(self):
            return {"choices": [{"message": {"content": json.dumps(review)}}]}

    def send(endpoint, payload, headers, trace, *, stage):
        seen.append(payload["response_format"])
        return Response()

    monkeypatch.setattr("sffwiki_rag.query.request_model", send)
    monkeypatch.setattr("sffwiki_rag.query.openai_key", lambda: "test")
    result = verify_answer("q", "draft", [])
    assert result["gap"] == "verification_unavailable" and not result["supported"]
    assert seen[0]["json_schema"]["strict"] is True


def test_reuse_existing_evidence_does_not_search_and_still_requires_final_citation(
    monkeypatch,
):
    rows = [
        {"id": 1, "revision": 7, "title": "Tablet", "body": "Battery 8000 mAh."},
        {"id": 2, "revision": 7, "title": "Tablet", "body": "Speakers and kickstand."},
    ]
    drafts = iter(
        [
            ("Tablet은 킥스탠드 모델이며 배터리는 8000 mAh입니다. [1]", [1, 2]),
            ("Tablet의 킥스탠드[2] 및 배터리 8000 mAh[1]를 확인했습니다.", [1, 2]),
        ]
    )
    generated = []

    def generate(question, rows, *args):
        generated.append(([row["id"] for row in rows], question))
        prose, ids = next(drafts)
        return [(id, "source") for id in ids], ("answered", prose), "grounded_answer"

    def no_search(*args):
        pytest.fail("a known evidence candidate must not start a new search")

    monkeypatch.setattr("sffwiki_rag.query.product_evidence", lambda *a, **kw: rows)
    monkeypatch.setattr("sffwiki_rag.query.field_facts", lambda *a: {})
    monkeypatch.setattr("sffwiki_rag.query.extract_with_model", generate)
    monkeypatch.setattr("sffwiki_rag.query.recover_evidence", no_search)
    monkeypatch.setattr("sffwiki_rag.query.openai_key", lambda: "test")

    class Response:
        def __init__(self, review):
            self.review = review

        def raise_for_status(self):
            pass

        def json(self):
            return {"choices": [{"message": {"content": json.dumps(self.review)}}]}

    seen = []

    def send(endpoint, payload, headers, trace, *, stage):
        evidence = json.loads(payload["messages"][1]["content"])
        seen.append(
            (
                [r["id"] for r in evidence["cited_evidence"]],
                [r["id"] for r in evidence["available_evidence"]],
            )
        )
        fully_cited = len(seen) == 2
        return Response(
            {
                "supported": fully_cited,
                "complete": True,
                "issues": [],
                "target": "",
                "aspect": "",
                "gap": "none" if fully_cited else "reuse_evidence",
                "support_ids": [1, 2] if fully_cited else [1],
                "reuse_ids": [] if fully_cited else [2],
            }
        )

    monkeypatch.setattr("sffwiki_rag.query.request_model", send)
    trace = []
    result = grounded_query(
        None,
        "킥스탠드가 있는 태블릿 모델과 용량은?",
        None,
        None,
        lambda *a: a,
        trace,
        {},
    )
    assert result[0] == "answered" and "[1]" in result[1] and "[2]" in result[1]
    assert seen == [([1], [2]), ([2, 1], [])]
    assert generated[1][0] == [2, 1] and "후보 ID [2]" in generated[1][1]
    assert {"action": "retry_answer", "reason": "reuse_evidence", "ids": [2]} in trace


@pytest.mark.parametrize(
    ("gap", "supported", "support_ids", "reuse_ids"),
    [
        ("none", True, [2], []),
        ("reuse_evidence", False, [], [7]),
        ("reuse_evidence", False, [], [1]),
        ("reuse_evidence", False, [], []),
    ],
)
def test_review_cannot_use_uncited_sources_to_approve_or_request_unknown_candidates(
    monkeypatch,
    gap,
    supported,
    support_ids,
    reuse_ids,
):
    output = {
        "supported": supported,
        "complete": True,
        "issues": [],
        "gap": gap,
        "target": "",
        "aspect": "",
        "support_ids": support_ids,
        "reuse_ids": reuse_ids,
    }

    class Response:
        def raise_for_status(self):
            pass

        def json(self):
            return {"choices": [{"message": {"content": json.dumps(output)}}]}

    monkeypatch.setattr("sffwiki_rag.query.request_model", lambda *a, **kw: Response())
    monkeypatch.setattr("sffwiki_rag.query.openai_key", lambda: "test")
    cited = [{"id": 1, "title": "Product", "body": "Cited."}]
    candidate = [{"id": 2, "title": "Product", "body": "Not cited."}]
    trace = []
    assert (
        verify_answer("q", "draft", cited, trace, candidate)["gap"]
        == "verification_unavailable"
    )
    assert trace[-1]["reason"] == "review_evidence_boundary"

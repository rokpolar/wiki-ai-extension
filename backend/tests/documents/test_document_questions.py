"""Question state, resume and title identity against isolated MediaWiki transport."""

import asyncio
import zlib
from dataclasses import replace
from types import SimpleNamespace

import pytest
from mcp.server import MCPServer

import app.mcp_server.tools as _deps_mcp_server_tools
import app.storage.db as db
from app.core.errors import AppError
from app.documents import pipeline
from app.documents import store as ledger
from app.integrations.mediawiki.revisions import PageSnapshot
from app.products import page_identity
from tests.support.draft_publication import PRINCIPAL
from tests.support.mcp_tools import tool_definition
from tests.support.web_documents import USER_DATA

TITLE = "Fractal Terra"
TERRA = dict(category="case", manufacturer="Fractal Design", model="Terra")
OLD = "{{Case|이름=Fractal Design Terra|제조사=Fractal Design}}\n== 개요 ==\n기존 문서 본문이다."
NEW = "{{Case|이름=Fractal Design Terra|제조사=Fractal Design}}\n== 개요 ==\n사용자가 준 설명이다."
UNPROVEN = "{{Case}}\n== 개요 ==\n기존 문서 본문이다."


def seed(wiki, title=TITLE, text=OLD, revision=291):  # noqa: F811
    wiki.pages[title] = PageSnapshot(
        title, True, revision, "t", text, "u", zlib.crc32(title.encode()), 0
    )


def prepare(title=TITLE, product=TERRA, run="run", principal=PRINCIPAL):
    return pipeline.prepare(principal, {}, title, run, "publish", product=product)


def validate(prepared, text=NEW, principal=PRINCIPAL, **kwargs):
    return pipeline.validate(
        principal,
        {},
        "",
        text,
        preparation_id=prepared["preparation_id"],
        sources=USER_DATA,
        **kwargs,
    )


def submit(prepared, checked, text=NEW, key="k"):
    return asyncio.run(
        pipeline.submit(
            PRINCIPAL,
            {},
            prepared["preparation_id"],
            "publish",
            key,
            text,
            checked["candidate_hash"],
            sources=USER_DATA,
        )
    )


def ask(wiki, title=TITLE, run="run"):  # noqa: F811
    seed(wiki, title, UNPROVEN)
    prepared = prepare(title, run=run)
    return prepared, validate(prepared)


def record(**fields):
    return {**TERRA, "product_id": "case:fractaldesign:terra", **fields}


def test_short_title_with_matching_page_identity_is_the_same_product(wiki):  # noqa: F811
    seed(wiki)
    prepared = prepare()
    checked = validate(prepared)
    assert checked["ready"], checked
    assert checked["product_id"] == "case:fractaldesign:terra"
    assert checked["identity_resolution"] == {"status": "same_product", "basis": "infobox_name"}
    assert checked["workflow_state"] == "ready"
    assert checked["decision_required"] is False


def test_title_is_never_changed_by_identity_resolution(wiki):  # noqa: F811
    seed(wiki)
    prepared = prepare()
    result = submit(prepared, validate(prepared))
    assert result["published"] is True
    assert wiki.writes[0]["title"] == TITLE
    assert len(wiki.pages) == 1


def test_exact_title_needs_no_resolution(wiki):  # noqa: F811
    seed(wiki, "Fractal Design Terra")
    prepared = prepare("Fractal Design Terra")
    assert validate(prepared)["identity_resolution"] is None


@pytest.mark.parametrize(
    ("title", "params", "status", "basis"),
    [
        ("Fractal Terra", {"제조사": "Fractal Audio"}, "conflict", "different_manufacturer"),
        ("Fractal Terra Pro", {"이름": "Fractal Design Terra"}, "unproven", None),
        ("Design Fractal Terra", {"이름": "Fractal Design Terra"}, "unproven", None),
        ("Other Terra", {"이름": "Fractal Design Terra"}, "unproven", None),
        ("Fractal Terra", {"이름": "Fractal Design Terra Jade"}, "unproven", None),
        ("Fractal Terra", {}, "unproven", "no_page_identity"),
    ],
)
def test_similar_names_do_not_merge_products(title, params, status, basis):
    found = page_identity.resolve(title, record(), page_exists=True, params=params)
    assert found["status"] == status
    assert basis in {None, found["basis"]}


@pytest.mark.parametrize(
    ("field", "stored", "candidate"),
    [
        ("hardware_revision", "V1", "V2"),
        ("variant", "Graphite", "Jade"),
        ("model_number", "FD-C-TER1N-01", "FD-C-TER1N-03"),
    ],
)
def test_different_revision_or_sku_keeps_the_conflict(field, stored, candidate):
    spec = {"identity": {"manufacturer": "Fractal Design", "model": "Terra", field: stored}}
    found = page_identity.resolve(
        "Fractal Terra", record(**{field: candidate}), page_exists=True, spec=spec
    )
    assert found == {"status": "conflict", "basis": f"different_{field}"}


def test_revision_absent_from_the_page_is_not_assumed_equal():
    found = page_identity.resolve(
        "Fractal Terra",
        record(hardware_revision="V2"),
        page_exists=True,
        params={"이름": "Fractal Design Terra"},
    )
    assert found["status"] == "unproven"


def test_other_page_identity_evidence():
    spec = {"identity": {"manufacturer": "Fractal Design", "model": "Terra"}}
    assert page_identity.resolve("Fractal Terra", record(), page_exists=True, spec=spec) == {
        "status": "same_product",
        "basis": "projection_identity",
    }
    spec = {"identity": {"model": "Terra", "aliases": ["Terra Case"]}}
    assert (
        page_identity.resolve("Terra Case", record(), page_exists=True, spec=spec)["basis"]
        == "projection_alias"
    )
    assert (
        page_identity.resolve(
            "Anything", record(), page_exists=True, bound_product_id=record()["product_id"]
        )["basis"]
        == "product_record"
    )


def test_a_contradicting_record_binding_does_not_override_the_page():
    found = page_identity.resolve(
        "Fractal Terra",
        record(),
        page_exists=True,
        params={"제조사": "Other"},
        bound_product_id=record()["product_id"],
    )
    assert found["status"] == "conflict"


def test_no_page_evidence_asks_with_concrete_choices(wiki):  # noqa: F811
    _prepared, checked = ask(wiki)
    assert checked["outcome"] == "needs_user_input"
    assert checked["workflow_state"] == "awaiting_user"
    assert checked["decision_required"] is True
    assert checked["blocking_issue"] == "target_identity_conflict"
    assert checked["question_channel"] == "conversation"
    assert checked["required_action"] == "ask_user_in_conversation"
    question = checked["questions"][0]
    assert "Fractal Terra" in question["question"]
    assert "Fractal Design Terra" in question["question"]
    assert [c["effect"] for c in question["choices"]] == [
        "keep_existing_page",
        "review_title_change",
        "change_target",
    ]
    for item in question["choices"]:
        assert item["label"] and item["impact"] and item["target"]
        assert item["revalidation_required"] is True
    move = question["choices"][1]
    assert move["separate_write_required"] is True and "리다이렉트" in move["impact"]


def test_real_conflict_cannot_be_kept_by_choice(wiki):  # noqa: F811
    seed(wiki, text="{{Case|이름=Fractal Terra|제조사=Other Maker}}\n== 개요 ==\n본문.")
    prepared = prepare()
    checked = validate(prepared)
    choices = {c["effect"] for c in checked["questions"][0]["choices"]}
    assert "keep_existing_page" not in choices
    with pytest.raises(ValueError, match="invalid_question_answer"):
        validate(
            prepared,
            answers=[
                dict(issue_id=checked["questions"][0]["issue_id"], effect="keep_existing_page")
            ],
        )


def test_new_page_cannot_keep_a_page_that_does_not_exist(wiki):  # noqa: F811
    prepared = prepare("Fractal Case")
    checked = validate(prepared)
    assert "keep_existing_page" not in {c["effect"] for c in checked["questions"][0]["choices"]}


def test_publication_stays_blocked_until_answered(wiki):  # noqa: F811
    prepared, checked = ask(wiki)
    held = submit(prepared, checked)
    assert held["published"] is False and held["outcome"] == "needs_user_input"
    assert wiki.writes == []


def test_question_and_resume_survive_on_the_ledger(wiki):  # noqa: F811
    prepared, checked = ask(wiki)
    pending = ledger.open_questions(PRINCIPAL, "run")
    assert pending[0]["issue_id"] == checked["questions"][0]["issue_id"]
    assert pending[0]["page_title"] == TITLE
    assert pending[0]["preparation_id"] == prepared["preparation_id"]
    assert pending[0]["base_revision_id"] == 291
    assert checked["resume"]["run_key"] == "run"
    assert checked["resume"]["candidate_hash"] == checked["candidate_hash"]
    with db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM publication_targets").fetchone()[0] == 0


def test_article_text_is_not_stored_with_the_question(wiki):  # noqa: F811
    prepared, _checked = ask(wiki)
    assert "사용자가 준 설명" not in str(ledger.preparation(PRINCIPAL, prepared["preparation_id"]))


def test_review_without_preparation_stores_nothing(wiki):  # noqa: F811
    seed(wiki, text=UNPROVEN)
    checked = pipeline.validate(
        PRINCIPAL, {}, TITLE, NEW, base_revision_id=291, product=TERRA, sources=USER_DATA
    )
    assert checked["workflow_state"] == "awaiting_user"
    assert checked["resume"]["preparation_id"] is None
    assert ledger.run_payloads(PRINCIPAL, "run") == []


def test_repeated_validation_keeps_one_question(wiki):  # noqa: F811
    prepared, first = ask(wiki)
    second = validate(prepared)
    assert second["questions"][0]["issue_id"] == first["questions"][0]["issue_id"]
    assert len(ledger.open_questions(PRINCIPAL, "run")) == 1


def test_other_documents_do_not_lose_the_question(wiki):  # noqa: F811
    ask(wiki)
    seed(wiki, "Fractal North", UNPROVEN)
    product = dict(TERRA, model="North")
    other = pipeline.with_pending_questions(
        PRINCIPAL, prepare("Fractal North", product=product), "run"
    )
    assert [q["page_title"] for q in other["unresolved_questions"]] == [TITLE]
    status = pipeline.run_status(PRINCIPAL, "run")
    assert status["counts"]["awaiting_user"] == 1
    assert status["complete"] is False
    assert {d["page_title"] for d in status["documents"]} == {TITLE, "Fractal North"}


def test_run_status_separates_outcomes(wiki):  # noqa: F811
    ask(wiki)
    seed(wiki, "Fractal Design North", OLD.replace("Terra", "North"), 300)
    product = dict(TERRA, model="North")
    done = prepare("Fractal Design North", product=product)
    text = NEW.replace("Terra", "North")
    assert submit(done, validate(done, text), text)["published"]
    seed(wiki, "Fractal Design Ridge", OLD.replace("Terra", "Ridge"), 301)
    prepare("Fractal Design Ridge", product=dict(TERRA, model="Ridge"))
    status = pipeline.run_status(PRINCIPAL, "run")
    by_title = {d["page_title"]: d for d in status["documents"]}
    assert by_title["Fractal Design North"]["status"] == "published"
    assert by_title["Fractal Design North"]["revision_id"]
    assert by_title[TITLE]["status"] == "awaiting_user"
    assert by_title["Fractal Design Ridge"]["status"] == "needs_revision"


def test_answer_then_revalidate_and_publish_without_moving_the_page(wiki):  # noqa: F811
    prepared, checked = ask(wiki)
    issue = checked["questions"][0]["issue_id"]
    answered = validate(
        prepared, answers=[dict(issue_id=issue, effect="keep_existing_page", answer="같은 제품")]
    )
    assert answered["ready"], answered
    assert answered["candidate_hash"] != checked["candidate_hash"]
    assert answered["identity_resolution"]["status"] == "user_decision"
    assert "title_kept_by_user_decision" in {w["code"] for w in answered["warnings"]}
    assert ledger.open_questions(PRINCIPAL, "run") == []
    result = submit(prepared, answered)
    assert result["published"] is True and wiki.writes[0]["title"] == TITLE


def test_redirecting_answer_never_publishes(wiki):  # noqa: F811
    prepared, checked = ask(wiki)
    issue = checked["questions"][0]["issue_id"]
    again = validate(prepared, answers=[dict(issue_id=issue, effect="change_target")])
    assert again["ready"] is False
    assert submit(prepared, again)["published"] is False
    assert pipeline.run_status(PRINCIPAL, "run")["documents"][0]["status"] == "needs_new_target"
    assert ledger.open_questions(PRINCIPAL, "run") == []


def test_answer_needs_a_question_this_preparation_raised(wiki):  # noqa: F811
    seed(wiki)
    prepared = prepare()
    with pytest.raises(ValueError, match="invalid_question_answer"):
        validate(prepared, answers=[dict(issue_id="made-up", effect="keep_existing_page")])
    with pytest.raises(ValueError, match="preparation_required_for_answers"):
        pipeline.validate(PRINCIPAL, {}, TITLE, NEW, answers=[dict(issue_id="x")])


def test_changed_page_after_the_answer_is_detected(wiki):  # noqa: F811
    prepared, checked = ask(wiki)
    seed(wiki, text=UNPROVEN + "\n수정", revision=292)
    result = validate(
        prepared,
        answers=[dict(issue_id=checked["questions"][0]["issue_id"], effect="keep_existing_page")],
    )
    assert result["error_code"] == "wiki_revision_conflict"
    assert result["workflow_state"] == "needs_revision"


def test_old_candidate_hash_cannot_publish_a_changed_candidate(wiki):  # noqa: F811
    seed(wiki)
    prepared = prepare()
    old = validate(prepared)
    changed = NEW + "\n추가 문장."
    validate(prepared, changed)
    result = submit(prepared, old, changed)
    assert result["error_code"] == "candidate_changed_since_validation"
    assert wiki.writes == []


def test_another_account_or_target_cannot_resume(wiki):  # noqa: F811
    prepared, checked = ask(wiki)
    other = replace(PRINCIPAL, account_id="other-account")
    with pytest.raises(AppError, match="document_preparation_not_owned"):
        validate(prepared, principal=other)
    assert ledger.open_questions(other, "run") == []
    with pytest.raises(ValueError, match="preparation_target_conflict"):
        pipeline.validate(
            PRINCIPAL, {}, "Another Page", NEW, preparation_id=prepared["preparation_id"]
        )
    assert pipeline.run_status(other, "run")["documents"] == []


def test_user_decision_is_not_specification_evidence(wiki):  # noqa: F811
    prepared, checked = ask(wiki)
    issue = checked["questions"][0]["issue_id"]
    validate(prepared, answers=[dict(issue_id=issue, effect="keep_existing_page")])
    text = NEW.replace("|제조사=Fractal Design", "|제조사=Fractal Design|부피=10.4 L")
    decision = [
        dict(source_id="d1", kind="user_decision", evidence="같은 제품", targets=["infobox:부피"])
    ]
    result = pipeline.validate(
        PRINCIPAL,
        {},
        "",
        text,
        preparation_id=prepared["preparation_id"],
        sources=decision,
    )
    assert result["ready"] is False


class Elicit:
    def __init__(self, action):
        self.action = action

    async def elicit(self, *_args):
        return SimpleNamespace(action=self.action)


@pytest.mark.parametrize("action", ["decline", "cancel"])
def test_declined_question_stops_the_document(wiki, monkeypatch, action):  # noqa: F811
    prepared, checked = ask(wiki)
    monkeypatch.setattr(
        pipeline.publication,
        "capabilities",
        lambda _ctx: {"elicitation_form": True, "backchannel": True},
    )
    result = asyncio.run(
        pipeline.questions(checked, Elicit(action), use_elicitation=True, principal=PRINCIPAL)
    )
    assert result["workflow_state"] == "user_declined"
    assert result["published"] is False
    assert pipeline.run_status(PRINCIPAL, "run")["documents"][0]["status"] == "user_declined"
    again = validate(prepared)
    assert submit(prepared, again)["published"] is False
    assert ledger.open_questions(PRINCIPAL, "run") == []


def test_no_elicitation_support_keeps_the_conversation_question(wiki, monkeypatch):  # noqa: F811
    _prepared, checked = ask(wiki)
    monkeypatch.setattr(
        pipeline.publication,
        "capabilities",
        lambda _ctx: {"elicitation_form": False, "backchannel": False},
    )
    result = asyncio.run(pipeline.questions(checked, None, use_elicitation=True))
    assert result["question_channel"] == "conversation"
    assert result["workflow_state"] == "awaiting_user"
    assert len(ledger.open_questions(PRINCIPAL, "run")) == 1


def test_get_document_run_is_a_read_only_tool(monkeypatch, wiki):  # noqa: F811
    ask(wiki)
    mcp = MCPServer("run")
    _deps_mcp_server_tools.register_legacy_tools(mcp)
    tool = tool_definition(mcp, "get_document_run")
    assert tool.annotations.read_only_hint is True
    assert tool.fn(run_key="run")["counts"] == {"awaiting_user": 1}

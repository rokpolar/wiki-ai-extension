"""Real document validation/storage/receipts with isolated MediaWiki transport; no model claims."""

import asyncio
import json
from dataclasses import replace
from threading import Event
from types import SimpleNamespace

import pytest
from mcp.server.elicitation import AcceptedElicitation
from mcp.shared.exceptions import NoBackChannelError

import app.drafts.store as draft_store
import app.storage.db as db
from app.core.config import settings
from app.core.errors import AppError
from app.documents import candidates, pipeline
from app.documents import store as ledger
from app.drafts import status as workflow
from app.integrations.mediawiki.errors import WikiApiError, WikiPermissionError
from app.integrations.mediawiki.revisions import PageSnapshot
from app.publication import approvals as publication_store
from app.publication import attempts as publication_attempts
from app.publication import engine as publication_engine
from tests.support.draft_publication import PRINCIPAL
from tests.support.mcp_tools import tool_definition
from tests.support.policy_drafts import _fn
from tests.support.tool_dependencies import patch_tool_dependency
from tests.support.web_documents import (
    BODY,
    CPU_TEXT,
    USER_DATA,
    _projection,
    counts,
    prepare,
    rendered,
    submit,
    validate,
)


def test_web_product_publishes_without_draft_record_or_work(wiki):
    with db.connect() as conn:
        assert not conn.execute("SELECT 1 FROM sqlite_master WHERE name='work_items'").fetchone()
    p = prepare(wiki)
    v = validate(p)
    assert v["ready"], v
    assert counts() == dict(
        drafts=0, product_records=0, document_submissions=0, publication_targets=0
    )
    result = submit(p, v)
    assert result["outcome"] == "published" and result["revision_id"] == 101
    assert result["namespace"] == 0 and result["page_title"] == p["page_title"]
    assert result["url"].startswith("https://wiki.test/")
    assert [w["title"] for w in wiki.writes] == [p["page_title"]]
    assert counts() == dict(
        drafts=0, product_records=0, document_submissions=1, publication_targets=0
    )
    receipt = pipeline.read_submission(PRINCIPAL, p["preparation_id"], "s1")
    assert receipt["receipt"] == result["receipt"] and receipt["published"]
    status = workflow.status("alice", result["product_id"])
    assert status["outcome"] == "published" and status["publication"]["revision_id"] == 101
    assert submit(p, v)["already"] and len(wiki.writes) == 1


def test_general_article_and_edit_use_same_publication_engine(wiki):
    p = prepare(wiki, title="조립 안내", product=None)
    v = validate(p, BODY)
    assert v["ready"], v
    first = submit(p, v, BODY)
    p2 = prepare(wiki, title="조립 안내", product=None, run="edit")
    text = BODY + "\n추가 절차이다."
    v2 = validate(p2, text)
    edited = submit(p2, v2, text)
    assert first["revision_id"] != edited["revision_id"]
    assert len(wiki.writes) == 2 and counts()["drafts"] == 0


def test_review_only_validation_has_no_persistent_records(wiki):
    v = pipeline.validate(PRINCIPAL, {}, "조립 안내", BODY, sources=USER_DATA)
    assert v["ready"] and not v["saved"] and not v["published"]
    assert not __import__("pathlib").Path(settings.PLUGIN_DB_PATH).exists()
    assert wiki.writes == []


def test_explicit_private_draft_never_publishes(wiki, monkeypatch):
    from app.drafts import service as drafts

    monkeypatch.setattr(drafts, "get_page_snapshot", wiki.snapshot)
    p = prepare(wiki, mode="draft")
    v = validate(p)
    result = submit(p, v)
    assert result["outcome"] == "draft_saved" and not result["published"]
    assert counts()["drafts"] == 1 and counts()["product_records"] == 0
    assert not wiki.writes


@pytest.mark.parametrize("stored_backend", ["legacy", "mediawiki"])
def test_saved_backend_metadata_is_ignored_and_draft_remains_private(wiki, stored_backend):
    p = prepare(wiki, mode="draft")
    # Simulate a preparation written before the backend input was retired.
    with db.connect() as conn:
        raw = conn.execute(
            "SELECT payload_json FROM document_preparations WHERE preparation_id=?",
            (p["preparation_id"],),
        ).fetchone()[0]
        payload = {**json.loads(raw), "draft_backend": stored_backend}
        raw = json.dumps(payload)
        conn.execute(
            "UPDATE document_preparations SET payload_json=? WHERE preparation_id=?",
            (raw, p["preparation_id"]),
        )
    resumed = prepare(wiki, mode="draft")
    assert resumed["preparation_id"] == p["preparation_id"]
    result = submit(resumed, validate(resumed))
    assert result["outcome"] == "draft_saved" and not result["published"]
    assert result["storage_backend"] == "sqlite" and result["visibility"] == "private"
    assert result["management_url"].endswith("/mcp-drafts?draft_id=" + result["draft_id"])
    assert not wiki.writes
    assert counts()["drafts"] == 1
    with db.connect() as conn:
        assert (
            conn.execute(
                "SELECT payload_json FROM document_preparations WHERE preparation_id=?",
                (p["preparation_id"],),
            ).fetchone()[0]
            == raw
        )


def test_question_no_writes_then_corrected_candidate_revalidates_and_publishes(wiki):
    p = prepare(wiki)
    conflict = [
        dict(
            field="socket",
            source_ids=["u1"],
            details="같은 모델의 소켓 근거 충돌",
            severity="optional",
        )
    ]
    v = validate(p, conflicts=conflict)
    assert v["outcome"] == "needs_user_input" and v["questions"]
    question = v["questions"][0]
    assert (
        question["issue_id"]
        and question["question"]
        and question["resume"]["preparation_id"] == p["preparation_id"]
    )
    assert wiki.writes == [] and counts()["drafts"] == 0 and counts()["publication_targets"] == 0
    held = submit(p, v, conflicts=conflict)
    assert held["outcome"] == "needs_user_input" and not held["published"]
    corrected = CPU_TEXT.replace("6 코어 / 12 스레드", "6 / 12")
    revised = validate(p, corrected)
    result = submit(
        p,
        revised,
        corrected,
        key="answered",
        answers=[
            dict(
                issue_id=question["issue_id"],
                effect=question["choices"][0]["effect"],
                answer="자료의 잘못된 모델 표기를 수정함",
            )
        ],
    )
    assert result["published"] and counts()["drafts"] == 0
    # submit records the answer on the preparation, as validate_document does.
    with db.connect() as conn:
        payload = json.loads(
            conn.execute(
                "SELECT payload_json FROM document_preparations WHERE preparation_id=?",
                (p["preparation_id"],),
            ).fetchone()[0]
        )
    assert (
        payload["question_state"][question["issue_id"]]["answer"]["effect"]
        == (question["choices"][0]["effect"])
    )


def test_changed_payload_cannot_reuse_key(wiki):
    p = prepare(wiki)
    v = validate(p)
    submit(p, v)
    with pytest.raises(ValueError, match="idempotency_conflict"):
        submit(p, v, CPU_TEXT + "수정")


def test_optional_conflict_omits_claim_but_core_conflict_cannot_be_downgraded(wiki):
    p = prepare(wiki)
    text = CPU_TEXT.replace("|소켓 규격", "|TDP=65 W|소켓 규격")
    conflict = [
        dict(field="rated_tdp", source_ids=["u1"], details="선택 사양이 상충", severity="optional")
    ]
    v = validate(p, text, conflicts=conflict)
    assert v["ready"], v
    assert "|TDP=" not in v["wikitext"]
    assert "optional_spec_conflict" in {w["code"] for w in v["warnings"]}
    assert submit(p, v, text, conflicts=conflict)["published"]


def test_user_choice_is_not_product_evidence(wiki):
    p = prepare(wiki)
    sources = [dict(USER_DATA[0], kind="user_decision")]
    v = validate(p, sources=sources)
    assert not v["ready"] and "decision_is_not_fact_evidence" in {e["code"] for e in v["errors"]}
    assert not wiki.writes


def test_product_cannot_hide_behind_general_document_kind(wiki):
    p = prepare(wiki, product=None)
    v = validate(p)
    assert v["outcome"] == "needs_user_input"
    assert any(q["code"] == "product_identity_required" for q in v["questions"])


@pytest.mark.parametrize("namespace", [6, 10, 14, 118])
def test_only_main_namespace_can_be_published(wiki, namespace):
    wiki.pages["문서"] = PageSnapshot("문서", False, None, None, "", "url", namespace=namespace)
    with pytest.raises(ValueError, match="main_namespace"):
        prepare(wiki, title="문서", product=None)


def test_wiki_title_normalization_keeps_the_prepared_target(wiki):
    wiki.pages["be quiet!_SFX  Power"] = PageSnapshot(
        "Be quiet! SFX Power", False, None, None, "", "url", namespace=0
    )
    p = prepare(wiki, title="be quiet!_SFX  Power", product=None)
    assert p["page_title"] == "Be quiet! SFX Power"
    wiki.pages["be quiet! SFX Power"] = wiki.pages["be quiet!_SFX  Power"]
    result = pipeline.validate(
        PRINCIPAL, {}, "be quiet! SFX Power", BODY, preparation_id=p["preparation_id"]
    )
    assert result["preparation_id"] == p["preparation_id"]


@pytest.mark.parametrize("canonical", ["Be Quiet Sfx Power", "다른 문서"])
def test_title_comparison_still_rejects_another_page(wiki, canonical):
    wiki.pages["be quiet SFX Power"] = PageSnapshot(canonical, False, None, None, "", "url")
    with pytest.raises(ValueError, match="main_namespace"):
        prepare(wiki, title="be quiet SFX Power", product=None)


def test_revision_changes_during_question_wait_are_rechecked(wiki):
    p = prepare(wiki, title="조립 안내", product=None)
    v = validate(p, BODY)
    wiki.pages["조립 안내"] = PageSnapshot("조립 안내", True, 80, "t", "다른 편집", "url")
    result = submit(p, v, BODY)
    assert result["error_code"] == "wiki_revision_conflict" and not result["published"]
    assert wiki.writes == [] and counts()["publication_targets"] == 0


def test_mode_and_account_bindings_cannot_change(wiki):
    p = prepare(wiki)
    with pytest.raises(ValueError, match="immutable_execution_contract"):
        prepare(wiki, mode="draft")
    with pytest.raises(ValueError, match="immutable_execution_contract"):
        asyncio.run(
            pipeline.submit(PRINCIPAL, {}, p["preparation_id"], "draft", "a", CPU_TEXT, "x")
        )
    with pytest.raises(AppError, match="document_preparation_not_owned"):
        ledger.preparation(replace(PRINCIPAL, account_id="other"), p["preparation_id"])
    with pytest.raises(AppError, match="document_preparation_not_owned"):
        pipeline.read_submission(replace(PRINCIPAL, wiki_id="other"), p["preparation_id"], "x")


def test_lost_response_recovers_real_revision_without_second_write(wiki):
    p = prepare(wiki)
    v = validate(p)
    wiki.fail_after_write = True
    done = submit(p, v)
    assert done["published"] and done["already"] and len(wiki.writes) == 1
    assert submit(p, v)["published"] and len(wiki.writes) == 1


def test_uncertain_submission_blocks_new_candidate_and_recovers_same_key(wiki, monkeypatch):
    p = prepare(wiki)
    v = validate(p)
    real_find = pipeline.find_published_revision
    wiki.fail_after_write = True
    monkeypatch.setattr(pipeline, "find_published_revision", lambda *a, **kw: None)
    held = submit(p, v)
    assert held["outcome"] == "uncertain" and counts()["publication_targets"] == 1
    with pytest.raises(ValueError, match="previous_submission_unresolved"):
        submit(p, v, CPU_TEXT + "changed", key="new")
    monkeypatch.setattr(pipeline, "find_published_revision", real_find)
    done = submit(p, v)
    assert done["published"] and len(wiki.writes) == 1
    assert counts()["publication_targets"] == 0


def test_recovery_rejects_unrelated_author_marker_parent_and_hash(wiki):
    p = prepare(wiki)
    v = validate(p)
    row = ledger.register(p, "k", dict(input="x"))
    attempt = ledger.claim(p, row, v, PRINCIPAL)
    wiki.write(
        p["page_title"],
        v["wikitext"],
        0,
        summary="unrelated [SFFWiki wrong]",
        wiki_username="alice",
    )
    assert pipeline._reconcile(p, row, v, attempt, {}) is None
    wiki.revisions[0]["comment"] = f"[SFFWiki {attempt['attempt_id']}]"
    wiki.revisions[0]["userid"] = 999
    assert pipeline._reconcile(p, row, v, attempt, {}) is None
    wiki.revisions[0]["userid"] = PRINCIPAL.user_id
    wiki.revisions[0]["parentid"] = 88
    assert pipeline._reconcile(p, row, v, attempt, {}) is None


def test_permission_denial_is_not_draft_success(wiki, monkeypatch):
    def deny(*a, **kw):
        raise WikiPermissionError("denied")

    monkeypatch.setattr(publication_engine, "create_page", deny)
    p = prepare(wiki)
    result = submit(p, validate(p))
    assert result["outcome"] == "permission_denied" and not result["published"]
    assert counts()["drafts"] == counts()["publication_targets"] == 0


def test_tool_scope_denial_prevents_all_submission_storage(wiki, monkeypatch):
    def denied():
        raise PermissionError("wiki:write required")

    patch_tool_dependency(monkeypatch, "_write_session", denied)
    result = asyncio.run(_fn("submit_document")("not-owned", "publish", "k", BODY, "hash"))
    assert result["outcome"] == "permission_denied" and not wiki.writes
    assert counts()["document_submissions"] == 0


@pytest.mark.parametrize("channel,form", [(False, True), (True, False), (None, None)])
def test_elicitation_unsupported_falls_back_to_conversation_without_write(
    wiki, monkeypatch, channel, form
):
    p = prepare(wiki, product=None)
    v = validate(p)
    monkeypatch.setattr(
        pipeline.publication,
        "capabilities",
        lambda ctx: dict(elicitation_form=form, backchannel=channel),
    )

    class Ctx:
        async def elicit(self, *a):
            pytest.fail("unsupported channel must not be called")

    result = asyncio.run(pipeline.questions(v, Ctx(), use_elicitation=True))
    assert result["outcome"] == "needs_user_input" and result["question_channel"] == "conversation"
    assert wiki.writes == [] and counts()["publication_targets"] == 0


@pytest.mark.parametrize("action", ["accept", "decline", "cancel", "timeout", "no_backchannel"])
def test_elicitation_content_answers_never_publish(wiki, monkeypatch, action):
    p = prepare(wiki, product=None)
    v = validate(p)
    monkeypatch.setattr(
        pipeline.publication,
        "capabilities",
        lambda ctx: dict(elicitation_form=True, backchannel=True),
    )

    class Ctx:
        async def elicit(self, *a):
            assert counts()["publication_targets"] == 0
            if action == "timeout":
                raise TimeoutError()
            if action == "no_backchannel":
                raise NoBackChannelError("elicitation/create")
            if action == "accept":
                return AcceptedElicitation(
                    data=pipeline.QuestionAnswer(answer="정확한 모델을 선택함")
                )
            return SimpleNamespace(action=action)

    result = asyncio.run(pipeline.questions(v, Ctx(), use_elicitation=True))
    expected = {"accept": "needs_revision", "decline": "user_declined", "cancel": "cancelled"}.get(
        action, "needs_user_input"
    )
    assert result["outcome"] == expected and not result["published"]
    assert wiki.writes == [] and counts()["drafts"] == 0


def test_legacy_and_web_claim_same_target_atomically(wiki):
    p = prepare(wiki)
    v = validate(p)
    draft = draft_store.save_draft(
        dict(
            owner="alice",
            page_title=p["page_title"],
            mode="new",
            template_name="CPU",
            wikitext=v["wikitext"],
            content_hash=v["content_hash"],
            base_revision_id=None,
            policy_version=v["policy_version"],
            schema_version=v["schema_version"],
            validation=dict(ok=True),
            refs={},
        )
    )
    approval = publication_store.issue_request(draft, PRINCIPAL, "host_action", "test")
    approval = publication_store.decide(approval["approval_id"], draft, PRINCIPAL, True)
    publication_attempts.claim(draft, PRINCIPAL, approval)
    with pytest.raises(ValueError, match="publication_in_progress"):
        submit(p, v)
    assert wiki.writes == []


def test_concurrent_same_submission_writes_once(wiki, monkeypatch):
    p = prepare(wiki)
    v = validate(p)
    entered, release = Event(), Event()

    def slow(*a, **kw):
        entered.set()
        assert release.wait(4)
        return wiki.create(*a, **kw)

    monkeypatch.setattr(publication_engine, "create_page", slow)

    async def exercise():
        args = (PRINCIPAL, {}, p["preparation_id"], "publish", "s1", CPU_TEXT, v["candidate_hash"])
        first = asyncio.create_task(pipeline.submit(*args, sources=USER_DATA))
        try:
            assert await asyncio.to_thread(entered.wait, 3)
            second = await pipeline.submit(*args, sources=USER_DATA)
            assert second["outcome"] == "publishing" and not second["published"]
        finally:
            release.set()
        return await first

    assert asyncio.run(exercise())["published"] and len(wiki.writes) == 1


def test_main_namespace_and_exact_title_are_verified_after_write(wiki, monkeypatch):
    def incorrect(*a, **kw):
        return PageSnapshot(
            "초안:Intel Core i5-12400", True, 5, "t", CPU_TEXT, "wrong", namespace=118
        )

    monkeypatch.setattr(publication_engine, "create_page", incorrect)
    p = prepare(wiki)
    result = submit(p, validate(p))
    assert not result["published"] and result["outcome"] == "uncertain"
    assert counts()["drafts"] == 0


def test_questions_include_choices_impacts_and_resume_ids(wiki):
    prepared = prepare(wiki, product=None)
    result = validate(prepared)
    question = result["questions"][0]
    assert question["decision_is_not_evidence"] is True
    assert question["resume"]["run_key"] == prepared["run_key"]
    assert question["resume"]["candidate_hash"] and question["resume"]["base_revision_id"] is None
    assert all(item["label"] and item["impact"] and item["effect"] for item in question["choices"])


def test_footnote_evidence_allows_review_without_inventing_a_url(wiki):
    text = "== 안내 ==\n첫 절차를 따른다. 둘째 확인을 마친다.<ref>사용자가 제공한 절차</ref>\n"
    sources = [
        dict(
            source_id="u1",
            kind="user_provided",
            evidence="사용자가 제공한 절차",
            targets=["infobox:없음"],
        )
    ]
    result = pipeline.validate(PRINCIPAL, {}, "조립 안내", text, sources=sources)
    assert result["ready"], result
    assert result["verification"]["server_source_verified"] is False
    assert "url" not in sources[0]


def test_style_warning_and_missing_photo_do_not_block(wiki):
    result = pipeline.validate(PRINCIPAL, {}, "조립 안내", BODY, sources=USER_DATA)
    assert result["ready"], result
    assert not {"short_section", "structure"} & {item["code"] for item in result["warnings"]}


def test_user_decision_does_not_authorize_an_unverified_image(wiki, monkeypatch):
    monkeypatch.setattr(
        candidates, "verify_wiki_file", lambda name: {"status": "missing", "filename": name}
    )
    text = CPU_TEXT.replace("}}", "|사진=Missing.png}}")
    sources = [dict(USER_DATA[0], kind="user_decision", evidence="이 사진을 쓰자")]
    result = validate(prepare(wiki), text, sources=sources)
    assert "image_not_verified" in {item["code"] for item in result["errors"]}
    assert not result["ready"] and not wiki.writes


def test_edit_preserves_existing_references_and_categories(wiki):
    original = BODY + "\n<ref>기존 출처</ref>\n[[분류:안내]]\n"
    wiki.pages["조립 안내"] = PageSnapshot(
        "조립 안내", True, 7, "t", original, "https://wiki.test/index.php/조립_안내"
    )
    prepared = prepare(wiki, title="조립 안내", product=None, run="edit-preserve")
    replacement = "== 안내 ==\n새 절차이다. 둘째 문장이다.\n"
    result = validate(prepared, replacement)
    assert "removed_existing_content" in {item["code"] for item in result["errors"]}
    assert not result["ready"] and not wiki.writes


def test_composite_units_configurations_and_skus_stay_split(wiki):
    unlabeled = "{{SSD|이름=Samsung 990 PRO|제조사=Samsung|읽기/쓰기 속도=3500/3000 MB/s}}\n== 개요 ==\n속도이다. 조건이다.\n"
    blocked = validate(
        prepare(
            wiki,
            title="Samsung 990 PRO",
            product=dict(category="ssd", manufacturer="Samsung", model="990 PRO"),
            run="ssd",
        ),
        unlabeled,
    )
    assert "composite_value_unresolved" in {item["code"] for item in blocked["errors"]}
    assert not blocked["ready"]

    labeled = unlabeled.replace("3500/3000 MB/s", "읽기 3500 MB/s / 쓰기 3000 MB/s")
    ready = validate(
        prepare(
            wiki,
            title="Samsung 990 PRO",
            product=dict(category="ssd", manufacturer="Samsung", model="990 PRO"),
            run="ssd-ok",
        ),
        labeled,
    )
    assert ready["ready"], ready
    stored = _projection(ready["wikitext"])["fields"]
    assert stored["read_speed"]["value"] == 3500 and stored["write_speed"]["value"] == 3000

    case = (
        "{{Case|이름=Example SFF|제조사=Example|사이즈=200 × 300 × 400 mm (W×D×H)"
        "|CPU 높이=기본 (측판 장착): 최대 70 mm; 수냉 (상단): 최대 55 mm}}\n== 개요 ==\n구성이다. 조건이다.\n"
    )
    identity = dict(category="case", manufacturer="Example", model="SFF")
    parsed = validate(prepare(wiki, title="Example SFF", product=identity, run="case"), case)
    assert parsed["ready"], parsed
    configs = _projection(parsed["wikitext"])["configurations"]
    assert {item["condition"] for item in configs} == {"측판 장착", "상단"}
    assert {item["fields"]["cpu_cooler_max_height"]["value"] for item in configs} == {70, 55}

    merged = case.replace("기본 (측판 장착): 최대 70 mm; 수냉 (상단): 최대 55 mm", "최대 70/55 mm")
    rejected = validate(
        prepare(wiki, title="Example SFF", product=identity, run="case-bad"), merged
    )
    assert not rejected["ready"]
    assert "composite_value_unresolved" in {
        item["code"] for item in rejected["errors"]
    } or "configuration_scope_required" in {item["code"] for item in rejected["errors"]}

    bare = "{{CPU|이름=Intel Core i5-12400|제조사=Intel|TDP=65/125 W|소켓 규격=LGA1700|코어/스레드=6 / 12}}\n== 개요 ==\n전력이다. 조건이다.\n"
    power = validate(prepare(wiki, run="tdp"), bare)
    assert not power["ready"]
    assert "unparsed_infobox_value" in {item["code"] for item in power["errors"]}

    skus = json.dumps(
        [
            {"sku": "F5-16", "capacity_gb": 16, "option": "16GB"},
            {"sku": "F5-32", "capacity_gb": 32, "option": "32GB"},
        ],
        ensure_ascii=False,
    )
    ram = (
        "{{DRAM|이름=G.SKILL Flare X5|제조사=G.SKILL|메모리 규격=DDR5|SKU 사양="
        + skus
        + "}}\n== 개요 ==\n조합이다. 둘이다.\n"
    )
    ram_id = dict(category="ram", manufacturer="G.SKILL", model="Flare X5")
    recorded = validate(prepare(wiki, title="G.SKILL Flare X5", product=ram_id, run="ram"), ram)
    assert recorded["ready"], recorded
    assert [
        (item["sku"], item["capacity_gb"]) for item in _projection(recorded["wikitext"])["skus"]
    ] == [
        ("F5-16", 16),
        ("F5-32", 32),
    ]
    collapsed = ram.replace(skus, "32 GB")
    invalid = validate(
        prepare(wiki, title="G.SKILL Flare X5", product=ram_id, run="ram-bad"), collapsed
    )
    assert "invalid_skus" in {item["code"] for item in invalid["errors"]}


def test_wiki_outage_is_blocked_and_confirmed_is_not_an_input(wiki, monkeypatch):
    def down(*args, **kwargs):
        raise WikiApiError("down", code="maxlag")

    monkeypatch.setattr(pipeline, "get_page_snapshot", down)
    from tests.support.legacy_mcp import mcp

    result = asyncio.run(
        tool_definition(mcp, "prepare_document").run(
            {"page_title": "조립 안내", "run_key": "outage", "publication_intent": "publish"},
            context=None,
        )
    )
    assert (
        result["outcome"] == "blocked"
        and counts()["drafts"] == counts()["document_submissions"] == 0
    )
    assert "confirmed" not in tool_definition(mcp, "submit_document").parameters["properties"]


def test_web_publish_claim_blocks_a_legacy_draft_of_the_same_page(wiki, monkeypatch):
    prepared = prepare(wiki)
    checked = validate(prepared)
    monkeypatch.setattr(pipeline, "find_published_revision", lambda *args, **kwargs: None)
    wiki.fail_after_write = True
    held = submit(prepared, checked)
    assert held["outcome"] == "uncertain"
    draft = draft_store.save_draft(
        dict(
            owner="alice",
            page_title=prepared["page_title"],
            mode="new",
            template_name="CPU",
            wikitext=checked["wikitext"],
            content_hash=checked["content_hash"],
            base_revision_id=None,
            policy_version=checked["policy_version"],
            schema_version=checked["schema_version"],
            validation=dict(ok=True),
            refs={},
        )
    )
    approval = publication_store.issue_request(draft, PRINCIPAL, "host_action", "test")
    approval = publication_store.decide(approval["approval_id"], draft, PRINCIPAL, True)
    with pytest.raises(ValueError, match="publication_in_progress"):
        publication_attempts.claim(draft, PRINCIPAL, approval)
    assert len(wiki.writes) == 1


def test_submission_ledger_is_absent_from_draft_listing(wiki):
    from app.drafts.listing import list_drafts

    prepared = prepare(wiki, title="조립 안내", product=None)
    checked = validate(prepared, BODY)
    submit(prepared, checked, BODY)
    listed = list_drafts(PRINCIPAL, {})
    assert listed["drafts"] == []
    assert counts()["document_submissions"] == 1


def test_all_web_probes_and_annotations_use_real_registered_tools(wiki):
    from tests.support.legacy_mcp import mcp

    calls = {
        "prepare_document": dict(page_title="", run_key="", publication_intent="publish"),
        "validate_document": dict(page_title="", wikitext=""),
        "submit_document": dict(
            preparation_id="",
            mode="publish",
            idempotency_key="",
            wikitext="",
            expected_candidate_hash="",
        ),
        "get_document_submission": dict(preparation_id="", idempotency_key=""),
    }
    responses = []
    for name, args in calls.items():
        tool = tool_definition(mcp, name)
        result = asyncio.run(tool.run(dict(args, capability_probe=True), context=None))
        responses.append(result)
    assert all(r["callable"] and not r["published"] and not r["saved"] for r in responses)
    assert len({r["tool_contract_hash"] for r in responses}) == 1
    assert tool_definition(mcp, "submit_document").annotations.read_only_hint is False
    assert tool_definition(mcp, "validate_document").annotations.read_only_hint is True
    assert counts()["document_submissions"] == 0 and not wiki.writes


def test_render_check_passes_when_the_infobox_values_are_visible(wiki, monkeypatch):
    html = "<table><tr><td>Intel Core i5-12400</td><td>Intel</td><td>6 코어 / 12 스레드</td><td>LGA1700</td></tr></table>"
    result = rendered(wiki, monkeypatch, dict(rendered_html=html, parse_warnings=[]))
    assert result["render_check"]["status"] == "ok"


def test_render_problems_warn_and_never_block(wiki, monkeypatch):
    html = "<table><tr><td>Intel Core i5-12400</td></tr></table>"
    result = rendered(wiki, monkeypatch, dict(rendered_html=html, parse_warnings=["loop"]))
    assert result["render_check"]["status"] == "warnings"
    assert "소켓 규격" in result["render_check"]["missing_values"]
    assert "render_check_warning" in {item["code"] for item in result["warnings"]}
    assert "render_check_warning" not in {item["code"] for item in result["errors"]}


def test_empty_preview_is_not_checked(wiki, monkeypatch):
    result = rendered(wiki, monkeypatch, dict(rendered_html=""))
    assert result["render_check"]["status"] == "not_checked"

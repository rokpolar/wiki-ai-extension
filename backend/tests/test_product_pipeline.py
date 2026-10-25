"""Integrated Work submissions: real storage/validation/publication, fake wiki transport."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest

from app.collection import queue, work
from app.integrations.mediawiki.revisions import PageSnapshot
from app.plugin import product_pipeline as pipeline
from app.plugin import publication, store
from app.products.contract import example_record, record_schema
from app.products.record import normalize_record
from tests.test_policy_drafts import _draft_env, _fn, _Wiki
from tests.test_record_contract import case_record

BODY = "== 개요 ==\n소형 케이스이다.\n== 상세 ==\n공식 부피는 11.5 L이다.<ref>https://maker.example/sg13</ref>\n== 각주 ==\n<references />"
EVIDENCE = [
    {
        "source_ids": ["s1"],
        "evidence": "Compared the model and 11.5 L volume with the official specifications.",
    }
]


def configure(monkeypatch, *, exists=False):
    wiki = _Wiki(
        PageSnapshot(
            "SilverStone SG13",
            exists,
            5 if exists else None,
            "t",
            "{{Case|이름=SilverStone SG13}}\n" + BODY if exists else "",
            "u",
        )
    )
    _draft_env(monkeypatch, wiki)
    monkeypatch.setattr(pipeline, "get_page_snapshot", wiki.snapshot)
    monkeypatch.setattr(
        pipeline,
        "find_product_pages",
        lambda **kw: {
            "exact_match": {"page_title": wiki.page.page_title} if exists else None,
            "probable_matches": [],
            "search_complete": True,
            "match_status": "candidate_found" if exists else "no_match",
        },
    )
    return wiki


def prepare():
    return _fn("prepare_product")("case", "SilverStone", "SG13", "test-run")


def submit(p, mode="draft", **overrides):
    record = case_record()
    record["fields"]["volume_method"] = {"value": "manufacturer_stated"}
    args = dict(
        preparation_id=p["preparation_id"],
        mode=mode,
        idempotency_key="submission",
        record=record,
        body_wikitext=BODY,
        source_review=EVIDENCE,
    )
    return asyncio.run(_fn("submit_product")(**{**args, **overrides}))


def test_two_calls_finish_private_draft_and_retry_without_more_saves(monkeypatch):
    wiki = configure(monkeypatch)
    p = prepare()
    assert p["prepared"] and p["contract_included"] and p["profile"]["username"] == "alice"
    targets = p["schema"]["categories"]["case"]["infobox_research"]["targets"]
    assert "재질" in {row["param"] for row in targets}  # Optional specs are research targets too.
    assert "infobox_research" in {rule["id"] for rule in p["policy"]["rules"]}
    assert prepare()["preparation_id"] == p["preparation_id"]
    assert "schema" not in prepare() and "policy" not in prepare()
    result = submit(p)
    assert result["outcome"] == "draft_reported", result
    receipt = result["receipt"]
    assert receipt["product_id"] == p["product_id"]
    assert receipt["account_id"] == p["account_id"]
    assert receipt["wiki_id"] == p["wiki_id"]
    assert receipt["policy_hash"] == p["policy_hash"]
    assert receipt["schema_hash"] == p["schema_hash"]
    assert len(receipt["request_hash"]) == 64
    assert _fn("get_product_submission")(p["preparation_id"], "submission")["receipt"] == receipt
    assert result["item"]["state"] == "awaiting_approval"
    assert result["item"]["lease_owner"] is None
    assert result["preview"]["validation"]["warnings"]
    assert wiki.saved == []
    assert submit(p)["already"]
    with store.connect() as conn:
        assert conn.execute("SELECT count(*) FROM drafts").fetchone()[0] == 1
        assert conn.execute("SELECT count(*) FROM product_records").fetchone()[0] == 1
    changed = submit(p, body_wikitext=BODY + "changed")
    assert changed["error_code"] == "idempotency_conflict"


def test_publish_uses_host_action_without_additional_elicitation(monkeypatch):
    wiki = configure(monkeypatch)

    async def forbidden(*args, **kwargs):
        raise AssertionError("legacy approval path was invoked")

    monkeypatch.setattr(publication, "fallback", forbidden)
    p = prepare()
    result = submit(p, "publish")
    assert result["published"] and result["outcome"] == "published", result
    assert result["published_revision_id"] == 11
    assert result["approval_channel"] == "host_action"
    assert result["item"]["state"] == "published"
    assert len(wiki.saved) == 1
    assert submit(p, "publish")["published"]
    assert len(wiki.saved) == 1


def test_draft_can_be_published_later_without_recreating_it(monkeypatch):
    wiki = configure(monkeypatch)
    p = prepare()
    first = submit(p)
    # A later publication prepares the current saved Record/Draft first.
    p = _fn("prepare_product")("case", "SilverStone", "SG13", "later-publish-run")
    result = submit(
        p,
        "publish",
        record=None,
        body_wikitext="",
        draft_id=first["draft_id"],
        idempotency_key="publish-saved",
    )
    assert result["published"], result
    assert result["draft_id"] == first["draft_id"]
    assert len(wiki.saved) == 1


def test_successful_alternate_official_read_preserves_failed_fetch_metadata():
    record = case_record()
    record["sources"][0].update(
        read_status="failed",
        alternate_read={
            "method": "browser",
            "tool": "web.run",
            "evidence": "The model-specific official specifications state 11.5 L.",
        },
    )
    result = normalize_record(record)
    assert result["ok"], result
    source = result["normalized_record"]["sources"][0]
    assert source["read_status"] == "client_reported" and source["failed_read_status"] == "failed"
    record["sources"][0].pop("alternate_read")
    assert not normalize_record(record)["ok"]


def test_changed_revision_blocks_before_record_or_draft_save(monkeypatch):
    wiki = configure(monkeypatch)
    p = prepare()
    wiki.page = PageSnapshot("SilverStone SG13", True, 8, "t", "human edit", "u")
    result = submit(p, "publish")
    assert result["error_code"] == "wiki_revision_conflict"
    assert store.product_drafts(p["product"]["product_id"], "alice") == []
    assert store.get_product_record(p["product"]["product_id"], "alice") is None
    assert not wiki.saved


def test_expired_or_reassigned_lease_cannot_save(monkeypatch):
    configure(monkeypatch)
    p = prepare()
    with store.connect() as conn:
        conn.execute("UPDATE work_items SET lease_expires_at=0")
    work.start("alice", "other-run")
    result = submit(p)
    assert result["outcome"] == "review"
    assert store.get_product_record(p["product"]["product_id"], "alice") is None


def test_wrong_identity_and_unsourced_core_facts_block(monkeypatch):
    wiki = configure(monkeypatch)
    p = prepare()
    assert (
        submit(p, record={**case_record(), "model": "Different"})["error_code"]
        == "product_identity_conflict"
    )
    record = case_record()
    record["fields"]["volume"].pop("source_ids")
    result = submit(p, record=record, idempotency_key="bad-source")
    assert not result["saved"] and result["errors"]
    assert not wiki.saved


def test_failed_record_save_does_not_advance_the_work_item(monkeypatch):
    configure(monkeypatch)
    p = prepare()
    record = case_record()
    store.save_product_record(
        "alice", record, wiki_title=None, wiki_revision_id=None, infobox_hash=None
    )
    record["fields"]["volume"]["value"] = 12
    failed = _fn("save_product_record")(record, expected_record_hash="outdated")
    assert not failed["saved"] and failed["error_code"] == "record_version_conflict"
    assert work.context("alice", p["item_id"], p["run_id"])["item"]["state"] == "eligible"


def test_combined_official_review_accepts_sff_fit_without_separate_submission(monkeypatch):
    from app.plugin import workflow

    configure(monkeypatch)
    record = example_record("cpu_cooler")
    saved = _fn("save_product_record")(record)
    draft = _fn("save_wiki_draft")(
        page_title="Example Example Model",
        mode="new",
        template_name="CPU쿨러",
        fields=saved["infobox_fields"],
        body_wikitext=BODY,
        product_id=record["product_id"],
        record_hash=saved["record_hash"],
    )
    result = workflow.complete(
        "alice",
        record["product_id"],
        draft["draft_id"],
        saved["record_hash"],
        draft["content_hash"],
        source_review=[
            {
                "source_ids": ["s1"],
                "evidence": "Read the official specs using the browser after server fetch 429.",
                "sff_fit_evidence": "Official product description explicitly identifies it as a low-profile SFF cooler.",
            }
        ],
        wiki_cookies={},
    )
    assert result["outcome"] == "draft_reported", result
    assert result["server_source_verified"] is False


def test_compact_socket_lists_and_nullable_optional_warranty_region():
    from jsonschema import Draft202012Validator

    record = example_record("cpu_cooler")
    record["fields"]["sockets"] = {"items": ["AM4", "AM5"], "source_ids": ["s1"]}
    record["fields"]["warranty"] = {"years": 6, "region": None, "source_ids": ["s1"]}
    Draft202012Validator(record_schema("cpu_cooler")).validate(record)
    result = normalize_record(record)
    assert result["ok"], result
    assert result["normalized_record"]["fields"]["sockets"]["items"] == [
        {"value": "AM4"},
        {"value": "AM5"},
    ]
    assert result["infobox_fields"]["보증기간"] == "6년"
    record["fields"]["sockets"] = {"state": "unknown"}
    normalized = normalize_record(record)["normalized_record"]
    assert normalized["fields"]["sockets"] == {"state": "unknown"}
    assert normalize_record(normalized)["ok"]


def test_legacy_invalid_state_returns_allowed_next_states(monkeypatch):
    configure(monkeypatch)
    p = prepare()
    result = _fn("work_update_item")(p["item_id"], "record_saved", run_id=p["run_id"])
    assert not result["updated"]
    assert "sourced" in result["allowed_next_states"]


def test_submission_claim_is_serialized_and_bound_to_arguments(monkeypatch):
    configure(monkeypatch)
    p = prepare()
    token, _ = pipeline._claim(p["preparation_id"], "a", "one")
    assert token
    assert pipeline._claim(p["preparation_id"], "b", "two")[1]["outcome"] == "in_progress"
    with pytest.raises(ValueError, match="idempotency_conflict"):
        pipeline._claim(p["preparation_id"], "a", "different")


def test_prepare_unresolved_search_does_not_claim_queue(monkeypatch):
    configure(monkeypatch)
    monkeypatch.setattr(
        pipeline,
        "find_product_pages",
        lambda **kw: {"search_complete": False, "exact_match": None, "match_status": "incomplete"},
    )
    assert not prepare()["prepared"]
    assert queue.list_items() == []


def test_record_draft_and_preview_advance_state_without_manual_updates(monkeypatch):
    configure(monkeypatch)
    p = prepare()
    record = case_record()
    record["fields"]["volume_method"] = {"value": "manufacturer_stated"}
    saved = _fn("save_product_record")(record)
    assert work.context("alice", p["item_id"], p["run_id"])["item"]["state"] == "sourced"
    draft = _fn("save_wiki_draft")(
        page_title=p["page_title"],
        mode="new",
        template_name="Case",
        fields=saved["infobox_fields"],
        body_wikitext=BODY,
        product_id=record["product_id"],
        record_hash=saved["record_hash"],
    )
    item = work.context("alice", p["item_id"], p["run_id"])["item"]
    assert item["state"] == "drafted" and item["draft_id"] == draft["draft_id"]
    _fn("complete_product_draft")(
        record["product_id"],
        draft["draft_id"],
        saved["record_hash"],
        draft["content_hash"],
        EVIDENCE,
    )
    assert work.context("alice", p["item_id"], p["run_id"])["item"]["state"] == "validated"


@pytest.mark.parametrize("mode", ["draft", "publish"])
def test_lost_final_response_recovers_completed_evidence_without_more_writes(monkeypatch, mode):
    wiki = configure(monkeypatch)
    p = prepare()
    first = submit(p, mode)
    with store.connect() as conn:
        conn.execute("UPDATE product_submissions SET result_json=NULL")
        if mode == "publish":
            conn.execute("UPDATE work_items SET state='validated',lease_expires_at=0")
    resumed = submit(p, mode)
    assert resumed["outcome"] == first["outcome"], resumed
    assert resumed["draft_id"] == first["draft_id"]
    assert len(wiki.saved) == (1 if mode == "publish" else 0)


def test_uncertain_publication_recovers_exact_submission_and_blocks_new_draft(monkeypatch):
    from app.plugin import drafts

    wiki = configure(monkeypatch)
    calls = []

    def unavailable(*args, **kwargs):
        calls.append(1)
        raise ConnectionError("response lost before confirmation")

    monkeypatch.setattr(drafts, "create_page", unavailable)
    p = prepare()
    first = submit(p, "publish")
    assert not first["published"]
    second = submit(p, "publish")
    assert not second["published"] and second["draft_id"] == first["draft_id"]
    replacement = submit(p, "publish", idempotency_key="replacement", body_wikitext=BODY + "\nnew")
    assert replacement["error_code"] == "publication_in_progress"
    with store.connect() as conn:
        assert conn.execute("SELECT count(*) FROM drafts").fetchone()[0] == 1
    assert len(calls) == 1 and not wiki.saved


def test_real_permission_denial_never_completes_as_published(monkeypatch):
    from app.integrations.mediawiki.errors import WikiPermissionError
    from app.plugin import drafts

    configure(monkeypatch)

    def denied(*args, **kwargs):
        raise WikiPermissionError("protected page")

    monkeypatch.setattr(drafts, "create_page", denied)
    p = prepare()
    result = submit(p, "publish")
    assert not result["published"] and result["outcome"] == "permission_denied"
    assert work.context("alice", p["item_id"], p["run_id"])["item"]["state"] == "validated"
    assert store.get_publication(result["draft_id"]) is None


def test_revision_changes_after_preview_block_the_actual_publish(monkeypatch):
    from app.plugin import workflow

    wiki = configure(monkeypatch)
    original = workflow.complete

    def changed_after_preview(*args, **kwargs):
        result = original(*args, **kwargs)
        wiki.page = PageSnapshot("SilverStone SG13", True, 9, "t", "human edit", "u")
        return result

    monkeypatch.setattr(workflow, "complete", changed_after_preview)
    result = submit(prepare(), "publish")
    assert not result["published"] and result["error_code"] == "stale"
    assert not wiki.saved


@pytest.mark.parametrize("title", ["TestCPU쿨러", "TestCPU", "TestSSD", "TestHDD"])
def test_example_pages_do_not_become_exact_product_matches(monkeypatch, title):
    from app.products import search

    monkeypatch.setattr(search, "product_title_index", lambda: ([title], True, None))
    monkeypatch.setattr(search, "search_product_titles", lambda q: ([title], True))
    monkeypatch.setattr(
        search,
        "get_pages_wikitext",
        lambda names: {
            title: "{{CPU쿨러|이름=Noctua NH-L12S|제조사=Noctua|문서 상태=시험}}"
            if title.startswith("Test")
            else None
            for title in names
        },
    )
    result = search.find_product_pages(product_name="NH-L12S", manufacturer="Noctua")
    assert result["exact_match"] is None and not result["probable_matches"]
    assert result["excluded_example_titles"] == [title]
    assert result["match_status"] == "no_match" and result["search_complete"]
    assert not search.is_example_title("TestLab Pro")


def test_concurrent_integrated_submissions_write_only_once(monkeypatch):
    from app.plugin import saving

    wiki = configure(monkeypatch)
    p = prepare()
    entered, release = Event(), Event()
    original = saving.save_record

    def slow_save(*args, **kwargs):
        entered.set()
        assert release.wait(3)
        return original(*args, **kwargs)

    monkeypatch.setattr(saving, "save_record", slow_save)
    with ThreadPoolExecutor(max_workers=1) as pool:
        first = pool.submit(submit, p, "publish")
        try:
            assert entered.wait(2)
            second = submit(p, "publish")
            assert second["outcome"] == "in_progress"
        finally:
            release.set()
        assert first.result(timeout=4)["published"]
    assert len(wiki.saved) == 1


def test_auth_failure_and_account_switch_cannot_submit(monkeypatch):
    from app.plugin import tools
    from app.plugin.principal import DraftPrincipal

    configure(monkeypatch)
    p = prepare()
    monkeypatch.setattr(
        tools,
        "_draft_principal",
        lambda session: DraftPrincipal("alice", "other-wiki", 2, "other-account"),
    )
    assert submit(p)["outcome"] == "permission_denied"
    assert store.get_product_record(p["product"]["product_id"], "alice") is None
    monkeypatch.setattr(tools, "get_access_token", lambda: None)
    assert not prepare()["prepared"]
    assert submit(p)["outcome"] == "permission_denied"


def test_existing_page_can_publish_under_normal_wiki_permission(monkeypatch):
    from app.plugin import drafts

    wiki = configure(monkeypatch, exists=True)
    monkeypatch.setattr(drafts, "update_page", wiki.create)
    p = prepare()
    result = submit(p, "publish", full_wikitext="{{Case|이름=SilverStone SG13}}\n" + BODY)
    assert result["published"], result
    assert result["approval_channel"] == "host_action" and len(wiki.saved) == 1


@pytest.mark.parametrize("mode", ["draft", "publish"])
@pytest.mark.parametrize("full", ["", " \n\t"])
def test_existing_page_requires_full_text_before_saving_record_or_draft(monkeypatch, mode, full):
    wiki = configure(monkeypatch, exists=True)
    original = wiki.page.wikitext
    p = prepare()
    result = submit(p, mode, body_wikitext="== 추가 ==\n새 문단만 있다.", full_wikitext=full)
    assert result["error_code"] == "existing_product_requires_full_wikitext", result
    assert store.get_product_record(p["product_id"], "alice") is None
    assert store.product_drafts(p["product_id"], "alice") == []
    assert not wiki.saved and wiki.page.wikitext == original


def test_existing_page_full_text_preserves_unmodified_body_and_parameters(monkeypatch):
    from app.plugin import drafts

    wiki = configure(monkeypatch, exists=True)
    original = "{{Case|이름=SilverStone SG13|사용자 사양=보존}}\n" + BODY
    original += "\n== 기존 기록 ==\n편집자가 작성한 문장이다.\n[[분류:소형 케이스]]"
    wiki.page = PageSnapshot("SilverStone SG13", True, 5, "t", original, "u")
    monkeypatch.setattr(drafts, "update_page", wiki.create)
    p = prepare()
    result = submit(p, "publish", full_wikitext=original + "\n== 추가 ==\n새 문장이다.")
    assert result["published"], result
    assert "편집자가 작성한 문장이다." in wiki.page.wikitext
    assert "사용자 사양=보존" in wiki.page.wikitext
    assert "[[분류:소형 케이스]]" in wiki.page.wikitext


def test_same_condition_official_spec_conflict_blocks_integrated_publication(monkeypatch):
    wiki = configure(monkeypatch)
    p = prepare()
    record = case_record()
    record["source_conflicts"] = [
        {
            "field": "volume",
            "source_ids": ["s1"],
            "details": "Official specs disagree for the same model and condition.",
        }
    ]
    result = submit(p, "publish", record=record)
    assert not result["saved"]
    assert any(e["code"] == "official_spec_conflict" for e in result["errors"]), result
    assert not wiki.saved


def test_private_draft_can_be_enriched_without_revalidation_only(monkeypatch):
    wiki = configure(monkeypatch)
    first = submit(prepare())
    p = _fn("prepare_product")("case", "SilverStone", "SG13", "enrich-run")
    record = case_record()
    record["fields"]["volume_method"] = {"value": "manufacturer_stated"}
    record["fields"]["volume"]["value"] = 12
    body = BODY.replace("11.5", "12")
    result = submit(p, record=record, body_wikitext=body, idempotency_key="enrich")
    assert result["outcome"] == "draft_reported", result
    assert result["draft_id"] != first["draft_id"]
    assert result["content_hash"] != first["content_hash"]
    assert body in store.get_draft(result["draft_id"], "alice")["wikitext"]
    assert store.get_draft(first["draft_id"], "alice")
    assert result["item"]["state"] == "awaiting_approval"
    assert submit(p, record=record, body_wikitext=body, idempotency_key="enrich")["already"]
    assert not wiki.saved
    stale = submit(p, body_wikitext=BODY + "changed", idempotency_key="stale-edit")
    assert stale["error_code"] == "record_version_conflict"


def test_published_item_cannot_be_reopened_for_new_content(monkeypatch):
    configure(monkeypatch)
    submit(prepare(), "publish")
    p = _fn("prepare_product")("case", "SilverStone", "SG13", "after-publish")
    result = submit(p, body_wikitext=BODY + "changed", idempotency_key="changed")
    assert result["outcome"] == "review"
    assert work.context("alice", p["item_id"], p["run_id"])["item"]["state"] == "published"


def test_collection_intent_is_persisted_and_cannot_change(monkeypatch):
    configure(monkeypatch)
    p = _fn("prepare_product")(
        "case", "SilverStone", "SG13", "collection", publication_intent="publish"
    )
    assert p["publication_intent"] == "publish"
    restored = _fn("prepare_product")("case", "SilverStone", "SG13", "collection")
    assert restored["publication_intent"] == "publish"
    conflict = _fn("prepare_product")(
        "case", "SilverStone", "SG13", "collection", publication_intent="draft"
    )
    assert conflict["error_code"] == "collection_intent_conflict"
    assert submit(p, "draft")["error_code"] == "collection_intent_conflict"
    assert submit(p, "publish")["published"]


def test_product_lock_serializes_distinct_preparations(monkeypatch):
    configure(monkeypatch)
    first = submit(prepare())
    a = _fn("prepare_product")("case", "SilverStone", "SG13", "editor-a")
    b = _fn("prepare_product")("case", "SilverStone", "SG13", "editor-b")
    assert a["preparation_id"] != b["preparation_id"]
    token, _ = pipeline._claim(a["preparation_id"], "write", "a")
    blocked = pipeline._claim(b["preparation_id"], "write", "b")[1]
    assert blocked["error_code"] == "product_submission_in_progress"
    pipeline._release(a["preparation_id"], "write", token, None)
    token, _ = pipeline._claim(b["preparation_id"], "write", "b")
    assert token
    assert store.get_draft(first["draft_id"], "alice")


def test_research_is_retained_on_wiki_revision_failure(monkeypatch):
    from app.collection import dataset

    wiki = configure(monkeypatch)
    p = prepare()
    wiki.page = PageSnapshot("SilverStone SG13", True, 8, "t", "human edit", "u")
    result = submit(p, "publish")
    assert result["error_code"] == "wiki_revision_conflict"
    assert result["data_saved"]
    rows = dataset.export_rows("alice")
    assert rows["products"] and rows["sources"] and rows["body"]
    assert not wiki.saved


def test_retailer_only_can_publish_and_missing_photo_queues_backfill(monkeypatch):
    from app.collection import dataset

    configure(monkeypatch)
    record = case_record()
    record["sources"][0]["kind"] = "retailer"
    result = submit(prepare(), "publish", record=record)
    assert result["published"], result
    assert result["content_action"] == "created"
    assert not result["photo"]["included"]
    assert dataset.photo_backfill("alice")


def test_authorized_collection_can_enrich_published_page(monkeypatch):
    from app.plugin import drafts

    wiki = configure(monkeypatch)
    first = submit(prepare(), "publish")
    monkeypatch.setattr(drafts, "update_page", wiki.create)
    p = _fn("prepare_product")(
        "case", "SilverStone", "SG13", "collection-update", publication_intent="publish"
    )
    result = submit(
        p,
        "publish",
        full_wikitext=wiki.page.wikitext + "\n추가 설명이다.",
        idempotency_key="update",
    )
    assert result["published"], result
    assert result["content_action"] == "enriched"
    assert result["content_hash"] != first["content_hash"]


def test_representative_photo_is_included_and_verified(monkeypatch):
    from app.collection import dataset
    from app.integrations import mediawiki
    from app.integrations.mediawiki import fileinfo

    configure(monkeypatch)
    monkeypatch.setattr(
        mediawiki, "get_template_data", lambda name: {"params": {"이름": {}, "사진": {}}}
    )
    monkeypatch.setattr(
        fileinfo, "verify_wiki_file", lambda filename: {"status": "verified", "filename": filename}
    )
    result = submit(prepare(), "publish", representative_image_filename="SG13.jpg")
    assert result["published"], result
    assert result["photo"]["included"] and result["photo"]["verified"]
    assert "|사진=SG13.jpg" in store.get_draft(result["draft_id"], "alice")["wikitext"]
    assert not dataset.photo_backfill("alice")


def test_photo_verification_failure_cannot_erase_successful_publication(monkeypatch, caplog):
    from app.collection import dataset
    from app.integrations.mediawiki import fileinfo

    configure(monkeypatch)

    def fail(filename):
        raise ConnectionError("image service down")

    monkeypatch.setattr(fileinfo, "verify_wiki_file", fail)
    result = submit(prepare(), "publish", representative_image_filename="Unavailable.jpg")
    assert result["published"], result
    assert dataset.photo_backfill("alice")
    assert "Representative image verification unavailable" in caplog.text


def test_unexpected_photo_error_is_logged_without_blocking_publication(monkeypatch, caplog):
    from app.integrations.mediawiki import fileinfo

    configure(monkeypatch)

    def broken(filename):
        raise TypeError("invalid image adapter result")

    monkeypatch.setattr(fileinfo, "verify_wiki_file", broken)
    result = submit(prepare(), "publish", representative_image_filename="Unavailable.jpg")
    assert result["published"], result
    assert "Unexpected representative image verification failure" in caplog.text
    assert any(row.exc_info and row.levelname == "ERROR" for row in caplog.records)


def test_stale_collection_edit_preserves_published_state(monkeypatch):
    wiki = configure(monkeypatch)
    submit(prepare(), "publish")
    p = _fn("prepare_product")(
        "case", "SilverStone", "SG13", "stale-collection", publication_intent="publish"
    )
    wiki.page = PageSnapshot("SilverStone SG13", True, 44, "t", "human edit", "u")
    result = submit(p, "publish", body_wikitext=BODY + "\n추가", idempotency_key="changed")
    assert result["error_code"] == "wiki_revision_conflict"
    assert work.context("alice", p["item_id"], p["run_id"])["item"]["state"] == "published"


def test_post_publication_photo_read_failure_preserves_revision(monkeypatch):
    from app.plugin import publication

    configure(monkeypatch)
    actual_publish = publication.publish

    async def publish_then_break(*a, **kw):
        result = await actual_publish(*a, **kw)

        def broken(*a, **kw):
            raise ConnectionError("verification read failed")

        monkeypatch.setattr(pipeline, "get_page_snapshot", broken)
        return result

    monkeypatch.setattr(publication, "publish", publish_then_break)
    result = submit(prepare(), "publish")
    assert result["published"] and result["published_revision_id"] > 0
    assert result["postprocess_error"] == "ConnectionError"

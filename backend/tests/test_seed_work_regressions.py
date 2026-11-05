"""Issue #10: reject wrong identities, unsafe recovery and stale completion evidence."""

import asyncio
import json
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app.collection import seed_work
from app.collection.seed_work import SeedManifest
from app.content.wikitext import generate_wikitext
from app.core.config import settings
from app.integrations.mediawiki.revisions import PageSnapshot
from app.plugin import drafts, publication, store, tools, workflow
from app.products.record import normalize_record
from tests.publication_helpers import record_publication
from tests.test_draft_publication import PRINCIPAL
from tests.test_policy_drafts import _draft_env, _fn, _Wiki
from tests.test_record_contract import case_record
from tests.test_seed_work import claim, manifest, ready_draft


def finish(item, record, draft, outcome="draft_reported"):
    return seed_work.complete(
        "alice",
        item["item_id"],
        item["lease_token"],
        outcome,
        record["product_id"],
        draft["draft_id"] if draft else "",
        "checked stored evidence",
    )


def unchanged(monkeypatch):
    record = case_record()
    text = generate_wikitext(
        "Case",
        normalize_record(record)["infobox_fields"],
        "== 개요 ==\n소형 케이스이다. 부피가 확인되었다.",
    )
    wiki = _Wiki(PageSnapshot("SilverStone SG13", True, 9, "t", text, "u"))
    _draft_env(monkeypatch, wiki)
    saved = _fn("save_product_record")(record=record, wiki_title=wiki.page.page_title)
    done = _fn("complete_product_draft")(
        product_id=record["product_id"],
        record_hash=saved["record_hash"],
        no_changes=True,
        wiki_revision_id=9,
        source_review=[{"source_ids": ["s1"], "evidence": "Compared current facts"}],
    )
    assert done["outcome"] == "done"
    return wiki, record, saved


def saved_edit(wiki, record, saved):
    return drafts.build_and_validate(
        owner="alice",
        page_title=wiki.page.page_title,
        mode="edit",
        wikitext=wiki.page.wikitext,
        template_name="Case",
        image_param=None,
        base_revision_id=9,
        base_wikitext=wiki.page.wikitext,
        templatedata=None,
        fields=saved["infobox_fields"],
        related=None,
        sources=record["sources"],
        image_refs=None,
        product_id=record["product_id"],
        record_hash=saved["record_hash"],
    )


def test_unicode_names_do_not_collapse_and_punctuation_duplicates_agree():
    value = manifest(2).model_dump()
    for p, maker in zip(value["products"], ("제조사하나", "제조사둘"), strict=True):
        p.update(manufacturer=maker, model="동일모델")
    assert len(SeedManifest.model_validate(value).products) == 2
    record = {
        "category": "case",
        "manufacturer": "제조사하나",
        "model": "SG13",
        "aliases": ["다른제품"],
    }
    assert not seed_work._identity_matches(record, value["products"][0])
    value = manifest(2).model_dump()
    value["products"][0]["model"] = "SG-13"
    value["products"][1]["model"] = "SG13"
    with pytest.raises(ValidationError, match="duplicate_seed_product"):
        SeedManifest.model_validate(value)


def test_split_hardware_revision_and_variant_are_checked_without_losing_decimal_version():
    seed = manifest().products[0].model_dump()
    record = {
        "category": "case",
        "manufacturer": "SilverStone",
        "model": "T1",
        "hardware_revision": "V2.1",
        "variant": "Black",
    }
    for model, expected in (
        ("T1 V2.1", True),
        ("T1", False),
        ("T1 V21", False),
        ("T1 V2.1 Black", True),
        ("T1 V2.1 White", False),
    ):
        assert seed_work._identity_matches(record, {**seed, "model": model}) is expected


@pytest.mark.parametrize("outcome", ["draft_reported", "review", "blocked"])
def test_every_outcome_rejects_other_product_identity(monkeypatch, outcome):
    _, record, draft = ready_draft(monkeypatch)
    source = manifest()
    source.products[0].model = "SG14"
    batch = seed_work.import_manifest("alice", source)["batch_id"]
    item = seed_work.start("alice", batch)["items"][0]
    with pytest.raises(ValueError, match="seed_identity_or_record_conflict"):
        finish(item, record, draft, outcome)
    assert seed_work.list_items("alice", batch)["items"][0]["draft_id"] is None


def test_matching_wiki_title_is_required_even_for_review(monkeypatch):
    _, record, draft = ready_draft(monkeypatch)
    source = manifest()
    source.products[0].wiki_match_title = "Different article"
    batch = seed_work.import_manifest("alice", source)["batch_id"]
    item = seed_work.start("alice", batch)["items"][0]
    with pytest.raises(ValueError, match="seed_identity_or_record_conflict"):
        finish(item, record, draft, "review")


def test_update_seed_cannot_be_closed_with_a_new_article_draft(monkeypatch):
    _, record, draft = ready_draft(monkeypatch)
    source = manifest()
    source.products[0].queue_action = "update_review"
    batch = seed_work.import_manifest("alice", source)["batch_id"]
    item = seed_work.start("alice", batch)["items"][0]
    with pytest.raises(ValueError, match="seed_queue_action_or_draft_state_conflict"):
        finish(item, record, draft)


def test_no_change_checkpoint_wins_over_a_previous_publication(monkeypatch):
    wiki, record, saved = unchanged(monkeypatch)
    draft = saved_edit(wiki, record, saved)
    record_publication(store.get_draft(draft["draft_id"], "alice"), 9, "test")
    assert workflow.status("alice", record["product_id"])["outcome"] == "done"


def test_pending_draft_wins_over_a_previous_no_change_checkpoint(monkeypatch):
    wiki, record, saved = unchanged(monkeypatch)
    draft = saved_edit(wiki, record, saved)
    status = workflow.status("alice", record["product_id"])
    assert status["outcome"] is None and status["draft_id"] == draft["draft_id"]
    source = manifest()
    source.products[0].queue_action = "update_review"
    batch = seed_work.import_manifest("alice", source)["batch_id"]
    item = seed_work.start("alice", batch)["items"][0]
    with pytest.raises(ValueError, match="seed_checkpoint_not_complete"):
        finish(item, record, None, "done")


def test_wiki_change_after_first_preview_is_detected(monkeypatch):
    wiki, record, draft = ready_draft(monkeypatch)
    _, (item,) = claim()
    original = workflow.status

    def changed(*args, **kwargs):
        result = original(*args, **kwargs)
        wiki.page = PageSnapshot("SilverStone SG13", True, 10, "t", "concurrent edit", "u")
        return result

    monkeypatch.setattr(workflow, "status", changed)
    with pytest.raises(ValueError, match="seed_wiki_revision_conflict"):
        finish(item, record, draft)


def test_local_completion_change_after_preview_is_detected(monkeypatch):
    _, record, draft = ready_draft(monkeypatch)
    _, (item,) = claim()
    original = workflow.status

    def changed(*args, **kwargs):
        result = original(*args, **kwargs)
        completion = store.get_completion(draft["draft_id"], "alice")
        completion["outcome"] = "review"
        store.save_completion(draft["draft_id"], "alice", completion)
        return result

    monkeypatch.setattr(workflow, "status", changed)
    with pytest.raises(ValueError, match="seed_checkpoint_changed"):
        finish(item, record, draft)


def test_done_with_draft_has_a_distinct_error():
    _, (item,) = claim()
    with pytest.raises(ValueError, match="seed_done_must_not_include_draft"):
        seed_work.complete(
            "alice", item["item_id"], item["lease_token"], "done", "p", "d", "checked"
        )


def test_listing_exposes_expiry_and_retry_without_checkpoint_is_honest():
    batch, (item,) = claim(now=1)
    listing = seed_work.list_items("alice", batch)
    blocked = listing["items"][0]
    assert listing["finished"] and listing["counts"] == {"blocked": 1}
    assert blocked["blocked_reason"] == "lease_expired"
    with pytest.raises(ValueError, match="seed_lease_expired"):
        seed_work.complete(
            "alice", item["item_id"], item["lease_token"], "review", reason="expired"
        )
    result = seed_work.retry(
        "alice", item["item_id"], blocked["updated_at"], True, "checked storage"
    )
    assert result["resume_from_saved_checkpoint"] is False
    assert result["resume"] is None


def test_retry_discards_wrong_legacy_checkpoint_ids(monkeypatch):
    _, record, draft = ready_draft(monkeypatch)
    source = manifest()
    source.products[0].model = "SG14"
    batch = seed_work.import_manifest("alice", source)["batch_id"]
    item = seed_work.start("alice", batch)["items"][0]
    detail = item["detail"]
    detail["result"] = {
        "product_id": record["product_id"],
        "draft_id": draft["draft_id"],
        "outcome": "review",
    }
    with store.connect() as conn:
        conn.execute(
            "UPDATE work_items SET state='blocked',draft_id=?,detail_json=? WHERE item_id=?",
            (draft["draft_id"], json.dumps(detail), item["item_id"]),
        )
    result = seed_work.retry(
        "alice", item["item_id"], item["updated_at"], True, "checked legacy result"
    )
    assert not result["resume_from_saved_checkpoint"]
    resumed = seed_work.start("alice", batch)["items"][0]
    assert resumed["draft_id"] is None and resumed["detail"]["resume"] is None


def test_import_adds_later_export_rows_and_reports_entire_batch():
    source = manifest(3)
    subset = SeedManifest.model_validate(
        {**source.model_dump(), "products": [source.products[2].model_dump()]}
    )
    first = seed_work.import_manifest("alice", subset)
    active = seed_work.start("alice", first["batch_id"])["items"][0]
    added = seed_work.import_manifest("alice", source)
    assert added["imported"] == 2 and added["reused"] == 1 and added["total"] == 3
    assert added["counts"] == {"discovered": 2, "researching": 1}
    assert (
        seed_work.list_items("alice", added["batch_id"])["items"][2]["item_id"] == active["item_id"]
    )


def test_import_rejects_a_different_export_account(monkeypatch):
    _draft_env(monkeypatch, _Wiki(PageSnapshot("", False, None, None, "", "")))
    with pytest.raises(ValueError, match="seed_account_mismatch"):
        _fn("work_import_seed")(manifest=manifest(), expected_account_id="other-account")
    with store.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM work_items").fetchone()[0] == 0


def test_max_attempts_stops_claims_and_explicit_retry(monkeypatch):
    monkeypatch.setattr(settings, "WORK_MAX_ATTEMPTS", 1)
    batch, (item,) = claim()
    seed_work.complete(
        "alice", item["item_id"], item["lease_token"], "review", reason="needs review"
    )
    blocked = seed_work.list_items("alice", batch)["items"][0]
    with pytest.raises(ValueError, match="seed_max_attempts"):
        seed_work.retry("alice", item["item_id"], blocked["updated_at"], True, "checked")
    # A stale discovered row must also respect the configured limit.
    with store.connect() as conn:
        conn.execute("UPDATE work_items SET state='discovered' WHERE item_id=?", (item["item_id"],))
    run = seed_work.start("alice", batch)
    assert not run["items"] and run["counts"] == {"blocked": 1} and run["finished"]


@pytest.mark.parametrize("consent", [None, "cancel", "retry"])
def test_mcp_retry_requires_live_consent_not_a_model_boolean(monkeypatch, consent):
    _, _, _ = ready_draft(monkeypatch)
    batch, (item,) = claim()
    seed_work.complete(
        "alice", item["item_id"], item["lease_token"], "review", reason="check saved state"
    )
    blocked = seed_work.list_items("alice", batch)["items"][0]

    class Context:
        async def elicit(self, message, schema):
            return SimpleNamespace(action="accept", data=schema(decision=consent))

    result = asyncio.run(
        _fn("work_retry_seed_item")(
            item["item_id"],
            blocked["updated_at"],
            True,
            "user inspected checkpoints",
            ctx=Context() if consent else None,
        )
    )
    assert result["requeued"] is (consent == "retry")


def test_seed_draft_cannot_consume_generic_scheduled_publish_grant(monkeypatch):
    wiki, _, draft = ready_draft(monkeypatch)
    claim()
    monkeypatch.setattr(settings, "WORK_MODE", "publish")
    store.create_preapproval(
        "alice", scope={"sources": ["publish:new"], "namespaces": [0]}, max_files=1, ttl_sec=3600
    )
    response = asyncio.run(
        publication.publish(PRINCIPAL, draft["draft_id"], draft["content_hash"], {})
    )
    assert not response["published"] and not wiki.saved
    assert store.consume_preapproval("alice", source="publish:new", namespace=0, count=1)


def test_seed_completion_and_legacy_listing_do_not_repeat_preview_bodies(monkeypatch):
    _, record, draft = ready_draft(monkeypatch)
    batch, (item,) = claim()
    result = finish(item, record, draft)
    assert result["item"]["detail"]["result"]["verification_scope"] == "wiki_snapshot"
    assert "preview" not in result["item"]["detail"]["result"]["checkpoint"]
    monkeypatch.setattr(
        tools, "_profile_identity", lambda session: tools._draft_principal(session).profile()
    )
    workflow_result = _fn("get_single_product_workflow")("case", product_id=record["product_id"])
    assert "publish_wiki_draft" not in workflow_result["checkpoint"]["next_actions"]
    with store.connect() as conn:
        row = conn.execute(
            "SELECT detail_json FROM work_items WHERE item_id=?", (item["item_id"],)
        ).fetchone()
        detail = json.loads(row["detail_json"])
        legacy = {"checkpoint": {"preview": {"diff": "legacy-preview-body" * 1000}}}
        detail["history"] = [{"result": legacy}]
        conn.execute(
            "UPDATE work_items SET detail_json=? WHERE item_id=?",
            (json.dumps(detail), item["item_id"]),
        )
    assert "legacy-preview-body" not in json.dumps(seed_work.list_items("alice", batch))

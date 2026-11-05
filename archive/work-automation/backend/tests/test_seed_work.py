"""Native Work: owner isolation, atomic claims, and actual private-draft checkpoints."""

import asyncio
import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor

import pytest
from pydantic import ValidationError

from app.collection import queue, seed_work
from app.collection.seed_work import SeedManifest
from app.content.wikitext import generate_wikitext
from app.core.config import settings
from app.integrations.mediawiki.revisions import PageSnapshot
from app.plugin import redaction, store
from app.plugin.main import mcp
from app.products.record import normalize_record
from app.storage import pipeline
from tests.test_plugin import _stub_tool_auth
from tests.test_policy_drafts import _draft_env, _fn, _Wiki
from tests.test_record_contract import case_record


def manifest(count=1):
    return SeedManifest.model_validate(
        {
            "version": 1,
            "source": {"filename": "seed.xlsx", "sha256": "a" * 64, "sheet": "Seed products"},
            "products": [
                {
                    "seed_id": f"seed:{'a' * 16}:{i+2}",
                    "source_row": i + 2,
                    "category": "case",
                    "manufacturer": "SilverStone",
                    "product_name": f"SG{13+i}",
                    "model": f"SG{13+i}",
                    "official_source_url": "https://maker.example/sg13",
                    "wiki_match_title": "",
                    "queue_action": "new_draft_candidate",
                }
                for i in range(count)
            ],
        }
    )


def claim(count=1, now=None):
    batch = seed_work.import_manifest("alice", manifest(count))["batch_id"]
    return batch, seed_work.start("alice", batch, now=now)["items"]


def ready_draft(monkeypatch):
    wiki = _Wiki(PageSnapshot("SilverStone SG13", False, None, None, "", "u"))
    _draft_env(monkeypatch, wiki)
    record = case_record()
    record["fields"]["volume_method"] = {"value": "manufacturer_stated"}
    saved = _fn("save_product_record")(record=record, idempotency_key="seed-record")
    draft = _fn("save_wiki_draft")(
        page_title="SilverStone SG13",
        mode="new",
        template_name="Case",
        fields=saved["infobox_fields"],
        body_wikitext="== 개요 ==\n소형 케이스이다. 부피가 확인되었다.<ref>https://maker.example/sg13</ref>\n== 각주 ==\n<references />",
        product_id=record["product_id"],
        record_hash=saved["record_hash"],
        sources=record["sources"],
        idempotency_key="seed-draft",
    )
    complete = _fn("complete_product_draft")(
        product_id=record["product_id"],
        draft_id=draft["draft_id"],
        record_hash=saved["record_hash"],
        content_hash=draft["content_hash"],
        source_review=[
            {
                "source_ids": ["s1"],
                "evidence": "Compared official model and volume",
                "scope": "claims",
            }
        ],
    )
    assert complete["outcome"] == "draft_reported", complete
    return wiki, record, draft


def test_import_is_idempotent_private_and_does_not_reset_claims():
    first = seed_work.import_manifest("alice", manifest(2))
    active = seed_work.start("alice", first["batch_id"], 1)["items"][0]
    repeated = seed_work.import_manifest("alice", manifest(2))
    assert repeated["imported"] == 0 and repeated["reused"] == 2
    assert seed_work.list_items("alice", first["batch_id"])["counts"] == {
        "researching": 1,
        "discovered": 1,
    }
    bob = seed_work.import_manifest("bob", manifest(2))
    assert bob["imported"] == 2
    assert active["item_id"] not in {
        r["item_id"] for r in seed_work.list_items("bob", bob["batch_id"])["items"]
    }
    with pytest.raises(ValueError, match="not_found"):
        seed_work.renew("bob", active["item_id"], active["lease_token"])
    changed = manifest(3)
    changed.products[1].model = "wrong model"
    changed.products = [changed.products[2], *changed.products[:2]]
    with pytest.raises(ValueError, match="conflict"):
        seed_work.import_manifest("alice", changed)
    assert seed_work.list_items("alice", first["batch_id"])["total"] == 2


def test_client_export_and_mcp_import_share_the_manifest_contract(monkeypatch):
    from pathlib import Path

    monkeypatch.syspath_prepend(str(Path(__file__).parents[2] / "mac-chat-runner"))
    from work_bundle import prepare

    value = manifest(2).model_dump()
    exported, _ = prepare(
        {
            "path": "/private/local/seed.xlsx",
            "sha256": value["source"]["sha256"],
            "sheet": "Seed products",
            "products": value["products"],
        }
    )
    assert SeedManifest.model_validate(exported).model_dump() == value


def test_hardware_versions_keep_distinct_seed_items():
    value = manifest(2).model_dump()
    for product, revision in zip(value["products"], ("V1", "V2"), strict=True):
        product.update(model=f"G200 {revision}", product_name=f"G200 {revision}")
    batch = seed_work.import_manifest("alice", SeedManifest.model_validate(value))["batch_id"]
    assert seed_work.list_items("alice", batch)["total"] == 2
    value["products"][1]["model"] = value["products"][0]["model"]
    with pytest.raises(ValidationError, match="duplicate"):
        SeedManifest.model_validate(value)


@pytest.mark.parametrize(
    "change",
    [
        {"seed_id": "invented"},
        {"category": "bad"},
        {"source_row": True},
        {"official_source_url": "http://user:password@maker.example"},
        {"publish": True},
    ],
)
def test_manifest_rejects_bad_scope_before_writes(change):
    value = manifest().model_dump()
    value["products"][0].update(change)
    with pytest.raises(ValidationError):
        SeedManifest.model_validate(value)
    with store.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM work_items").fetchone()[0] == 0


def test_atomic_claims_do_not_overlap_even_for_the_same_account():
    batch = seed_work.import_manifest("alice", manifest(8))["batch_id"]
    with ThreadPoolExecutor(max_workers=3) as pool:
        runs = list(pool.map(lambda _: seed_work.start("alice", batch, 100)["items"], range(3)))
    ids = [r["item_id"] for run in runs for r in run]
    assert sorted(map(len, runs)) == [2, 3, 3]
    assert len(ids) == len(set(ids)) == 8
    row_numbers = [[r["detail"]["seed"]["source_row"] for r in run] for run in runs]
    assert all(rows == sorted(rows) for rows in row_numbers)
    assert sorted(n for rows in row_numbers for n in rows) == list(range(2, 10))
    listing = seed_work.list_items("alice", batch, limit=3)
    assert listing["next_offset"] == 3 and listing["total"] == 8
    assert "lease_token" not in json.dumps(listing)
    with store.connect() as conn:
        hashes = [r[0] for r in conn.execute("SELECT lease_token_hash FROM work_items")]
    assert all(r["lease_token"] not in hashes for run in runs for r in run)


def test_gallery_tools_cannot_lease_list_or_transition_seed_rows():
    batch, items = claim()
    gallery = queue.enqueue("wiki:Other product")
    assert [r["item_id"] for r in queue.list_items()] == [gallery["item_id"]]
    assert [r["item_id"] for r in queue.lease("alice")] == [gallery["item_id"]]
    with pytest.raises(queue.QueueError, match="Seed"):
        queue.transition(items[0]["item_id"], "alice", "validated")
    assert seed_work.start("alice", batch)["items"] == []


def test_expired_leases_require_review_and_explicit_compare_and_retry():
    batch, items = claim(now=100)
    item = items[0]
    token = item["lease_token"]
    with pytest.raises(ValueError, match="lease"):
        seed_work.renew("alice", item["item_id"], "wrong", now=101)
    renewed = seed_work.renew("alice", item["item_id"], token, now=200)
    assert renewed["lease_expires_at"] > item["lease_expires_at"]
    expired_at = renewed["lease_expires_at"] + 1
    assert not seed_work.start("alice", batch, now=expired_at)["items"]
    blocked = seed_work.list_items("alice", batch)["items"][0]
    assert blocked["state"] == "blocked" and blocked["blocked_reason"] == "lease_expired"
    with pytest.raises(ValueError, match="explicit"):
        seed_work.retry("alice", item["item_id"], blocked["updated_at"])
    with pytest.raises(ValueError, match="conflict"):
        seed_work.retry("alice", item["item_id"], 0, True, "checked checkpoints")
    seed_work.retry("alice", item["item_id"], blocked["updated_at"], True, "checked checkpoints")
    next_item = seed_work.start("alice", batch)["items"][0]
    assert next_item["lease_token"] != token
    assert next_item["detail"]["history"][0]["reason"] == "lease_expired"


def test_one_review_item_does_not_block_other_pending_rows():
    batch, items = claim(5)
    seed_work.complete(
        "alice", items[0]["item_id"], items[0]["lease_token"], "review", reason="revision ambiguous"
    )
    next_run = seed_work.start("alice", batch)["items"]
    assert len(next_run) == 2
    assert seed_work.list_items("alice", batch)["counts"] == {"blocked": 1, "researching": 4}


def test_forged_success_and_publication_outcomes_are_not_accepted():
    batch, (item,) = claim()
    with pytest.raises(ValueError, match="checkpoint"):
        seed_work.complete(
            "alice",
            item["item_id"],
            item["lease_token"],
            "draft_reported",
            "invented",
            "invented-draft",
            "model says success",
        )
    with pytest.raises(ValueError, match="outcome"):
        seed_work.complete(
            "alice", item["item_id"], item["lease_token"], "published", reason="published"
        )
    assert seed_work.list_items("alice", batch)["counts"] == {"researching": 1}


def test_real_mcp_import_and_draft_completion_are_idempotent_without_publishing(monkeypatch):
    wiki, record, draft = ready_draft(monkeypatch)
    asyncio.run(
        mcp.call_tool(
            "work_import_seed",
            {
                "manifest": manifest().model_dump(),
                "expected_account_id": "test-account",
            },
        )
    )
    batch = "seed_" + "a" * 64
    item = _fn("work_start_seed_run")(batch_id=batch)["items"][0]
    args = dict(
        item_id=item["item_id"],
        lease_token=item["lease_token"],
        outcome="draft_reported",
        product_id=record["product_id"],
        draft_id=draft["draft_id"],
        reason="Actual saved preview checked",
    )
    response = _fn("work_complete_seed_item")(**args)
    assert response["accepted"] and response["item"]["state"] == "validated"
    assert _fn("work_complete_seed_item")(**args)["already"]
    with pytest.raises(ValueError, match="lease"):
        _fn("work_complete_seed_item")(**{**args, "reason": "changed result"})
    assert not _fn("work_start_seed_run")(batch_id=batch)["items"]
    assert _fn("work_list_seed_items")(batch_id=batch)["finished"]
    assert not wiki.saved
    assert store.get_publication(draft["draft_id"]) is None


def test_wrong_seed_identity_and_stale_preview_cannot_complete(monkeypatch):
    wiki, record, draft = ready_draft(monkeypatch)
    source = manifest()
    source.products[0].model = "SG14"
    batch = seed_work.import_manifest("alice", source)["batch_id"]
    item = seed_work.start("alice", batch)["items"][0]
    args = (
        "alice",
        item["item_id"],
        item["lease_token"],
        "draft_reported",
        record["product_id"],
        draft["draft_id"],
        "compared source",
    )
    with pytest.raises(ValueError, match="identity_or_record_conflict"):
        seed_work.complete(*args)
    wiki.page = PageSnapshot("SilverStone SG13", True, 9, "t", "someone created it", "u")
    with pytest.raises(ValueError, match="checkpoint_not_complete"):
        seed_work.complete(*args)


def test_done_needs_current_comparison_and_creates_no_draft(monkeypatch):
    record = case_record()
    text = generate_wikitext(
        "Case", normalize_record(record)["infobox_fields"], "== 개요 ==\n본문이다. 두 문장이다."
    )
    wiki = _Wiki(PageSnapshot("SilverStone SG13", True, 9, "t", text, "u"))
    _draft_env(monkeypatch, wiki)
    saved = _fn("save_product_record")(record=record, wiki_title="SilverStone SG13")
    source = manifest()
    source.products[0].queue_action = "update_review"
    source.products[0].wiki_match_title = "SilverStone SG13"
    batch = seed_work.import_manifest("alice", source)["batch_id"]
    (item,) = seed_work.start("alice", batch)["items"]
    args = (
        "alice",
        item["item_id"],
        item["lease_token"],
        "done",
        record["product_id"],
        "",
        "no new facts after comparison",
    )
    with pytest.raises(ValueError, match="checkpoint"):
        seed_work.complete(*args)
    _fn("complete_product_draft")(
        product_id=record["product_id"],
        record_hash=saved["record_hash"],
        no_changes=True,
        wiki_revision_id=9,
        source_review=[{"source_ids": ["s1"], "evidence": "Compared all current facts"}],
    )
    assert seed_work.complete(*args)["item"]["state"] == "done"
    assert seed_work.list_items("alice", batch)["finished"]
    assert not store.product_drafts(record["product_id"], "alice") and not wiki.saved


def test_completion_rechecks_record_after_preview_race(monkeypatch):
    _, record, draft = ready_draft(monkeypatch)
    _, (item,) = claim()
    original = seed_work.workflow.status

    def changed_during_preview(*args, **kwargs):
        result = original(*args, **kwargs)
        with store.connect() as conn:
            conn.execute(
                "UPDATE product_records SET wiki_revision_id=999 WHERE product_id=?",
                (record["product_id"],),
            )
        return result

    monkeypatch.setattr(seed_work.workflow, "status", changed_during_preview)
    with pytest.raises(ValueError, match="record_conflict"):
        seed_work.complete(
            "alice",
            item["item_id"],
            item["lease_token"],
            "draft_reported",
            record["product_id"],
            draft["draft_id"],
            "compared",
        )


def test_additive_work_migration_preserves_old_gallery_items(tmp_path, monkeypatch):
    path = tmp_path / "legacy.sqlite"
    with sqlite3.connect(path) as conn:
        conn.executescript(pipeline._SCHEMA)
        conn.execute(
            "INSERT INTO work_items (item_id,product_key,state,detail_json,created_at,updated_at) "
            "VALUES ('old','wiki:old','validated','{}',1,2)"
        )
    monkeypatch.setattr(settings, "PLUGIN_DB_PATH", str(path))
    with pipeline.connect() as conn:
        row = dict(conn.execute("SELECT * FROM work_items").fetchone())
    assert (row["item_id"], row["state"], row["updated_at"], row["workflow"]) == (
        "old",
        "validated",
        2,
        "gallery",
    )
    assert row["seed_owner"] is None and row["lease_token_hash"] is None


def test_seed_tokens_are_redacted_and_writes_require_oauth_write_scope(monkeypatch):
    token = "private-seed-lease"
    assert token not in json.dumps(
        redaction.mask({"lease_token": token, "lease_token_hash": token})
    )
    assert token not in redaction.redact_text('{"lease_token":"' + token)
    _stub_tool_auth(monkeypatch)
    from app.plugin import tools

    access = tools.get_access_token()
    access.scopes = ["wiki:read"]
    with pytest.raises(PermissionError, match="wiki:write"):
        _fn("work_import_seed")(manifest=manifest(), expected_account_id="a" * 64)

"""Hosted Work isolation, recovery and evidence-based completion without external writes."""

import json
import sqlite3
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

from app.collection import queue, work
from app.core.config import settings
from app.core.versions import EDITORIAL_POLICY_VERSION, PRODUCT_SCHEMA_VERSION
from app.plugin import store
from app.plugin.tools import WorkProduct
from app.products.record import normalize_record
from tests.publication_helpers import record_publication
from tests.test_draft_publication import prepared
from tests.test_policy_drafts import _fn
from tests.test_record_contract import case_record

PRODUCT = {"category": "case", "manufacturer": "SilverStone", "model": "SG13"}


def pending():
    return work.import_products("alice", [PRODUCT])["items"][0]


def test_import_is_idempotent_and_never_rewinds_progress():
    item = pending()
    run = work.start("alice", "one")
    queue.transition(item["item_id"], "alice", "eligible", run_id=run["run_id"])
    second = work.import_products("alice", [PRODUCT])
    assert second["created_count"] == 0
    assert second["items"][0]["item_id"] == item["item_id"]
    assert second["items"][0]["state"] == "eligible"
    with pytest.raises(queue.QueueError):
        work.import_products("bob", [PRODUCT])


def test_whole_import_rolls_back_when_later_product_belongs_to_another_account():
    pending()
    with pytest.raises(queue.QueueError):
        work.import_products("bob", [{**PRODUCT, "model": "New model"}, PRODUCT])
    assert len(queue.list_items()) == 1


def test_import_reuses_the_existing_canonical_record_id():
    record = case_record()
    record["product_id"] = "case:silverstone:legacy-sg13-id"
    store.save_product_record(
        "alice", record, wiki_title=None, wiki_revision_id=None, infobox_hash=None
    )
    item = pending()
    assert item["product_key"] == record["product_id"]
    run = work.start("alice", "canonical")
    assert run["items"][0]["detail"]["product"]["product_id"] == record["product_id"]


def test_ambiguous_existing_records_require_reconciliation():
    for identifier in ("first", "second"):
        record = {**case_record(), "product_id": identifier}
        store.save_product_record(
            "alice", record, wiki_title=None, wiki_revision_id=None, infobox_hash=None
        )
    with pytest.raises(queue.QueueError, match="여러 개"):
        pending()
    assert queue.list_items() == []


def test_import_cli_previews_without_creating_a_database(tmp_path):
    import os
    import subprocess
    import sys

    payload = tmp_path / "products.json"
    payload.write_text(json.dumps({"products": [PRODUCT]}))
    database = tmp_path / "cli.sqlite3"
    env = {**os.environ, "PLUGIN_DB_PATH": str(database)}
    command = [
        sys.executable,
        "-m",
        "app.cli.work_queue",
        "import-products",
        "--file",
        str(payload),
        "--owner",
        "alice",
    ]
    result = subprocess.run(command, env=env, capture_output=True, text=True, check=True)
    assert json.loads(result.stdout)["apply"] is False and not database.exists()
    applied = subprocess.run(
        command + ["--apply"], env=env, capture_output=True, text=True, check=True
    )
    assert json.loads(applied.stdout)["created_count"] == 1
    again = subprocess.run(
        command + ["--apply"], env=env, capture_output=True, text=True, check=True
    )
    assert json.loads(again.stdout)["created_count"] == 0


def test_same_start_key_claims_once_even_with_concurrent_retries():
    for model in ("SG13", "SG14", "SG15"):
        work.import_products("alice", [{**PRODUCT, "model": model}])
    with ThreadPoolExecutor(max_workers=3) as pool:
        runs = list(pool.map(lambda _: work.start("alice", "same", 1), range(3)))
    assert len({r["run_id"] for r in runs}) == 1
    assert len({r["items"][0]["item_id"] for r in runs}) == 1
    assert sum(not r["reused"] for r in runs) == 1
    assert sum(row["attempts"] for row in queue.list_items()) == 1


def test_explicit_product_scope_cannot_claim_unrelated_queue_items():
    pending()
    second = work.import_products("alice", [{**PRODUCT, "model": "SG14"}])["items"][0]
    selected = work.start("alice", "scoped", 1, [second["product_key"]])
    assert [i["item_id"] for i in selected["items"]] == [second["item_id"]]
    with pytest.raises(queue.QueueError):
        work.start("alice", "scoped", 1, ["case:silverstone:sg13"])
    with pytest.raises(queue.QueueError):
        work.start("alice", "empty", 1, [])


def test_two_runs_with_same_account_do_not_share_active_item():
    item = pending()
    run = work.start("alice", "first")
    assert work.start("alice", "second")["items"] == []
    assert queue.lease("alice") == []
    assert work.start("bob", "first")["items"] == []
    for owner, run_id in [("bob", run["run_id"]), ("alice", "other-run")]:
        with pytest.raises(queue.QueueError):
            work.context(owner, item["item_id"], run_id)
        with pytest.raises(queue.QueueError):
            work.renew(owner, item["item_id"], run_id)
    with pytest.raises(queue.QueueError):
        queue.transition(item["item_id"], "alice", "eligible")


def test_expired_run_cannot_renew_or_mutate_after_another_run_claims():
    item = pending()
    old = work.start("alice", "old")
    with store.connect() as conn:
        conn.execute("UPDATE work_items SET lease_expires_at=0")
    assert not work.context("alice", item["item_id"], old["run_id"])["lease_active"]
    with pytest.raises(queue.QueueError):
        work.renew("alice", item["item_id"], old["run_id"])
    new = work.start("alice", "new")
    assert new["items"][0]["item_id"] == item["item_id"]
    with pytest.raises(queue.QueueError):
        queue.transition(item["item_id"], "alice", "eligible", run_id=old["run_id"])
    assert work.renew("alice", item["item_id"], new["run_id"])["renewed"]


def completed_draft(monkeypatch):
    _, draft = prepared(monkeypatch)
    record = normalize_record(case_record())["normalized_record"]
    saved = store.save_product_record(
        "alice", record, wiki_title=None, wiki_revision_id=None, infobox_hash=None
    )
    with store.connect() as conn:
        conn.execute(
            "INSERT INTO draft_products VALUES (?,?,?,?)",
            (draft["draft_id"], "alice", record["product_id"], saved["record_hash"]),
        )
    completion = {
        "product_id": record["product_id"],
        "record_hash": saved["record_hash"],
        "content_hash": draft["content_hash"],
        "outcome": "draft_reported",
        "policy_version": EDITORIAL_POLICY_VERSION,
        "schema_version": PRODUCT_SCHEMA_VERSION,
    }
    store.save_completion(draft["draft_id"], "alice", completion)
    item = pending()
    run = work.start("alice", "complete")
    return item, run, draft, record, completion


def test_only_saved_preview_completion_settles_a_private_draft(monkeypatch):
    item, run, draft, _, _ = completed_draft(monkeypatch)
    context = work.context("alice", item["item_id"], run["run_id"])
    assert context["draft"] is None  # Attach immediately after the save response.
    for state in ("eligible", "sourced", "drafted"):
        queue.transition(
            item["item_id"], "alice", state, draft_id=draft["draft_id"], run_id=run["run_id"]
        )
    assert (
        work.context("alice", item["item_id"], run["run_id"])["completion"]["outcome"]
        == "draft_reported"
    )
    result = work.finish(
        "alice", item["item_id"], run["run_id"], "draft_reported", draft["draft_id"]
    )
    assert result["state"] == "awaiting_approval" and result["lease_owner"] is None
    assert (
        work.finish("alice", item["item_id"], run["run_id"], "draft_reported")["state"]
        == "awaiting_approval"
    )
    assert work.start("alice", "next")["items"] == []


@pytest.mark.parametrize(
    "corruption", ["no_completion", "changed_record", "changed_draft", "old_policy"]
)
def test_completion_rejects_missing_or_stale_evidence(monkeypatch, corruption):
    item, run, draft, record, completion = completed_draft(monkeypatch)
    with store.connect() as conn:
        if corruption == "no_completion":
            conn.execute("DELETE FROM draft_completions")
        elif corruption == "changed_draft":
            conn.execute("UPDATE drafts SET content_hash='different'")
        elif corruption == "old_policy":
            completion["policy_version"] = "old"
            conn.execute("UPDATE draft_completions SET result_json=?", (json.dumps(completion),))
        else:
            record["model"] = "Changed model"
            conn.execute("UPDATE product_records SET record_json=?", (json.dumps(record),))
    with pytest.raises(queue.QueueError):
        work.finish("alice", item["item_id"], run["run_id"], "draft_reported", draft["draft_id"])


def test_unconfirmed_publication_cannot_be_reported_as_success(monkeypatch):
    item, run, draft, _, _ = completed_draft(monkeypatch)
    with pytest.raises(queue.QueueError):
        work.finish("alice", item["item_id"], run["run_id"], "published", draft["draft_id"])
    record_publication(draft, 21, "fixture")
    assert (
        work.finish("alice", item["item_id"], run["run_id"], "published", draft["draft_id"])[
            "state"
        ]
        == "published"
    )


def test_human_publication_can_settle_a_parked_draft_without_reclaiming(monkeypatch):
    item, run, draft, _, _ = completed_draft(monkeypatch)
    work.finish("alice", item["item_id"], run["run_id"], "draft_reported", draft["draft_id"])
    with pytest.raises(queue.QueueError):
        work.finish("alice", item["item_id"], run["run_id"], "published", draft["draft_id"])
    record_publication(draft, 22, "web")
    assert (
        work.finish("alice", item["item_id"], run["run_id"], "published", draft["draft_id"])[
            "state"
        ]
        == "published"
    )


def test_done_requires_current_unchanged_product_completion():
    item = pending()
    run = work.start("alice", "unchanged")
    with pytest.raises(queue.QueueError):
        work.finish("alice", item["item_id"], run["run_id"], "done", product_id=item["product_key"])
    record = case_record()
    saved = store.save_product_record(
        "alice", record, wiki_title="SilverStone SG13", wiki_revision_id=5, infobox_hash=None
    )
    store.save_product_completion(
        "alice",
        {
            "product_id": record["product_id"],
            "record_hash": saved["record_hash"],
            "outcome": "done",
            "wiki_title": "SilverStone SG13",
            "wiki_revision_id": 5,
            "policy_version": EDITORIAL_POLICY_VERSION,
            "schema_version": PRODUCT_SCHEMA_VERSION,
        },
    )
    assert (
        work.finish(
            "alice", item["item_id"], run["run_id"], "done", product_id=record["product_id"]
        )["state"]
        == "done"
    )
    assert work.start("alice", "later")["items"] == []


def test_generic_state_updates_cannot_forge_work_completion():
    item = pending()
    run = work.start("alice", "states")
    with pytest.raises(queue.QueueError, match="work_complete_item"):
        queue.transition(item["item_id"], "alice", "awaiting_approval", run_id=run["run_id"])


def test_mcp_tools_isolate_accounts_and_retry_successfully(monkeypatch):
    from tests.test_plugin import _stub_tool_auth

    _stub_tool_auth(monkeypatch)
    contract = _fn("get_work_run_workflow")()
    assert contract["work_contract_version"] == work.CONTRACT_VERSION
    assert _fn("work_enqueue_products")([WorkProduct(**PRODUCT)])["created_count"] == 1
    run = _fn("work_start_run")(1, "adapter-key")
    item = run["items"][0]
    next_states = _fn("work_get_item")(item["item_id"], run["run_id"])["next_states"]
    assert next_states == contract["state_transitions"][item["state"]]
    next_state = next(s for s in next_states if s == "eligible")
    advanced = _fn("work_update_item")(item["item_id"], next_state, run_id=run["run_id"])
    assert advanced["state"] == "eligible"
    assert _fn("work_renew_lease")(item["item_id"], run["run_id"])["renewed"]
    assert _fn("work_get_item")(item["item_id"], "wrong").get("error")
    assert not _fn("work_complete_item")(item["item_id"], run["run_id"], "published")["completed"]
    queue.enqueue("private:bob", owner="bob")
    assert len(_fn("work_list_items")()["items"]) == 1


def test_additive_work_migration_preserves_legacy_rows(tmp_path, monkeypatch):
    path = tmp_path / "legacy.sqlite3"
    with sqlite3.connect(path) as conn:
        conn.execute(
            "CREATE TABLE work_items (item_id TEXT PRIMARY KEY,product_key TEXT UNIQUE,state TEXT,lease_owner TEXT,lease_expires_at REAL,attempts INTEGER,last_error TEXT,blocked_reason TEXT,draft_id TEXT,detail_json TEXT,created_at REAL,updated_at REAL)"
        )
        conn.execute(
            "INSERT INTO work_items VALUES ('w','wiki:T1','eligible','alice',?,1,NULL,NULL,NULL,'{}',1,1)",
            (time.time() + 60,),
        )
    monkeypatch.setattr(settings, "PLUGIN_DB_PATH", str(path))
    with store.connect() as conn:
        row = dict(conn.execute("SELECT * FROM work_items").fetchone())
    assert row["owner"] == "alice" and row["run_id"] is None
    assert row["item_id"] == "w" and row["attempts"] == 1
    assert work.start("bob", "other")["items"] == []

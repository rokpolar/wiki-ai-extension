"""Issue #10: seed rows must stay isolated from main's Work runs and publication hints."""

import pytest

from app.collection import queue, seed_work
from app.core.config import settings
from app.plugin import store, tools
from tests.test_policy_drafts import _fn
from tests.test_seed_work import claim, manifest, ready_draft
from tests.test_seed_work_regressions import finish, unchanged


def test_work_runs_cannot_claim_seed_rows_for_any_account():
    """main's work_start_run selects owner-less queue rows; seed rows are not gallery work."""
    from app.collection import work

    batch = seed_work.import_manifest("alice", manifest(2))["batch_id"]
    gallery = queue.enqueue("wiki:Gallery candidate", owner="bob")
    other = work.start("bob", "run-without-scope", limit=3)
    assert [item["item_id"] for item in other["items"]] == [gallery["item_id"]]
    seed_keys = [row["product_key"] for row in seed_work.list_items("alice", batch)["items"]]
    scoped = work.start("alice", "run-with-explicit-seed-keys", limit=3, product_keys=seed_keys)
    assert scoped["items"] == []
    listing = seed_work.list_items("alice", batch)
    assert listing["counts"] == {"discovered": 2}
    with store.connect() as conn:
        rows = conn.execute(
            "SELECT run_id, lease_owner, attempts FROM work_items WHERE workflow='seed'"
        ).fetchall()
    assert [tuple(row) for row in rows] == [(None, None, 0), (None, None, 0)]


def test_new_draft_seed_cannot_be_closed_as_unchanged_existing_page(monkeypatch):
    _, record, _ = unchanged(monkeypatch)
    batch = seed_work.import_manifest("alice", manifest())["batch_id"]  # new_draft_candidate
    item = seed_work.start("alice", batch)["items"][0]
    with pytest.raises(ValueError, match="seed_queue_action_conflict"):
        finish(item, record, None, "done")
    assert seed_work.list_items("alice", batch)["counts"] == {"researching": 1}


def test_lease_failures_are_distinguished_and_start_reports_progress():
    batch, (item,) = claim(now=100)
    with pytest.raises(ValueError, match="seed_lease_invalid"):
        seed_work.complete("alice", item["item_id"], "wrong-token", "review", reason="x", now=101)
    with pytest.raises(ValueError, match="seed_lease_expired"):
        seed_work.complete(
            "alice", item["item_id"], item["lease_token"], "review", reason="x", now=10**9
        )
    run = seed_work.start("alice", batch, now=10**9)
    assert run["items"] == [] and run["counts"] == {"blocked": 1} and run["finished"]


def test_seed_checkpoint_does_not_advertise_publication_even_to_automatic_accounts(
    monkeypatch,
):
    _, record, draft = ready_draft(monkeypatch)
    claim()
    monkeypatch.setattr(settings, "PLUGIN_AUTOMATION_EDIT_ACCOUNTS", "test-account")
    monkeypatch.setattr(
        tools, "_profile_identity", lambda session: tools._draft_principal(session).profile()
    )
    contract = _fn("get_single_product_workflow")("case", product_id=record["product_id"])
    assert contract["checkpoint"]["outcome"] == "draft_reported"
    assert "publish_wiki_draft" not in contract["checkpoint"]["next_actions"]
    assert "publish_wiki_draft" not in contract["allowed_write_tools"]
    assert contract["legacy_mode"] == "draft_only"
    assert not any("publish_wiki_draft" in step for step in contract["steps"])


def test_non_seed_checkpoint_and_allowed_tools_agree_for_automatic_accounts(monkeypatch):
    _, record, _ = ready_draft(monkeypatch)  # no seed row: not part of any Excel batch
    monkeypatch.setattr(settings, "PLUGIN_AUTOMATION_EDIT_ACCOUNTS", "test-account")
    monkeypatch.setattr(
        tools, "_profile_identity", lambda session: tools._draft_principal(session).profile()
    )
    contract = _fn("get_single_product_workflow")("case", product_id=record["product_id"])
    advertised = "publish_wiki_draft" in contract["checkpoint"]["next_actions"]
    assert advertised == ("publish_wiki_draft" in contract["allowed_write_tools"]) is True
    monkeypatch.setattr(settings, "PLUGIN_AUTOMATION_EDIT_ACCOUNTS", "")
    contract = _fn("get_single_product_workflow")("case", product_id=record["product_id"])
    assert "publish_wiki_draft" not in contract["checkpoint"]["next_actions"]
    assert "publish_wiki_draft" not in contract["allowed_write_tools"]

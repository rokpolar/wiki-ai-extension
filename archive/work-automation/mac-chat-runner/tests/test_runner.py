import importlib.util
import json
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parents[1]))
spec = importlib.util.spec_from_file_location(
    "chat_runner", Path(__file__).parents[1] / "runner.py"
)
runner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(runner)


def report(job, outcome="draft_reported"):
    return {
        "nonce": job["nonce"],
        "outcome": outcome,
        "item_id": job.get("seed", {}).get("seed_id", "item-1"),
        "draft_id": "draft-1",
        "reason": "",
    }


def test_single_claim_under_concurrent_tabs(tmp_path):
    ledger = seed_ledger(tmp_path / "state.json", 3)
    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(
            pool.map(
                lambda n: ledger.rpc({"action": "claim", "client": f"client-{n}"}),
                range(6),
            )
        )
    assert sum(bool(value["job"]) for value in results) == 1
    job = next(value["job"] for value in results if value["job"])
    assert "prepare_product" in job["prompt"]
    assert job["nonce"] in job["prompt"]
    assert "mode=publish" in job["prompt"]
    assert "publication_intent=publish" in job["prompt"]
    assert "representative_image_filename=" in job["prompt"]


def test_report_ack_is_idempotent_but_prompt_not_reclaimed(tmp_path):
    ledger = seed_ledger(tmp_path / "state.json", 1)
    job = ledger.rpc({"action": "claim", "client": "client-one"})["job"]
    packet = {
        "action": "result",
        "nonce": job["nonce"],
        "client": "client-one",
        "result": report(job),
        "conversation_url": "https://chatgpt.com/c/example",
    }
    assert ledger.rpc(packet)["accepted"]
    assert ledger.rpc(packet)["accepted"]
    assert ledger.rpc({"action": "claim", "client": "client-two"})["finished"]
    packet["result"] = report(job, "review")
    with pytest.raises(ValueError, match="conflict"):
        ledger.rpc(packet)


def test_status_summary_is_small_and_reads_do_not_rewrite_ledger(tmp_path, monkeypatch):
    ledger = seed_ledger(tmp_path / "state.json", 3)
    writes = []
    original_save = ledger.save

    def tracked_save():
        writes.append(True)
        original_save()

    monkeypatch.setattr(ledger, "save", tracked_save)
    status = ledger.rpc({"action": "status", "summary": True})
    assert status == {
        "paused": False,
        "intent": ledger.data["intent"],
        "intent_migration_required": False,
        "active": False,
        "pending_count": 3,
        "needs_review_count": 0,
        "total_count": 3,
    }
    assert len(ledger.rpc({"action": "status"})["jobs"]) == 3
    assert writes == []
    ledger.rpc({"action": "claim", "client": "client-one"})
    assert len(writes) == 1
    ledger.data["jobs"][0]["deadline"] = 0
    expired = ledger.rpc({"action": "status", "summary": True})
    assert expired["paused"] and expired["needs_review_count"] == 1
    assert len(writes) == 2
    assert json.loads(ledger.path.read_text())["jobs"][0]["state"] == "needs_review"


def test_resume_pending_preserves_only_approval_required_holds(tmp_path):
    ledger = seed_ledger(tmp_path / "state.json", 2)
    (held,) = ledger.data["jobs"][:1]
    held.update(state="needs_review", reason="approval_required")
    ledger.data["paused"] = True
    ledger.save()

    resumed = ledger.rpc({"action": "resume_pending"})

    assert resumed == {"resumed": True, "held_for_review": 1, "pending_count": 1}
    assert ledger.data["paused"] is False
    assert held["state"] == "needs_review"
    assert (
        ledger.rpc({"action": "claim", "client": "client-one"})["job"]["nonce"]
        == ledger.data["jobs"][1]["nonce"]
    )


@pytest.mark.parametrize(
    "reason", ["response_timeout", "worker_tab_closed", "browser_stopped"]
)
def test_resume_pending_rejects_uncertain_delivery_holds(tmp_path, reason):
    ledger = seed_ledger(tmp_path / "state.json", 2)
    ledger.data["jobs"][0].update(state="needs_review", reason=reason)
    ledger.data["paused"] = True
    with pytest.raises(ValueError, match="approval_only"):
        ledger.rpc({"action": "resume_pending"})


def test_resume_pending_rejects_new_blocked_result(tmp_path):
    ledger = seed_ledger(tmp_path / "state.json", 2)
    ledger.data["jobs"][0].update(state="needs_review", reason="approval_required")
    ledger.data["jobs"][1].update(
        state="reported",
        result={"outcome": "blocked"},
    )
    ledger.data["paused"] = True
    with pytest.raises(ValueError, match="approval_only"):
        ledger.rpc({"action": "resume_pending"})


@pytest.mark.parametrize("cause", ["restart", "timeout", "abort"])
def test_uncertain_delivery_pauses_without_resend(tmp_path, cause):
    path = tmp_path / "state.json"
    ledger = seed_ledger(path, 2)
    job = ledger.rpc({"action": "claim", "client": "client-one"})["job"]
    ledger.rpc({"action": "submitted", "nonce": job["nonce"], "client": "client-one"})
    if cause == "restart":
        ledger = seed_ledger(path, 2)
    elif cause == "timeout":
        ledger.data["jobs"][0]["deadline"] = 0
    else:
        ledger.rpc(
            {
                "action": "abort",
                "nonce": job["nonce"],
                "client": "client-one",
                "reason": "approval_required",
            }
        )
    assert ledger.rpc({"action": "claim", "client": "client-two"})["job"] is None
    state = ledger.rpc({"action": "status"})
    assert state["paused"]
    assert state["jobs"][0]["state"] == "needs_review"
    assert state["jobs"][1]["state"] == "pending"


def test_worker_intervention_keeps_conversation_and_stops_next_seed(tmp_path):
    ledger = seed_ledger(tmp_path / "state.json", 2)
    job = ledger.rpc({"action": "claim", "client": "client-one"})["job"]
    url = "https://chatgpt.com/c/interrupted-worker"
    ledger.rpc(
        {
            "action": "abort",
            "nonce": job["nonce"],
            "client": "client-one",
            "reason": "worker_user_intervention",
            "conversation_url": url,
        }
    )
    assert ledger.rpc({"action": "claim", "client": "client-one"})["job"] is None
    state = ledger.rpc({"action": "status"})
    assert state["paused"]
    assert state["jobs"][0]["conversation_url"] == url
    assert state["jobs"][0]["reason"] == "worker_user_intervention"
    assert state["jobs"][1]["state"] == "pending"


@pytest.mark.parametrize(
    "change",
    [
        {"nonce": "wrong"},
        {"outcome": "published"},
        {"draft_id": ""},
        {"reason": 1},
        {"extra": "unexpected"},
    ],
)
def test_bad_result_rejected(tmp_path, change):
    ledger = seed_ledger(tmp_path / "state.json", 1)
    job = ledger.rpc({"action": "claim", "client": "client-one"})["job"]
    value = {**report(job), **change}
    with pytest.raises(ValueError):
        runner.validate_report(value, job["nonce"])


def test_wrong_client_cannot_finish_job(tmp_path):
    ledger = seed_ledger(tmp_path / "state.json", 1)
    job = ledger.rpc({"action": "claim", "client": "client-one"})["job"]
    with pytest.raises(ValueError, match="wrong_job"):
        ledger.rpc({"action": "abort", "nonce": job["nonce"], "client": "client-two"})


def test_seed_allowlist_never_uses_gallery_queue_and_binds_result(tmp_path):
    products = [
        {"seed_id": f"seed:hash:{i}", "manufacturer": "Test", "model": str(i)}
        for i in range(2, 107)
    ]
    seed = {
        "path": "/test.xlsx",
        "sha256": "hash",
        "sheet": "Seed products",
        "products": products,
    }
    ledger = runner.Ledger(
        tmp_path / "seed.json",
        1,
        seed=seed,
        mode="publish",
        account="account-1",
        wiki="https://wiki.test",
        draft_backend="legacy",  # Existing delivery tests also cover legacy ledger compatibility.
    )
    assert len(ledger.data["jobs"]) == 105
    job = ledger.rpc({"action": "claim", "client": "client-one"})["job"]
    assert job["seed"] == products[0]
    assert '"model": "2"' in job["prompt"]
    assert '"model": "3"' not in job["prompt"]
    assert "work_start_run, work_enqueue_candidates를 호출하지 않는다" in job["prompt"]
    packet = {
        "action": "result",
        "nonce": job["nonce"],
        "client": "client-one",
        "result": report(job),
        "conversation_url": "https://chatgpt.com/c/example",
    }
    packet["result"]["item_id"] = "wrong-product"
    with pytest.raises(ValueError, match="seed_result_mismatch"):
        ledger.rpc(packet)
    packet["result"]["item_id"] = products[0]["seed_id"]
    assert ledger.rpc(packet)["accepted"]
    resumed = runner.Ledger(tmp_path / "seed.json", 1)
    assert resumed.data["seed_source"]["sha256"] == "hash"
    with pytest.raises(ValueError, match="seed 파일"):
        runner.Ledger(tmp_path / "seed.json", 1, seed={**seed, "sha256": "changed"})


@pytest.mark.parametrize("outcome", ["blocked"])
def test_terminal_environment_failure_stops_batch(tmp_path, outcome):
    ledger = seed_ledger(tmp_path / "state.json", 3)
    job = ledger.rpc({"action": "claim", "client": "client-one"})["job"]
    assert ledger.rpc(
        {
            "action": "result",
            "client": "client-one",
            "nonce": job["nonce"],
            "result": report(job, outcome),
            "conversation_url": "https://chatgpt.com/c/example",
        }
    )["paused"]


def test_http_loopback_auth_origin_and_body(tmp_path):
    ledger = seed_ledger(tmp_path / "state.json", 1)
    server = ThreadingHTTPServer(
        ("127.0.0.1", 0), runner.handler_for(ledger, "test-secret")
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:

        def call(headers, body='{"action":"status"}'):
            connection = HTTPConnection("127.0.0.1", server.server_port, timeout=2)
            connection.request("POST", "/rpc", body, headers)
            response = connection.getresponse()
            value = (response.status, json.loads(response.read()))
            connection.close()
            return value

        headers = {"Host": "127.0.0.1:8765", "Authorization": "Bearer test-secret"}
        assert call(headers)[0] == 200
        assert call({**headers, "Origin": "moz-extension://unit-test"})[0] == 200
        assert call({**headers, "Origin": "https://chatgpt.com"})[0] == 403
        assert call({**headers, "Origin": "https://evil.example"})[0] == 403
        assert call({**headers, "Authorization": "Bearer wrong"})[0] == 401
        assert call({**headers, "Host": "evil.example"})[0] == 404
        assert call(headers, "[]")[0] == 400
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def seed_ledger(path, count):
    seed = {
        "path": "fixture.xlsx",
        "sha256": "test-hash",
        "sheet": "Seed products",
        "products": [
            {
                "seed_id": f"seed-{number}",
                "category": "case",
                "manufacturer": "Maker",
                "product_name": "Case",
                "model": "Case",
                "official_source_url": "https://example.test/case",
            }
            for number in range(count)
        ],
    }
    return runner.Ledger(
        path,
        count,
        seed=seed,
        mode="publish",
        account="account-1",
        wiki="https://wiki.test",
        draft_backend="legacy",
    )


def test_intent_and_prompt_are_frozen_across_resume_and_prompt_upgrade(
    tmp_path, monkeypatch
):
    ledger = seed_ledger(tmp_path / "state.json", 1)
    original = dict(ledger.data["jobs"][0])
    import prompts

    monkeypatch.setattr(prompts, "PROMPT_VERSION", "future")
    resumed = runner.Ledger(ledger.path, 1)
    claimed = resumed.rpc({"action": "claim", "client": "client-one"})["job"]
    assert claimed["prompt"] == original["prompt"]
    assert claimed["prompt_sha256"] == original["prompt_sha256"]
    with pytest.raises(ValueError, match="immutable_run_intent"):
        runner.Ledger(ledger.path, 1, mode="draft")


def test_legacy_requires_explicit_intent_migration_without_replaying_uncertain_job(
    tmp_path,
):
    path = tmp_path / "legacy.json"
    ledger = seed_ledger(path, 2)
    job = ledger.rpc({"action": "claim", "client": "client-one"})["job"]
    del ledger.data["intent"]
    for row in ledger.data["jobs"]:
        for name in ("intent", "prompt", "prompt_sha256", "prompt_template"):
            row.pop(name, None)
    ledger.save()
    legacy = runner.Ledger(path, 2)
    with pytest.raises(ValueError, match="migration_required"):
        legacy.rpc({"action": "claim", "client": "client-two"})
    migrated = runner.Ledger(
        path,
        2,
        migrate_legacy=True,
        mode="draft",
        account="account-1",
        wiki="https://wiki.test",
    )
    assert migrated.data["jobs"][0]["nonce"] == job["nonce"]
    assert migrated.data["jobs"][0]["state"] == "needs_review"
    assert migrated.data["paused"]
    assert "mode=draft" in migrated.data["jobs"][1]["prompt"]


def test_draft_intent_rejects_published_report(tmp_path):
    ledger = seed_ledger(tmp_path / "state.json", 1)
    # Create a separate explicitly draft run from the same source.
    draft = runner.Ledger(
        tmp_path / "draft.json",
        1,
        seed={
            **ledger.data["seed_source"],
            "products": [ledger.data["jobs"][0]["seed"]],
        },
        mode="draft",
        account="account-1",
        wiki="https://wiki.test",
    )
    job = draft.rpc({"action": "claim", "client": "client-one"})["job"]
    with pytest.raises(ValueError, match="draft_intent"):
        draft.rpc(
            {
                "action": "result",
                "client": "client-one",
                "nonce": job["nonce"],
                "result": {**report(job, "published"), "revision_id": 123},
            }
        )


def test_resume_uses_frozen_prompt_even_if_current_template_is_missing(
    tmp_path, monkeypatch
):
    ledger = seed_ledger(tmp_path / "state.json", 1)
    import ledger as ledger_module

    monkeypatch.setattr(ledger_module, "ROOT", tmp_path / "missing-template-directory")
    resumed = runner.Ledger(ledger.path, 1)
    job = resumed.rpc({"action": "claim", "client": "client-one"})["job"]
    assert job["prompt"] == ledger.data["jobs"][0]["prompt"]
    assert job["intent"]["policy_version"] == "2026-10-24.1"
    assert job["intent"]["schema_version"] == "2026-10-24.1"


def test_claim_rejects_changed_frozen_prompt(tmp_path):
    ledger = seed_ledger(tmp_path / "state.json", 1)
    ledger.data["jobs"][0]["prompt"] += "unexpected publication instruction"
    with pytest.raises(ValueError, match="frozen_prompt_hash_mismatch"):
        ledger.rpc({"action": "claim", "client": "client-one"})
    assert ledger.data["jobs"][0]["state"] == "pending"


def test_v2_ledger_missing_prompt_requires_explicit_migration(tmp_path):
    ledger = seed_ledger(tmp_path / "state.json", 1)
    ledger.data["jobs"][0].pop("prompt")
    ledger.save()
    with pytest.raises(ValueError, match="explicit_migration"):
        runner.Ledger(ledger.path, 1)


def test_partial_old_intent_with_unknown_policy_requires_migration(tmp_path):
    ledger = seed_ledger(tmp_path / "state.json", 1)
    ledger.data["intent"].pop("policy_version")
    ledger.save()
    resumed = runner.Ledger(ledger.path, 1)
    assert resumed.data["paused"]
    assert resumed.data["intent_migration_required"]
    with pytest.raises(ValueError, match="migration_required"):
        resumed.rpc({"action": "claim", "client": "client-one"})

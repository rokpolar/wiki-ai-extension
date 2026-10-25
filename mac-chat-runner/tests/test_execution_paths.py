"""All adapters retain the same intent and require server-backed success."""

import importlib.util
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[2]
sys.path.insert(0, str(ROOT / "mac-chat-runner"))
from execution_contract import from_manifest  # noqa: E402
from ledger import Ledger  # noqa: E402
from server_receipts import verify_submission  # noqa: E402
import server_receipts  # noqa: E402


PRODUCT = {"category": "case", "manufacturer": "Maker", "model": "Case"}
MANIFEST = {
    "mode": "draft",
    "run_key": "shared-run",
    "draft_backend": "mediawiki",
    "account": "Alice",
    "wiki": "https://wiki.test",
    "products": [PRODUCT],
}


def test_work_handoff_preserves_contract_and_rejects_mode_change(tmp_path):
    spec = importlib.util.spec_from_file_location(
        "automation_run", ROOT / "automation/run.py"
    )
    runner = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(runner)
    source = tmp_path / "input.json"
    source.write_text(json.dumps(MANIFEST))
    result = runner.work_bundle(source, tmp_path / "work", "draft")
    assert result["run_key"] == "shared-run" and result["draft_backend"] == "mediawiki"
    with pytest.raises(ValueError, match="immutable"):
        runner.work_bundle(source, tmp_path / "changed", "publish")


def test_three_adapters_share_contract_and_resume_keeps_mode(tmp_path):
    spec = importlib.util.spec_from_file_location(
        "collect_contract_test", ROOT / "mac-chat-runner/codex_collect.py"
    )
    collect = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(collect)
    contract = from_manifest(MANIFEST, "draft", "unused")
    codex = collect.CollectionRunner(tmp_path / "codex", tmp_path)
    state = codex.setup([PRODUCT], "draft", run_contract=contract)
    seed = {
        "path": "input.json",
        "sha256": "fixed",
        "sheet": "products",
        "products": [{**PRODUCT, "seed_id": "one"}],
    }
    web = Ledger(
        tmp_path / "web.json",
        1,
        seed=seed,
        mode="draft",
        account="Alice",
        wiki="https://wiki.test",
        run_key=contract["run_key"],
    )
    for key in ("mode", "run_key", "draft_backend"):
        assert state[key] == contract[key] == web.data["intent"][key]
    with pytest.raises(ValueError, match="immutable"):
        Ledger(web.path, 1, mode="publish")


def test_model_marker_alone_never_confirms_native_success(tmp_path):
    seed = {
        "path": "input.json",
        "sha256": "fixed",
        "sheet": "products",
        "products": [{**PRODUCT, "seed_id": "one"}],
    }
    ledger = Ledger(
        tmp_path / "web.json",
        1,
        seed=seed,
        mode="draft",
        account="Alice",
        wiki="https://wiki.test",
    )
    job = ledger.rpc({"action": "claim", "client": "web-client"})["job"]
    ack = ledger.rpc(
        {
            "action": "result",
            "client": "web-client",
            "nonce": job["nonce"],
            "conversation_url": "https://chatgpt.com/c/test",
            "result": {
                "nonce": job["nonce"],
                "outcome": "draft_reported",
                "item_id": "one",
                "draft_id": "drf-1",
                "reason": "saved",
            },
        }
    )
    assert ack["paused"] and not ledger.data["jobs"][0]["server_verified"]
    assert ledger.data["jobs"][0]["state"] == "needs_review"


def test_receipt_must_match_account_model_and_immutable_mode(monkeypatch):
    intent = {
        k: MANIFEST[k] for k in ("mode", "run_key", "draft_backend", "account", "wiki")
    }
    submission = {
        "preparation_id": "prep-1",
        "idempotency_key": "same",
        "receipt_token": "opaque",
    }
    report = {
        "outcome": "draft_reported",
        "draft_id": "drf-1",
        "submission": submission,
    }
    receipt = {
        **submission,
        "username": "Alice",
        "account_id": "account-1",
        "wiki_url": intent["wiki"],
        "mode": "draft",
        "publication_intent": "draft",
        "run_key": "shared-run",
        "draft_backend": "mediawiki",
        "product": PRODUCT,
    }
    monkeypatch.setattr(
        server_receipts,
        "fetch_receipt",
        lambda *args: {
            "receipt": receipt,
            "draft_id": "drf-1",
            "outcome": "draft_reported",
        },
    )
    assert verify_submission(intent, PRODUCT, report) == receipt
    for changed in ({"mode": "publish"}, {"account": "Bob"}):
        with pytest.raises(ValueError, match="mismatch"):
            verify_submission({**intent, **changed}, PRODUCT, report)
    with pytest.raises(ValueError, match="product_mismatch"):
        verify_submission(intent, {**PRODUCT, "model": "Other"}, report)

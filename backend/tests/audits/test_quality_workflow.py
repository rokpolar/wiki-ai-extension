"""Adversarial local fixtures only. Never commit simulated completed reviews."""

import copy
import json
import multiprocessing
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import pytest
from jsonschema.exceptions import ValidationError

from app.audits import quality_workflow as w
from app.audits.quality_schema import CHECKS, IDENTITY_FIELDS
from app.cli.product_quality_audit import main
from app.core.config import settings

REPO = Path(__file__).resolve().parents[3]
SHIPPED = REPO / "docs/audits/product-quality"


@pytest.fixture
def root(tmp_path):
    inventory = json.loads((SHIPPED / "inventory.json").read_text())
    # A small isolated population; IDs still come from the real preparation input.
    inventory["products"] = inventory["products"][:3]
    inventory["total_products"] = 3
    path = tmp_path / "audit"
    w.initialize(path, inventory)
    return path


def action(root, kind, payload, head=None):
    return w.mutate(root, kind, payload, expected_head=head or w.status(root)[1]["checkpoint_head"])


def start(root, session="fixture-web"):
    return action(root, "START", {"batch_id": "B001", "session_id": session})


def result_for(root, index=0, *, rid="fixture-result", status="COMPLETED"):
    item = w.status(root)[0]["items"][index]
    evidence = [
        {
            "evidence_id": key,
            "kind": kind,
            "url": f"https://example.org/fixture/{key}",
            "locator": "Fixture only; not a real source review",
            "checked_at": "2026-11-09T00:00:00Z",
            "scope": "Synthetic test in tmp_path only",
        }
        for key, kind in [
            ("spec", "manufacturer"),
            ("rights", "image_license"),
            ("wiki", "wiki_snapshot"),
            ("answer", "user_decision"),
        ]
    ]
    checks = {
        k: {
            "status": "VERIFIED" if status == "COMPLETED" else "NOT_VERIFIED",
            "details": "Fixture only",
            "evidence_refs": ["spec"] if status == "COMPLETED" else [],
        }
        for k in CHECKS
    }
    if status == "COMPLETED":
        checks["images"]["evidence_refs"] = ["wiki", "rights"]
    return {
        "schema_version": 1,
        "result_id": rid,
        "page_id": item["page_id"],
        "wiki_title": item["wiki_title"],
        "wiki_revision_id": item["wiki_revision_id"],
        "batch_id": "B001",
        "session_id": "fixture-web",
        "reviewer": {"execution_path": "CHATGPT_WEB", "name": "fixture-not-an-actual-review"},
        "checked_at": "2026-11-09T00:00:00Z",
        "review_status": status,
        "priority": None if status == "COMPLETED" else "UNASSESSED",
        "summary": "Synthetic fixture only",
        "projection_valid": True,
        "latest_wiki_read": {
            "lookup_kind": "LATEST_PAGE_QUERY",
            "page_id": item["page_id"],
            "wiki_title": item["wiki_title"],
            "wiki_revision_id": item["wiki_revision_id"],
            "wiki_exists": True,
            "checked_at": "2026-11-09T00:00:00Z",
            "evidence_ref": "wiki",
            "observed_identity": {key: None for key in IDENTITY_FIELDS},
        },
        "checks": checks,
        "evidence": evidence,
        "findings": [],
        "questions": [],
    }


def submit(root, *results):
    return action(root, "IMPORT", {"results": list(results)})


def observation(root, **changes):
    item = w.status(root)[0]["items"][0]
    return {
        "page_id": item["page_id"],
        "wiki_title": item["wiki_title"],
        "wiki_revision_id": item["wiki_revision_id"],
        "wiki_exists": True,
        "evidence_refs": ["https://example.org/fixture/current-wiki"],
        **changes,
    }


def test_initial_population_batches_and_zero_actual_reviews(tmp_path):
    # Initial-state guarantees must not assume the live ledger stays empty.
    root = tmp_path / "full-initial-audit"
    w.initialize(root, w.read(SHIPPED / "inventory.json"))
    queue, progress, results = w.status(root)
    assert len(queue["items"]) == progress["total_products"] == progress["prepared_products"] == 312
    assert progress["verified_products"] == progress["checkpoint_sequence"] == 0 and results == {}
    assert progress["total_batches"] == 9 and progress["batch_counts"] == {"READY": 9}
    ids = [pid for batch in progress["batches"] for pid in batch["page_ids"]]
    assert len(ids) == len(set(ids)) == 312 and ids == sorted(ids)
    assert all(30 <= len(b["page_ids"]) <= 40 for b in progress["batches"])
    assert all(
        x["review_status"] == "PENDING" and x["priority"] == "UNASSESSED" for x in queue["items"]
    )
    assert all(
        all(
            x[k] == "NOT_VERIFIED"
            for k in (
                "identity_verification_status",
                "fact_verification_status",
                "source_verification_status",
                "sku_verification_status",
                "image_verification_status",
            )
        )
        for x in queue["items"]
    )
    assert progress["last_completed_batch"] is None and progress["next_resume_batch"] == "B001"
    assert not list((root / "events").glob("*.json"))


def test_shipped_checkpoints_preserve_population_and_initial_identity():
    queue, progress, _ = w.status(SHIPPED)
    products = w.read(SHIPPED / "inventory.json")["products"]
    assert queue["total_products"] == progress["total_products"] == len(products) == 312
    assert [x["page_id"] for x in queue["items"]] == [p["page_id"] for p in products]
    assert [pid for b in progress["batches"] for pid in b["page_ids"]] == [
        p["page_id"] for p in products
    ]
    for item, product in zip(queue["items"], products, strict=True):
        assert item["initial_identity"] == {
            k: product[k] for k in ("page_id", "wiki_title", "wiki_revision_id", *IDENTITY_FIELDS)
        }
        for field in (
            "embedded_product_id",
            "known_product_id",
            "canonical_product_id",
            "historical_alias_ids",
            "historical_record_ids",
            "historical_receipt_revision_id",
        ):
            assert item[field] == product[field]


@pytest.mark.parametrize("size", [30, 35, 40])
def test_balanced_initial_batches_cover_each_product_once(tmp_path, size):
    inventory = json.loads((SHIPPED / "inventory.json").read_text())
    progress = w.initialize(tmp_path / "fresh", inventory, batch_size=size)
    assert all(30 <= len(b["page_ids"]) <= 40 for b in progress["batches"])
    ids = [i for b in progress["batches"] for i in b["page_ids"]]
    assert ids == [r["page_id"] for r in inventory["products"]]


def test_reinitialize_and_schema_tampering_do_not_replace_history(root):
    initial = (root / "inventory.json").read_bytes()
    with pytest.raises(ValueError, match="already exists"):
        w.initialize(root, w.read(root / "inventory.json"))
    assert (root / "inventory.json").read_bytes() == initial
    schema = w.read(root / "result.schema.json")
    schema["$ref"] = "https://example.org/must-never-fetch"
    with pytest.raises(ValueError, match="custom schemas"):
        w.validate_result({}, schema)
    w.atomic_json(root / "result.schema.json", schema)
    with pytest.raises(ValueError, match="Immutable"):
        w.rebuild(root)


def test_claim_cas_and_same_session_resume(root):
    old = w.status(root)[1]["checkpoint_head"]
    progress = start(root)
    assert start(root) == progress
    with pytest.raises(ValueError, match="Stale checkpoint"):
        action(root, "START", {"batch_id": "B001", "session_id": "other"}, old)
    with pytest.raises(ValueError, match="already claimed"):
        start(root, "other")
    with pytest.raises(ValueError, match="owning session"):
        action(root, "PAUSE", {"batch_id": "B001", "session_id": "other"})


def test_partial_completion_pause_resume_and_idempotency(root):
    start(root)
    result = result_for(root)
    progress = submit(root, result)
    assert progress["verified_products"] == 1
    assert submit(root, result) == progress
    original_event = (root / "events/00000002.json").read_bytes()
    conflict = {**result, "summary": "different content with the same ID"}
    with pytest.raises(ValueError, match="Result ID conflict"):
        submit(root, conflict)
    action(root, "PAUSE", {"batch_id": "B001", "session_id": "fixture-web"})
    start(root)
    assert w.status(root)[0]["items"][0]["review_status"] == "COMPLETED"
    with pytest.raises(ValueError, match="Completed/held"):
        submit(root, {**result, "result_id": "another-id"})
    rest = [result_for(root, i, rid=f"rest-{i}") for i in (1, 2)]
    progress = submit(root, *rest)
    assert progress["verified_products"] == 3 and progress["last_completed_batch"] == "B001"
    assert progress["next_resume_batch"] is None
    with pytest.raises(ValueError, match="No pending"):
        start(root)
    assert (root / "events/00000002.json").read_bytes() == original_event


@pytest.mark.parametrize("outcome", ["HELD", "FAILED", "NEEDS_USER_INPUT"])
def test_explicit_retry_retains_failed_and_user_question_results(root, outcome):
    start(root)
    first = result_for(root, status=outcome)
    if outcome == "NEEDS_USER_INPUT":
        first["questions"] = [
            {
                "question_id": "choice",
                "question": "Which scope?",
                "status": "OPEN",
                "answer": None,
                "evidence_refs": [],
            }
        ]
    submit(root, first)
    progress = w.status(root)[1]
    assert progress["verified_products"] == 0
    assert len(progress["unresolved_errors"]) == (1 if outcome == "FAILED" else 0)
    with pytest.raises(ValueError, match="Pause"):
        action(root, "RETRY", {"page_ids": [first["page_id"]]})
    action(root, "PAUSE", {"batch_id": "B001", "session_id": "fixture-web"})
    action(root, "RETRY", {"page_ids": [first["page_id"]]})
    start(root)
    second = result_for(root, rid="review-after-retry")
    if outcome == "NEEDS_USER_INPUT":
        second["questions"] = [
            {
                "question_id": "choice",
                "question": "Which scope?",
                "status": "ANSWERED",
                "answer": "Recorded fixture decision",
                "evidence_refs": ["answer"],
            }
        ]
    submit(root, second)
    item = w.status(root)[0]["items"][0]
    assert item["result_history"] == [first["result_id"], second["result_id"]]
    assert w.status(root)[2][first["result_id"]] == first


def test_revision_change_invalidates_current_results_and_preserves_immutable_history(root):
    start(root)
    old = result_for(root)
    submit(root, old)
    original_id = w.status(root)[0]["items"][0]["known_product_id"]
    newer = observation(root, wiki_revision_id=old["wiki_revision_id"] + 1)
    progress = action(root, "OBSERVE", {"observations": [newer]})
    assert progress["verified_products"] == 0 and progress["next_resume_batch"] == "B001"
    item = w.status(root)[0]["items"][0]
    assert item["review_status"] == "RECHECK_REQUIRED" and item["projection_valid"] is None
    assert item["fact_verification_status"] == "NOT_VERIFIED" and item["last_checked_at"] is None
    assert item["known_product_id"] == original_id
    assert w.status(root)[2][old["result_id"]] == old
    start(root)
    with pytest.raises(ValueError, match="Stale result"):
        submit(root, {**old, "result_id": "stale-result"})
    with pytest.raises(ValueError, match="Stale observation"):
        action(
            root,
            "OBSERVE",
            {"observations": [observation(root, wiki_revision_id=old["wiki_revision_id"])]},
        )
    submit(root, result_for(root, rid="new-revision"))
    assert w.status(root)[1]["verified_products"] == 1


def test_title_change_and_missing_page_are_explicit_rechecks_not_removals(root):
    start(root)
    submit(root, result_for(root))
    assert w.status(root)[0]["items"][0]["observed_identity"] is not None
    pid = observation(root)["page_id"]
    action(root, "OBSERVE", {"observations": [observation(root, wiki_title="fixture rename")]})
    assert w.status(root)[0]["items"][0]["review_status"] == "RECHECK_REQUIRED"
    assert w.status(root)[0]["items"][0]["observed_identity"] is None
    action(
        root,
        "OBSERVE",
        {"observations": [observation(root, wiki_exists=False, wiki_revision_id=None)]},
    )
    item = w.status(root)[0]["items"][0]
    assert (
        item["page_id"] == pid
        and item["review_status"] == "HELD"
        and len(w.status(root)[0]["items"]) == 3
    )


@pytest.mark.parametrize(
    "fault",
    [
        "missing",
        "page_id",
        "wiki_title",
        "wiki_revision_id",
        "historical_query",
        "missing_page",
        "unknown_evidence",
        "wrong_kind",
        "time_mismatch",
        "future_read",
        "invalid_time",
    ],
)
def test_completed_requires_bound_latest_web_read_atomically(root, fault):
    start(root)
    good = result_for(root, rid="valid")
    bad = result_for(root, 1, rid="invalid")
    latest = bad["latest_wiki_read"]
    if fault == "missing":
        del bad["latest_wiki_read"]
    elif fault in {"page_id", "wiki_revision_id"}:
        latest[fault] += 1
    elif fault == "wiki_title":
        latest["wiki_title"] = "Different page"
    elif fault == "historical_query":
        latest["lookup_kind"] = "PINNED_REVISION_QUERY"
    elif fault == "missing_page":
        latest["wiki_exists"] = False
    elif fault == "unknown_evidence":
        latest["evidence_ref"] = "missing"
    elif fault == "wrong_kind":
        latest["evidence_ref"] = "spec"
    elif fault == "time_mismatch":
        latest["checked_at"] = "2026-11-08T23:59:59Z"
    elif fault == "future_read":
        latest["checked_at"] = bad["evidence"][2]["checked_at"] = "2026-11-09T00:00:01Z"
    else:
        latest["checked_at"] = "2026-11-09"
    before = w.status(root)
    with pytest.raises((ValueError, ValidationError)):
        submit(root, good, bad)
    assert w.status(root) == before
    assert len(list((root / "events").glob("*.json"))) == 1


def test_incomplete_review_can_omit_latest_read_without_claiming_completion(root):
    start(root)
    held = result_for(root, status="HELD")
    del held["latest_wiki_read"]
    submit(root, held)
    assert w.status(root)[1]["verified_products"] == 0


def test_initial_and_web_identity_are_separate_and_revision_scoped(root):
    initial = copy.deepcopy(w.status(root)[0]["items"][0]["initial_identity"])
    assert w.status(root)[0]["items"][0]["observed_identity"] is None
    start(root)
    result = result_for(root)
    values = {key: None for key in IDENTITY_FIELDS}
    values.update(manufacturer="Fixture maker", model="Observed fixture", variant="Blue")
    result["latest_wiki_read"]["observed_identity"] = values
    submit(root, result)
    item = w.status(root)[0]["items"][0]
    assert item["identity_fields_scope"] == "INITIAL_SNAPSHOT"
    assert item["initial_identity"] == initial
    assert item["model"] == initial["model"]
    assert item["observed_identity"]["values"] == values
    previous = copy.deepcopy(w.status(root)[2])
    newer = observation(root, wiki_revision_id=item["wiki_revision_id"] + 1)
    action(root, "OBSERVE", {"observations": [newer]})
    assert w.status(root)[0]["items"][0]["observed_identity"] is None
    observed = observation(root, observed_identity=values, observed_at="2026-11-09T00:01:00Z")
    action(root, "OBSERVE", {"observations": [observed]})
    item = w.status(root)[0]["items"][0]
    assert item["initial_identity"] == initial
    assert item["observed_identity"]["values"] == values
    assert item["observed_identity"]["wiki_revision_id"] == newer["wiki_revision_id"]
    assert item["observed_identity"]["evidence_level"] == "WEB_REPORTED"
    assert item["identity_verification_status"] == "NOT_VERIFIED"
    assert w.status(root)[2] == previous


def test_same_revision_identity_change_requires_review_and_keeps_old_result(root):
    start(root)
    completed = result_for(root)
    submit(root, completed)
    changed = observation(
        root,
        observed_identity={key: "Changed fixture" for key in IDENTITY_FIELDS},
        observed_at="2026-11-09T00:01:00Z",
    )
    progress = action(root, "OBSERVE", {"observations": [changed]})
    assert progress["verified_products"] == 0
    item = w.status(root)[0]["items"][0]
    assert item["recheck_reason"] == "WEB_OBSERVED_IDENTITY_CHANGED"
    assert item["result_history"] == [completed["result_id"]]
    assert w.status(root)[2][completed["result_id"]] == completed


@pytest.mark.parametrize("fault", ["missing_time", "unknown_field", "blank", "missing_page"])
def test_invalid_observed_identity_does_not_advance_checkpoint(root, fault):
    values = {key: None for key in IDENTITY_FIELDS}
    obs = observation(root, observed_identity=values, observed_at="2026-11-09T00:00:00Z")
    if fault == "missing_time":
        del obs["observed_at"]
    elif fault == "unknown_field":
        values["product_id"] = "must-not-create"
    elif fault == "blank":
        values["model"] = " "
    else:
        obs.update(wiki_exists=False, wiki_revision_id=None)
    before = w.status(root)
    with pytest.raises((ValueError, ValidationError)):
        action(root, "OBSERVE", {"observations": [obs]})
    assert w.status(root) == before


@pytest.mark.parametrize(
    "fault",
    [
        "schema",
        "revision",
        "title",
        "batch",
        "session",
        "unknown_page",
        "priority",
        "no_license",
        "wrong_evidence_kind",
        "unknown_ref",
        "no_evidence",
        "unverified",
        "projection",
        "open_question",
        "duplicate_evidence",
        "timestamp",
        "credentials",
        "product_id",
    ],
)
def test_result_import_failures_are_atomic_and_do_not_advance_checkpoint(root, fault):
    start(root)
    first = result_for(root, rid="first-good")
    bad = result_for(root, 1, rid="second-bad")
    if fault == "schema":
        del bad["summary"]
    elif fault == "revision":
        bad["wiki_revision_id"] += 1
    elif fault == "title":
        bad["wiki_title"] = "wrong target"
    elif fault == "batch":
        bad["batch_id"] = "B002"
    elif fault == "session":
        bad["session_id"] = "not-owner"
    elif fault == "unknown_page":
        bad["page_id"] = 149  # deleted FormD
    elif fault == "priority":
        bad["priority"] = "CRITICAL"
    elif fault == "no_license":
        bad["checks"]["images"]["evidence_refs"] = ["wiki"]
    elif fault == "wrong_evidence_kind":
        bad["checks"]["facts"]["evidence_refs"] = ["rights"]
    elif fault == "unknown_ref":
        bad["checks"]["facts"]["evidence_refs"] = ["missing"]
    elif fault == "no_evidence":
        bad["checks"]["facts"]["evidence_refs"] = []
    elif fault == "unverified":
        bad["checks"]["facts"]["status"] = "NOT_VERIFIED"
    elif fault == "projection":
        bad["projection_valid"] = False
    elif fault == "open_question":
        bad["questions"] = [
            {
                "question_id": "q",
                "question": "Unanswered?",
                "status": "OPEN",
                "answer": None,
                "evidence_refs": [],
            }
        ]
    elif fault == "duplicate_evidence":
        bad["evidence"].append(bad["evidence"][0])
    elif fault == "timestamp":
        bad["checked_at"] = "not-a-date"
    elif fault == "credentials":
        bad["evidence"][0]["url"] += "?access_token=not-a-real-token"
    else:
        bad["product_id"] = "must-not-allocate"
    before = w.status(root)[1]
    with pytest.raises((ValueError, ValidationError)):
        submit(root, first, bad)
    assert w.status(root)[1] == before and len(list((root / "events").glob("*.json"))) == 1


def test_duplicate_products_and_answers_without_user_evidence_are_rejected(root):
    start(root)
    good = result_for(root)
    with pytest.raises(ValueError, match="Duplicate"):
        submit(root, good, good)
    good["questions"] = [
        {
            "question_id": "q",
            "question": "Scope?",
            "status": "ANSWERED",
            "answer": "fixture",
            "evidence_refs": ["spec"],
        }
    ]
    with pytest.raises(ValueError, match="user-decision"):
        submit(root, good)


@pytest.mark.parametrize("group", ["questions", "findings"])
def test_retry_cannot_drop_unresolved_questions_or_findings(root, group):
    start(root)
    first = result_for(root, status="HELD")
    if group == "questions":
        first[group] = [
            {
                "question_id": "q",
                "question": "Choose the actual scope",
                "status": "OPEN",
                "answer": None,
                "evidence_refs": [],
            }
        ]
    else:
        first[group] = [
            {
                "finding_id": "f",
                "severity": "HIGH",
                "summary": "Fixture conflict",
                "status": "OPEN",
                "evidence_refs": ["spec"],
            }
        ]
        first["priority"] = "HIGH"
    submit(root, first)
    action(root, "PAUSE", {"batch_id": "B001", "session_id": "fixture-web"})
    action(root, "RETRY", {"page_ids": [first["page_id"]]})
    start(root)
    newer = result_for(root, rid="newer")
    with pytest.raises(ValueError, match="cannot disappear"):
        submit(root, newer)
    newer[group] = copy.deepcopy(first[group])
    newer[group][0]["status"] = "ANSWERED" if group == "questions" else "RESOLVED"
    if group == "questions":
        newer[group][0].update(answer="Explicit fixture choice", evidence_refs=["answer"])
    assert submit(root, newer)["verified_products"] == 1


def test_crash_after_event_commit_is_recoverable_without_result_loss(root, monkeypatch):
    start(root)
    result = result_for(root)
    real_project = w.project
    monkeypatch.setattr(
        w, "project", lambda *args: (_ for _ in ()).throw(OSError("fixture projection failure"))
    )
    with pytest.raises(OSError):
        submit(root, result)
    assert (root / "events/00000002.json").is_file()
    with pytest.raises(ValueError, match="stale or edited"):
        w.status(root)
    monkeypatch.setattr(w, "project", real_project)
    recovered = w.rebuild(root)
    assert recovered["verified_products"] == 1
    assert submit(root, result) == recovered
    assert len(list((root / "events").glob("*.json"))) == 2


def test_manual_progress_edits_rebuild_but_corrupt_history_never_silently_repairs(root):
    progress = w.read(root / "progress.json")
    progress["verified_products"] = 312
    w.atomic_json(root / "progress.json", progress)
    with pytest.raises(ValueError, match="edited"):
        w.status(root)
    assert w.rebuild(root)["verified_products"] == 0
    start(root)
    path = root / "events/00000001.json"
    event = w.read(path)
    event["payload"]["session_id"] = "tampered"
    w.atomic_json(path, event)
    with pytest.raises(ValueError, match="checkpoint chain"):
        w.rebuild(root)


def test_rebuild_never_accepts_deletion_of_last_acknowledged_result(root):
    start(root)
    submit(root, result_for(root))
    progress_bytes = (root / "progress.json").read_bytes()
    (root / "events/00000002.json").unlink()  # Simulated damaged checkout, not a CLI action.
    with pytest.raises(ValueError, match="Acknowledged history"):
        w.rebuild(root)
    assert (root / "progress.json").read_bytes() == progress_bytes


def _concurrent_claim(root, head, session):
    try:
        w.mutate(
            Path(root), "START", {"batch_id": "B001", "session_id": session}, expected_head=head
        )
        return "accepted"
    except ValueError:
        return "rejected"


def test_concurrent_writers_cannot_both_advance_one_checkpoint(root):
    head = w.status(root)[1]["checkpoint_head"]
    with ProcessPoolExecutor(
        max_workers=2, mp_context=multiprocessing.get_context("spawn")
    ) as pool:
        jobs = [
            pool.submit(_concurrent_claim, str(root), head, name) for name in ("first", "second")
        ]
        assert sorted(job.result(timeout=30) for job in jobs) == ["accepted", "rejected"]
    assert w.status(root)[1]["checkpoint_sequence"] == 1


def test_cli_readonly_resume_packets_and_error_exit_do_not_touch_operational_storage(root, capsys):
    before = Path(settings.PLUGIN_DB_PATH).exists()
    main(["--root", str(root), "validate"])
    assert json.loads(capsys.readouterr().out)["verified_products"] == 0
    main(["--root", str(root), "batch", "--batch", "B001"])
    packet = json.loads(capsys.readouterr().out)
    assert len(packet["products"]) == 3 and packet["mode"] == "CHAT_WEB_REVIEW_ONLY"
    with pytest.raises(SystemExit) as caught:
        main(
            [
                "--root",
                str(root),
                "start",
                "--batch",
                "B001",
                "--session",
                "fixture",
                "--expected-head",
                "stale",
            ]
        )
    assert caught.value.code == 2 and "Stale checkpoint" in capsys.readouterr().err
    assert Path(settings.PLUGIN_DB_PATH).exists() == before


def test_event_directory_symlinks_cannot_escape_audit_root(root, tmp_path):
    (root / "events/.gitkeep").unlink()
    (root / "events").rmdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (root / "events").symlink_to(outside, target_is_directory=True)
    with pytest.raises(ValueError, match="symlink"):
        start(root)
    assert not list(outside.iterdir())

"""Repository evidence only: no services, no ID allocation and no live claims."""

import json
import shutil
from collections import Counter
from pathlib import Path

import pytest

from app.audits.quality_identity import INPUTS, build_inventory

REPO = Path(__file__).resolve().parents[3]


def build(repo=REPO):
    return build_inventory(repo, source_commit="test-base", generated_at="2026-11-09T00:00:00Z")


def test_population_identity_levels_and_no_invented_ids():
    data = build()
    rows = data["products"]
    assert len(rows) == len({r["page_id"] for r in rows}) == 312
    assert [r["page_id"] for r in rows] == sorted(r["page_id"] for r in rows)
    assert not {r["page_id"] for r in rows} & set(
        data["excluded_test_page_ids"] + data["excluded_deleted_page_ids"]
    )
    assert len(data["excluded_test_page_ids"]) == 16
    assert len(data["excluded_deleted_page_ids"]) == 10
    assert Counter(r["identity_status"] for r in rows) == {
        "HISTORICAL_CANONICAL_ALIAS_RESOLVED": 7,
        "HISTORICAL_LEDGER_ONLY": 295,
        "HISTORICAL_PUBLICATION_AND_EMBEDDED_ID": 3,
        "EMBEDDED_ID_ONLY": 6,
        "NOT_VERIFIED": 1,
    }
    assert sum(r["embedded_product_id"] is None for r in rows) == 303
    assert sum(r["known_product_id"] is not None for r in rows) == 305
    assert sum(r["canonical_product_id"] is not None for r in rows) == 7
    assert sum(len(r["historical_alias_ids"]) for r in rows) == 9
    assert data["new_product_ids_issued"] == 0 and not data["live_services_accessed"]
    assert all(r["live_identity_lookup_status"] == "NOT_VERIFIED" for r in rows)
    allowed = set()

    def collect(value):
        if isinstance(value, str):
            allowed.add(value)
        elif isinstance(value, dict):
            for child in value.values():
                collect(child)
        elif isinstance(value, list):
            for child in value:
                collect(child)

    for relative in INPUTS.values():
        collect(json.loads((REPO / "docs/audits/infobox-backfill" / relative).read_text()))
    for row in rows:
        assert all(
            pid is None or pid in allowed
            for pid in [
                row["embedded_product_id"],
                row["known_product_id"],
                row["canonical_product_id"],
                *row["historical_alias_ids"],
            ]
        )


def test_completed_migration_is_historical_not_a_new_conflict_or_execution():
    rows = build()["products"]
    migrated = [r for r in rows if r["canonical_product_id"]]
    assert all(r["identity_status"] == "HISTORICAL_CANONICAL_ALIAS_RESOLVED" for r in migrated)
    assert all(
        r["canonical_migration_status"] == "APPLIED_HISTORICAL_EVIDENCE_ONLY" for r in migrated
    )
    msi = next(
        r for r in migrated if r["canonical_product_id"] == "motherboard:msi:mpgb850iedgetiwifi"
    )
    assert msi["known_product_id"] == "motherboard:msi:mpgb850i엣지tiwifi"
    a4000 = next(r for r in migrated if r["canonical_product_id"] == "gpu:nvidia:rtxa4000")
    assert a4000["known_product_id"] == "gpu:nvidia:rtxa4000d616gb"


def test_revision_drift_and_title_move_are_not_ledger_rewrites():
    rows = build()["products"]
    drift = next(
        r
        for r in rows
        if "HISTORICAL_RECEIPT_REVISION_DRIFT_IMAGE_ONLY_EXPLAINED" in r["historical_flags"]
    )
    assert drift["historical_receipt_revision_id"] == 386 and drift["wiki_revision_id"] == 393
    nvidia = next(r for r in rows if r["page_id"] == 136)
    assert nvidia["wiki_title"] == "NVIDIA RTX PRO 5000 Blackwell 48GB"
    assert nvidia["wiki_revision_id"] == 832 and nvidia["projection_valid"]
    assert nvidia["known_product_id"] is nvidia["canonical_product_id"] is None
    assert nvidia["identity_status"] == "NOT_VERIFIED"


@pytest.fixture
def sources(tmp_path):
    root = tmp_path / "docs/audits/infobox-backfill"
    shutil.copytree(REPO / "docs/audits/infobox-backfill", root)
    return tmp_path


def test_shared_existing_id_is_flagged_without_merging_or_issuing_an_id(sources):
    path = sources / "docs/audits/infobox-backfill" / INPUTS["id_queue"]
    data = json.loads(path.read_text())
    shared = data["items"][0]["existing_product_id"]
    data["items"][1]["existing_product_id"] = shared
    path.write_text(json.dumps(data))
    current = build(sources)
    ambiguous = [p for p in current["products"] if p["identity_status"] == "AMBIGUOUS"]
    assert len(ambiguous) == 2 and current["new_product_ids_issued"] == 0
    assert all(shared in p["shared_identity_links"] for p in ambiguous)


@pytest.mark.parametrize("fault", ["counts", "unknown_classification", "nonterminal_backfill"])
def test_incomplete_population_and_nonterminal_previous_work_are_not_silently_accepted(
    sources, fault
):
    key = "backfill_queue" if fault == "nonterminal_backfill" else "inventory"
    path = sources / "docs/audits/infobox-backfill" / INPUTS[key]
    data = json.loads(path.read_text())
    if fault == "counts":
        data["total_pages"] += 1
    elif fault == "unknown_classification":
        extra = {**data["rows"][0], "page_id": 999999, "review_classification": "unknown"}
        data["rows"].append(extra)
        data["total_pages"] += 1
        data["counts"][extra["status"]] += 1
    else:
        data["items"][0]["terminal"] = False
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError):
        build(sources)


@pytest.mark.parametrize(
    "failure",
    [
        "duplicate_page",
        "bad_population",
        "test_in_product",
        "bad_migration",
        "missing_alias",
        "unbound_queue",
        "publication_drift",
    ],
)
def test_inconsistent_evidence_fails_closed(sources, failure):
    root = sources / "docs/audits/infobox-backfill"
    key = (
        "inventory"
        if failure in {"duplicate_page", "bad_population", "test_in_product"}
        else "migration"
        if failure == "bad_migration"
        else "plan"
        if failure == "missing_alias"
        else "reconciliation"
        if failure == "unbound_queue"
        else "publications"
    )
    path = root / INPUTS[key]
    data = json.loads(path.read_text())
    if failure == "duplicate_page":
        data["rows"].append(data["rows"][0])
    elif failure == "bad_population":
        data["rows"].pop()
    elif failure == "test_in_product":
        next(r for r in data["rows"] if r["review_classification"] == "test_document")[
            "review_classification"
        ] = "product_document"
    elif failure == "bad_migration":
        data["products"][0]["canonical_product_id"] = "fixture-conflict"
    elif failure == "missing_alias":
        data["mappings"][0]["historical_ids"] = []
    elif failure == "unbound_queue":
        data["product_id_queue_checks"][0]["original_title"] = "not the ledger target"
    else:
        data["published"][0]["revision_id"] = 1
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError):
        build(sources)

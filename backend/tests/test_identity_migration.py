"""Canonical identity migration: no wiki writes, no source DB mutation."""

import json
import sqlite3
from copy import deepcopy
from pathlib import Path

import pytest

from app.core.config import settings
from app.plugin import identity_aliases, identity_migration, store, workflow
from tests.test_record_contract import case_record


def sample(model="SG13", number=1):
    source = deepcopy(case_record())
    source["model"] = model
    source["product_id"] = f"case:silverstone:{model.lower()}-legacy"
    source["sources"][0]["applies_to"]["model"] = model
    return source


def setup_case(model="SG13", number=1, *, owner="alice"):
    record = sample(model, number)
    title = f"SilverStone {model}"
    saved = store.save_product_record(
        owner, record, wiki_title=title, wiki_revision_id=70 + number, infobox_hash=None
    )
    assert saved["saved"]
    canonical = f"case:silverstone:{model.lower()}"
    receipt_id = canonical
    submission = f"sub-{number}"
    with store.connect() as conn:
        conn.execute(
            "INSERT INTO document_publications VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (
                submission,
                owner,
                "account-a",
                "wiki-a",
                receipt_id,
                title,
                f"content-{number}",
                70 + number,
                f"https://wiki.test/{model}",
                float(number),
                "{}",
            ),
        )
    merged = deepcopy(record)
    merged["product_id"] = canonical
    live = deepcopy(merged)
    mapping = {
        "queue_index": number,
        "canonical_product_id": canonical,
        "existing_record_id": record["product_id"],
        "previous_publication_id": receipt_id,
        "current_page_title": title,
        "expected_wiki_revision_id": 70 + number,
        "previous_submission_id": submission,
        "existing_record_hash": saved["record_hash"],
        "category": "case",
        "manufacturer": "SilverStone",
        "official_model": model,
    }
    review = {
        "queue_index": number,
        "merged_record": merged,
        "live_projection_record": live,
        "verified_live_revision_id": 70 + number,
        "approved_field_overrides": {},
        "review_status": "approved",
        "approval_scope": "backup_copy_only",
    }
    return mapping, review


def execute(mapping, review, owner="alice"):
    with store.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        return identity_migration._migration(conn, owner, "wiki-a", "account-a", mapping, review)


def test_alias_reconciles_title_and_retains_original_receipt():
    mapping, review = setup_case()
    before = workflow.status("alice", wiki_title="SilverStone SG13")
    assert before["state"] == "ambiguous"
    out = execute(mapping, review)
    assert not out["already"]
    after = workflow.status("alice", wiki_title="SilverStone SG13")
    assert after["product_id"] == mapping["canonical_product_id"]
    assert mapping["existing_record_id"] in after["historical_product_ids"]
    assert after["publications"][0]["product_id"] == mapping["previous_publication_id"]
    same = workflow.status("alice", product_id=mapping["existing_record_id"])
    assert same["product_id"] == mapping["canonical_product_id"]
    assert same["requested_product_id"] == mapping["existing_record_id"]
    assert workflow.status("bob", product_id=mapping["existing_record_id"])["state"] == (
        "not_started"
    )
    with store.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM product_records").fetchone()[0] == 2
        assert conn.execute("SELECT COUNT(*) FROM document_publications").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM product_identity_migrations").fetchone()[0] == 1


def test_legacy_write_rejected_and_idempotent_migration():
    mapping, review = setup_case()
    execute(mapping, review)
    assert execute(mapping, review)["already"]
    record = deepcopy(review["merged_record"])
    record["product_id"] = mapping["existing_record_id"]
    saved = store.save_product_record(
        "alice",
        record,
        wiki_title="SilverStone SG13",
        wiki_revision_id=71,
        infobox_hash=None,
    )
    assert saved["error_code"] == "legacy_product_id_read_only"
    with store.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM product_identity_aliases").fetchone()[0] == 1


def test_third_id_blocks_transaction_and_preserves_receipts():
    mapping, review = setup_case()
    with store.connect() as conn:
        conn.execute(
            "INSERT INTO document_publications VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (
                "sub-third",
                "alice",
                "account-a",
                "wiki-a",
                "case:silverstone:unreviewed",
                "SilverStone SG13",
                "content",
                71,
                "https://wiki.test",
                2.0,
                "{}",
            ),
        )
    with pytest.raises(ValueError, match="unreviewed_third_product_id"):
        execute(mapping, review)
    with store.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM product_identity_aliases").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM product_records").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM document_publications").fetchone()[0] == 2


@pytest.mark.parametrize(
    "change,error",
    [
        ("hash", "original_record_hash_changed"),
        ("revision", "wiki_revision_drift"),
        ("drop_field", "data_loss:stored:fields.volume"),
        ("wrong_model", "official_model_identity_mismatch"),
    ],
)
def test_identity_guards(change, error):
    mapping, review = setup_case()
    if change == "hash":
        mapping["existing_record_hash"] = "bad-hash"
    elif change == "revision":
        review["verified_live_revision_id"] = 72
    elif change == "drop_field":
        del review["merged_record"]["fields"]["volume"]
    elif change == "wrong_model":
        review["merged_record"]["model"] = "SG14"
    with pytest.raises(ValueError, match=error):
        execute(mapping, review)
    with store.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM product_identity_aliases").fetchone()[0] == 0


def test_cross_wiki_receipt_rejects_unsafe_alias():
    mapping, review = setup_case()
    with store.connect() as conn:
        conn.execute(
            "INSERT INTO document_publications VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (
                "sub-other-wiki",
                "alice",
                "account-a",
                "wiki-b",
                mapping["previous_publication_id"],
                "SilverStone SG13",
                "other-hash",
                71,
                "https://other-wiki.test",
                2.0,
                "{}",
            ),
        )
    with pytest.raises(ValueError, match="identity_shared_across_wikis_or_titles"):
        execute(mapping, review)
    with store.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM product_identity_aliases").fetchone()[0] == 0


def test_rejected_pending_review_never_creates_canonical_record():
    mapping, review = setup_case()
    review["review_status"] = "pending_official_fact_review"
    with pytest.raises(ValueError, match="merged_record_review_required"):
        execute(mapping, review)
    with store.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM product_records").fetchone()[0] == 1


def test_unreviewed_changed_fact_is_rejected():
    mapping, review = setup_case()
    review["merged_record"]["fields"]["volume"]["value"] = 12.0
    with pytest.raises(ValueError, match="unreviewed_fact_change"):
        execute(mapping, review)
    review["approved_field_overrides"] = {
        "volume": "Official manufacturer revision independently verified."
    }
    assert not execute(mapping, review)["already"]


def test_alias_chains_and_retargeting_are_rejected():
    with store.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        identity_aliases.register(conn, "alice", "case:old", "case:canonical", "Maker Model")
    with store.connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        with pytest.raises(ValueError, match="canonical_id_is_legacy_alias"):
            identity_aliases.register(conn, "alice", "case:older", "case:old", "Maker Model")
        with pytest.raises(ValueError, match="identity_alias_conflict"):
            identity_aliases.register(conn, "alice", "case:old", "case:other", "Maker Model")


def test_configuration_and_sku_value_changes_need_review():
    before = {
        "fields": {},
        "sources": [{"url": "https://vendor.test/product"}],
        "configurations": [
            {"name": "CPU max", "cpu_cooler_max_height": {"value": 77, "unit": "mm"}}
        ],
        "skus": [{"sku": "SKU-1", "option": "PCIe 5.0"}],
    }
    after = deepcopy(before)
    after["configurations"][0]["cpu_cooler_max_height"]["value"] = 75
    with pytest.raises(ValueError, match="unreviewed_fact_change:wiki:configurations"):
        identity_migration._preserve_facts(before, after, {}, "wiki")
    after = deepcopy(before)
    after["skus"][0]["option"] = "PCIe 4.0"
    with pytest.raises(ValueError, match="unreviewed_fact_change:stored:skus"):
        identity_migration._preserve_facts(before, after, {}, "stored")


def test_evidence_backed_configuration_deduplication():
    before = {
        "fields": {},
        "sources": [{"url": "https://vendor.test/compatibility"}],
        "configurations": [
            {"name": "Legacy CPU max", "cpu_cooler_max_height": {"value": 77, "unit": "mm"}},
            {"name": "Radiator", "gpu_max_length": {"value": 200, "unit": "mm"}},
        ],
    }
    after = deepcopy(before)
    after["configurations"][0]["name"] = "Spine 1"
    aliases = {
        "Legacy CPU max": {
            "to": "Spine 1",
            "reason": "Manufacturer compatibility table confirms identical clearance.",
        }
    }
    with pytest.raises(ValueError, match="data_loss:stored:configurations"):
        identity_migration._preserve_facts(before, after, {}, "stored")
    identity_migration._preserve_facts(before, after, {}, "stored", aliases)
    after["configurations"][0]["cpu_cooler_max_height"]["value"] = 72
    with pytest.raises(ValueError, match="unreviewed_fact_change:stored:configurations"):
        identity_migration._preserve_facts(before, after, {}, "stored", aliases)


def test_sku_missing_details_is_not_identity_preservation():
    before = {
        "fields": {},
        "sources": [],
        "skus": [{"sku": "A4 H2OX5", "option": "PCIe 5.0", "color": "Black"}],
    }
    after = deepcopy(before)
    del after["skus"][0]["option"]
    with pytest.raises(ValueError, match="data_loss:stored:skus"):
        identity_migration._preserve_facts(before, after, {}, "stored")


def test_migration_preserves_version_conflicts_and_unmapped_facts():
    before = {
        "fields": {},
        "sources": [],
        "aliases": ["Legacy Vendor Product"],
        "hardware_revision": "V1",
        "revisions": [{"name": "V1", "condition": "PCIe 4.0 riser"}],
        "source_conflicts": [{"field": "power", "reason": "disputed source"}],
        "unmapped_facts": [{"field": "physical_length", "value": "supplier-specific"}],
    }
    after = deepcopy(before)
    identity_migration._preserve_facts(before, after, {}, "stored")
    for field, expected in (
        ("revisions", "data_loss:stored:revisions"),
        ("source_conflicts", "data_loss:stored:source_conflicts"),
        ("unmapped_facts", "data_loss:stored:unmapped_facts"),
        ("aliases", "data_loss:stored:aliases"),
        ("hardware_revision", "version_scope_changed:stored:hardware_revision"),
    ):
        after = deepcopy(before)
        if field == "hardware_revision":
            after[field] = "V2"
        elif isinstance(after[field], list):
            after[field] = []
        with pytest.raises(ValueError, match=expected):
            identity_migration._preserve_facts(before, after, {}, "stored")


def test_source_scope_cannot_change_during_identity_merge():
    before = {
        "fields": {},
        "sources": [
            {
                "source_id": "official-blue",
                "url": "https://manufacturer.test/model/blue",
                "applies_to": {"model": "Example", "color": "blue"},
            }
        ],
    }
    after = deepcopy(before)
    after["sources"][0]["applies_to"]["color"] = "red"
    with pytest.raises(ValueError, match="source_scope_changed:stored"):
        identity_migration._preserve_facts(before, after, {}, "stored")
    after = deepcopy(before)
    after["sources"][0]["url"] = "https://manufacturer.test/other"
    with pytest.raises(ValueError, match="source_scope_changed:stored"):
        identity_migration._preserve_facts(before, after, {}, "stored")
    after = deepcopy(before)
    after["sources"] = []
    with pytest.raises(ValueError, match="source_provenance_lost:stored"):
        identity_migration._preserve_facts(before, after, {}, "stored")


def test_all_seven_real_candidates_preserve_live_projection():
    """Check the checked-in migration records without touching the live service."""
    root = Path(__file__).resolve().parents[2]
    path = (
        root
        / "docs"
        / "audits"
        / "infobox-backfill"
        / "remediation"
        / "canonical-merged-record-candidates.json"
    )
    data = json.loads(path.read_text(encoding="utf-8"))
    entries = data["items"]
    assert {entry["queue_index"] for entry in entries} == {
        140,
        175,
        245,
        246,
        257,
        261,
        269,
    }
    for entry in entries:
        assert entry["review_status"] == "approved"
        assert entry["approval_scope"] == "backup_copy_only"
        record = deepcopy(entry["merged_record"])
        outcome = identity_migration.normalize_record(record)
        assert outcome["ok"], (entry["queue_index"], outcome["errors"])
        identity_migration._preserve_facts(
            entry["live_projection_record"],
            outcome["normalized_record"],
            entry["approved_field_overrides"],
            "wiki",
            entry.get("approved_configuration_aliases"),
        )


def test_historical_non_product_note_extraction_requires_immutable_backup():
    before = {
        "fields": {},
        "sources": [],
        "unmapped_facts": [
            {"name": "cuda_cores", "value": 6144},
            {"name": "wiki_identity_note", "value": "Historical wiki revision 102"},
        ],
    }
    after = deepcopy(before)
    after["unmapped_facts"] = [before["unmapped_facts"][0]]
    with pytest.raises(ValueError, match="data_loss:stored:unmapped_facts"):
        identity_migration._preserve_facts(before, after, {}, "stored")
    extraction = {
        "wiki_identity_note": {
            "reason": (
                "The wiki revision statement belongs in the immutable migration "
                "history rather than product technical specifications."
            ),
            "evidence_destination": "immutable_original_record_snapshot",
        }
    }
    identity_migration._preserve_facts(before, after, {}, "stored", unmapped_extractions=extraction)
    after["unmapped_facts"].append({"name": "wiki_identity_note", "value": "Revision 999"})
    with pytest.raises(ValueError, match="unmapped_fact_changed_instead_of_extracted"):
        identity_migration._preserve_facts(
            before, after, {}, "stored", unmapped_extractions=extraction
        )


def test_reviewed_candidates_include_complete_field_evidence_inventory():
    root = Path(__file__).resolve().parents[2]
    path = (
        root
        / "docs"
        / "audits"
        / "infobox-backfill"
        / "remediation"
        / "canonical-merged-record-candidates.json"
    )
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data["field_review_completion"]["coverage"] == {
        "fields": 69,
        "differences": 32,
        "unchanged": 22,
        "candidateOnly": 15,
        "knownExclusive": 9,
        "explicitUnknown": 6,
        "unmapped": 14,
        "historical_extractions": 1,
        "conflicting_and_not_asserted": 0,
        "evidence_items_total": 69,
    }
    for item in data["items"]:
        keys = set(item["merged_record"]["fields"])
        counted = (
            {entry["field"] for entry in item["field_review"]}
            | {entry["field"] for entry in item["candidate_only_field_review"]}
            | {entry["field"] for entry in item["unchanged_common_field_review"]}
        )
        assert counted == keys
        assert item["field_coverage"]["all_accounted_for"]
        assert item["review_status"] == "approved"
        assert item["approval_scope"] == "backup_copy_only"
    nvidia = next(item for item in data["items"] if item["queue_index"] == 261)
    assert not any(
        entry.get("name") == "wiki_identity_note"
        for entry in nvidia["merged_record"]["unmapped_facts"]
    )
    assert nvidia["historical_evidence_note"]["original_entry"]["name"] == ("wiki_identity_note")
    assert (
        nvidia["approved_unmapped_fact_extractions"]["wiki_identity_note"]["evidence_destination"]
        == "immutable_original_record_snapshot"
    )


def test_nvidia_editorial_160w_keeps_historical_140w_evidence():
    """An explicit editorial choice is not a claim of manufacturer consensus."""
    path = (
        Path(__file__).resolve().parents[2]
        / "docs"
        / "audits"
        / "infobox-backfill"
        / "remediation"
        / "canonical-merged-record-candidates.json"
    )
    data = json.loads(path.read_text(encoding="utf-8"))
    candidate = next(item for item in data["items"] if item["queue_index"] == 261)
    merged = candidate["merged_record"]
    outcome = identity_migration.normalize_record(deepcopy(merged))
    assert outcome["ok"], outcome["errors"]
    asserted = outcome["normalized_record"]["fields"]["board_power"]
    assert asserted["value"] == 160 and asserted["unit"] == "W"
    assert outcome["normalized_record"]["source_conflicts"] == []
    evidence = next(
        item for item in merged["unmapped_facts"]
        if item.get("name") == "board_power_official_document_discrepancy"
    )
    assert "140 W" in evidence["value"] and "160 W" in evidence["value"]
    sources = {item["source_id"]: item for item in merged["sources"]}
    assert sources[asserted["source_ids"][0]]["url"].endswith(
        "/products/workstations/nvidia-rtx-a4000-datasheet.pdf"
    )
    assert any("gtcs21/rtx-a4000" in item["url"] for item in sources.values())
    assert candidate["source_conflict_review"]["manufacturer_disagreement_resolved"] is False
    assert candidate["approval_scope"] == "backup_copy_only"
    old_140 = {
        "fields": {
            "board_power": {"value": 140, "unit": "W", "source_ids": ["old-140-source"]}
        },
        "sources": [],
    }
    identity_migration._preserve_facts(
        old_140, outcome["normalized_record"], candidate["approved_field_overrides"], "stored"
    )
    with pytest.raises(ValueError, match="unreviewed_fact_change"):
        identity_migration._preserve_facts(
            old_140, outcome["normalized_record"], {}, "stored"
        )

def test_copy_migration_does_not_modify_original(tmp_path):
    mappings, reviewed = [], []
    for i in range(1, 8):
        mapping, review = setup_case(f"SG{i}", i)
        mappings.append(mapping)
        reviewed.append(review)
    source = settings.PLUGIN_DB_PATH
    output = tmp_path / "identity-migrated.sqlite3"
    with sqlite3.connect(source) as conn:
        original = conn.execute("SELECT COUNT(*) FROM product_records").fetchone()[0]
    result = identity_migration.migrate_backup_copy(
        source,
        output,
        {"mappings": mappings},
        {"items": reviewed},
        owner="alice",
        wiki_id="wiki-a",
        account_id="account-a",
    )
    assert result["source_unchanged"]
    assert result["integrity"] == "ok"
    assert len(result["results"]) == 7
    assert result["aliases_count"] == 7
    with sqlite3.connect(source) as conn:
        assert conn.execute("SELECT COUNT(*) FROM product_records").fetchone()[0] == original
        assert conn.execute("SELECT COUNT(*) FROM document_publications").fetchone()[0] == 7
    with sqlite3.connect(output) as conn:
        assert conn.execute("SELECT COUNT(*) FROM product_records").fetchone()[0] == 14
        assert conn.execute("SELECT COUNT(*) FROM document_publications").fetchone()[0] == 7
    assert output.is_file()
    with pytest.raises(FileExistsError):
        identity_migration.migrate_backup_copy(
            source,
            output,
            {"mappings": mappings},
            {"items": reviewed},
            owner="alice",
            wiki_id="wiki-a",
            account_id="account-a",
        )


def test_selected_copy_migration_skips_unresolved_record(tmp_path):
    mappings, reviewed = [], []
    for i in range(1, 8):
        mapping, review = setup_case(f"SG{i}", i)
        if i == 6:
            review["review_status"] = "blocked_official_source_conflict"
            review["approval_scope"] = "blocked"
        mappings.append(mapping)
        reviewed.append(review)
    selected = [1, 2, 3, 4, 5, 7]
    source = settings.PLUGIN_DB_PATH
    output = tmp_path / "selected-approved.sqlite3"
    result = identity_migration.migrate_backup_copy(
        source,
        output,
        {"mappings": mappings},
        {"items": reviewed},
        owner="alice",
        wiki_id="wiki-a",
        account_id="account-a",
        selected_queue_indices=selected,
    )
    assert result["selected_queue_indices"] == selected
    assert result["skipped_queue_indices"] == [6]
    assert result["aliases_count"] == 6
    assert len(result["results"]) == 6
    assert result["source_unchanged"]
    with sqlite3.connect(source) as conn:
        assert conn.execute("SELECT COUNT(*) FROM product_records").fetchone()[0] == 7
    with sqlite3.connect(output) as conn:
        assert conn.execute("SELECT COUNT(*) FROM product_records").fetchone()[0] == 13
        assert conn.execute("SELECT COUNT(*) FROM product_identity_aliases").fetchone()[0] == 6
        assert conn.execute("SELECT COUNT(*) FROM document_publications").fetchone()[0] == 7
    all_output = tmp_path / "full-must-fail.sqlite3"
    with pytest.raises(ValueError, match="merged_record_review_required"):
        identity_migration.migrate_backup_copy(
            source,
            all_output,
            {"mappings": mappings},
            {"items": reviewed},
            owner="alice",
            wiki_id="wiki-a",
            account_id="account-a",
        )
    assert not all_output.exists()
    for indices in ([], [1, 1], [8], [1, 2, 8]):
        path = tmp_path / ("bad-selection-" + "-".join(map(str, indices)) + ".db")
        with pytest.raises(ValueError, match="invalid_migration_selection"):
            identity_migration.migrate_backup_copy(
                source,
                path,
                {"mappings": mappings},
                {"items": reviewed},
                owner="alice",
                wiki_id="wiki-a",
                account_id="account-a",
                selected_queue_indices=indices,
            )
        assert not path.exists()


def test_backup_copy_approval_scope_required():
    mapping, reviewed = setup_case()
    del reviewed["approval_scope"]
    with pytest.raises(ValueError, match="merged_record_review_required"):
        execute(mapping, reviewed)
    with store.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM product_identity_aliases").fetchone()[0] == 0


def test_bad_copy_plan_leaves_no_output(tmp_path):
    mapping, review = setup_case()
    output = tmp_path / "bad-migration.sqlite3"
    with pytest.raises(ValueError, match="unexpected_identity_plan"):
        identity_migration.migrate_backup_copy(
            settings.PLUGIN_DB_PATH,
            output,
            {"mappings": [mapping]},
            {"items": [review]},
            owner="alice",
            wiki_id="wiki-a",
            account_id="account-a",
        )
    assert not output.exists()

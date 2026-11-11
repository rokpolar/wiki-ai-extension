"""Offline safety checks for the reviewed Phase 2 corpus; never contact live services."""

import difflib
import hashlib
import json
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

import mwparserfromhell
import pytest
from jsonschema import Draft202012Validator

from app.products.record import normalize_record
from app.products.schema import CATEGORIES
from app.products.wiki_record import read

AUDIT = Path(__file__).resolve().parents[3] / "docs/audits/infobox-backfill"
REMEDIATION = AUDIT / "remediation"
READINESS = json.loads((REMEDIATION / "backfill-readiness.json").read_text())
PROPOSALS = [
    json.loads((REMEDIATION / item["proposal"]).read_text()) for item in READINESS["items"]
]
PROPOSAL_SCHEMA = {
    "type": "object",
    "required": [
        "mode",
        "status",
        "wiki_guard",
        "writes",
        "approval",
        "existing_storage",
        "proposed_record",
        "patch",
        "validation",
        "required_decisions",
    ],
    "properties": {
        "mode": {"const": "PREPARE_ONLY"},
        "status": {"enum": ["READY_FOR_REVIEW", "NEEDS_REVIEW", "BLOCKED", "NOT_APPLICABLE"]},
        "wiki_guard": {
            "type": "object",
            "required": [
                "page_id",
                "expected_revision_id",
                "wikitext_sha256",
                "infobox_sha256",
                "revision_matches_queue",
            ],
            "properties": {
                "page_id": {"type": "integer", "minimum": 1},
                "expected_revision_id": {"type": "integer", "minimum": 1},
                "wikitext_sha256": {"type": "string", "pattern": "^[a-f0-9]{64}$"},
                "infobox_sha256": {"type": "string", "pattern": "^[a-f0-9]{64}$"},
                "revision_matches_queue": {"const": True},
            },
        },
        "proposed_record": {"type": ["object", "null"]},
        "patch": {"type": ["object", "null"]},
        "required_decisions": {"type": "array", "minItems": 1},
    },
}


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


def params(text):
    boxes = mwparserfromhell.parse(text).filter_templates(recursive=False)
    assert len(boxes) == 1
    return {str(p.name).strip(): str(p.value).strip() for p in boxes[0].params}


def assert_known_references(value, known):
    if isinstance(value, dict):
        if "source_ids" in value:
            assert isinstance(value["source_ids"], list)
            assert all(isinstance(s, str) and s in known for s in value["source_ids"])
        for child in value.values():
            assert_known_references(child, known)
    elif isinstance(value, list):
        for child in value:
            assert_known_references(child, known)


def test_inventory_population_is_complete_and_tests_are_never_candidates():
    inventory = json.loads((AUDIT / "inventory/before-backfill-2026-11-08.json").read_text())
    comparison = inventory["population_comparison"]
    assert inventory["writes"] == "none"
    assert inventory["total_pages"] == len(inventory["rows"]) == 338
    assert len({row["page_id"] for row in inventory["rows"]}) == 338
    assert Counter(row["status"] for row in inventory["rows"]) == inventory["counts"]
    assert inventory["counts"] == {"valid_projection": 308, "legacy_without_projection": 30}
    tests = [r for r in inventory["rows"] if r["review_classification"] == "test_document"]
    products = [r for r in inventory["rows"] if r["review_classification"] == "product_document"]
    assert len(tests) == 16
    assert all(not r["agent_ready_candidate"] for r in tests)
    assert len(products) == 322
    assert {r["page_title"] for r in products if r["status"] == "legacy_without_projection"} == {
        p["page_title"] for p in PROPOSALS
    }
    assert all(isinstance(r["wiki_revision_id"], int) for r in inventory["rows"])
    assert comparison["all_page_ids_match_previous_audit"]
    assert comparison["revision_changes"] == []
    assert comparison["template_alias_additional_pages"] == 0
    assert len(comparison["template_aliases_checked"]) == 7
    assert len(comparison["excluded_without_product_template"]) == 7
    assert all(
        row["supplemental_record_validation"]
        == {"normalize_record_ok": True, "all_nested_source_references_valid": True}
        for row in inventory["rows"]
        if row["status"] == "valid_projection"
    )


def test_readiness_summary_matches_every_proposal_and_has_no_write_authority():
    assert READINESS["mode"] == "PREPARE_ONLY"
    assert READINESS["publication_authorized"] is False
    assert len(PROPOSALS) == READINESS["total_targets"] == 14
    assert len({p["page_title"] for p in PROPOSALS}) == 14
    assert Counter(p["status"] for p in PROPOSALS) == READINESS["counts"]
    assert sum(p["proposed_record"] is not None for p in PROPOSALS) == 9
    assert sum(bool(p["validation"].get("ready_gate_pass")) for p in PROPOSALS) == 3
    queue = json.loads((REMEDIATION / "queue.json").read_text())["items"]
    assert {p["page_title"] for p in PROPOSALS} == {p["wiki_title"] for p in queue}
    assert sum(p["existing_storage"]["record_count"] for p in PROPOSALS) == 2
    for item, proposal in zip(READINESS["items"], PROPOSALS, strict=True):
        assert item["status"] == proposal["status"]
        assert item["wiki_revision_id"] == proposal["wiki_guard"]["expected_revision_id"]


@pytest.mark.parametrize("proposal", PROPOSALS, ids=lambda p: p["page_title"])
def test_proposal_guards_normalization_and_review_patch(proposal):
    Draft202012Validator(PROPOSAL_SCHEMA).validate(proposal)
    assert not any(proposal["writes"].values())
    assert proposal["approval"]["publish_authorized"] is False
    assert proposal["wiki_guard"]["final_recheck"]["revision_unchanged"] is True
    assert proposal["wiki_guard"]["final_recheck"]["wikitext_sha256_unchanged"] is True
    preflight = proposal["identity_guard"]["snapshot_preflight"]
    assert preflight["collision_found"] is False
    assert preflight["authorizes_allocation_or_write"] is False
    assert preflight["record_hashes_unchanged_since_initial_read"] is True
    assert sha(proposal["before_infobox_wikitext"]) == proposal["wiki_guard"]["infobox_sha256"]
    assert params(proposal["before_infobox_wikitext"]) == proposal["current_infobox"]
    record = proposal["proposed_record"]
    if record is None:
        assert proposal["status"] in {"BLOCKED", "NOT_APPLICABLE"}
        assert proposal["patch"] is None
        assert not proposal["validation"].get("ready_gate_pass")
        return

    assert proposal["status"] in {"READY_FOR_REVIEW", "NEEDS_REVIEW"}
    assert (
        sha(json.dumps(record, ensure_ascii=False, sort_keys=True, separators=(",", ":")))
        == (proposal["candidate_record_sha256"])
    )
    normalized = normalize_record(record)
    assert normalized["ok"], normalized["errors"]
    assert_known_references(record, {s["source_id"] for s in record["sources"]})
    for existing in proposal["existing_storage"]["records"]:
        assert existing["product_id"] == record["product_id"]
        assert proposal["historical_record_preservation"]["original_sources_retained"]
        assert proposal["historical_record_preservation"]["original_aliases_retained"]

    patch = proposal["patch"]
    assert patch["publish_allowed"] is False
    assert patch["scope"] == "infobox_only"
    assert patch["replace_occurrences_required"] == 1
    assert patch["before"] == proposal["before_infobox_wikitext"]
    assert patch["outside_infobox_sha256_before"] == patch["outside_infobox_sha256_after"]
    before, after = params(patch["before"]), params(patch["after"])
    assert set(before) <= set(after)  # No legacy parameter, even an empty one, is removed.
    assert after.get("사진") == before.get("사진")
    assert patch["image_parameters_before"] == patch["image_parameters_after"]
    for key in patch["uncovered_legacy_parameters"] + patch["preserved_pending_review_parameters"]:
        assert before[key] == after[key]  # Pending facts cannot disappear in a partial preview.
    assert patch["unified_diff"] == "".join(
        difflib.unified_diff(
            patch["before"].splitlines(keepends=True),
            patch["after"].splitlines(keepends=True),
            fromfile=f"{proposal['page_title']}@{proposal['wiki_guard']['expected_revision_id']}",
            tofile=f"{proposal['page_title']}@REVIEW_ONLY",
        )
    )
    result = read(
        SimpleNamespace(
            wikitext=patch["after"], revision_id=proposal["wiki_guard"]["expected_revision_id"]
        ),
        {
            "category": record["category"],
            "manufacturer": record["manufacturer"],
            "model": record["model"],
        },
    )
    is_ready = proposal["status"] == "READY_FOR_REVIEW"
    assert result["projection_valid"] is is_ready
    assert proposal["validation"]["ready_gate_pass"] is is_ready
    if is_ready:
        assert not proposal["reasons"]
        assert not patch["uncovered_legacy_parameters"]
        assert not patch["semantic_display_gaps"]
        assert after == {**before, **normalized["infobox_fields"]}
        assert (
            str(mwparserfromhell.parse(patch["after"]).filter_templates()[0].name).strip()
            == (CATEGORIES[record["category"]]["template"])
        )


def test_priority_candidates_keep_dimension_axes_and_conditional_limits():
    z5i = next(p for p in PROPOSALS if p["audit_index"] == 188)["proposed_record"]
    assert z5i["model_number"] == "GC-MKGW1-Z5I"
    assert z5i["fields"]["dimensions"]["axes"] == {"W": 190, "D": 307.5, "H": 417.5}
    gpu = [c for c in z5i["configurations"] if "gpu_max_length" in c]
    assert [(c["name"], c["gpu_max_length"]["value"]) for c in gpu] == [
        ("HDD 미장착", 330),
        ("HDD 장착", 230),
    ]
    assert all(c["condition"] for c in gpu)
    zotac = next(p for p in PROPOSALS if p["audit_index"] == 337)
    assert zotac["proposed_record"]["product_id"] == (
        "gpu:zotac:geforce-rtx-4080-super-trinity-black-edition-16gb"
    )
    fields = zotac["proposed_record"]["fields"]
    assert [fields[k]["value"] for k in ("length", "height", "thickness")] == [
        306.8,
        119.4,
        58.5,
    ]
    assert fields["board_power"]["value"] == 320
    assert fields["chip_tdp"]["state"] == "unknown"
    assert fields["price"]["state"] == "unknown"
    assert fields["release_date"]["source_ids"] == ["zotac-availability-20261108"]
    assert zotac["existing_storage"]["records"][0]["record_hash"] == (
        "b1a8385ee2380a3f51eadf8a8bcc65ce030bc407911c13d150f60a4620e10bc3"
    )
    north = next(p for p in PROPOSALS if p["audit_index"] == 185)["proposed_record"]
    assert len(north["skus"]) == 4
    assert [
        c["cpu_cooler_max_height"]["value"]
        for c in north["configurations"]
        if "cpu_cooler_max_height" in c
    ] == [145, 170, 170]
    assert [
        c["gpu_max_length"]["value"] for c in north["configurations"] if "gpu_max_length" in c
    ] == [355, 300]


def test_held_conflicts_and_duplicate_are_not_silently_promoted():
    by_index = {p["audit_index"]: p for p in PROPOSALS}
    b4 = by_index[262]
    assert b4["status"] == "NEEDS_REVIEW"
    assert "CPU 높이" in b4["patch"]["uncovered_legacy_parameters"]
    assert params(b4["patch"]["after"])["CPU 높이"] == "168 mm"
    assert all("cpu_cooler_max_height" not in c for c in b4["proposed_record"]["configurations"])
    nvidia = by_index[278]
    assert nvidia["proposed_record"]["fields"]["memory_size"]["value"] == 48
    assert nvidia["proposed_record"]["fields"]["memory_bus"]["value"] == 384
    assert nvidia["status"] == "NEEDS_REVIEW"
    intel = by_index[340]
    assert intel["status"] == "NOT_APPLICABLE"
    assert intel["duplicate_comparison"]["projection_valid"] is True
    assert intel["duplicate_comparison"]["merge_or_redirect_executed"] is False

import pytest
from jsonschema import Draft202012Validator

import app.storage.draft_rows as draft_rows
from app.drafts import completion as draft_completion
from app.drafts import service as drafts
from app.integrations.mediawiki.revisions import PageSnapshot
from app.policy.validate import validate_draft
from app.products.record import normalize_record
from app.products.schema import schema_document
from app.wikitext.patches import apply_section_patches, section_spans
from tests.draft_helpers import save_private_draft
from tests.product_helpers import frozen_record
from tests.support.policy_drafts import _draft_env, _fn, _Wiki
from tests.support.record_contract import case_record

BASE = "{{Case|이름=SilverStone SG13}}\n== 개요 ==\n원문이다. 기존 문장이다.\n== 상세 ==\n보존한다.<ref>출처</ref>\n[[분류:케이스]]\n"


def test_patch_changes_only_body_and_refuses_ambiguity():
    section = section_spans(BASE, 42)[0]
    patch = {
        "section_id": section["section_id"],
        "expected_body_hash": section["body_hash"],
        "new_body_wikitext": "새 문장이다.",
    }
    new = apply_section_patches(BASE, 42, [patch])
    assert new.startswith(BASE[: section["body_start"]])
    assert new[new.index("== 상세 ==") :] == BASE[section["body_end"] :]
    with pytest.raises(ValueError, match="section_not"):
        apply_section_patches(BASE, 43, [patch])
    with pytest.raises(ValueError, match="overlapping"):
        apply_section_patches(BASE, 42, [patch, patch])
    with pytest.raises(ValueError, match="hash"):
        apply_section_patches(BASE, 42, [{**patch, "expected_body_hash": "wrong"}])
    duplicated = BASE + "== 개요 ==\n다른 본문\n"
    with pytest.raises(ValueError, match="section_not"):
        apply_section_patches(duplicated, 42, [patch])


def test_patched_removal_of_reference_is_still_rejected():
    section = section_spans(BASE, 42)[1]
    changed = apply_section_patches(
        BASE,
        42,
        [
            {
                "section_id": section["section_id"],
                "expected_body_hash": section["body_hash"],
                "new_body_wikitext": "새 본문\n[[분류:케이스]]",
            }
        ],
    )
    assert not validate_draft(changed, template_name=None, mode="edit", base_wikitext=BASE)["ok"]


def test_every_schema_example_is_real_validator_input():
    for item in schema_document()["categories"].values():
        Draft202012Validator.check_schema(item["json_schema"])
        Draft202012Validator(item["json_schema"]).validate(item["example"])
        assert normalize_record(item["example"])["ok"]


def test_edit_patch_tool_checks_revision_and_preserves_outside_scope(monkeypatch):
    wiki = _Wiki(PageSnapshot("SilverStone SG13", True, 42, "t", BASE, "u"))
    _draft_env(monkeypatch, wiki)
    section = _fn("get_wiki_page")(page_title="SilverStone SG13")["sections"][0]
    args = {
        "page_title": "SilverStone SG13",
        "mode": "edit",
        "base_revision_id": 42,
        "patches": [
            {
                "section_id": section["section_id"],
                "expected_body_hash": section["body_hash"],
                "new_body_wikitext": "새 문장이다. 두 문장이다.",
            }
        ],
    }
    draft = save_private_draft(**args)
    stored = draft_rows.get_draft(draft["draft_id"], "alice")
    assert stored["wikitext"].endswith(BASE[section["body_end"] :])
    wiki.page = PageSnapshot("SilverStone SG13", True, 43, "t", BASE, "u")
    with pytest.raises(ValueError, match="바뀌었습니다"):
        save_private_draft(**args)
    assert drafts.preview(stored, wiki_cookies={})["stale"] == "page_changed_since_draft"


def test_cross_product_draft_and_explicit_stale_reconciliation(monkeypatch):
    from app.wikitext.wikitext import generate_wikitext

    record = case_record()
    normalized = normalize_record(record)
    original = generate_wikitext(
        "Case", normalized["infobox_fields"], "== 개요 ==\n본문이다. 두 문장이다."
    )
    wiki = _Wiki(PageSnapshot("SilverStone SG13", True, 1, "t", original, "u"))
    _draft_env(monkeypatch, wiki)
    saved = frozen_record(record=record, wiki_title="SilverStone SG13")
    rejected = save_private_draft(
        page_title="Other product",
        mode="new",
        template_name="Case",
        fields={"이름": "Other product"},
        product_id=record["product_id"],
        record_hash=saved["record_hash"],
    )
    assert rejected["error_code"] == "product_draft_identity_conflict"


def test_axp90_x53_record_checkpoint_completes_after_interruption(monkeypatch):
    from app.products.contract import example_record

    record = example_record("cpu_cooler")
    record.update(
        product_id="cpu_cooler:thermalright:axp90-x53",
        manufacturer="Thermalright",
        model="AXP90-X53",
    )
    record["sources"][0]["applies_to"]["model"] = "AXP90-X53"
    record["fields"]["total_height"] = {
        "value": 53,
        "unit": "mm",
        "source_ids": ["s1"],
        "value_origin": "calculated",
        "derivation": {
            "operation": "sum",
            "inputs": ["/fields/heatsink_height", "/fields/fan_thickness"],
        },
    }
    wiki = _Wiki(PageSnapshot("Thermalright AXP90-X53", False, None, None, "", "u"))
    _draft_env(monkeypatch, wiki)
    saved = frozen_record(record=record)
    assert saved["saved"]
    from app.cli.product_operations import get_product_history
    from tests.support.draft_publication import PRINCIPAL

    assert (
        get_product_history(PRINCIPAL, product_id=record["product_id"])["last_successful_step"]
        == "record_saved"
    )
    draft = save_private_draft(
        page_title="Thermalright AXP90-X53",
        mode="new",
        template_name="CPU쿨러",
        fields=saved["infobox_fields"],
        body_wikitext="== 개요 ==\n저상형 쿨러이다.\n== 상세 ==\n방열판과 팬을 합산한 높이는 53 mm이다.<ref>https://example.com/product</ref>\n== 각주 ==\n<references />",
        product_id=record["product_id"],
        record_hash=saved["record_hash"],
    )
    result = draft_completion.complete(
        "alice",
        product_id=record["product_id"],
        draft_id=draft["draft_id"],
        record_hash=saved["record_hash"],
        content_hash=draft["content_hash"],
        source_review=[
            {
                "source_ids": ["s1"],
                "evidence": "Compared heatsink, fan and 53 mm arithmetic with source",
                "scope": "claims",
            },
            {
                "source_ids": ["s1"],
                "evidence": "Verified sourced 53 mm low-profile fit against case clearance",
                "scope": "sff_fit",
            },
        ],
    )
    assert result["outcome"] == "draft_reported", result
    assert result["claim_verification"] == "client_reviewed"
    assert not result["server_source_verified"] and not wiki.saved

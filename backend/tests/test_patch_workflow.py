import pytest
from jsonschema import Draft202012Validator

from app.content.patches import apply_section_patches, section_spans
from app.integrations.mediawiki.revisions import PageSnapshot
from app.plugin import drafts, store
from app.policy.validate import validate_draft
from app.products.record import normalize_record
from app.products.schema import schema_document
from tests.test_policy_drafts import _draft_env, _fn, _Wiki
from tests.test_record_contract import case_record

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


def test_record_saved_interruption_resumes_to_same_draft_and_preview(monkeypatch):
    wiki = _Wiki(PageSnapshot("SilverStone SG13", False, None, None, "", "u"))
    _draft_env(monkeypatch, wiki)
    record = case_record()
    record["fields"]["volume_method"] = {"value": "manufacturer_stated"}
    saved = _fn("save_product_record")(record=record, idempotency_key="seed-record")
    assert saved["saved"]
    state = _fn("get_product_draft_status")(product_id=record["product_id"])
    assert state["last_successful_step"] == "record_saved"
    args = {
        "page_title": "SilverStone SG13",
        "mode": "new",
        "template_name": "Case",
        "fields": saved["infobox_fields"],
        "body_wikitext": "== 개요 ==\n소형 케이스이다.\n== 상세 ==\n공식 부피가 확인되었다.<ref>https://maker.example/sg13</ref>\n== 각주 ==\n<references />",
        "product_id": record["product_id"],
        "record_hash": saved["record_hash"],
        "sources": record["sources"],
        "idempotency_key": "seed-draft",
    }
    draft = _fn("save_wiki_draft")(**args)
    assert _fn("save_wiki_draft")(**args)["draft_id"] == draft["draft_id"]
    evidence = [
        {
            "source_ids": ["s1"],
            "evidence": "Compared volume and model with official specification",
            "scope": "claims",
        }
    ]
    result = _fn("complete_product_draft")(
        product_id=record["product_id"],
        draft_id=draft["draft_id"],
        record_hash=saved["record_hash"],
        content_hash=draft["content_hash"],
        source_review=evidence,
    )
    assert result["outcome"] == "draft_reported", result
    assert not result["server_source_verified"]
    assert (
        _fn("get_product_draft_status")(product_id=record["product_id"])["outcome"]
        == "draft_reported"
    )
    assert wiki.saved == []
    assert store.product_drafts(record["product_id"], "bob") == []
    assert (
        _fn("save_wiki_draft")(**{**args, "body_wikitext": "different"})["error_code"]
        == "idempotency_conflict"
    )
    assert not _fn("save_product_record")(record={**record, "model": "Other model"})["saved"]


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
    draft = _fn("save_wiki_draft")(**args)
    stored = store.get_draft(draft["draft_id"], "alice")
    assert stored["wikitext"].endswith(BASE[section["body_end"] :])
    wiki.page = PageSnapshot("SilverStone SG13", True, 43, "t", BASE, "u")
    with pytest.raises(ValueError, match="바뀌었습니다"):
        _fn("save_wiki_draft")(**args)
    assert drafts.preview(stored, wiki_cookies={})["stale"] == "page_changed_since_draft"


def test_cross_product_draft_and_explicit_stale_reconciliation(monkeypatch):
    from app.content.wikitext import generate_wikitext

    record = case_record()
    normalized = normalize_record(record)
    original = generate_wikitext(
        "Case", normalized["infobox_fields"], "== 개요 ==\n본문이다. 두 문장이다."
    )
    wiki = _Wiki(PageSnapshot("SilverStone SG13", True, 1, "t", original, "u"))
    _draft_env(monkeypatch, wiki)
    saved = _fn("save_product_record")(record=record, wiki_title="SilverStone SG13")
    rejected = _fn("save_wiki_draft")(
        page_title="Other product",
        mode="new",
        template_name="Case",
        fields={"이름": "Other product"},
        product_id=record["product_id"],
        record_hash=saved["record_hash"],
    )
    assert rejected["error_code"] == "product_draft_identity_conflict"
    changed = original.replace("11.5 L", "12 L")
    wiki.page = PageSnapshot("SilverStone SG13", True, 2, "t", changed, "u")
    assert _fn("save_product_record")(record=record)["error_code"] == "record_stale"
    checked = _fn("check_product_record")(product_id=record["product_id"], proposed_record=record)
    assert checked["current_wiki_revision_id"] == 2
    restored = _fn("save_product_record")(
        record=record, expected_record_hash=checked["record_hash"], expected_wiki_revision_id=2
    )
    assert restored["saved"] and restored["wiki_revision_id"] == 2


def test_no_changes_records_comparison_without_a_draft_or_publication(monkeypatch):
    from app.content.wikitext import generate_wikitext

    record = case_record()
    normalized = normalize_record(record)
    text = generate_wikitext(
        "Case", normalized["infobox_fields"], "== 개요 ==\n본문이다. 두 문장이다."
    )
    wiki = _Wiki(PageSnapshot("SilverStone SG13", True, 9, "t", text, "u"))
    _draft_env(monkeypatch, wiki)
    saved = _fn("save_product_record")(record=record, wiki_title="SilverStone SG13")
    result = _fn("complete_product_draft")(
        product_id=record["product_id"],
        record_hash=saved["record_hash"],
        no_changes=True,
        wiki_revision_id=9,
        source_review=[
            {
                "source_ids": ["s1"],
                "evidence": "Compared existing body and source; no new facts",
                "scope": "claims",
            }
        ],
    )
    assert result["outcome"] == "done"
    assert _fn("get_product_draft_status")(product_id=record["product_id"])["outcome"] == "done"
    assert not store.product_drafts(record["product_id"], "alice") and not wiki.saved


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
    saved = _fn("save_product_record")(record=record)
    assert saved["saved"]
    assert (
        _fn("get_product_draft_status")(product_id=record["product_id"])["last_successful_step"]
        == "record_saved"
    )
    draft = _fn("save_wiki_draft")(
        page_title="Thermalright AXP90-X53",
        mode="new",
        template_name="CPU쿨러",
        fields=saved["infobox_fields"],
        body_wikitext="== 개요 ==\n저상형 쿨러이다.\n== 상세 ==\n방열판과 팬을 합산한 높이는 53 mm이다.<ref>https://example.com/product</ref>\n== 각주 ==\n<references />",
        product_id=record["product_id"],
        record_hash=saved["record_hash"],
    )
    result = _fn("complete_product_draft")(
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

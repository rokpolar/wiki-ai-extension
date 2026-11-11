"""Shared minimal publication gates, including immutable legacy-draft upgrades."""

import asyncio
import json

import pytest
from jsonschema import Draft202012Validator

from app.core.versions import EDITORIAL_POLICY_VERSION, PRODUCT_SCHEMA_VERSION
from app.plugin import draft_management, publication, saving, store, tools, workflow
from app.policy.validate import validate_draft
from app.products.contract import example_record, record_schema
from app.products.record import normalize_record
from app.products.schema import CATEGORIES
from tests.publication_helpers import publish_draft
from tests.test_automation_policy import family_record
from tests.test_draft_publication import PRINCIPAL
from tests.test_policy_drafts import _allow_publish, _Ctx, _fn
from tests.test_product_pipeline import BODY, configure, prepare, submit
from tests.test_record_contract import case_record


@pytest.mark.parametrize("category", list(CATEGORIES))
def test_all_categories_complete_without_sff_or_review_notes(monkeypatch, category):
    configure(monkeypatch)
    record = example_record(category)
    if category == "case":
        record["fields"] = {}  # No volume, measurement method or form-factor evidence.
    p = _fn("prepare_product")(category, record["manufacturer"], record["model"], "no-fit-check")
    record["product_id"] = p["product"]["product_id"]
    result = asyncio.run(
        _fn("submit_product")(
            p["preparation_id"],
            "draft",
            "one",
            record=record,
            body_wikitext="== 상세 ==\n제품이다.<ref>https://example.com/product</ref>",
        )
    )
    assert result["outcome"] == "draft_reported", result
    assert result["claim_verification"] == "unverified" and not result["server_source_verified"]
    assert "eligibility" not in result and not result["review_items"]


def test_no_measurement_method_or_optional_review_explanations_required_to_publish(monkeypatch):
    wiki = configure(monkeypatch)
    p = prepare()
    result = submit(p, "publish", record=case_record(), source_review=None, reviews=None)
    assert result["published"] and len(wiki.saved) == 1
    assert store.get_completion(result["draft_id"], "alice")["claim_verification"] == "unverified"


def test_malformed_optional_notes_and_retired_sff_metadata_never_gate(monkeypatch):
    configure(monkeypatch)
    result = submit(
        prepare(),
        source_review=[{"scope": "sff_fit"}, {"bad": "note"}],
        reviews=[{"issue_id": "old"}],
    )
    assert result["outcome"] == "draft_reported", result
    assert result["claim_verification"] == "unverified" and result["warnings"]


def test_long_multiline_text_is_valid_record_input_and_advisory_in_drafts():
    record = example_record("accessory")
    text = "제품의 긴 설명 " * 20 + "\n추가 설명"
    record["fields"]["accessory_type"] = {"value": text, "source_ids": ["s1"]}
    Draft202012Validator(record_schema("accessory")).validate(record)
    result = normalize_record(record)
    assert result["ok"], result
    rendered = "{{잡템|이름=Example Example Model|종류=" + text + "}}"
    validation = validate_draft(rendered, template_name="잡템")
    assert validation["ok"] and not validation["review_items"]
    assert any(w["code"] == "infobox_long_value" for w in validation["warnings"])


def test_rewrite_ratio_is_not_checked_but_actual_reference_loss_is():
    protected = "<ref>https://maker.example/specs</ref>[[분류:케이스]][[파일:a.png]]"
    old = "{{Case|이름=A}}\n" + "기존 설명 " * 200 + protected
    new = "{{Case|이름=A}}\n짧은 새 설명." + protected
    result = validate_draft(new, template_name="Case", mode="edit", base_wikitext=old)
    assert result["ok"] and not result["review_items"]
    assert all(i["code"] != "broad_rewrite" for i in result["warnings"] + result["info"])
    dropped = validate_draft(
        new.replace(protected, ""), template_name="Case", mode="edit", base_wikitext=old
    )
    assert not dropped["ok"]
    assert {i["kind"] for i in dropped["errors"]} == {"ref", "category", "file"}
    assert validate_draft(
        new.replace(protected, ""),
        template_name="Case",
        mode="edit",
        base_wikitext=old,
        edit_policy="replace_product",
    )["ok"]


def test_missing_version_heading_warns_while_mixed_infobox_facts_block(monkeypatch):
    configure(monkeypatch)
    monkeypatch.setattr(
        saving, "get_template_data", lambda name: {"params": {"이름": {}, "제조사": {}, "부피": {}}}
    )
    record = family_record()
    saved = _fn("save_product_record")(record)
    args = dict(
        page_title="Example Example Model",
        mode="new",
        template_name="Case",
        fields=saved["infobox_fields"],
        body_wikitext=BODY,
        product_id=record["product_id"],
        record_hash=saved["record_hash"],
    )
    draft = _fn("save_wiki_draft")(**args)
    assert draft["saved"] and draft["validation"]["ok"], draft
    assert any(
        w["code"] == "revision_sections_missing" and w["severity"] == "warning"
        for w in draft["validation"]["warnings"]
    )
    assert (
        _fn("complete_product_draft")(
            record["product_id"], draft["draft_id"], saved["record_hash"], draft["content_hash"]
        )["outcome"]
        == "draft_reported"
    )
    bad = _fn("save_wiki_draft")(**{**args, "fields": {**args["fields"], "부피": "9.9 L"}})
    assert not bad["saved"] and bad["error_code"] == "mixed_revision_infobox"


def linked_style_draft(monkeypatch):
    wiki = configure(monkeypatch)
    saved = _fn("save_product_record")(case_record())
    draft = _fn("save_wiki_draft")(
        page_title="SilverStone SG13",
        mode="new",
        template_name="Case",
        fields=saved["infobox_fields"],
        body_wikitext=BODY + "\n== 조립 팁 ==\nTODO: 확인하지 못했다.",
        product_id=case_record()["product_id"],
        record_hash=saved["record_hash"],
    )
    return wiki, draft


@pytest.mark.parametrize("channel", ["legacy", "web"])
def test_publication_paths_need_no_separate_completion_or_review_explanation(monkeypatch, channel):
    wiki, draft = linked_style_draft(monkeypatch)
    assert store.get_completion(draft["draft_id"], "alice") is None
    ready = _fn("get_wiki_draft")(draft["draft_id"])["publish_readiness"]
    assert ready["ready"], ready
    if channel == "web":
        request = store.get_draft(draft["draft_id"], "alice")
        response = publication.web_decision(
            PRINCIPAL, draft["draft_id"], draft["content_hash"], {}, "approve"
        )
        assert response["approval_status"] == "approved", response
        result = asyncio.run(
            publication.publish(PRINCIPAL, draft["draft_id"], draft["content_hash"], {})
        )
        assert request["wikitext"] == wiki.saved[0]
    else:
        result = asyncio.run(
            publish_draft(draft["draft_id"], draft["content_hash"], ctx=_Ctx(_allow_publish()))
        )
    assert result["published"] and len(wiki.saved) == 1


@pytest.mark.parametrize("mode", ["draft", "publish"])
def test_integrated_submission_upgrades_old_draft_once_without_rewriting(monkeypatch, mode):
    wiki = configure(monkeypatch)
    monkeypatch.setattr(draft_management, "get_template_data", tools.get_template_data)
    first = submit(prepare(), source_review=None)
    parent = store.get_draft(first["draft_id"], "alice")
    old_validation = {
        **parent["validation"],
        "ok": False,
        "errors": [{"code": "author_note"}],
        "review_items": [{"code": "generic_advice"}],
    }
    with store.connect() as conn:
        conn.execute(
            "UPDATE drafts SET policy_version='old',schema_version='old',validation_json=? WHERE draft_id=?",
            (json.dumps(old_validation), parent["draft_id"]),
        )
    p = _fn("prepare_product")("case", "SilverStone", "SG13", "upgrade")
    args = dict(
        preparation_id=p["preparation_id"],
        mode=mode,
        idempotency_key="upgrade",
        draft_id=parent["draft_id"],
    )
    result = asyncio.run(_fn("submit_product")(**args))
    assert result["outcome"] == ("published" if mode == "publish" else "draft_reported"), result
    child = store.get_draft(result["draft_id"], "alice")
    assert child["draft_id"] != parent["draft_id"] and child["wikitext"] == parent["wikitext"]
    assert child["content_hash"] == parent["content_hash"]
    assert (
        child["policy_version"] == EDITORIAL_POLICY_VERSION
        and child["schema_version"] == PRODUCT_SCHEMA_VERSION
    )
    assert store.get_draft(parent["draft_id"], "alice")["policy_version"] == "old"
    # Lose only the final response, retaining the exact submission and durable child.
    with store.connect() as conn:
        conn.execute(
            "UPDATE product_submissions SET result_json=NULL WHERE preparation_id=?",
            (p["preparation_id"],),
        )
    again = asyncio.run(_fn("submit_product")(**args))
    assert again["draft_id"] == child["draft_id"] and again["outcome"] == result["outcome"], again
    with store.connect() as conn:
        assert conn.execute("SELECT count(*) FROM drafts").fetchone()[0] == 2
    assert len(wiki.saved) == (1 if mode == "publish" else 0)


def test_unchanged_comparison_does_not_require_optional_review_notes(monkeypatch):
    from app.integrations.mediawiki.revisions import PageSnapshot

    wiki = configure(monkeypatch)
    record = case_record()
    text = "{{Case|이름=SilverStone SG13|제조사=SilverStone|부피=11.5 L}}"
    wiki.page = PageSnapshot("SilverStone SG13", True, 7, "t", text, "u")
    saved = _fn("save_product_record")(record, wiki_title=wiki.page.page_title)
    result = workflow.complete_unchanged("alice", record["product_id"], saved["record_hash"], 7)
    assert result["outcome"] == "done" and result["claim_verification"] == "unverified", result

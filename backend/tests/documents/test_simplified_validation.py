"""Shared minimal publication gates, including immutable legacy-draft upgrades."""

import asyncio

import pytest
from jsonschema import Draft202012Validator

import app.drafts.store as draft_store
import app.storage.draft_rows as draft_rows
from app.drafts import completion as draft_completion
from app.drafts import publish as publication
from app.drafts import saving
from app.policy.validate import validate_draft
from app.products.contract import example_record, record_schema
from app.products.record import normalize_record
from app.products.schema import CATEGORIES
from tests.draft_helpers import save_private_draft
from tests.product_helpers import BODY, configure, frozen_record
from tests.publication_helpers import publish_draft
from tests.support.automation_policy import family_record
from tests.support.draft_publication import PRINCIPAL
from tests.support.policy_drafts import _fn
from tests.support.record_contract import case_record


@pytest.mark.parametrize("category", list(CATEGORIES))
def test_all_categories_complete_without_sff_or_review_notes(monkeypatch, category):
    from app.documents import candidates as document_candidates
    from app.documents import pipeline as document_pipeline
    from app.wikitext.wikitext import generate_wikitext

    wiki = configure(monkeypatch)
    record = example_record(category)
    if category == "case":
        record["fields"] = {}
    normalized = normalize_record(record)
    assert normalized["ok"]
    monkeypatch.setattr(
        document_candidates,
        "get_template_data",
        lambda *args: {"params": {name: {} for name in normalized["infobox_fields"]}},
    )
    text = generate_wikitext(
        normalized["template"],
        normalized["infobox_fields"],
        "== 상세 ==\n사용자가 제공한 제품 설명이다.",
    )
    title = record["manufacturer"] + " " + record["model"]
    from dataclasses import replace

    wiki.page = replace(wiki.page, page_title=title)
    prepared = document_pipeline.prepare(
        PRINCIPAL,
        {},
        title,
        "no-fit-check",
        "draft",
        product={key: record[key] for key in ("category", "manufacturer", "model")},
    )
    result = document_pipeline.validate(
        PRINCIPAL,
        {},
        title,
        text,
        preparation_id=prepared["preparation_id"],
        sources=[
            {
                "source_id": "user-fixture",
                "kind": "user_provided",
                "evidence": text,
                "targets": ["document"],
            }
        ],
    )
    assert result["ready"], (result.get("errors"), result.get("questions"))
    assert "eligibility" not in result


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
    assert not any(w["code"] == "infobox_long_value" for w in validation["warnings"])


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
        edit_policy="replace",
    )["ok"]


def test_each_version_infobox_matches_its_record_while_mixed_facts_block(monkeypatch):
    configure(monkeypatch)
    monkeypatch.setattr(
        saving, "get_template_data", lambda name: {"params": {"이름": {}, "제조사": {}, "부피": {}}}
    )
    record = family_record()
    saved = frozen_record(record)
    args = dict(
        page_title="Example Example Model",
        mode="new",
        template_name="Case",
        fields=saved["infoboxes"],
        body_wikitext=BODY,
        product_id=record["product_id"],
        record_hash=saved["record_hash"],
    )
    draft = save_private_draft(**args)
    assert draft["saved"] and draft["validation"]["ok"], draft
    assert (
        draft_completion.complete(
            "alice",
            record["product_id"],
            draft["draft_id"],
            saved["record_hash"],
            draft["content_hash"],
        )["outcome"]
        == "draft_reported"
    )
    first, second = saved["infoboxes"]
    bad = save_private_draft(**{**args, "fields": [first, {**second, "부피": "9.9 L"}]})
    assert not bad["saved"] and bad["error_code"] == "revision_infobox_mismatch"
    # One infobox of a model with revisions may still show only what every version shares.
    legacy = save_private_draft(**{**args, "fields": {"이름": first["이름"], "제조사": "Example"}})
    assert legacy["saved"], legacy
    shown = save_private_draft(**{**args, "fields": {**first, "부피": "9.9 L"}})
    assert not shown["saved"] and shown["error_code"] == "revision_infobox_missing"


def linked_style_draft(monkeypatch):
    wiki = configure(monkeypatch)
    saved = frozen_record(case_record())
    draft = save_private_draft(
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
    assert draft_store.get_completion(draft["draft_id"], "alice") is None
    ready = _fn("get_wiki_draft")(draft["draft_id"])["publish_readiness"]
    assert ready["ready"], ready
    if channel == "web":
        request = draft_rows.get_draft(draft["draft_id"], "alice")
        response = publication.web_decision(
            PRINCIPAL, draft["draft_id"], draft["content_hash"], {}, "approve"
        )
        assert response["approval_status"] == "approved", response
        result = asyncio.run(
            publication.publish(PRINCIPAL, draft["draft_id"], draft["content_hash"], {})
        )
        assert request["wikitext"] == wiki.saved[0]
    else:
        result = asyncio.run(publish_draft(draft["draft_id"], draft["content_hash"], approve=True))
    assert result["published"] and len(wiki.saved) == 1

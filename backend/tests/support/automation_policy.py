"""Shared automation policy test support."""

from copy import deepcopy

import app.storage.draft_rows as draft_rows
from app.core.config import settings
from app.drafts import completion as draft_completion
from app.drafts import service as drafts
from app.integrations.mediawiki.revisions import PageSnapshot
from app.products.contract import example_record
from app.products.record import normalize_record
from tests.draft_helpers import save_private_draft
from tests.product_helpers import frozen_record
from tests.support.policy_drafts import _draft_env, _Wiki


def family_record():
    """A case sold as hardware revisions V1 and V2: the volume method is common, the volume and
    its source are each revision's own.
    """
    record = example_record("case")
    record["fields"] = {"volume_method": {"value": "manufacturer_stated"}}
    record["sources"] = []
    record["revisions"] = []
    for name, volume in [("V1", 9.9), ("V2", 10.5)]:
        source = deepcopy(example_record("case")["sources"][0])
        source["source_id"] = name
        source["applies_to"]["hardware_revision"] = name
        record["sources"].append(source)
        record["revisions"].append(
            {
                "name": name,
                "hardware_revision": name,
                "fields": {"volume": {"value": volume, "unit": "L", "source_ids": [name]}},
                "configurations": [],
            }
        )
    return record


def edit_env(monkeypatch, *, enabled=True, replace=False, category="case"):
    """An authorized edit of an existing page. By default the draft keeps the page's
    sections, reference and category and adds a sentence; replace=True drops them.
    """
    title = "Example Example Model"
    wiki = _Wiki(PageSnapshot(title, True, 10, "t", "", "u"))
    _draft_env(monkeypatch, wiki)
    monkeypatch.setattr(drafts, "update_page", wiki.create)
    monkeypatch.setattr(
        settings, "PLUGIN_AUTOMATION_EDIT_ACCOUNTS", "test-account" if enabled else ""
    )
    record = example_record(category)
    saved = frozen_record(record=record, wiki_title=title)
    assert saved["saved"], saved
    normalized = normalize_record(record)
    box = (
        "{{"
        + normalized["template"]
        + "\n"
        + "\n".join(f"|{key}={value}" for key, value in normalized["infobox_fields"].items())
        + "\n}}\n"
    )
    if replace:
        old = (
            "{{Case|이름=Wrong Product}}\n== 개요 ==\n"
            + "오래된 다른 제품 설명이다. " * 30
            + "<ref>wrong source</ref>\n[[분류:Wrong]]"
        )
        text = box + "== 개요 ==\n공식 자료에 근거한 제품 설명이다. 구조와 호환성을 설명한다."
    else:
        old = box + "== 개요 ==\n제품이다. 기존 내용이다.<ref>기존 출처</ref>\n[[분류:기존]]"
        text = old + "\n공식 자료로 확인한 새로운 설명이다."
    wiki.page = PageSnapshot(title, True, 10, "t", old, "u")
    created = save_private_draft(
        page_title=title,
        mode="edit",
        full_wikitext=text,
        base_revision_id=10,
        product_id=record["product_id"],
        record_hash=saved["record_hash"],
    )
    assert created["saved"], created
    return wiki, record, saved, draft_rows.get_draft(created["draft_id"], "alice")


def complete(record, saved, draft):
    return draft_completion.complete(
        "alice",
        record["product_id"],
        draft["draft_id"],
        saved["record_hash"],
        draft["content_hash"],
        source_review=[
            {
                "source_ids": ["s1"],
                "evidence": "Compared current official specifications and model",
                "scope": "claims",
            },
            {
                "source_ids": ["s1"],
                "evidence": "Compared official form factor and an SFF installation",
                "scope": "sff_fit",
            },
        ],
    )

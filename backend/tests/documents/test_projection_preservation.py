"""Offline regressions for #66 and the current-Wiki read/search boundary."""

import json

import mwparserfromhell
import pytest

import app.storage.db as db
from app.documents import pipeline
from app.products import search
from app.products.projection import PARAMETER
from app.products.wiki_record import read
from tests.support.draft_publication import PRINCIPAL
from tests.support.web_documents import (
    CPU,
    USER_DATA,
    _projection,
    prepare,
    submit,
    validate,
)
from tests.support.web_documents import (
    IDENTITY_TITLE as TITLE,
)
from tests.support.web_documents import (
    LEGACY_PRODUCT_ID as LEGACY_ID,
)
from tests.support.web_documents import (
    existing_product_page as existing_page,
)


def replace_projection(text, data):
    code = mwparserfromhell.parse(text)
    code.filter_templates(recursive=False)[0].add(
        PARAMETER, "<nowiki>" + json.dumps(data, ensure_ascii=False) + "</nowiki>"
    )
    return str(code)


@pytest.fixture
def structured_page(document_wiki):
    wiki = document_wiki
    text = existing_page(wiki)
    data = _projection(text)
    data["identity"]["aliases"] = ["Intel local name"]
    data["fields"]["socket"]["condition"] = "retained condition"
    data["skus"] = [{"sku": f"EXAMPLE-{i}", "source_ids": ["u1"]} for i in range(6)]
    data["revisions"] = [
        {
            "name": f"V{i}",
            "hardware_revision": f"V{i}",
            "fields": {"l3_cache": {"value": 18 + i, "unit": "MB", "source_ids": ["u1"]}},
            "configurations": [],
        }
        for i in range(3)
    ]
    for i in range(2):
        data["sources"].append({**data["sources"][0], "source_id": f"retained-{i}"})
    data["source_conflicts"] = [
        {
            "field": "release_date",
            "severity": "optional",
            "details": "Retained metadata",
            "source_ids": ["retained-0", "retained-1"],
        }
    ]
    text = replace_projection(text, data)
    from dataclasses import replace

    wiki.pages[TITLE] = replace(wiki.snapshot(TITLE), wikitext=text)
    return wiki, text, data


def test_review_only_roundtrip_preserves_all_structured_metadata(structured_page):
    wiki, text, data = structured_page
    checked = pipeline.validate(
        PRINCIPAL,
        {},
        TITLE,
        text,
        base_revision_id=811,
        product=CPU,
        sources=USER_DATA,
        render_preview=False,
    )
    assert checked["ready"], (checked["errors"], checked["questions"])
    result = _projection(checked["wikitext"])
    for key in ("skus", "revisions", "sources", "source_conflicts", "identity", "fields"):
        assert result[key] == data[key], key
    assert wiki.writes == []


def test_publish_then_manual_edit_is_visible_to_reads_and_search(structured_page, monkeypatch):
    wiki, text, data = structured_page
    prepared = prepare(wiki)
    checked = validate(prepared, text + "\n추가 설명.")
    assert checked["ready"], (checked["errors"], checked["questions"])
    posted = submit(prepared, checked, text + "\n추가 설명.")
    assert posted["published"], posted
    snapshot = wiki.snapshot(TITLE)
    assert snapshot.wikitext == checked["wikitext"]
    current = read(snapshot, {"category": "cpu"})
    assert current["projection_valid"]
    assert current["record"]["product_id"] == LEGACY_ID
    for key in ("skus", "revisions", "source_conflicts"):
        assert current["record"][key] == data[key]
    with db.connect() as conn:
        for table in ("product_records", "product_identity_aliases"):
            assert conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0] == 0

    # A user changes a visible field without regenerating the embedded JSON.
    wiki.update(
        TITLE,
        snapshot.wikitext.replace("LGA1700", "LGA1200", 1),
        base_revision_id=snapshot.revision_id,
        summary="manual fixture edit",
    )
    current = read(wiki.snapshot(TITLE), {"category": "cpu"})
    assert current["wiki_revision_id"] != snapshot.revision_id
    assert not current["projection_valid"]
    assert current["record"]["fields"]["socket"]["value"] == "LGA1200"

    monkeypatch.setattr(search, "product_title_index", lambda: ([TITLE], True, None))
    monkeypatch.setattr(search, "search_product_titles", lambda query: ([TITLE], True))
    monkeypatch.setattr(
        search,
        "get_pages_wikitext",
        lambda titles: {
            title: wiki.snapshot(title).wikitext if wiki.snapshot(title).exists else None
            for title in titles
        },
    )
    found = search.find_product_pages(product_name=CPU["model"], manufacturer="Intel")
    assert found["exact_match"]["page_title"] == TITLE
    # Cached titles must not conceal a newly conflicting infobox name.
    wiki.update(
        TITLE,
        "{{CPU|이름=Intel Core i7-12700|제조사=Intel}}",
        base_revision_id=wiki.snapshot(TITLE).revision_id,
        summary="manual fixture identity change",
    )
    found = search.find_product_pages(product_name=CPU["model"], manufacturer="Intel")
    assert found["exact_match"]["body_identity_conflict"]


def test_invalid_sku_shape_is_not_silently_replaced_with_empty_array(structured_page):
    wiki, text, data = structured_page
    data["skus"] = "invalid"
    checked = validate(prepare(wiki), replace_projection(text, data))
    assert not checked["ready"]
    assert checked["errors"]
    assert wiki.writes == []


def test_explicit_structured_sku_update_survives_validation(structured_page):
    wiki, text, data = structured_page
    data["skus"].append({"sku": "EXAMPLE-new", "source_ids": ["u1"]})
    checked = validate(prepare(wiki), replace_projection(text, data))
    assert checked["ready"], (checked["errors"], checked["questions"])
    assert _projection(checked["wikitext"])["skus"] == data["skus"]

"""Existing public identity survives document validation and private draft storage."""

import json

import mwparserfromhell
import pytest

import app.storage.db as db
import app.storage.draft_rows as draft_rows
from app.documents import candidates
from app.drafts import management as draft_management
from app.drafts import service as drafts
from app.integrations.mediawiki.revisions import PageSnapshot
from app.products.projection import PARAMETER
from tests.documents.test_web_documents import (
    CPU,
    CPU_TEXT,
    USER_DATA,
    _projection,
    prepare,
    submit,
    validate,
)
from tests.documents.test_web_documents import wiki as wiki_fixture

TITLE = "Intel Core i5-12400"
LEGACY_ID = "cpu:intel:core-i5-12400"


@pytest.fixture(name="wiki")
def identity_wiki(monkeypatch):
    return wiki_fixture.__wrapped__(monkeypatch)


def existing_page(wiki, *, product_id=LEGACY_ID, identity=None, valid=True):
    candidate = candidates.validate(
        TITLE, CPU_TEXT, wiki.snapshot(TITLE), product=CPU, sources=USER_DATA
    )
    assert candidate["ready"]
    data = _projection(candidate["wikitext"])
    data["identity"].update(identity or {})
    if product_id is not None:
        data["identity"]["product_id"] = product_id
    if not valid:
        data["display_hash"] = "invalid"
    code = mwparserfromhell.parse(candidate["wikitext"])
    code.filter_templates(recursive=False)[0].add(
        PARAMETER, "<nowiki>" + json.dumps(data, ensure_ascii=False) + "</nowiki>"
    )
    text = str(code)
    wiki.pages[TITLE] = PageSnapshot(TITLE, True, 811, "t", text, "https://wiki.test/page", 42, 0)
    return text


@pytest.mark.parametrize("product_id", [LEGACY_ID, "cpu:intel:corei512400"])
def test_existing_identity_survives_validation_save_and_read(wiki, monkeypatch, product_id):
    monkeypatch.setattr(drafts, "get_page_snapshot", wiki.snapshot)
    original = existing_page(wiki, product_id=product_id)
    prepared = prepare(wiki, mode="draft")
    checked = validate(prepared, original)
    assert checked["ready"]
    assert checked["product_id"] == product_id
    assert _projection(checked["wikitext"])["identity"]["product_id"] == product_id
    result = submit(prepared, checked, original)
    assert result["outcome"] == "draft_saved" and result["published"] is False
    stored = draft_rows.get_draft(result["draft_id"], "alice")
    assert _projection(stored["wikitext"])["identity"]["product_id"] == product_id
    from tests.drafts.test_draft_publication import PRINCIPAL

    detail = draft_management.detail(PRINCIPAL, stored["draft_id"], {})
    assert detail["product_id"] == product_id
    assert detail["record_hash"] is None and detail["product_record"] is None
    assert draft_rows.draft_product(stored["draft_id"], "alice") is None
    with db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM product_records").fetchone()[0] == 0
    assert wiki.snapshot(TITLE).wikitext == original and wiki.writes == []


@pytest.mark.parametrize(
    "change",
    [
        {"manufacturer": "Other"},
        {"model": "Other model"},
        {"variant": "Other variant"},
        {"hardware_revision": "Other revision"},
        {"model_number": "Other number"},
    ],
)
def test_existing_id_is_not_transferred_to_a_different_identity(wiki, change):
    original = existing_page(wiki, identity=change)
    prepared = prepare(wiki, mode="draft")
    checked = validate(prepared, original)
    assert not checked["ready"]
    assert any(e["code"] == "existing_product_identity_conflict" for e in checked["errors"])
    assert wiki.writes == []


def test_explicit_id_change_is_blocked_without_issuing_an_alias(wiki):
    original = existing_page(wiki)
    prepared = prepare(wiki, mode="draft", product={**CPU, "product_id": "cpu:intel:another"})
    checked = validate(prepared, original)
    assert not checked["ready"]
    assert any(e["code"] == "existing_product_identity_conflict" for e in checked["errors"])
    with db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM product_identity_aliases").fetchone()[0] == 0


def test_candidate_cannot_replace_the_observed_public_id(wiki):
    original = existing_page(wiki)
    prepared = prepare(wiki, mode="draft")
    proposed = original.replace(LEGACY_ID, "cpu:intel:forged")
    checked = validate(prepared, proposed)
    assert checked["ready"] and checked["product_id"] == LEGACY_ID
    assert _projection(checked["wikitext"])["identity"]["product_id"] == LEGACY_ID


def test_unverified_existing_projection_id_requires_review(wiki):
    original = existing_page(wiki, valid=False)
    checked = validate(prepare(wiki, mode="draft"), original)
    assert not checked["ready"]
    assert any(e["code"] == "existing_product_identity_unverified" for e in checked["errors"])


def test_page_without_embedded_id_keeps_existing_behavior(wiki):
    original = existing_page(wiki, product_id=None)
    checked = validate(prepare(wiki, mode="draft"), original)
    assert checked["ready"] and checked["product_id"] == "cpu:intel:corei512400"
    assert "product_id" not in _projection(checked["wikitext"])["identity"]


def test_existing_identity_cannot_be_silently_dropped_by_changing_category(wiki):
    original = existing_page(wiki)
    product = {"category": "cpu_cooler", "manufacturer": "Intel", "model": "Core i5-12400"}
    proposed = "{{CPU쿨러|이름=Intel Core i5-12400|제조사=Intel}}"
    checked = validate(prepare(wiki, mode="draft", product=product), proposed)
    assert not checked["ready"]
    assert any(e["code"] == "existing_product_identity_conflict" for e in checked["errors"])
    assert wiki.snapshot(TITLE).wikitext == original and wiki.writes == []


@pytest.mark.parametrize("identity", [[], "invalid", {"product_id": 123}])
def test_draft_id_reader_does_not_trust_malformed_projection_identity(wiki, identity):
    from app.products.wiki_record import embedded_product_id

    original = existing_page(wiki)
    data = _projection(original)
    data["identity"] = identity
    code = mwparserfromhell.parse(original)
    code.filter_templates(recursive=False)[0].add(
        PARAMETER, "<nowiki>" + json.dumps(data) + "</nowiki>"
    )
    assert embedded_product_id(str(code)) is None


def test_embedded_id_reader_finds_only_one_product_infobox(wiki):
    from app.products.wiki_record import embedded_product_id

    original = existing_page(wiki)
    assert embedded_product_id("{{DISPLAYTITLE:Example}}\n" + original) == LEGACY_ID
    assert embedded_product_id(original + "\n" + original) is None

"""One write path: identity matching, unreadable revisions, replacement and batch rows."""

import asyncio
import zlib
from types import SimpleNamespace

import pytest

from app.core.errors import AppError
from app.documents import pipeline
from app.integrations.mediawiki import pages, revisions
from app.integrations.mediawiki.errors import WikiApiError
from app.integrations.mediawiki.revisions import PageSnapshot, get_page_snapshot
from app.mcp_server.tools import documents as document_tools
from app.products.match import match_products
from tests.support.mcp_tools import tool_definition
from tests.support.tool_dependencies import patch_tool_dependency
from tests.support.web_documents import PRINCIPAL, USER_DATA

TITLE = "설치 안내"
BASE = "== 안내 ==\n사용자가 정한 절차를 따른다.\n== 옛 문단 ==\n지울 내용이다.\n둘째 줄이다.\n[[분류:가이드]]"
REWRITE = "== 안내 ==\n사용자가 정한 절차를 따른다."


def _seed(wiki, text=BASE, revision=500):
    wiki.pages[TITLE] = PageSnapshot(
        TITLE, True, revision, "t", text, "u", zlib.crc32(TITLE.encode()), 0
    )


def _prepare(policy, run):
    return pipeline.prepare(PRINCIPAL, {}, TITLE, run, "publish", edit_policy=policy)


def _validate(prepared, text=REWRITE):
    return pipeline.validate(
        PRINCIPAL, {}, "", text, preparation_id=prepared["preparation_id"], sources=USER_DATA
    )


# ─── product identity ──────────────────────────────────────────────────────


def _match(title, product_name, manufacturer="Fractal Design", infobox_name=None):
    page = {
        "page_title": title,
        "wikitext": f"{{{{Case|이름={infobox_name or title}|제조사=Fractal Design}}}}",
    }
    return match_products([page], product_name=product_name, manufacturer=manufacturer)


def test_partial_manufacturer_prefix_names_the_same_product():
    found = _match("Fractal Design Terra", "Fractal Terra")
    assert found["exact_match"]["title_identity_match"]
    assert not found["exact_match"]["body_identity_conflict"]
    reverse = _match("Fractal Terra", "Fractal Design Terra", infobox_name="Fractal Design Terra")
    assert reverse["exact_match"]["title_identity_match"]


@pytest.mark.parametrize("other", ["Fractal Terra 2", "Fractal Design North", "Terra Jade"])
def test_other_models_and_versions_stay_distinct(other):
    found = _match("Fractal Design Terra", other)
    assert not (found["exact_match"] or {}).get("title_identity_match")


# ─── batch lookups ─────────────────────────────────────────────────────────


def test_bad_batch_row_fails_alone(monkeypatch):
    from tests.support.legacy_mcp import mcp

    patch_tool_dependency(monkeypatch, "_session", lambda *a: SimpleNamespace(wiki_cookies={}))
    patch_tool_dependency(monkeypatch, "_draft_principal", lambda *a: PRINCIPAL)
    calls = []

    def find(**query):
        calls.append(query)
        return {
            "exact_match": None,
            "probable_matches": [],
            "search_complete": True,
            "match_status": "no_match",
        }

    patch_tool_dependency(monkeypatch, "find_product_pages", find)
    result = tool_definition(mcp, "find_matching_product_pages").fn(
        [
            {"product_name": "Terra", "aliases": [1, 2]},
            {"product_name": 5},
            "not a row",
            {"product_name": "Terra", "manufacturer": "Fractal Design", "aliases": ["T"]},
        ]
    )
    codes = [item.get("error_code") for item in result["items"]]
    assert codes[:3] == ["invalid_product_input"] * 3
    assert result["items"][3]["success"] and calls == [
        {
            "product_name": "Terra",
            "manufacturer": "Fractal Design",
            "model_number": "",
            "aliases": ["T"],
        }
    ]


def test_lookup_exception_in_one_row_does_not_end_the_batch(monkeypatch):
    from tests.support.legacy_mcp import mcp

    patch_tool_dependency(monkeypatch, "_session", lambda *a: SimpleNamespace(wiki_cookies={}))
    patch_tool_dependency(monkeypatch, "_draft_principal", lambda *a: PRINCIPAL)

    def find(**query):
        if query["product_name"] == "boom":
            raise RuntimeError("search backend down")
        return {
            "exact_match": None,
            "probable_matches": [],
            "search_complete": False,
            "match_status": "incomplete",
        }

    patch_tool_dependency(monkeypatch, "find_product_pages", find)
    items = tool_definition(mcp, "find_matching_product_pages").fn(
        [{"product_name": "boom"}, {"product_name": "ok"}]
    )["items"]
    assert items[0] == {**items[0], "success": False, "error_code": "RuntimeError"}
    assert items[1]["success"] and items[1]["match_status"] == "incomplete"


def test_title_search_ranks_titles_and_drops_body_only_hits(monkeypatch):
    def get(_action, **params):
        if params.get("list") == "search":
            return {
                "query": {
                    "search": [
                        {"title": "Unrelated case review"},
                        {"title": "Terra Jade build"},
                        {"title": "Terra"},
                    ]
                }
            }
        if params.get("apnamespace") == 0:
            return {"query": {"allpages": [{"title": "Terra"}, {"title": "Terra (2023)"}]}}
        return {"query": {"allpages": []}}

    monkeypatch.setattr(pages, "readonly_site", lambda: SimpleNamespace(get=get))
    assert pages.list_page_titles("terra", 10) == ["Terra", "Terra Jade build", "Terra (2023)"]


# ─── unreadable revisions ──────────────────────────────────────────────────


def _api(page):
    return SimpleNamespace(get=lambda **kw: {"query": {"pages": [page]}})


@pytest.mark.parametrize(
    "revision",
    [
        {},
        {"revid": 9},
        {"revid": 9, "slots": {"main": {"texthidden": True}}},
        {"revid": 9, "slots": {"main": {"textmissing": True}}},
    ],
)
def test_existing_page_without_readable_text_is_an_error(monkeypatch, revision):
    page = {"title": "A", "pageid": 3, "ns": 0, "revisions": [revision]}
    monkeypatch.setattr(revisions, "WikiApi", lambda **kw: _api(page))
    with pytest.raises(WikiApiError) as caught:
        get_page_snapshot("A")
    assert caught.value.code == "incomplete_revision"


def test_empty_and_missing_pages_are_normal_reads(monkeypatch):
    empty = {
        "title": "A",
        "pageid": 3,
        "ns": 0,
        "revisions": [{"revid": 9, "slots": {"main": {"content": ""}}}],
    }
    monkeypatch.setattr(revisions, "WikiApi", lambda **kw: _api(empty))
    snapshot = get_page_snapshot("A")
    assert snapshot.exists and snapshot.revision_id == 9 and snapshot.wikitext == ""
    monkeypatch.setattr(revisions, "WikiApi", lambda **kw: _api({"title": "B", "missing": True}))
    assert not get_page_snapshot("B").exists


def test_unreadable_revision_is_reported_and_nothing_is_written(wiki, monkeypatch):
    def unreadable(title, **kwargs):
        raise WikiApiError("x", code="incomplete_revision", transient=True)

    monkeypatch.setattr(pipeline, "get_page_snapshot", unreadable)
    with pytest.raises(WikiApiError) as caught:
        pipeline.prepare(PRINCIPAL, {}, TITLE, "r", "publish")
    result = document_tools.failure(caught.value)
    assert result["error_code"] == "incomplete_revision" and not result["published"]
    assert wiki.writes == []


# ─── replacement ───────────────────────────────────────────────────────────


def test_preserve_blocks_removal_and_replace_lists_what_goes(wiki):
    _seed(wiki)
    kept = _validate(_prepare("preserve", "keep"))
    assert not kept["ready"]
    assert "removed_existing_content" in {e["code"] for e in kept["errors"]}

    prepared = _prepare("replace", "rewrite")
    assert prepared["edit_policy"] == "replace"
    checked = _validate(prepared)
    assert checked["ready"], checked["errors"]
    assert checked["edit_policy"] == "replace"
    assert checked["removed_sections"] == [{"title": "옛 문단", "lines": 4}]
    assert checked["verification"]["claims"] == "unverified"
    assert checked["verification"]["server_source_verified"] is False

    result = asyncio.run(
        pipeline.submit(
            PRINCIPAL,
            {},
            prepared["preparation_id"],
            "publish",
            "k",
            REWRITE,
            checked["candidate_hash"],
            sources=USER_DATA,
        )
    )
    assert result["published"] and wiki.writes[-1]["text"] == REWRITE


def test_replacement_is_part_of_the_candidate_and_fixed_for_the_run(wiki):
    _seed(wiki)
    preserve = _validate(_prepare("preserve", "a"), BASE)
    replace = _validate(_prepare("replace", "b"), BASE)
    assert preserve["candidate_hash"] != replace["candidate_hash"]
    with pytest.raises(AppError, match="immutable_execution_contract"):
        _prepare("preserve", "b")
    with pytest.raises(AppError, match="invalid_edit_policy"):
        _prepare("overwrite", "c")


def test_preparations_saved_before_edit_policy_preserve():
    assert pipeline.edit_policy_of({"page_title": "x"}) == "preserve"
    assert pipeline.edit_policy_of(None) == "preserve"


def test_a_web_edit_keeps_the_replacement_the_user_asked_for(wiki, monkeypatch):
    from app.drafts import review as draft_review
    from app.drafts import saving
    from app.drafts import service as draft_service

    for module in (draft_service, saving):
        monkeypatch.setattr(module, "get_page_snapshot", lambda title, **kw: wiki.pages[title])
    _seed(wiki)
    prepared = pipeline.prepare(PRINCIPAL, {}, TITLE, "d", "draft", edit_policy="replace")
    checked = _validate(prepared)
    saved = asyncio.run(
        pipeline.submit(
            PRINCIPAL,
            {},
            prepared["preparation_id"],
            "draft",
            "k",
            REWRITE,
            checked["candidate_hash"],
            sources=USER_DATA,
        )
    )
    child = draft_review.save_edit(
        PRINCIPAL, saved["draft_id"], saved["content_hash"], REWRITE + " 오타를 고쳤다.", {}, "e"
    )
    assert child["saved"] and child["validation"]["ok"], child


def test_preserve_refuses_dropping_only_a_section(wiki):
    _seed(wiki)
    kept_category = REWRITE + "\n[[분류:가이드]]"
    checked = _validate(_prepare("preserve", "only-section"), kept_category)
    removed = [e for e in checked["errors"] if e["code"] == "removed_existing_content"]
    assert [(e["kind"], e["items"]) for e in removed] == [("section", ["옛 문단"])]


def test_a_supplied_source_recommends_a_specific_locator_without_blocking(monkeypatch):
    from tests.support.web_documents import CPU_TEXT, prepare, setup_document_wiki, validate

    wiki = setup_document_wiki(monkeypatch)
    p = prepare(wiki)
    official = dict(
        source_id="o1",
        kind="official",
        url="https://intel.example/spec",
        read_status="observed",
        evidence="Specifications: LGA1700, 6 cores, 12 threads",
        targets=["document"],
    )
    for locator in (None, "", "본문 근거"):
        source = {**official, **({} if locator is None else {"locator": locator})}
        result = validate(p, CPU_TEXT, sources=[source])
        assert result["ready"] is True
        assert not result["errors"]
        assert "source_locator_recommended" in {w["code"] for w in result["warnings"]}
    result = validate(p, CPU_TEXT, sources=[{**official, "locator": "Specifications 표"}])
    assert result["ready"] is True
    assert "source_locator_recommended" not in {w["code"] for w in result["warnings"]}
    # A user's own material needs no locator.
    assert "source_locator_recommended" not in {
        w["code"] for w in validate(p, CPU_TEXT)["warnings"]
    }


def test_validation_reports_the_rows_the_audit_would_find_missing(monkeypatch):
    from tests.support.web_documents import CPU_TEXT, prepare, setup_document_wiki, validate

    wiki = setup_document_wiki(monkeypatch)
    result = validate(prepare(wiki), CPU_TEXT)
    assert result["coverage"]["core"] == []
    assert "기본클럭" in result["coverage"]["recommended"]


def test_a_user_decision_needs_no_locator(monkeypatch):
    from tests.support.web_documents import BODY, prepare, setup_document_wiki, validate

    wiki = setup_document_wiki(monkeypatch)
    p = prepare(wiki, title="안내", product=None)
    decision = dict(
        source_id="d1", kind="user_decision", evidence="같은 절차", targets=["document"]
    )
    result = validate(p, BODY, sources=[decision])
    assert "source_locator_required" not in {e["code"] for e in result["errors"]}

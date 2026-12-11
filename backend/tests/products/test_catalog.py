"""Product page catalog: counts and search from MediaWiki lists, never from wikitext."""

import time

import pytest

from app.core.errors import AppError
from app.products import catalog as catalog_module
from app.products.catalog import CatalogPage, category_statistics, read_catalog, search

NOW = time.mktime((2026, 11, 26, 12, 0, 0, 0, 0, 0)) - time.timezone


class FakeApi:
    """Serves embeddedin+revisions per template and the creation log, in continued pages."""

    def __init__(self, templates, log):
        self.templates, self.log, self.calls = templates, log, []

    def get(self, **params):
        self.calls.append(params)
        if params.get("list") == "logevents":
            start = int(params.get("lecontinue", 0))
            chunk = self.log[start : start + 2]
            out = {"query": {"logevents": chunk}}
            if start + 2 < len(self.log):
                out["continue"] = {"lecontinue": str(start + 2), "continue": "-||"}
            return out
        assert "rvprop" in params and "content" not in params["rvprop"]
        pages = self.templates.get(params["geititle"].removeprefix("Template:"), [])
        if "rvcontinue" not in params and len(pages) > 1:
            # First round: the second page arrives without its revision, then again with it.
            first = [pages[0], {k: v for k, v in pages[1].items() if k != "revisions"}]
            return {"query": {"pages": first}, "continue": {"rvcontinue": "1", "continue": "||"}}
        return {"query": {"pages": pages[1:] if "rvcontinue" in params else pages}}


def page(pid, title, at, **extra):
    return {"pageid": pid, "title": title, "revisions": [{"timestamp": at}], **extra}


TEMPLATES = {
    "HDD": [
        page(1, "Seagate Exos X24 24TB", "2026-11-25T10:00:00Z"),
        page(2, "Western Digital WD Red Pro WD240KFGX", "2026-11-26T09:00:00Z"),
    ],
    "SSD": [
        page(3, "Crucial T700", "2026-11-24T08:00:00Z"),
        page(4, "Crucial T700/후기/someone", "2026-11-24T09:00:00Z"),
        page(5, "Old SSD", "2026-10-01T00:00:00Z", redirect=True),
    ],
}
LOG = [
    {"title": "Western Digital WD Red Pro WD240KFGX", "timestamp": "2026-11-26T08:00:00Z"},
    {"title": "Seagate Exos X24 24TB", "timestamp": "2026-11-20T00:00:00Z"},
    # A page deleted and created again: the first creation counts.
    {"title": "Seagate Exos X24 24TB", "timestamp": "2026-11-01T00:00:00Z"},
]


def pages():
    return read_catalog(FakeApi(TEMPLATES, LOG))


def test_the_catalog_reads_lists_only_and_leaves_out_redirects_and_reviews():
    api = FakeApi(TEMPLATES, LOG)
    found = read_catalog(api)
    assert [(p.category, p.title) for p in found] == [
        ("ssd", "Crucial T700"),
        ("hdd", "Seagate Exos X24 24TB"),
        ("hdd", "Western Digital WD Red Pro WD240KFGX"),
    ]
    by_title = {p.title: p for p in found}
    assert by_title["Seagate Exos X24 24TB"].created_at == "2026-11-01T00:00:00Z"
    # A page continued in two rounds keeps the revision it got in the second.
    assert by_title["Western Digital WD Red Pro WD240KFGX"].updated_at == "2026-11-26T09:00:00Z"
    # Not in the creation log (moved or imported): unknown, never guessed.
    assert by_title["Crucial T700"].created_at is None
    assert all("rvslots" not in call for call in api.calls)


def test_statistics_count_each_category_and_its_recent_pages():
    stats = category_statistics(pages(), recent_days=7, read_at=NOW)
    rows = {row["category"]: row for row in stats["categories"]}
    assert rows["hdd"] == {
        "category": "hdd",
        "template": "HDD",
        "total_pages": 2,
        "recently_created": 1,
        "recently_updated": 2,
        "last_created_at": "2026-11-26T08:00:00Z",
        "last_updated_at": "2026-11-26T09:00:00Z",
        "created_at_unknown": 0,
    }
    assert rows["ssd"]["total_pages"] == 1 and rows["ssd"]["created_at_unknown"] == 1
    assert rows["psu"]["total_pages"] == 0 and rows["psu"]["last_created_at"] is None
    assert stats["since"] == "2026-11-19T12:00:00Z"


def test_search_filters_by_category_manufacturer_and_dates():
    found = pages()
    assert search(found, category="hdd", manufacturer="western  DIGITAL")["total"] == 1
    # The manufacturer is a whole leading word sequence, not any prefix.
    assert search(found, manufacturer="Western Dig")["total"] == 0
    assert search(found, query="exos 24tb")["total"] == 1
    assert [r["title"] for r in search(found, created_to="2026-11-01")["results"]] == [
        "Seagate Exos X24 24TB"
    ]
    # A page with no known creation never matches a creation bound.
    assert search(found, category="ssd", created_from="2020-01-01")["total"] == 0
    assert search(found, updated_from="2026-11-26T08:30:00Z")["total"] == 1


def test_search_sorts_unknown_creation_last_and_pages_with_a_cursor():
    found = pages()
    first = search(found, sort="created_at", descending=True, limit=2)
    assert [r["title"] for r in first["results"]] == [
        "Western Digital WD Red Pro WD240KFGX",
        "Seagate Exos X24 24TB",
    ]
    assert first["total"] == 3 and not first["complete"]
    rest = search(found, sort="created_at", descending=True, limit=2, cursor=first["next_cursor"])
    assert [r["title"] for r in rest["results"]] == ["Crucial T700"]
    assert rest["complete"] and rest["next_cursor"] is None
    # A cursor from other filters is refused rather than silently skipping results.
    with pytest.raises(AppError) as error:
        search(found, sort="title", cursor=first["next_cursor"])
    assert error.value.code == "invalid_cursor"


@pytest.mark.parametrize(
    "kwargs, code",
    [
        ({"category": "nope"}, "invalid_category"),
        ({"sort": "price"}, "invalid_sort"),
        ({"created_from": "26/11/2026"}, "invalid_date"),
        ({"cursor": "garbage"}, "invalid_cursor"),
    ],
)
def test_bad_search_input_is_a_clear_error(kwargs, code):
    with pytest.raises(AppError) as error:
        search(pages(), **kwargs)
    assert error.value.code == code


def test_the_catalog_is_reused_for_five_minutes(monkeypatch):
    reads = []
    monkeypatch.setattr(catalog_module, "_cached", None)
    monkeypatch.setattr(
        catalog_module,
        "read_catalog",
        lambda: reads.append(1) or [CatalogPage("A", 1, "hdd", None, None)],
    )
    catalog_module.catalog(now=NOW)
    catalog_module.catalog(now=NOW + 299)
    assert len(reads) == 1
    catalog_module.catalog(now=NOW + 301)
    assert len(reads) == 2


def test_the_search_tool_keeps_plain_title_search_and_adds_product_filters(monkeypatch):
    from app.mcp_server.tools import wiki_read
    from tests.support.legacy_mcp import mcp
    from tests.support.mcp_tools import tool_definition
    from tests.support.plugin import _stub_tool_auth

    _stub_tool_auth(monkeypatch)
    monkeypatch.setattr(wiki_read, "list_page_titles", lambda q, n: [f"title:{q}:{n}"])
    monkeypatch.setattr(wiki_read, "product_catalog", lambda: (pages(), NOW))
    tool = tool_definition(mcp, "search_wiki_pages").fn
    # Only query and limit: the old title search, the old response.
    assert tool("exos", 5) == {"pages": ["title:exos:5"]}
    found = tool(category="hdd", sort="updated_at", descending=True, limit=1)
    assert found["pages"] == ["Western Digital WD Red Pro WD240KFGX"]
    assert found["total"] == 2 and found["next_cursor"] and not found["complete"]
    stats = tool_definition(mcp, "get_category_statistics").fn(recent_days=500)
    assert stats["recent_days"] == 90

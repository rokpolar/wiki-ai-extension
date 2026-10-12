from app.products import search


def test_existing_titles_survive_empty_index_search_and_eight_other_results(monkeypatch):
    target = "LIAN LI A4-H2O"
    monkeypatch.setattr(
        search, "product_title_index", lambda: ([target, "Fractal Design Terra"], True, None)
    )
    monkeypatch.setattr(
        search, "search_product_titles", lambda q: ([f"Other product {i}" for i in range(20)], True)
    )
    monkeypatch.setattr(
        search,
        "get_page_wikitext",
        lambda title: "{{Case|이름=" + title + "}}"
        if title in {target, "Fractal Design Terra"} or title.startswith("Other")
        else None,
    )
    result = search.find_product_pages(product_name="A4 H2O", manufacturer="LIAN LI")
    assert result["exact_match"]["page_title"] == target
    assert result["search_complete"]
    assert not result["exact_match"]["auto_edit_allowed"]
    assert (
        search.find_product_pages(product_name="Terra", manufacturer="Fractal Design")[
            "exact_match"
        ]["page_title"]
        == "Fractal Design Terra"
    )


def test_partial_failure_never_returns_no_match(monkeypatch):
    monkeypatch.setattr(search, "product_title_index", lambda: ([], False, "timeout"))
    monkeypatch.setattr(search, "search_product_titles", lambda q: ([], True))
    monkeypatch.setattr(search, "get_page_wikitext", lambda t: None)
    result = search.find_product_pages(product_name="Unknown")
    assert result["match_status"] == "incomplete"
    assert not result["search_complete"]
    assert result["search_errors"]


def test_title_index_paginates_and_caches_only_complete_lookup(monkeypatch):
    class Site:
        def __init__(self):
            self.calls = []

        def get(self, *args, **kwargs):
            self.calls.append(kwargs)
            if "apcontinue" not in kwargs:
                return {
                    "query": {"allpages": [{"title": "First"}]},
                    "continue": {"apcontinue": "Next", "continue": "-||"},
                }
            return {"query": {"allpages": [{"title": "Fractal Design Terra"}]}}

    site = Site()
    monkeypatch.setattr(search, "readonly_site", lambda: site)
    search._CACHE.clear()
    assert search.product_title_index() == (["First", "Fractal Design Terra"], True, None)
    assert search.product_title_index()[1]
    assert len(site.calls) == 2
    assert all(c["apnamespace"] == 0 for c in site.calls)


def test_partial_search_retains_candidates_from_successful_pages(monkeypatch):
    class Site:
        def get(self, *args, **kwargs):
            if "sroffset" in kwargs:
                raise TimeoutError("search page timed out")
            return {
                "query": {"search": [{"title": "Fractal Design Terra"}]},
                "continue": {"sroffset": 50, "continue": "-||"},
            }

    monkeypatch.setattr(search, "readonly_site", lambda: Site())
    monkeypatch.setattr(search, "product_title_index", lambda: ([], True, None))
    reads = {}

    def read(title):
        reads[title] = reads.get(title, 0) + 1
        if title == "Fractal Design Terra" and reads[title] > 1:
            return "{{Case|이름=Fractal Design Terra}}"
        return None

    monkeypatch.setattr(search, "get_page_wikitext", read)
    out = search.find_product_pages(product_name="Terra", manufacturer="Fractal Design")
    assert out["exact_match"]["page_title"] == "Fractal Design Terra"
    assert out["match_status"] == "incomplete" and out["search_errors"]


def test_alias_limit_is_not_reported_as_complete_no_match(monkeypatch):
    monkeypatch.setattr(search, "product_title_index", lambda: ([], True, None))
    monkeypatch.setattr(search, "search_product_titles", lambda q: ([], True))
    monkeypatch.setattr(search, "get_page_wikitext", lambda t: None)
    out = search.find_product_pages(product_name="X", aliases=[f"Alias {i}" for i in range(11)])
    assert out["match_status"] == "incomplete" and out["limited"]
    assert any(e["code"] == "query_limit" for e in out["search_errors"])

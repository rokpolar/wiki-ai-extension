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
        "get_pages_wikitext",
        lambda titles: {
            title: "{{Case|이름=" + title + "}}"
            if title in {target, "Fractal Design Terra"} or title.startswith("Other")
            else None
            for title in titles
        },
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
    monkeypatch.setattr(search, "get_pages_wikitext", lambda titles: dict.fromkeys(titles))
    result = search.find_product_pages(product_name="Unknown")
    assert result["match_status"] == "incomplete"
    assert not result["search_complete"]
    assert result["search_errors"]


def test_title_index_paginates_and_caches_complete_lookup(monkeypatch):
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

    monkeypatch.setattr(search, "get_pages_wikitext", lambda titles: {t: read(t) for t in titles})
    out = search.find_product_pages(product_name="Terra", manufacturer="Fractal Design")
    assert out["exact_match"]["page_title"] == "Fractal Design Terra"
    assert out["match_status"] == "incomplete" and out["search_errors"]


def test_alias_limit_is_not_reported_as_complete_no_match(monkeypatch):
    monkeypatch.setattr(search, "product_title_index", lambda: ([], True, None))
    monkeypatch.setattr(search, "search_product_titles", lambda q: ([], True))
    monkeypatch.setattr(search, "get_pages_wikitext", lambda titles: dict.fromkeys(titles))
    out = search.find_product_pages(product_name="X", aliases=[f"Alias {i}" for i in range(11)])
    assert out["match_status"] == "incomplete" and out["limited"]
    assert any(e["code"] == "query_limit" for e in out["search_errors"])


def test_capped_title_index_shares_one_refresh_between_threads(monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    entered, release = Event(), Event()

    class Site:
        calls = 0

        def get(self, *args, **kwargs):
            self.calls += 1
            entered.set()
            assert release.wait(5)
            offset = kwargs.get("apcontinue", 0)
            return {
                "query": {
                    "allpages": [{"title": f"Product {i}"} for i in range(offset, offset + 500)]
                },
                "continue": {"apcontinue": offset + 500},
            }

    site = Site()
    monkeypatch.setattr(search, "readonly_site", lambda: site)
    monkeypatch.setattr(search, "_INDEX_LIMIT", 1000)
    search._CACHE.clear()
    with ThreadPoolExecutor(max_workers=4) as pool:
        jobs = [pool.submit(search.product_title_index) for _ in range(4)]
        try:
            assert entered.wait(5)
        finally:
            release.set()
        values = [job.result(timeout=5) for job in jobs]
    assert site.calls == 2
    assert all(
        len(value[0]) == 1000 and value[1:] == (False, "title_index_limit") for value in values
    )


def test_failed_title_index_has_short_ttl_and_recovers(monkeypatch):
    from types import SimpleNamespace

    now, calls = [0], []

    def get(*args, **kwargs):
        calls.append(1)
        if len(calls) == 1:
            raise TimeoutError()
        return {"query": {"allpages": [{"title": "Recovered"}]}}

    site = SimpleNamespace(get=get)
    monkeypatch.setattr(search, "readonly_site", lambda: site)
    monkeypatch.setattr(search, "monotonic", lambda: now[0])
    search._CACHE.clear()
    assert search.product_title_index()[1] is False
    assert search.product_title_index()[1] is False
    assert len(calls) == 1
    now[0] = search._PARTIAL_TTL + 1
    assert search.product_title_index() == (["Recovered"], True, None)
    assert len(calls) == 2


def test_one_hundred_candidate_bodies_use_two_batches(monkeypatch):
    candidates = [f"Brand X {i}" for i in range(100)]
    calls = []
    monkeypatch.setattr(search, "product_title_index", lambda: ([], True, None))
    monkeypatch.setattr(search, "search_product_titles", lambda q: (candidates, True))

    def read(titles):
        calls.append(titles)
        return {t: "{{Case|이름=" + t + "}}" if t in candidates else None for t in titles}

    monkeypatch.setattr(search, "get_pages_wikitext", read)
    result = search.find_product_pages(product_name="X", manufacturer="Brand")
    assert result["search_complete"] and result["candidate_count"] == 100
    assert [len(group) for group in calls] == [2, 50, 50]


def test_body_batch_failure_keeps_successful_batches_and_marks_incomplete(monkeypatch):
    candidates = [f"Brand X {i}" for i in range(100)]
    monkeypatch.setattr(search, "product_title_index", lambda: ([], True, None))
    monkeypatch.setattr(search, "search_product_titles", lambda q: (candidates, True))

    def read(titles):
        if len(titles) == 50 and "Brand X 99" in titles:
            raise TimeoutError()
        return {t: "{{Case|이름=" + t + "}}" if t in candidates else None for t in titles}

    monkeypatch.setattr(search, "get_pages_wikitext", read)
    result = search.find_product_pages(product_name="X", manufacturer="Brand")
    assert not result["search_complete"] and result["match_status"] == "incomplete"
    assert result["candidate_count"] == 100 and result["probable_matches"]
    assert any(error["stage"] == "body" for error in result["search_errors"])

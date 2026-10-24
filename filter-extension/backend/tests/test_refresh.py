"""Refresh failures never replace a last-good snapshot or block ASGI health."""

import asyncio
import threading
import time

import httpx
import pytest

import cache
import index_builder as index
import main
import mediawiki_read as mw
from config import settings


@pytest.fixture(autouse=True)
def local_mock(monkeypatch):
    monkeypatch.setattr(settings, "MOCK_MODE", True)
    monkeypatch.setattr(cache, "_client", lambda: None)
    cache._memory.clear()
    main._last_refresh = None
    yield
    cache._memory.clear()


def client_request(method, path, **kwargs):
    async def run():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=main.app), base_url="http://test"
        ) as client:
            return await client.request(method, path, **kwargs)

    return asyncio.run(run())


def test_refresh_denies_missing_credentials_and_unknown_groups(monkeypatch):
    calls = []
    monkeypatch.setattr(main, "refresh_group", lambda name: calls.append(name))
    monkeypatch.setattr(main, "list_part_groups", lambda **_: [{"name": "CPU"}])
    monkeypatch.setattr(settings, "FILTER_REFRESH_TOKEN", "")
    assert client_request("POST", "/api/refresh").status_code == 401
    monkeypatch.setattr(settings, "FILTER_REFRESH_TOKEN", "secret")
    assert client_request("POST", "/api/group/CPU/refresh").status_code == 401
    headers = {"Authorization": "Bearer secret"}
    assert (
        client_request(
            "POST", "/api/group/unknown/refresh", headers=headers
        ).status_code
        == 404
    )
    assert calls == []


def test_refresh_global_interval_includes_all_refresh_endpoints(monkeypatch):
    monkeypatch.setattr(settings, "FILTER_REFRESH_TOKEN", "secret")
    monkeypatch.setattr(main, "list_part_groups", lambda **_: [{"name": "CPU"}])
    monkeypatch.setattr(main, "refresh_group", lambda name: {"template": name})
    headers = {"Authorization": "Bearer secret"}
    assert (
        client_request("POST", "/api/group/CPU/refresh", headers=headers).status_code
        == 200
    )
    response = client_request("POST", "/api/refresh", headers=headers)
    assert response.status_code == 429 and int(response.headers["retry-after"]) >= 1


@pytest.mark.parametrize(
    "response",
    [
        {"error": {"code": "readapidenied"}},
        {"error": {"code": "maxlag"}},
        {},
        {"query": {}},
    ],
)
def test_api_errors_and_incomplete_lists_fail(response, monkeypatch):
    class Response:
        def raise_for_status(self):
            pass

        def json(self):
            return response

    monkeypatch.setattr(mw._session, "get", lambda *args, **kwargs: Response())
    monkeypatch.setattr(mw.time, "sleep", lambda *_: None)
    with pytest.raises(RuntimeError):
        mw._paged({"list": "embeddedin"}, "embeddedin", ["eicontinue"], 100)


def test_valid_empty_list_is_success(monkeypatch):
    monkeypatch.setattr(mw, "_api_get", lambda *_: {"query": {"embeddedin": []}})
    assert mw._paged({}, "embeddedin", [], 100) == []


def test_failed_refresh_preserves_good_and_read_returns_stale(monkeypatch):
    original = {
        "template": "CPU",
        "items": [{"title": "Good"}],
        "total": 1,
        "built_at": 1,
    }
    key = index._group_key("CPU")
    cache.cache_set(key + ":lastgood", original, ttl=86400)

    def fail(*_):
        raise RuntimeError("upstream failure")

    monkeypatch.setattr(index, "build_group_index", fail)
    with pytest.raises(RuntimeError):
        index.refresh_group("CPU")
    assert cache.cache_get(key + ":lastgood") == original
    stale = index.get_group_index("CPU")
    assert stale["stale"] and stale["items"] == original["items"]
    assert stale["refresh_error"] == "WIKI_ERROR"
    # A verified normal empty result is allowed to replace the last-good snapshot.
    monkeypatch.setattr(
        index,
        "build_group_index",
        lambda *_: {
            "template": "CPU",
            "items": [],
            "total": 0,
            "built_at": int(time.time()),
        },
    )
    assert index.refresh_group("CPU")["total"] == 0
    assert cache.cache_get(key + ":lastgood")["total"] == 0


def test_singleflight_and_two_global_slots(monkeypatch):
    active = 0
    maximum = 0
    calls = []
    mutex = threading.Lock()

    def build(name):
        nonlocal active, maximum
        with mutex:
            calls.append(name)
            active += 1
            maximum = max(maximum, active)
        time.sleep(0.05)
        with mutex:
            active -= 1
        return {"template": name, "built_at": time.time()}

    monkeypatch.setattr(index, "build_group_index", build)
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(max_workers=5) as pool:
        list(pool.map(index.get_group_index, ["CPU", "CPU", "GPU", "HDD", "DRAM"]))
    assert calls.count("CPU") == 1 and maximum <= 2


def test_sync_build_does_not_block_health_event_loop(monkeypatch):
    monkeypatch.setattr(main, "list_part_groups", lambda **_: [{"name": "CPU"}])
    entered = threading.Event()

    def slow(*_):
        entered.set()
        time.sleep(0.15)
        return {"template": "CPU"}

    monkeypatch.setattr(main, "get_group_index", slow)

    async def run():
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=main.app), base_url="http://test"
        ) as client:
            task = asyncio.create_task(client.get("/api/group/CPU"))
            while not entered.is_set():
                await asyncio.sleep(0.001)
            start = time.monotonic()
            result = await client.get("/livez")
            elapsed = time.monotonic() - start
            await task
            assert result.status_code == 200 and elapsed < 0.1

    asyncio.run(run())


def test_production_cache_and_readiness_fail_closed_without_redis(monkeypatch):
    monkeypatch.setattr(settings, "MOCK_MODE", False)
    monkeypatch.setattr(settings, "MW_SITE_URL", "https://wiki.example/")
    assert client_request("GET", "/readyz").status_code == 503
    with pytest.raises(RuntimeError):
        cache.cache_set("key", {"value": 1})
    assert client_request("GET", "/livez").status_code == 200


def test_currency_default_prefers_krw_else_majority_then_code():
    def rows(*currencies):
        return [{"money": {"가격": {"currency": currency}}} for currency in currencies]

    assert index._default_currency(rows("USD", "USD", "KRW")) == "KRW"
    assert index._default_currency(rows("USD", "EUR")) == "EUR"
    assert index._default_currency(rows("USD", "EUR", "USD")) == "USD"
    assert index._default_currency(rows("UNKNOWN")) is None


def test_distributed_leases_enforce_shared_group_and_global_limits(monkeypatch):
    import build_guard

    values = {}

    class Redis:
        def set(self, key, value, **_):
            if key in values:
                return False
            values[key] = value
            return True

        def eval(self, script, count, key, token):
            if values.get(key) != token:
                return 0
            if "'del'" in script:
                del values[key]
            return 1

    monkeypatch.setattr(settings, "MOCK_MODE", False)
    monkeypatch.setattr(build_guard, "required_client", lambda: Redis())
    with build_guard.distributed_build("CPU") as verify_cpu:
        with pytest.raises(build_guard.BuildBusy):
            with build_guard.distributed_build("CPU"):
                pass
        with build_guard.distributed_build("GPU") as verify_gpu:
            verify_cpu()
            verify_gpu()
            with pytest.raises(build_guard.BuildBusy):
                with build_guard.distributed_build("HDD"):
                    pass
    assert not values


def test_distributed_lost_lease_cannot_publish(monkeypatch):
    import build_guard

    class Redis:
        def set(self, *args, **kwargs):
            return True

        def eval(self, *args):
            return 0

    monkeypatch.setattr(settings, "MOCK_MODE", False)
    monkeypatch.setattr(build_guard, "required_client", lambda: Redis())
    with build_guard.distributed_build("CPU") as verify:
        with pytest.raises(RuntimeError):
            verify()


@pytest.mark.parametrize(
    "size,continued,failed",
    [
        (9999, False, False),
        (10000, False, False),
        (10000, True, True),
        (10001, False, True),
    ],
)
def test_page_cap_requires_an_exhausted_complete_list(
    monkeypatch, size, continued, failed
):
    payload = {"query": {"embeddedin": [{"title": f"Page {n}"} for n in range(size)]}}
    if continued:
        payload["continue"] = {"eicontinue": "next"}
    calls = []

    def read(params):
        calls.append(params)
        return payload

    monkeypatch.setattr(mw, "_api_get", read)
    if failed:
        with pytest.raises(mw.IncompleteWikiResponse, match="WIKI_INCOMPLETE.*10000"):
            mw._paged({}, "embeddedin", ["eicontinue"], 10000)
    else:
        assert len(mw._paged({}, "embeddedin", ["eicontinue"], 10000)) == size
    assert len(calls) == 1  # Do not expand the configured cap to fetch the remainder.


def test_continuation_that_reaches_cap_on_a_later_batch_is_rejected(monkeypatch):
    calls = []

    def read(params):
        calls.append(params)
        return {
            "query": {"embeddedin": [{"title": str(len(calls))}]},
            "continue": {"eicontinue": str(len(calls))},
        }

    monkeypatch.setattr(mw, "_api_get", read)
    with pytest.raises(mw.IncompleteWikiResponse):
        mw._paged({}, "embeddedin", ["eicontinue"], 2)
    assert len(calls) == 2


@pytest.mark.parametrize(
    "titles_by_alias",
    [
        {"Case": ["A", "B"], "Alias": ["A"]},
        {"Case": ["A"], "Alias": ["B", "C"]},
    ],
)
def test_combined_alias_cap_does_not_hide_an_unread_or_excess_result(
    monkeypatch, titles_by_alias
):
    monkeypatch.setattr(settings, "MAX_PAGES_PER_GROUP", 2)
    monkeypatch.setattr(
        index, "list_pages_using_template", lambda name, limit: titles_by_alias[name]
    )
    with pytest.raises(mw.IncompleteWikiResponse):
        index._gather_titles("Case", {"Case", "Alias"})


def test_exact_cap_complete_single_name_and_alias_deduplication_are_valid(monkeypatch):
    monkeypatch.setattr(settings, "MAX_PAGES_PER_GROUP", 2)
    monkeypatch.setattr(
        index, "list_pages_using_template", lambda name, limit: ["A", "B"]
    )
    assert index._gather_titles("Case", {"Case"}) == ["A", "B"]
    monkeypatch.setattr(
        index,
        "list_pages_using_template",
        lambda name, limit: ["A"] if name == "Case" else ["A", "B"],
    )
    assert index._gather_titles("Case", {"Case", "Alias"}) == ["A", "B"]


def test_incomplete_refresh_keeps_both_good_snapshots_and_preserves_reason(
    monkeypatch, caplog
):
    original = {
        "template": "CPU",
        "items": [{"title": "Good"}],
        "total": 1,
        "built_at": 1,
    }
    key = index._group_key("CPU")
    cache.cache_set(key, original)
    cache.cache_set(key + ":lastgood", original, ttl=86400)

    def incomplete(*_):
        raise mw.IncompleteWikiResponse(
            "embeddedin limit 10000 reached with unread continuation"
        )

    monkeypatch.setattr(index, "build_group_index", incomplete)
    monkeypatch.setattr(main, "list_part_groups", lambda **_: [{"name": "CPU"}])
    monkeypatch.setattr(settings, "FILTER_REFRESH_TOKEN", "secret")
    response = client_request(
        "POST", "/api/group/CPU/refresh", headers={"Authorization": "Bearer secret"}
    )
    assert response.status_code == 502 and "WIKI_INCOMPLETE" in response.json()["error"]
    assert (
        cache.cache_get(key) == original
        and cache.cache_get(key + ":lastgood") == original
    )
    assert "WIKI_INCOMPLETE" in caplog.text
    # Once the fresh key expires, read requests return the same last-good data
    # with an explicit machine-readable reason instead of a truncated new list.
    cache.cache_delete(key)
    stale = client_request("GET", "/api/group/CPU").json()
    assert stale["items"] == original["items"] and stale["stale"]
    assert stale["refresh_error"] == "WIKI_INCOMPLETE"
    assert "10000" in stale["refresh_error_detail"]
    assert cache.cache_get(key + ":lastgood") == original


def test_unread_redirect_continuation_is_not_treated_as_complete(monkeypatch):
    monkeypatch.setattr(settings, "MOCK_MODE", False)
    monkeypatch.setattr(
        mw,
        "_api_get",
        lambda *_: {
            "query": {"pages": {"1": {"redirects": []}}},
            "continue": {"rdcontinue": "next"},
        },
    )
    with pytest.raises(mw.IncompleteWikiResponse, match="redirect list"):
        mw.get_template_redirect_names("Case")

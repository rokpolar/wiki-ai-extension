from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest

from app.core.config import settings
from app.integrations.http import FetchError, FetchResult
from app.sources import cache


@pytest.fixture(autouse=True)
def isolated_cache(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "PLUGIN_DB_PATH", str(tmp_path / "cache.sqlite"))
    monkeypatch.setattr(cache, "_pace", lambda host: None)


def test_shared_result_and_cached_block_do_not_repeat_requests(monkeypatch):
    calls = []
    monkeypatch.setattr(cache, "fetch", lambda url: calls.append(url) or FetchResult(url, 403))
    assert cache.cached_fetch("https://shop.example/a").status == 403
    assert cache.cached_fetch("https://shop.example/a").status == 403
    assert len(calls) == 1


def test_transient_retry_and_failure_preservation(monkeypatch):
    calls = []

    def fail(url):
        calls.append(url)
        raise FetchError("FETCH_TIMEOUT", "Timed out")

    monkeypatch.setattr(cache, "fetch", fail)
    for _ in range(2):
        with pytest.raises(FetchError, match="Timed out"):
            cache.cached_fetch("https://shop.example/a")
    assert len(calls) == 2


def test_concurrent_workers_share_fetch(monkeypatch):
    entered, release = Event(), Event()
    calls = []

    def read(url):
        calls.append(url)
        entered.set()
        assert release.wait(3)
        return FetchResult(url, 200, {}, b"specs")

    monkeypatch.setattr(cache, "fetch", read)
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(cache.cached_fetch, "https://shop.example/a")
        assert entered.wait(2)
        second = pool.submit(cache.cached_fetch, "https://shop.example/a")
        release.set()
        assert first.result().content == second.result().content == b"specs"
    assert len(calls) == 1


def test_private_response_is_not_shared(monkeypatch):
    calls = []
    monkeypatch.setattr(
        cache,
        "fetch",
        lambda url: calls.append(url)
        or FetchResult(url, 200, {"Cache-Control": "private"}, b"personal"),
    )
    cache.cached_fetch("https://shop.example/a")
    cache.cached_fetch("https://shop.example/a")
    assert len(calls) == 2

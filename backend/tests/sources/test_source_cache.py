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


def test_cache_hit_uses_no_write_transaction(monkeypatch):
    from contextlib import contextmanager

    monkeypatch.setattr(cache, "fetch", lambda url: FetchResult(url, 200, {}, b"cached"))
    cache.cached_fetch("https://example.test/hot")
    traces = []
    original = cache.connect

    @contextmanager
    def traced():
        with original() as conn:
            conn.set_trace_callback(traces.append)
            yield conn

    monkeypatch.setattr(cache, "connect", traced)
    assert cache.cached_fetch("https://example.test/hot").content == b"cached"
    assert not any("BEGIN IMMEDIATE" in query for query in traces)


def test_cache_quota_and_expired_rows_are_pruned(monkeypatch):
    monkeypatch.setattr(cache, "MAX_CACHE_ITEMS", 2)
    monkeypatch.setattr(cache, "fetch", lambda url: FetchResult(url, 200, {}, b"cached"))
    for i in range(5):
        cache.cached_fetch(f"https://example.test/{i}")
    with cache.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM source_cache").fetchone()[0] == 2
        conn.execute("UPDATE source_cache SET expires_at=0")
    cache.cached_fetch("https://example.test/fresh")
    with cache.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM source_cache").fetchone()[0] == 1


@pytest.mark.parametrize(
    "status,headers",
    [
        (200, {"Cache-Control": "no-store"}),
        (200, {"Set-Cookie": "session=private"}),
        (200, {"Vary": "Accept-Encoding, Authorization"}),
        (200, {"Vary": "Cookie"}),
        (200, {"Vary": "*"}),
        (200, {"WWW-Authenticate": "Bearer"}),
        (401, {}),
        (407, {}),
    ],
)
def test_authenticated_and_nonshareable_responses_never_enter_cache(monkeypatch, status, headers):
    calls = []
    monkeypatch.setattr(
        cache,
        "fetch",
        lambda url: calls.append(url) or FetchResult(url, status, headers, b"private"),
    )
    for _ in range(2):
        cache.cached_fetch("https://example.test/private")
    with cache.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM source_cache").fetchone()[0] == 0
    assert len(calls) == 2


def test_hit_decodes_after_closing_db_connection(monkeypatch):
    from contextlib import contextmanager

    monkeypatch.setattr(cache, "fetch", lambda url: FetchResult(url, 200, {}, b"cached"))
    cache.cached_fetch("https://example.test/hot")
    original_connect, original_decode, opened = cache.connect, cache._decode, []

    @contextmanager
    def tracked():
        with original_connect() as conn:
            opened.append(conn)
            try:
                yield conn
            finally:
                opened.pop()

    def decode(row):
        assert not opened
        return original_decode(row)

    monkeypatch.setattr(cache, "connect", tracked)
    monkeypatch.setattr(cache, "_decode", decode)
    assert cache.cached_fetch("https://example.test/hot").content == b"cached"


def test_cache_metadata_avoids_payload_scan_and_tracks_replacement_eviction_expiry(monkeypatch):
    from contextlib import contextmanager

    monkeypatch.setattr(cache, "MAX_CACHE_ITEMS", 3)
    monkeypatch.setattr(cache, "MAX_CACHE_BYTES", 800)
    monkeypatch.setattr(cache, "fetch", lambda url: FetchResult(url, 200, {}, b"x" * 90))
    cache.cached_fetch("https://example.test/first")
    traces, original = [], cache.connect

    @contextmanager
    def traced():
        with original() as conn:
            conn.set_trace_callback(traces.append)
            yield conn

    monkeypatch.setattr(cache, "connect", traced)
    for index in range(8):
        cache.cached_fetch(f"https://example.test/{index}")
    assert not any(
        "SUM(" in query.upper() or "LENGTH(CAST(RESULT_JSON" in query.upper() for query in traces
    )
    with original() as conn:
        count, size = conn.execute(
            "SELECT items,bytes FROM source_cache_totals WHERE id=1"
        ).fetchone()
        actual = conn.execute(
            "SELECT COUNT(*),SUM(length(CAST(result_json AS BLOB))) FROM source_cache"
        ).fetchone()
        assert (count, size) == tuple(actual)
        assert count <= 3 and size <= 800
        conn.execute("UPDATE source_cache SET expires_at=0")
    cache.cached_fetch("https://example.test/fresh")
    with original() as conn:
        assert conn.execute("SELECT items FROM source_cache_totals").fetchone()[0] == 1


def test_legacy_cache_migrates_stored_byte_totals_without_payload_changes(tmp_path, monkeypatch):
    import json
    import sqlite3
    import time

    path = tmp_path / "legacy-cache.sqlite"
    payload = json.dumps(
        {"url": "https://example.test/a", "status": 200, "headers": {}, "content": "eA=="}
    )
    with sqlite3.connect(path) as conn:
        conn.execute(
            "CREATE TABLE source_cache(url TEXT PRIMARY KEY,result_json TEXT NOT NULL,expires_at REAL NOT NULL)"
        )
        conn.execute(
            "INSERT INTO source_cache VALUES (?,?,?)",
            ("https://example.test/a", payload, time.time() + 600),
        )
    monkeypatch.setattr(settings, "PLUGIN_DB_PATH", str(path))
    assert cache.cached_fetch("https://example.test/a").content == b"x"
    with cache.connect() as conn:
        assert conn.execute("SELECT result_json FROM source_cache").fetchone()[0] == payload
        assert tuple(conn.execute("SELECT items,bytes FROM source_cache_totals").fetchone()) == (
            1,
            len(payload.encode()),
        )


def test_oversized_entries_and_expired_fetch_claims_cannot_write(monkeypatch):
    import time

    monkeypatch.setattr(cache, "MAX_ENTRY_BYTES", 100)
    monkeypatch.setattr(cache, "fetch", lambda url: FetchResult(url, 200, {}, b"x" * 101))
    cache.cached_fetch("https://example.test/large")
    with cache.connect() as conn:
        assert conn.execute("SELECT items,bytes FROM source_cache_totals").fetchone()[0] == 0
        conn.execute(
            "INSERT INTO source_fetch_claims VALUES (?,?,?)", ("url", "stale", time.time() - 1)
        )
    cache._save("url", "stale", {}, 60)
    with cache.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM source_cache").fetchone()[0] == 0


def _held_claim(url, seconds=90):
    import time

    cache._ready()
    with cache.connect() as conn:
        conn.execute(
            "INSERT INTO source_fetch_claims VALUES (?,?,?)", (url, "x", time.time() + seconds)
        )


def _fake_clock(monkeypatch, on_sleep=lambda count: None):
    from types import SimpleNamespace

    clock, sleeps = SimpleNamespace(now=1000.0), []

    def sleep(seconds):
        sleeps.append(seconds)
        clock.now += seconds
        on_sleep(len(sleeps))

    import time

    wall = time.time()
    monkeypatch.setattr(
        cache,
        "time",
        SimpleNamespace(monotonic=lambda: clock.now, time=lambda: wall, sleep=sleep),
    )
    return sleeps


def test_waiting_backs_off_within_the_deadline_without_write_locks(monkeypatch):
    from contextlib import contextmanager

    url = "https://shop.example/held"
    _held_claim(url)
    sleeps = _fake_clock(monkeypatch)
    traces, original = [], cache.connect

    @contextmanager
    def traced():
        with original() as conn:
            conn.set_trace_callback(traces.append)
            yield conn

    monkeypatch.setattr(cache, "connect", traced)
    monkeypatch.setattr(cache, "fetch", lambda url: pytest.fail("claimed by another reader"))
    with pytest.raises(FetchError) as caught:
        cache.cached_fetch(url)
    assert caught.value.code == "FETCH_TIMEOUT"
    assert sleeps[0] == 0.1 and max(sleeps) == 1.0
    assert sleeps[:-1] == sorted(sleeps[:-1])
    assert sum(sleeps) == pytest.approx(95)
    assert len(sleeps) < 110  # a fixed 0.1 s pause would need 950 passes
    assert not any("BEGIN IMMEDIATE" in query for query in traces)


def test_a_waiter_takes_over_when_the_other_reader_gives_up(monkeypatch):
    url = "https://shop.example/dropped"
    _held_claim(url)

    def release(count):
        if count == 3:
            with cache.connect() as conn:
                conn.execute("DELETE FROM source_fetch_claims")

    sleeps = _fake_clock(monkeypatch, release)
    monkeypatch.setattr(cache, "fetch", lambda url: FetchResult(url, 200, {}, b"mine"))
    assert cache.cached_fetch(url).content == b"mine"
    assert len(sleeps) == 3

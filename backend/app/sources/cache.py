"""Shared public-source cache, per-host pacing and bounded transient retries.

All network reads still use the SSRF-safe public fetcher. No authenticated responses
are cached. Failures are cached briefly to avoid repeated blocked reads.
"""

import base64
import json
import time
import uuid
from urllib.parse import urlsplit

from app.integrations.http import FetchError, FetchResult, fetch
from app.storage.pipeline import connect

_SCHEMA = """
CREATE TABLE IF NOT EXISTS source_cache (
 url TEXT PRIMARY KEY, result_json TEXT NOT NULL, expires_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS source_fetch_claims (
 url TEXT PRIMARY KEY, token TEXT NOT NULL, expires_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS source_host_slots (
 host TEXT PRIMARY KEY, next_at REAL NOT NULL
);
"""


def _ready():
    with connect() as conn:
        conn.executescript(_SCHEMA)


def _pace(host):
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute("SELECT next_at FROM source_host_slots WHERE host=?", (host,)).fetchone()
        now = time.time()
        slot = max(now, row[0] if row else now)
        conn.execute(
            "INSERT INTO source_host_slots VALUES (?,?) ON CONFLICT(host) DO UPDATE SET next_at=excluded.next_at",
            (host, slot + 0.5),
        )
    delay = slot - now
    if delay > 0:
        time.sleep(delay)


def cached_fetch(url):
    _ready()
    token = uuid.uuid4().hex
    deadline = time.monotonic() + 95
    while True:
        now = time.time()
        with connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row = conn.execute(
                "SELECT result_json FROM source_cache WHERE url=? AND expires_at>?", (url, now)
            ).fetchone()
            if row:
                value = json.loads(row[0])
                if "error" in value:
                    raise FetchError(value["error"], value["message"], status=value.get("status"))
                return FetchResult(
                    value["url"],
                    value["status"],
                    value["headers"],
                    base64.b64decode(value["content"]),
                )
            active = conn.execute(
                "SELECT 1 FROM source_fetch_claims WHERE url=? AND expires_at>?", (url, now)
            ).fetchone()
            if not active:
                conn.execute(
                    "INSERT INTO source_fetch_claims VALUES (?,?,?) ON CONFLICT(url) DO UPDATE SET token=excluded.token,expires_at=excluded.expires_at",
                    (url, token, now + 90),
                )
                break
        if time.monotonic() > deadline:
            raise FetchError(
                "FETCH_TIMEOUT", "Source cache reader timed out waiting for current fetch"
            )
        time.sleep(0.1)
    try:
        for attempt in range(2):
            _pace((urlsplit(url).hostname or "").lower())
            try:
                result = fetch(url)
            except FetchError as exc:
                if attempt == 0 and exc.code in {"FETCH_TIMEOUT", "FETCH_FAILED"}:
                    continue
                value = {"error": exc.code, "message": str(exc), "status": exc.status}
                _save(url, token, value, 60)
                raise
            if attempt == 0 and result.status in {500, 502, 503, 504}:
                continue
            value = {
                "url": result.url,
                "status": result.status,
                "headers": result.headers,
                "content": base64.b64encode(result.content).decode("ascii"),
            }
            # Cookie-setting or explicitly private/no-store responses must never be shared.
            headers = {k.lower(): v for k, v in result.headers.items()}
            private = "set-cookie" in headers or any(
                v in headers.get("cache-control", "").lower() for v in ("private", "no-store")
            )
            ttl = 600 if 200 <= result.status < 300 else 300 if result.status in {403, 429} else 60
            _save(url, token, value, 0 if private else ttl)
            return result
    finally:
        with connect() as conn:
            conn.execute("DELETE FROM source_fetch_claims WHERE url=? AND token=?", (url, token))


def _save(url, token, value, ttl):
    with connect() as conn:
        conn.execute("BEGIN IMMEDIATE")
        own = conn.execute(
            "SELECT 1 FROM source_fetch_claims WHERE url=? AND token=? AND expires_at>?",
            (url, token, time.time()),
        ).fetchone()
        if own and ttl:
            conn.execute(
                "INSERT INTO source_cache VALUES (?,?,?) ON CONFLICT(url) DO UPDATE SET result_json=excluded.result_json,expires_at=excluded.expires_at",
                (url, json.dumps(value), time.time() + ttl),
            )

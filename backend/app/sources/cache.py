"""Shared public-source cache, per-host pacing and bounded transient retries.

All network reads still use the SSRF-safe public fetcher. No authenticated responses
are cached. Failures are cached briefly to avoid repeated blocked reads.
"""

import base64
import json
import os
import threading
import time
import uuid
from urllib.parse import urlsplit

from app.core.config import settings
from app.integrations.http import FetchError, FetchResult
from app.integrations.source_fetch import fetch_page as fetch
from app.integrations.source_fetch import is_challenge_response
from app.storage.db import connect, transaction
from app.storage.schema import initialize_group

_initialized = set()
_initialization_lock = threading.Lock()
# Waiting for another reader's fetch: total limit, then the first and longest pause.
WAIT_LIMIT_SEC = 95
WAIT_FIRST_SEC = 0.1
WAIT_MAX_SEC = 1.0
MAX_CACHE_BYTES = 256 * 1024 * 1024
MAX_CACHE_ITEMS = 5000
MAX_ENTRY_BYTES = 4 * 1024 * 1024


def _ready():
    path = settings.PLUGIN_DB_PATH

    def identity():
        try:
            st = os.stat(path)
            return path, st.st_dev, st.st_ino
        except OSError:
            return path, None, None

    key = identity()
    if key in _initialized:
        return
    with _initialization_lock:
        if identity() in _initialized:
            return
        with connect() as conn:
            with transaction(conn):
                initialize_group(conn, "source_cache")
        _initialized.add(identity())


def _decode(row):
    value = json.loads(row[0])
    if "error" in value:
        raise FetchError(value["error"], value["message"], status=value.get("status"))
    return FetchResult(
        value["url"], value["status"], value["headers"], base64.b64decode(value["content"])
    )


def _pace(host):
    with connect() as conn:
        with transaction(conn):
            row = conn.execute(
                "SELECT next_at FROM source_host_slots WHERE host=?", (host,)
            ).fetchone()
            now = time.time()
            slot = max(now, row[0] if row else now)
            conn.execute(
                "INSERT INTO source_host_slots VALUES (?,?) ON CONFLICT(host) DO UPDATE SET next_at=excluded.next_at",
                (host, slot + 0.5),
            )
    delay = slot - now
    if delay > 0:
        time.sleep(delay)


def _claimed(conn, url, now):
    """Whether another reader is fetching this URL right now."""
    return bool(
        conn.execute(
            "SELECT 1 FROM source_fetch_claims WHERE url=? AND expires_at>?", (url, now)
        ).fetchone()
    )


def cached_fetch(url):
    _ready()
    token = uuid.uuid4().hex
    deadline = time.monotonic() + WAIT_LIMIT_SEC
    pause = WAIT_FIRST_SEC
    while True:
        now = time.time()
        with connect() as conn:
            row = conn.execute(
                "SELECT result_json FROM source_cache WHERE url=? AND expires_at>?", (url, now)
            ).fetchone()
            # Waiting for another reader must not take the shared writer lock on every pass.
            waiting = not row and _claimed(conn, url, now)
        if row:
            return _decode(row)
        if not waiting:
            with connect() as conn:
                with transaction(conn):
                    # A writer may have filled the cache between the read and claim.
                    row = conn.execute(
                        "SELECT result_json FROM source_cache WHERE url=? AND expires_at>?",
                        (url, now),
                    ).fetchone()
                    if row:
                        continue
                    if not _claimed(conn, url, now):
                        conn.execute(
                            "INSERT INTO source_fetch_claims VALUES (?,?,?) ON CONFLICT(url) DO UPDATE SET token=excluded.token,expires_at=excluded.expires_at",
                            (url, token, now + 90),
                        )
                        break
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise FetchError(
                "FETCH_TIMEOUT", "Source cache reader timed out waiting for current fetch"
            )
        time.sleep(min(pause, remaining))
        pause = min(pause * 1.5, WAIT_MAX_SEC)
    try:
        for attempt in range(2):
            _pace((urlsplit(url).hostname or "").lower())
            try:
                result = fetch(url)
            except FetchError as exc:
                if attempt == 0 and exc.code in {"FETCH_TIMEOUT", "FETCH_FAILED"}:
                    continue
                value = {"error": exc.code, "message": str(exc), "status": exc.status}
                _save(url, token, value, 0 if exc.status in {401, 407} else 60)
                raise
            challenge = is_challenge_response(result)
            if attempt == 0 and result.status in {500, 502, 503, 504} and not challenge:
                continue
            headers = {k.lower(): str(v) for k, v in result.headers.items()}
            vary = {field.strip().lower() for field in headers.get("vary", "").split(",")}
            private = (
                result.status in {401, 407}
                or "set-cookie" in headers
                or "www-authenticate" in headers
                or "proxy-authenticate" in headers
                or bool(vary & {"authorization", "cookie", "*"})
                or any(
                    v in headers.get("cache-control", "").lower()
                    for v in ("private", "no-store", "no-cache")
                )
            )
            refused = (challenge or result.status in {403, 429}) and result.status not in {401, 407}
            stored_headers = result.headers
            if refused:
                # Bot protection marks its answers private and sets a cookie. Remembering the refusal
                # is what stops repeated requests, so it is kept, without that cookie.
                private = False
                stored_headers = {
                    k: v for k, v in result.headers.items() if k.lower() != "set-cookie"
                }
                ttl = 300
            else:
                ttl = 600 if 200 <= result.status < 300 else 60
            value = (
                {}
                if private
                else {
                    "url": result.url,
                    "status": result.status,
                    "headers": stored_headers,
                    "content": base64.b64encode(result.content).decode("ascii"),
                }
            )
            _save(url, token, value, 0 if private else ttl)
            return result
    finally:
        with connect() as conn:
            conn.execute("DELETE FROM source_fetch_claims WHERE url=? AND token=?", (url, token))


def _save(url, token, value, ttl):
    # JSON/base64 work is outside the shared DB writer transaction.
    serialized = json.dumps(value)
    stored_bytes = len(serialized.encode("utf-8"))
    now = time.time()
    with connect() as conn:
        with transaction(conn):
            own = conn.execute(
                "SELECT 1 FROM source_fetch_claims WHERE url=? AND token=? AND expires_at>?",
                (url, token, now),
            ).fetchone()
            conn.execute("DELETE FROM source_cache WHERE expires_at<=?", (now,))
            conn.execute("DELETE FROM source_fetch_claims WHERE expires_at<=?", (now,))
            conn.execute("DELETE FROM source_host_slots WHERE next_at<?", (now - 86400,))
            if own and ttl and stored_bytes <= MAX_ENTRY_BYTES:
                conn.execute(
                    "INSERT INTO source_cache(url,result_json,expires_at,stored_bytes) VALUES (?,?,?,?) "
                    "ON CONFLICT(url) DO UPDATE SET result_json=excluded.result_json,expires_at=excluded.expires_at,stored_bytes=excluded.stored_bytes",
                    (url, serialized, now + ttl, stored_bytes),
                )
            count, size = conn.execute(
                "SELECT items,bytes FROM source_cache_totals WHERE id=1"
            ).fetchone()
            while count > MAX_CACHE_ITEMS or size > MAX_CACHE_BYTES:
                old = conn.execute(
                    "SELECT url,stored_bytes FROM source_cache ORDER BY expires_at,url LIMIT 1"
                ).fetchone()
                if old is None:
                    break
                conn.execute("DELETE FROM source_cache WHERE url=?", (old[0],))
                count -= 1
                size -= old[1]

"""Optional source reachability. Only a definite 404/410 counts as a dead link."""

import time
from urllib.parse import urlsplit

from app.integrations.http import FetchError, build_public_session, fetch

_MAX_BYTES = 2_000_000
_TIMEOUT_SEC = 15


def check_urls(urls, *, pause=1.0, fetcher=fetch, sleep=time.sleep):
    session = build_public_session()
    result, last_seen = {}, {}
    for url in sorted(set(urls)):
        host = urlsplit(url).netloc
        if host in last_seen:
            sleep(pause)
        last_seen[host] = True
        try:
            response = fetcher(url, session=session, timeout=_TIMEOUT_SEC, max_bytes=_MAX_BYTES)
        except FetchError as exc:
            result[url] = {"status": "not_checked", "http": exc.status, "reason": exc.code}
            continue
        if response.status in {404, 410}:
            result[url] = {"status": "dead", "http": response.status}
        elif 200 <= response.status < 300:
            result[url] = {"status": "ok", "http": response.status}
        else:
            result[url] = {
                "status": "not_checked",
                "http": response.status,
                "reason": "inconclusive",
            }
    return result

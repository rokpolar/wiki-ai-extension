"""Which wiki document a title means: page ids and redirects, never look-alike names.

Two readers share this module. The catalog follows moved pages through :class:`WikiPageIndex`, a cached
batch lookup that may serve old answers while the wiki is down. Publishing asks
:func:`identify_page` for the current state every time and must not proceed without an answer.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass, field
from typing import Any, Literal
from urllib.parse import quote

from ..domain.wiki_titles import title_key

log = logging.getLogger(__name__)

_BATCH_TITLES = 50  # MediaWiki's limit for ordinary clients
_BATCH_URL_BYTES = 6000  # percent-encoded Korean titles would otherwise outgrow proxy header limits
_MAX_CONTINUES = 5
_MAX_REDIRECT_DEPTH = 4
_MAX_CACHE_ENTRIES = 4096

Query = Callable[..., Any]


class WikiLookupFailed(Exception):
    """The wiki did not give a usable answer. Never read this as "the page does not exist"."""


@dataclass(frozen=True)
class PageRef:
    """The document a title or page id currently leads to."""

    page_id: int
    title: str
    # Reached through whole-page redirects, as a moved page is.
    redirected: bool = False
    # The answer does not identify one article: a section redirect, a redirect loop or another namespace.
    ambiguous: bool = False


@dataclass(frozen=True)
class WikiPageIdentity:
    """A fresh lookup of one title, used to decide which model a submission may replace."""

    # "unchecked": no wiki API is configured, so only titles can be compared.
    status: Literal["found", "missing", "unchecked"]
    title: str
    page_id: int | None = None
    url: str | None = None
    # Titles that redirect to the page and could be its former names.
    former_titles: tuple[str, ...] = ()
    # Redirects that cannot come from moving the page, e.g. to a section or from an older article.
    other_redirects: tuple[str, ...] = ()


@dataclass(frozen=True)
class ModelTarget:
    """Where a submission would publish."""

    key: str
    item: Any = None
    # Why this needs an explicit decision by an administrator, or None when the target is certain.
    conflict: str | None = None
    # Revision keys an administrator may choose from when there is a conflict.
    choices: tuple[str, ...] = field(default=())


def query_result(payload: Any) -> dict:
    result = payload.get("query") if isinstance(payload, dict) and "error" not in payload else None
    if not isinstance(result, dict):
        raise WikiLookupFailed("unexpected MediaWiki response")
    return result


def _pages(result: dict) -> list[dict]:
    pages = result.get("pages", [])
    if not isinstance(pages, list) or not all(isinstance(page, dict) for page in pages):
        raise WikiLookupFailed("unexpected MediaWiki page list")
    return pages


def _page_id(page: dict) -> int | None:
    value = page.get("pageid")
    return value if type(value) is int and value > 0 else None


def _batches(values: Iterable[str]) -> Iterator[list[str]]:
    batch: list[str] = []
    size = 0
    for value in values:
        length = len(quote(value, safe="")) + 3
        if batch and (len(batch) >= _BATCH_TITLES or size + length > _BATCH_URL_BYTES):
            yield batch
            batch, size = [], 0
        batch.append(value)
        size += length
    if batch:
        yield batch


def _follow(title: str, names: dict[str, str], redirects: dict[str, dict],
            pages: dict[str, dict]) -> PageRef | None:
    """Trace one requested title through a ``redirects=1`` response; None means the page is missing."""
    key = title_key(names.get(title, title))
    seen: set[str] = set()
    section = False
    while key in redirects:
        if key in seen:
            return PageRef(0, title, ambiguous=True)
        seen.add(key)
        section |= bool(redirects[key].get("tofragment"))
        key = title_key(str(redirects[key].get("to") or ""))
    page = pages.get(key)
    if page is None:
        # Loops and interwiki redirects never reach a local page.
        return PageRef(0, title, ambiguous=True)
    if page.get("missing") or page.get("invalid"):
        return None
    page_id = _page_id(page)
    if page_id is None:
        raise WikiLookupFailed("page without an id")
    return PageRef(page_id, str(page["title"]), redirected=bool(seen), ambiguous=section or page.get("ns") != 0)


def fetch_titles(query: Query, titles: Iterable[str]) -> dict[str, PageRef | None]:
    found: dict[str, PageRef | None] = {}
    for batch in _batches(title for title in dict.fromkeys(titles) if title and "|" not in title):
        result = query_result(query(
            action="query", titles="|".join(batch), redirects=1, prop="info", formatversion=2))
        names = {row["from"]: row["to"] for row in result.get("normalized", [])}
        redirects = {title_key(row["from"]): row for row in result.get("redirects", [])}
        pages = {title_key(str(page.get("title") or "")): page for page in _pages(result)}
        for title in batch:
            found[title] = _follow(title, names, redirects, pages)
    return found


def fetch_page_ids(query: Query, page_ids: Iterable[int]) -> dict[int, PageRef | None]:
    """Current titles by page id, which survive moves even when no redirect was left behind."""
    found: dict[int, PageRef | None] = {}
    for batch in _batches(str(page_id) for page_id in dict.fromkeys(page_ids)):
        result = query_result(query(action="query", pageids="|".join(batch), prop="info", formatversion=2))
        pages = {_page_id(page): page for page in _pages(result)}
        for value in map(int, batch):
            page = pages.get(value)
            if page is None:
                raise WikiLookupFailed("page id missing from the response")
            found[value] = None if page.get("missing") else PageRef(
                value, str(page.get("title") or ""), ambiguous=bool(page.get("redirect")) or page.get("ns") != 0)
    return found


def fetch_redirects(query: Query, titles: Iterable[str], **params: Any) -> dict[str, list[dict]]:
    """Main-namespace redirects pointing directly at each title, keyed by :func:`title_key`."""
    found: dict[str, list[dict]] = {}
    for batch in _batches(title for title in dict.fromkeys(titles) if title and "|" not in title):
        for page in _paged(query, titles="|".join(batch), prop="redirects", rdnamespace=0, rdlimit="max",
                           rdprop="pageid|title|fragment", **params):
            found.setdefault(title_key(str(page.get("title") or "")), []).extend(page.get("redirects") or [])
    return found


def _paged(query: Query, **params: Any) -> Iterator[dict]:
    extra: dict[str, Any] = {}
    for _ in range(_MAX_CONTINUES):
        payload = query(action="query", formatversion=2, **params, **extra)
        yield from _pages(query_result(payload))
        extra = payload.get("continue") or {}
        if not extra:
            return
    raise WikiLookupFailed("too many redirects to list")


def split_redirects(page_id: int, rows: Iterable[dict]) -> tuple[list[str], list[str]]:
    """Separate possible former titles from redirects that a page move cannot have created.

    A move keeps the page id and creates the redirect afterwards, so a redirect that is older than
    the page is an article somebody turned into a redirect.
    """
    former: list[str] = []
    other: list[str] = []
    for row in rows:
        title = row.get("title")
        if not isinstance(title, str) or not title:
            raise WikiLookupFailed("redirect without a title")
        redirect_id = _page_id(row)
        moved = not row.get("fragment") and (redirect_id is None or redirect_id > page_id)
        (former if moved else other).append(title)
    return former, other


def trace_former_titles(query: Query, page_id: int, title: str,
                        rows: list[dict]) -> tuple[tuple[str, ...], tuple[str, ...]]:
    """Follow redirects backwards, since a page moved twice leaves a chain of them."""
    seen = {title_key(title)}
    former: list[str] = []
    other: list[str] = []
    for _ in range(_MAX_REDIRECT_DEPTH):
        new, unrelated = split_redirects(page_id, rows)
        other += unrelated
        new = [name for name in new if title_key(name) not in seen]
        if not new:
            return tuple(former), tuple(other)
        seen.update(map(title_key, new))
        former += new
        rows = [row for found in fetch_redirects(query, new).values() for row in found]
    raise WikiLookupFailed("redirect chain too deep")


class WikiPageIndex:
    """Cached page lookups that let the public catalog follow moved documents.

    Entries are refreshed after ``ttl`` and may be served for up to ``max_stale`` while the wiki is
    unreachable, so nothing here may be used to decide who owns a model.
    """

    RETRY_SEC = 30.0

    def __init__(self, query: Query, ttl: float, max_stale: float = 3600.0,
                 clock: Callable[[], float] = time.monotonic):
        self._query = query
        self._ttl = ttl
        self._max_stale = max(max_stale, ttl)
        self._clock = clock
        self._entries: dict[tuple[str, Any], tuple[float, Any]] = {}
        self._retry_at = 0.0
        self._lock = threading.Lock()
        self._fetch_lock = threading.Lock()  # single flight

    def expire(self) -> None:
        """Look everything up again next time, keeping the old answers in case that fails."""
        with self._lock:
            now = self._clock()
            self._entries = {key: (min(at, now - self._ttl), value) for key, (at, value) in self._entries.items()}

    def _missing(self, kind: str, keys: list) -> list:
        now = self._clock()
        with self._lock:
            if now < self._retry_at:
                return []
            return [key for key in keys
                    if (kind, key) not in self._entries or now - self._entries[kind, key][0] >= self._ttl]

    def _get(self, kind: str, keys: Iterable, fetch: Callable[[Query, list], dict]) -> dict:
        keys = list(dict.fromkeys(keys))
        if self._missing(kind, keys):
            with self._fetch_lock:
                if wanted := self._missing(kind, keys):
                    self._store(kind, wanted, fetch)
        now = self._clock()
        with self._lock:
            return {key: entry[1] for key in keys
                    if (entry := self._entries.get((kind, key))) and now - entry[0] < self._max_stale}

    def _store(self, kind: str, wanted: list, fetch: Callable[[Query, list], dict]) -> None:
        try:
            found = fetch(self._query, wanted)
        except Exception as exc:
            log.warning("SFFWiki page lookup failed: %s", type(exc).__name__)
            with self._lock:
                self._retry_at = self._clock() + self.RETRY_SEC
            return
        now = self._clock()
        with self._lock:
            self._entries.update({(kind, key): (now, value) for key, value in found.items()})
            if len(self._entries) > _MAX_CACHE_ENTRIES:
                newest = sorted(self._entries.items(), key=lambda entry: entry[1][0])[-_MAX_CACHE_ENTRIES:]
                self._entries = dict(newest)

    def titles(self, titles: Iterable[str]) -> dict[str, PageRef | None]:
        """Titles without an entry in the result could not be checked."""
        return self._get("title", titles, fetch_titles)

    def page_ids(self, page_ids: Iterable[int]) -> dict[int, PageRef | None]:
        return self._get("id", page_ids, fetch_page_ids)

    def former_titles(self, titles: Iterable[str]) -> dict[str, tuple[str, ...]]:
        """Titles that redirect to each title, for names the catalog does not know yet."""
        def fetch(query: Query, wanted: list) -> dict:
            rows = fetch_redirects(query, wanted)
            return {title: tuple(str(row.get("title") or "") for row in rows.get(title_key(title), [])
                                 if not row.get("fragment")) for title in wanted}

        return self._get("redirects", titles, fetch)

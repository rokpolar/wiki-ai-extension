"""Bounded, paginated title recall; incomplete searches never become definite no-match."""

import re
from threading import Lock
from time import monotonic

from app.core.config import settings
from app.integrations.mediawiki.pages import PageBatchError, get_pages_wikitext
from app.integrations.mediawiki.site import readonly_site
from app.products.match import score_candidate
from app.products.normalize import identity_key

_CANDIDATE_LIMIT = 100
_INDEX_LIMIT = 10000
_CACHE = {}
_LOCK = Lock()
_COMPLETE_TTL = 300
_PARTIAL_TTL = 30


def is_example_title(title):
    """Explicit fixture/sandbox titles only; do not reject brands such as TestLab."""
    return bool(
        re.match(
            r"^(?:(?:test|테스트|예제|샌드박스)(?:\s*[:/_-]\s*|\s+|$)|"
            r"Test(?:CPU쿨러|CPU|SSD|HDD|Case|케이스|GPU|메인보드|파워|RAM)(?:\d*|\s.*)$)",
            title,
            re.I,
        )
    )


class _SearchPageError(Exception):
    def __init__(self, titles, cause):
        super().__init__(type(cause).__name__)
        self.titles = titles
        self.code = type(cause).__name__


def product_title_index():
    site = readonly_site()
    key = (settings.MW_SITE_URL, id(site))
    with _LOCK:
        cached = _CACHE.get(key)
        if cached and monotonic() - cached[0] < (_COMPLETE_TTL if cached[1][1] else _PARTIAL_TTL):
            return cached[1]
        # Hold the refresh lock until a complete or partial value is cached.
        # Concurrent callers share one refresh, including when the index is capped.
        value = _read_title_index(site)
        _CACHE.clear()
        _CACHE[key] = (monotonic(), value)
        return value


def _read_title_index(site):
    titles = []
    continuation = {}
    seen = set()
    try:
        while True:
            payload = site.get("query", list="allpages", apnamespace=0, aplimit=500, **continuation)
            titles.extend(p["title"] for p in payload["query"].get("allpages", []))
            continuation = payload.get("continue", {})
            if not continuation:
                return titles, True, None
            marker = repr(continuation)
            if len(titles) >= _INDEX_LIMIT or marker in seen:
                return titles, False, "title_index_limit"
            seen.add(marker)
    except Exception as exc:
        return titles, False, type(exc).__name__


def _read_bodies(titles, errors, stage):
    bodies = {}
    complete = True
    for offset in range(0, len(titles), 50):
        group = titles[offset : offset + 50]
        try:
            bodies.update(get_pages_wikitext(group))
        except Exception as exc:
            if isinstance(exc, PageBatchError):
                bodies.update(exc.partial)
            complete = False
            target_key = "query" if stage == "direct_title" else "title"
            errors.extend(
                {"stage": stage, target_key: title, "code": type(exc).__name__}
                for title in group
                if title not in bodies
            )
    return bodies, complete


def search_product_titles(query):
    site = readonly_site()
    titles = []
    continuation = {}
    seen = set()
    while True:
        try:
            payload = site.get(
                "query", list="search", srsearch=query, srnamespace=0, srlimit=50, **continuation
            )
            titles.extend(p["title"] for p in payload["query"].get("search", []))
        except Exception as exc:
            raise _SearchPageError(titles, exc) from exc
        continuation = payload.get("continue", {})
        if not continuation:
            return titles, True
        marker = repr(continuation)
        if len(titles) >= 200 or marker in seen:
            return titles, False
        seen.add(marker)


def find_product_pages(*, product_name="", manufacturer="", model_number="", aliases=None):
    all_names = list(
        dict.fromkeys([n.strip() for n in [product_name, *(aliases or [])] if n.strip()])
    )
    names = all_names[:10]
    queries = list(
        dict.fromkeys(
            [
                q.strip()
                for q in [model_number, *names, *(f"{manufacturer} {n}" for n in names)]
                if q.strip()
            ]
        )
    )
    if not queries and manufacturer.strip():
        queries = [manufacturer.strip()]
    errors = []
    titles = []
    limited = len(all_names) > len(names)
    complete = not limited
    if limited:
        errors.append({"stage": "queries", "code": "query_limit", "limit": 10})
    index, index_complete, index_error = product_title_index()
    complete &= index_complete
    if index_error:
        errors.append({"stage": "title_index", "code": index_error})
    direct, direct_complete = _read_bodies(queries, errors, "direct_title")
    complete &= direct_complete
    bodies = {title: text for title, text in direct.items() if text is not None}
    titles.extend(bodies)
    for query in queries:
        try:
            found, done = search_product_titles(query)
            titles.extend(found)
            complete &= done
            limited |= not done
        except Exception as exc:
            complete = False
            titles.extend(getattr(exc, "titles", []))
            errors.append(
                {
                    "stage": "search",
                    "query": query,
                    "code": getattr(exc, "code", type(exc).__name__),
                }
            )
    for title in index:
        if any(
            score_candidate(
                {"page_title": title},
                product_name=n,
                manufacturer=manufacturer,
                model_number=model_number,
            )
            for n in names or [""]
        ):
            titles.append(title)
    excluded = [title for title in dict.fromkeys(titles) if is_example_title(title)]
    titles = [title for title in dict.fromkeys(titles) if not is_example_title(title)]

    def rank(title):
        scores = [
            score_candidate(
                {"page_title": title},
                product_name=n,
                manufacturer=manufacturer,
                model_number=model_number,
            )
            for n in names or [""]
        ]
        return max((x["confidence"] for x in scores if x), default=0)

    titles.sort(key=lambda t: (-rank(t), identity_key(t)))
    if len(titles) > _CANDIDATE_LIMIT:
        complete = False
        limited = True
    candidates = []
    fetched, bodies_complete = _read_bodies(
        [title for title in titles[:_CANDIDATE_LIMIT] if title not in bodies], errors, "body"
    )
    bodies.update(fetched)
    complete &= bodies_complete
    for title in titles[:_CANDIDATE_LIMIT]:
        text = bodies.get(title)
        if text is None:
            complete = False
            errors.append(
                {
                    "stage": "body",
                    "title": title,
                    "code": "page_missing" if title in bodies else "page_unavailable",
                }
            )
        candidates.append({"page_title": title, "wikitext": text or ""})
    scored = {}
    for n in names or [""]:
        for candidate in candidates:
            item = score_candidate(
                candidate, product_name=n, manufacturer=manufacturer, model_number=model_number
            )
            if item and item["confidence"] > scored.get(candidate["page_title"], {}).get(
                "confidence", 0
            ):
                scored[candidate["page_title"]] = item
    exacts = [s for s in scored.values() if s["title_identity_match"]] or [
        s for s in scored.values() if s["exact"]
    ]
    exact = exacts[0] if len(exacts) == 1 else None
    probable = [
        {k: v for k, v in s.items() if k != "exact"}
        for s in sorted(scored.values(), key=lambda x: -x["confidence"])
        if s is not exact
    ]
    status = (
        "incomplete"
        if not complete
        else "ambiguous"
        if len(exacts) > 1
        else "candidate_found"
        if scored
        else "no_match"
    )
    return {
        "exact_match": {k: v for k, v in exact.items() if k != "exact"} if exact else None,
        "probable_matches": probable,
        "search_complete": bool(complete),
        "match_status": status,
        "match_reason": "Candidates require body/official-source identity verification."
        if scored
        else "Complete title/search lookup."
        if complete
        else "Search incomplete; absence is not no-match.",
        "search_errors": errors,
        "limited": limited or not index_complete,
        "candidate_count": len(candidates),
        "excluded_example_titles": excluded,
    }

"""Bounded, paginated title recall; incomplete searches never become definite no-match."""

from threading import Lock
from time import monotonic

from app.core.config import settings
from app.integrations.mediawiki.pages import get_page_wikitext
from app.integrations.mediawiki.site import readonly_site
from app.products.match import score_candidate
from app.products.normalize import identity_key

_CANDIDATE_LIMIT = 100
_INDEX_LIMIT = 10000
_CACHE = {}
_LOCK = Lock()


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
        if cached and monotonic() - cached[0] < 300:
            return cached[1]
    titles = []
    continuation = {}
    seen = set()
    try:
        while True:
            payload = site.get("query", list="allpages", apnamespace=0, aplimit=500, **continuation)
            titles.extend(p["title"] for p in payload["query"].get("allpages", []))
            continuation = payload.get("continue", {})
            if not continuation:
                value = (titles, True, None)
                with _LOCK:
                    _CACHE.clear()
                    _CACHE[key] = (monotonic(), value)
                return value
            marker = repr(continuation)
            if len(titles) >= _INDEX_LIMIT or marker in seen:
                return titles, False, "title_index_limit"
            seen.add(marker)
    except Exception as exc:
        return titles, False, type(exc).__name__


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
    bodies = {}
    limited = len(all_names) > len(names)
    complete = not limited
    if limited:
        errors.append({"stage": "queries", "code": "query_limit", "limit": 10})
    index, index_complete, index_error = product_title_index()
    complete &= index_complete
    if index_error:
        errors.append({"stage": "title_index", "code": index_error})
    for query in queries:
        try:
            text = get_page_wikitext(query)
            if text is not None:
                titles.append(query)
                bodies[query] = text
        except Exception as exc:
            complete = False
            errors.append({"stage": "direct_title", "query": query, "code": type(exc).__name__})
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
    titles = list(dict.fromkeys(titles))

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
    for title in titles[:_CANDIDATE_LIMIT]:
        try:
            text = bodies[title] if title in bodies else get_page_wikitext(title)
            if text is None:
                complete = False
                errors.append({"stage": "body", "title": title, "code": "page_missing"})
            candidates.append({"page_title": title, "wikitext": text or ""})
        except Exception as exc:
            complete = False
            errors.append({"stage": "body", "title": title, "code": type(exc).__name__})
            candidates.append({"page_title": title, "wikitext": ""})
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
    exacts = [s for s in scored.values() if s["exact"]]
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
    }

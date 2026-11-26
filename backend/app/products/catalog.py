"""The product page catalog, read from MediaWiki lists only (never wikitext): which pages
carry each product infobox, when each was first created and when it was last edited.

A product page is a main-namespace page, not a redirect and not a review subpage, that
transcludes its category's infobox template. A page whose creation is not in the creation
log (an import, or a page moved since) keeps `created_at` None rather than a guess.
"""

from __future__ import annotations

import base64
import hashlib
import json
import threading
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from app.core.errors import AppError
from app.core.titles import is_review_title
from app.integrations.mediawiki.api import WikiApi
from app.products.schema import CATEGORIES

CACHE_SECONDS = 300
SORTS = ("title", "created_at", "updated_at")
_MAX_ROUNDS = 200


@dataclass(frozen=True)
class CatalogPage:
    title: str
    page_id: int
    category: str
    created_at: str | None
    updated_at: str | None

    def row(self) -> dict:
        return {
            "title": self.title,
            "page_id": self.page_id,
            "category": self.category,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
        }


def _pages(api: WikiApi, **params):
    """Every page of a continued query, merged by page id: a continuation may return the
    same page again with the property it lacked before."""
    merged: dict[int, dict] = {}
    cont: dict = {}
    for _ in range(_MAX_ROUNDS):
        result = api.get(action="query", **params, **cont)
        for page in result.get("query", {}).get("pages", []):
            merged.setdefault(page["pageid"], {}).update(
                {k: v for k, v in page.items() if v not in (None, [], {})}
            )
        cont = result.get("continue") or {}
        if not cont:
            return list(merged.values())
    raise AppError("catalog_incomplete", "문서 목록을 끝까지 읽지 못했습니다.", status=503)


def _creations(api: WikiApi) -> dict[str, str]:
    """Title -> earliest creation time from the page-creation log of the main namespace."""
    created: dict[str, str] = {}
    cont: dict = {}
    for _ in range(_MAX_ROUNDS):
        result = api.get(
            action="query",
            list="logevents",
            letype="create",
            lenamespace=0,
            leprop="title|timestamp",
            lelimit="max",
            **cont,
        )
        for event in result.get("query", {}).get("logevents", []):
            title, at = event.get("title"), event.get("timestamp")
            if title and at and (title not in created or at < created[title]):
                created[title] = at
        cont = result.get("continue") or {}
        if not cont:
            return created
    raise AppError("catalog_incomplete", "문서 생성 기록을 끝까지 읽지 못했습니다.", status=503)


def read_catalog(api: WikiApi | None = None) -> list[CatalogPage]:
    api = api or WikiApi()
    created = _creations(api)
    out: dict[tuple[str, int], CatalogPage] = {}
    for category, schema in CATEGORIES.items():
        pages = _pages(
            api,
            generator="embeddedin",
            geititle="Template:" + schema["template"],
            geinamespace=0,
            geifilterredir="nonredirects",
            geilimit="max",
            prop="revisions",
            rvprop="timestamp",
        )
        for page in pages:
            title = page.get("title", "")
            if not title or is_review_title(title) or page.get("redirect"):
                continue
            revisions = page.get("revisions") or [{}]
            out[category, page["pageid"]] = CatalogPage(
                title=title,
                page_id=page["pageid"],
                category=category,
                created_at=created.get(title),
                updated_at=revisions[0].get("timestamp"),
            )
    order = {category: i for i, category in enumerate(CATEGORIES)}
    return sorted(out.values(), key=lambda p: (order[p.category], p.title))


_lock = threading.Lock()
_cached: tuple[float, list[CatalogPage]] | None = None


def catalog(*, now: float | None = None) -> tuple[list[CatalogPage], float]:
    """The catalog and when it was read, reused for CACHE_SECONDS."""
    global _cached
    now = time.time() if now is None else now
    with _lock:
        if _cached and now - _cached[0] < CACHE_SECONDS:
            return _cached[1], _cached[0]
        pages = read_catalog()
        _cached = (now, pages)
        return pages, now


def _iso(at: float) -> str:
    return datetime.fromtimestamp(at, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def category_statistics(pages: list[CatalogPage], *, recent_days: int, read_at: float) -> dict:
    since = _iso(read_at - timedelta(days=recent_days).total_seconds())
    rows = []
    for category in CATEGORIES:
        own = [p for p in pages if p.category == category]
        created = [p.created_at for p in own if p.created_at]
        updated = [p.updated_at for p in own if p.updated_at]
        rows.append(
            {
                "category": category,
                "template": CATEGORIES[category]["template"],
                "total_pages": len(own),
                "recently_created": sum(at >= since for at in created),
                "recently_updated": sum(at >= since for at in updated),
                "last_created_at": max(created, default=None),
                "last_updated_at": max(updated, default=None),
                "created_at_unknown": len(own) - len(created),
            }
        )
    return {"as_of": _iso(read_at), "recent_days": recent_days, "since": since, "categories": rows}


def _bound(value: str, *, end: bool) -> str | None:
    """A YYYY-MM-DD date or a full UTC timestamp, as a comparable timestamp string. A date
    as an upper bound includes that whole day."""
    value = (value or "").strip()
    if not value:
        return None
    try:
        if len(value) == 10:
            day = datetime.strptime(value, "%Y-%m-%d").replace(tzinfo=UTC)
            at = day + timedelta(days=1, seconds=-1) if end else day
        else:
            at = datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(UTC)
    except ValueError as exc:
        raise AppError(
            "invalid_date", "날짜는 YYYY-MM-DD 또는 ISO 8601 UTC 시각이어야 합니다."
        ) from exc
    return at.strftime("%Y-%m-%dT%H:%M:%SZ")


def _manufacturer_key(text: str) -> str:
    return " ".join(text.casefold().split())


def _filters_key(filters: dict) -> str:
    return hashlib.sha256(json.dumps(filters, sort_keys=True).encode()).hexdigest()[:16]


def _cursor(offset: int, key: str) -> str:
    raw = json.dumps({"o": offset, "k": key}).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _offset(cursor: str, key: str) -> int:
    if not cursor:
        return 0
    try:
        data = json.loads(base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)))
        offset = int(data["o"])
        if data["k"] != key or offset < 0:
            raise ValueError
    except (ValueError, KeyError, TypeError) as exc:
        raise AppError(
            "invalid_cursor", "cursor는 같은 조건의 이전 검색 결과에서 받은 값이어야 합니다."
        ) from exc
    return offset


def search(
    pages: list[CatalogPage],
    *,
    query: str = "",
    category: str = "",
    manufacturer: str = "",
    created_from: str = "",
    created_to: str = "",
    updated_from: str = "",
    updated_to: str = "",
    sort: str = "title",
    descending: bool = False,
    cursor: str = "",
    limit: int = 20,
) -> dict:
    """Product pages matching every filter. Manufacturer matches the start of the title,
    which product pages begin with (`<제조사> <모델>`). A page with no known creation time
    never matches a creation-date bound and sorts last by creation."""
    if category and category not in CATEGORIES:
        raise AppError("invalid_category", "지원하지 않는 category입니다.")
    if sort not in SORTS:
        raise AppError("invalid_sort", "sort는 title, created_at, updated_at 중 하나입니다.")
    bounds = {
        "created_from": _bound(created_from, end=False),
        "created_to": _bound(created_to, end=True),
        "updated_from": _bound(updated_from, end=False),
        "updated_to": _bound(updated_to, end=True),
    }
    words = query.casefold().split()
    maker = _manufacturer_key(manufacturer)

    def keep(page: CatalogPage) -> bool:
        if category and page.category != category:
            return False
        title = _manufacturer_key(page.title)
        if words and not all(word in title for word in words):
            return False
        if maker and not (title == maker or title.startswith(maker + " ")):
            return False
        for field in ("created", "updated"):
            at = getattr(page, field + "_at")
            low, high = bounds[field + "_from"], bounds[field + "_to"]
            if (low or high) and not at:
                return False
            if (low and at < low) or (high and at > high):
                return False
        return True

    found = [p for p in pages if keep(p)]
    if sort == "title":
        found.sort(key=lambda p: p.title.casefold(), reverse=descending)
    else:
        known = sorted(
            (p for p in found if getattr(p, sort)),
            key=lambda p: (getattr(p, sort), p.title),
            reverse=descending,
        )
        found = known + sorted((p for p in found if not getattr(p, sort)), key=lambda p: p.title)
    key = _filters_key(
        {"q": words, "c": category, "m": maker, "b": bounds, "s": sort, "d": descending}
    )
    start = _offset(cursor, key)
    window = found[start : start + limit]
    end = start + len(window)
    return {
        "results": [p.row() for p in window],
        "total": len(found),
        "next_cursor": _cursor(end, key) if end < len(found) else None,
        "complete": end >= len(found),
    }

"""Read-only page lookup. Legacy AI writes are archived; MCP uses revisions.py."""

from app.integrations.mediawiki.api import WikiApi
from app.integrations.mediawiki.errors import WikiApiError
from app.integrations.mediawiki.site import readonly_site

_BROWSE_NAMESPACES = (0, 10, 14)
_PREFIX_SEARCH_NAMESPACES = (0, 10, 14, 2)


class PageBatchError(WikiApiError):
    def __init__(self, partial):
        super().__init__("문서 본문을 확인하지 못했습니다.", code="incomplete_page_batch")
        self.partial = partial


def get_page_wikitext(page_title: str) -> str | None:
    """Return current page wikitext, or None if the page is absent."""
    page = readonly_site().pages[page_title]
    return page.text() if page.exists else None


def get_pages_wikitext(titles: list[str]) -> dict[str, str | None]:
    """Read up to 50 titles in one request, retaining requested title spellings.

    Only an explicit missing page becomes None. Missing/suppressed revision data
    is an incomplete lookup, never evidence that a product page does not exist.
    """
    if not titles:
        return {}
    if len(titles) > 50:
        raise ValueError("At most 50 titles can be read together")
    # POST action=query is read-only and avoids proxy URL length limits when
    # batches contain long/multibyte titles.
    payload = WikiApi().post(
        action="query",
        prop="revisions",
        titles="|".join(titles),
        rvprop="content",
        rvslots="main",
    )
    query = payload.get("query", {})
    aliases = {entry["from"]: entry["to"] for entry in query.get("normalized", [])}
    pages = {page["title"]: page for page in query.get("pages", [])}
    result, incomplete = {}, False
    for title in titles:
        page = pages.get(aliases.get(title, title))
        if page and page.get("missing") is True:
            result[title] = None
            continue
        revisions = page.get("revisions", []) if page else []
        revision = revisions[0] if revisions else {}
        slot = revision.get("slots", {}).get("main", {})
        content = slot.get("content", revision.get("content"))
        if not isinstance(content, str):
            incomplete = True
        else:
            result[title] = content
    if incomplete:
        raise PageBatchError(result)
    return result


def _append_unique(titles: list[str], candidates) -> None:
    for title in candidates:
        if title not in titles:
            titles.append(title)


def _title_rank(title: str, query: str) -> int | None:
    """0 exact, 1 prefix, 2 every query word in the title; None when only the body matched."""
    folded, wanted = " ".join(title.casefold().split()), " ".join(query.casefold().split())
    bare = folded.split(":", 1)[1].strip() if ":" in folded else folded
    if wanted in {folded, bare}:
        return 0
    if folded.startswith(wanted) or bare.startswith(wanted):
        return 1
    if all(word in folded for word in wanted.split()):
        return 2
    return None


def list_page_titles(prefix: str = "", limit: int = 50) -> list[str]:
    """Search page titles. Exact and prefix title matches come first; pages whose title
    does not contain the query (full-text body hits) are left out.
    """
    site = readonly_site()
    titles: list[str] = []
    if prefix:
        result = site.get("query", list="search", srsearch=prefix, srlimit=50)
        _append_unique(titles, (item["title"] for item in result["query"].get("search", [])))

    for namespace in _PREFIX_SEARCH_NAMESPACES if prefix else _BROWSE_NAMESPACES:
        if not prefix and len(titles) >= limit:
            break
        params: dict = {"list": "allpages", "apnamespace": namespace, "aplimit": limit}
        if prefix:
            params["apprefix"] = prefix
        result = site.get("query", **params)
        _append_unique(titles, (page["title"] for page in result["query"].get("allpages", [])))
    if prefix:
        ranked = [
            (rank, i, t)
            for i, t in enumerate(titles)
            if (rank := _title_rank(t, prefix)) is not None
        ]
        titles = [title for _rank, _i, title in sorted(ranked)]
    return titles[:limit]


_AUDIT_MAX_ROUNDS = 20
_AUDIT_LISTS = (("categories", "categories"), ("images", "images"), ("extlinks", "extlinks"))


def list_main_titles() -> list[str]:
    """Every main-namespace title except redirects. Any failed page of results raises."""
    api, titles, continuation = WikiApi(timeout=30), [], {}
    while True:
        payload = api.get(
            action="query",
            list="allpages",
            apnamespace=0,
            apfilterredir="nonredirects",
            aplimit=500,
            **continuation,
        )
        titles.extend(page["title"] for page in payload.get("query", {}).get("allpages", []))
        continuation = payload.get("continue") or {}
        if not continuation:
            return titles


def read_pages_for_audit(titles: list[str]) -> dict[str, dict | None]:
    """Current revision, categories, files and links for up to 50 titles.

    An explicit missing page is None. `incomplete` names what could not be read, so
    a caller can report "not checked" instead of treating absent data as empty.
    """
    if not titles:
        return {}
    if len(titles) > 50:
        raise ValueError("At most 50 titles can be read together")
    api, pages, aliases, continuation = WikiApi(timeout=30), {}, {}, {}
    for _ in range(_AUDIT_MAX_ROUNDS):
        payload = api.post(
            action="query",
            titles="|".join(titles),
            prop="revisions|categories|images|extlinks",
            rvprop="ids|timestamp|user|content",
            rvslots="main",
            cllimit="max",
            imlimit="max",
            ellimit="max",
            **continuation,
        )
        query = payload.get("query", {})
        aliases.update({entry["from"]: entry["to"] for entry in query.get("normalized", [])})
        for page in query.get("pages", []):
            current = pages.setdefault(page["title"], {key: [] for key, _ in _AUDIT_LISTS})
            current.update({k: v for k, v in page.items() if k not in current or k == "revisions"})
            for key, _field in _AUDIT_LISTS:
                current[key].extend(page.get(key, []))
        continuation = payload.get("continue") or {}
        if not continuation:
            break
    unfinished = [key for key, _ in _AUDIT_LISTS] if continuation else []
    result = {}
    for title in titles:
        page = pages.get(aliases.get(title, title))
        if page and page.get("missing") is True:
            result[title] = None
            continue
        revision = ((page or {}).get("revisions") or [{}])[0]
        slot = revision.get("slots", {}).get("main", {})
        content = slot.get("content", revision.get("content"))
        readable = isinstance(content, str)
        result[title] = {
            "page_title": (page or {}).get("title", title),
            "page_id": (page or {}).get("pageid"),
            "revision_id": revision.get("revid"),
            "revision_timestamp": revision.get("timestamp"),
            "last_editor": revision.get("user"),
            "wikitext": content if readable else "",
            "categories": [entry["title"] for entry in (page or {}).get("categories", [])],
            "images": [entry["title"] for entry in (page or {}).get("images", [])],
            "extlinks": [
                entry.get("url") or entry.get("*") for entry in (page or {}).get("extlinks", [])
            ],
            "incomplete": unfinished + ([] if readable else ["revision"]),
        }
    return result

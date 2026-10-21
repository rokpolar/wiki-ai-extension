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
    """문서의 현재 wikitext. 문서가 없으면 None."""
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


def list_page_titles(prefix: str = "", limit: int = 50) -> list[str]:
    """문서 제목 검색 — 접두사가 있으면 전문 검색 결과를 먼저, 이어서 네임스페이스별 접두사 목록."""
    site = readonly_site()
    titles: list[str] = []
    if prefix:
        result = site.get("query", list="search", srsearch=prefix, srlimit=limit)
        _append_unique(titles, (item["title"] for item in result["query"].get("search", [])))

    for namespace in _PREFIX_SEARCH_NAMESPACES if prefix else _BROWSE_NAMESPACES:
        if len(titles) >= limit:
            break
        params: dict = {"list": "allpages", "apnamespace": namespace, "aplimit": limit}
        if prefix:
            params["apprefix"] = prefix
        result = site.get("query", **params)
        _append_unique(titles, (page["title"] for page in result["query"].get("allpages", [])))
    return titles[:limit]

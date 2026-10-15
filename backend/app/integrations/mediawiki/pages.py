"""Read-only page lookup. Legacy AI writes are archived; MCP uses revisions.py."""

from app.integrations.mediawiki.site import readonly_site

_BROWSE_NAMESPACES = (0, 10, 14)
_PREFIX_SEARCH_NAMESPACES = (0, 10, 14, 2)


def get_page_wikitext(page_title: str) -> str | None:
    """문서의 현재 wikitext. 문서가 없으면 None."""
    page = readonly_site().pages[page_title]
    return page.text() if page.exists else None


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

"""DuckDuckGo 기반 URL 발견."""

from __future__ import annotations

from urllib.parse import urlparse

from duckduckgo_search import DDGS


class DiscoverError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _domain_matches(url: str, trusted_domains: list[str]) -> bool:
    host = (urlparse(url).hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    for domain in trusted_domains:
        d = domain.lower().lstrip(".")
        if host == d or host.endswith("." + d):
            return True
    return False


def discover_urls(
    search_queries: list[str],
    trusted_domains: list[str],
    *,
    max_results: int = 8,
) -> list[str]:
    """trusted_domains에 맞는 URL 목록을 반환한다."""
    if not search_queries:
        raise DiscoverError("DDG_EMPTY", "검색 쿼리가 없습니다.")

    seen: set[str] = set()
    urls: list[str] = []

    with DDGS() as ddgs:
        for query in search_queries:
            site_clause = " OR ".join(f"site:{d}" for d in trusted_domains[:4])
            full_query = f"{query} ({site_clause})" if site_clause else query
            try:
                results = list(ddgs.text(full_query, max_results=max_results))
            except Exception as exc:
                raise DiscoverError("DDG_ERROR", f"DDG 검색 실패: {exc}") from exc

            for item in results:
                href = (item.get("href") or "").strip()
                if not href or href in seen:
                    continue
                if trusted_domains and not _domain_matches(href, trusted_domains):
                    continue
                seen.add(href)
                urls.append(href)

    if not urls:
        raise DiscoverError("DDG_EMPTY", "trusted_domains에 맞는 URL을 찾지 못했습니다.")
    return urls

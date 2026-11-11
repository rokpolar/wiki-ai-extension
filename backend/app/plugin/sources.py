"""Read public HTML sources for document evidence without changing the wiki."""

from __future__ import annotations

from app.integrations.http import FetchError
from app.sources.cache import cached_fetch as fetch
from app.sources.errors import fetch_failure, http_failure, invalid_url_failure
from app.sources.readable import (
    bound_result,
    check_wiki_target,
    extract_readable,
    fetch_metadata,
    source_url,
)


def fetch_page_text(url: str, max_chars: int = 30000) -> dict:
    return bound_result(_fetch_page_text(url, max_chars))


def _fetch_page_text(url: str, max_chars: int = 30000) -> dict:
    """공개 웹 페이지를 받아 읽을 수 있는 텍스트를 반환한다.

    원격 차단·타임아웃·DNS 실패는 예외 대신 success=false 결과로 돌려 호출자가 배치를 계속하게 한다.
    """
    try:
        target = source_url(url)
    except ValueError as exc:
        return invalid_url_failure(url, exc)
    try:
        result = fetch(target)
    except FetchError as exc:
        return {**fetch_failure(target, exc), **fetch_metadata(target, None)}
    metadata = fetch_metadata(target, result)
    if not 200 <= result.status < 300:
        return {
            **http_failure(result.url or target, result.status),
            **metadata,
            "retry_after": result.headers.get("Retry-After") or result.headers.get("retry-after"),
        }
    if "application/pdf" in result.headers.get("content-type", ""):
        return {
            **http_failure(result.url or target, result.status),
            **metadata,
            "error_type": "invalid_content",
            "message": "PDF 링크입니다. HTML 본문으로 해석하지 않았습니다.",
            "retryable": False,
        }
    return check_wiki_target(
        target,
        {
            "success": True,
            **metadata,
            **extract_readable(result.text, result.url or target, max_chars),
        },
    )

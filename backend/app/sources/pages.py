"""Read public HTML sources for document evidence without changing the wiki."""

from __future__ import annotations

from app.integrations.http import FetchError
from app.sources.cache import cached_fetch as fetch
from app.sources.errors import (
    challenge_failure,
    fetch_failure,
    http_failure,
    invalid_url_failure,
)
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
    """Fetch readable text from a public page. Return success=false for remote blocking,
    timeouts or DNS failures so callers can continue a batch.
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
            **http_failure(result.url or target, result.status, result),
            **metadata,
            "retry_after": result.headers.get("Retry-After") or result.headers.get("retry-after"),
        }
    blocked = challenge_failure(result.url or target, result.status, result.text, result.headers)
    if blocked:
        return {**blocked, **metadata}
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

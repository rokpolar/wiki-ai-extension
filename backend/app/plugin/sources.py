"""문서 작성 자료로 쓸 외부 글을 읽어 텍스트로 돌려준다 (디시 글, 일반 웹 페이지)."""

from __future__ import annotations

from app.integrations.dcinside import DcClient, parse_dc_post, parse_dc_url
from app.integrations.http import FetchError
from app.sources.cache import cached_fetch as fetch
from app.sources.errors import fetch_failure, http_failure
from app.sources.page_read import assess_usable
from app.sources.readable import (
    bound_result,
    check_wiki_target,
    extract_readable,
    fetch_metadata,
    source_url,
)

MIN_CHARS = 1000
MAX_CHARS = 60000
_NON_TEXT_TAGS = ["script", "style", "noscript", "svg"]


def _clip(text: str, max_chars: int) -> tuple[str, bool]:
    """max_chars를 [MIN_CHARS, MAX_CHARS]로 맞춰 자르고 (본문, 잘렸는지)를 반환한다."""
    cap = max(MIN_CHARS, min(max_chars, MAX_CHARS))
    return text[:cap], len(text) > cap


def extract_dcinside_post(url: str, max_chars: int = 30000) -> dict:
    """디시인사이드 글 URL에서 제목과 본문을 추출한다."""
    parts = parse_dc_url(url.strip())
    html = DcClient().get_html(parts.canonical_url)
    post = parse_dc_post(html, parts)
    body, truncated = _clip(post.body_text, max_chars)
    return {
        "source_url": post.source_url,
        "title": post.title,
        "body_text": body,
        "truncated": truncated,
        "posted_at": post.posted_at,
        "image_count": len(post.images),
    }


def fetch_page_text(url: str, max_chars: int = 30000) -> dict:
    return bound_result(_fetch_page_text(url, max_chars))


def _fetch_page_text(url: str, max_chars: int = 30000) -> dict:
    """공개 웹 페이지를 받아 읽을 수 있는 텍스트를 반환한다.

    원격 차단·타임아웃·DNS 실패는 예외 대신 success=false 결과로 돌려 호출자가 배치를 계속하게 한다.
    """
    try:
        target = source_url(url)
    except ValueError as exc:
        return {
            "success": False,
            "error_type": "invalid_content",
            "error_code": "invalid_content",
            "stage": "fetch",
            "message": str(exc),
            "retryable": False,
            "checkpoint": None,
            "next_action": "pass a public http(s) url",
            "requested_url": url,
        }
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
    extracted = extract_readable(result.text, result.url or target, max_chars)
    usable, reason = assess_usable(extracted)
    if not usable:
        # HTTP 2xx is transport success only; an empty or bot-check body is not a source.
        return {
            "success": False,
            "error_type": "invalid_content",
            "error_code": reason,
            "stage": "read_body",
            "retryable": False,
            "checkpoint": None,
            "next_action": "use a different url or a client-reviewed read of this source",
            "usable": False,
            "message": "HTTP 성공이지만 사용할 수 있는 본문이나 표가 없습니다.",
            **metadata,
            "text": (extracted.get("text") or "")[:500],
        }
    return check_wiki_target(
        target,
        {"success": True, "usable": True, "error_code": None, **metadata, **extracted},
    )

"""Convert external page failures into structured results callers can branch on."""

from __future__ import annotations

import re

import requests

from app.integrations.http import FetchError, FetchResult
from app.integrations.source_fetch import has_challenge_marker, is_challenge_response
from app.sources.fallbacks import blocked_source_fallback

# Nonstandard remote automation-blocking codes; 468 was observed on Danawa/manufacturer sites.
BLOCK_STATUSES = frozenset({401, 403, 406, 468})
_CHALLENGE_MESSAGE = "The site answered with a bot-protection challenge instead of the page."


def _failure(url: str, status, error_type: str, retryable: bool, message: str) -> dict:
    return {
        "success": False,
        "url": url,
        "status": status,
        "error_type": error_type,
        "retryable": retryable,
        "message": message,
    }


def _blocked(failure: dict, *, challenge: bool) -> dict:
    return {
        **failure,
        "fallback": blocked_source_fallback([failure["url"]], challenge=challenge),
    }


def http_failure(url: str, status: int, result: FetchResult | None = None) -> dict:
    """Classify non-2xx HTTP responses by error_type; a refusal also says what to do instead.

    ``result`` lets a bot-protection challenge be told apart from a plain refusal.
    """
    if result is not None and is_challenge_response(result):
        return _blocked(
            _failure(url, status, "remote_block", False, _CHALLENGE_MESSAGE), challenge=True
        )
    if status == 404:
        error_type, retryable = "not_found", False
    elif status == 429:
        error_type, retryable = "rate_limited", True
    elif status in BLOCK_STATUSES:
        error_type, retryable = "remote_block", False
    elif status >= 500:
        error_type, retryable = "unknown", True
    else:
        error_type, retryable = "unknown", False
    failure = _failure(url, status, error_type, retryable, f"Remote server returned HTTP {status}.")
    return _blocked(failure, challenge=False) if error_type == "remote_block" else failure


def fetch_failure(url: str, exc: BaseException) -> dict:
    """Classify network/validation exceptions; use http_failure for HTTP status errors."""
    status = exc.status if isinstance(exc, FetchError) else None
    message = str(exc)
    code = exc.code if isinstance(exc, FetchError) else ""
    cause = exc.__cause__
    if code == "FETCH_TIMEOUT" or isinstance(cause, requests.Timeout):
        error_type, retryable = "timeout", True
    elif code == "FETCH_FAILED" and "호스트를 찾을 수 없습니다" in message:
        error_type, retryable = "dns_error", False
    elif isinstance(cause, requests.exceptions.SSLError):
        error_type, retryable = "ssl_error", False
    elif code == "RESPONSE_TOO_LARGE" or code == "URL_NOT_ALLOWED":
        error_type, retryable = "invalid_content", False
    else:
        error_type, retryable = "unknown", False
    return _failure(url, status, error_type, retryable, message)


def invalid_url_failure(url: str, exc: ValueError) -> dict:
    """Report a URL rejected before fetching; omit status because no remote request occurred."""
    return {
        "success": False,
        "error_type": "invalid_content",
        "message": str(exc),
        "retryable": False,
        "requested_url": url,
    }


def challenge_failure(url: str, status: int, html: str) -> dict | None:
    """A 200 response that is a bot-protection challenge rather than the page. Reading it as
    the page would report an empty source as read."""
    if not has_challenge_marker(html):
        return None
    # A real page that merely loads such a script still has its own text.
    visible = re.sub(
        r"\s+",
        " ",
        re.sub(
            r"<script.*?</script>|<style.*?</style>|<[^>]+>", " ", html or "", flags=re.S | re.I
        ),
    )
    if len(visible.strip()) > 400:
        return None
    return _blocked(
        _failure(url, status, "remote_block", False, _CHALLENGE_MESSAGE), challenge=True
    )

"""Convert external page failures into structured results callers can branch on."""

from __future__ import annotations

import re

import requests

from app.integrations.http import FetchError

# Nonstandard remote automation-blocking codes; 468 was observed on Danawa/manufacturer sites.
_BLOCK_STATUSES = frozenset({401, 403, 406, 468})


def _failure(url: str, status, error_type: str, retryable: bool, message: str) -> dict:
    return {
        "success": False,
        "url": url,
        "status": status,
        "error_type": error_type,
        "retryable": retryable,
        "message": message,
    }


def http_failure(url: str, status: int) -> dict:
    """Classify non-2xx HTTP responses by error_type."""
    if status == 404:
        error_type, retryable = "not_found", False
    elif status == 429:
        error_type, retryable = "rate_limited", True
    elif status in _BLOCK_STATUSES:
        error_type, retryable = "remote_block", False
    elif status >= 500:
        error_type, retryable = "unknown", True
    else:
        error_type, retryable = "unknown", False
    return _failure(url, status, error_type, retryable, f"Remote server returned HTTP {status}.")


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


# Bot-protection interstitials served with HTTP 200 instead of the page.
_CHALLENGE = (
    "_Incapsula_Resource",
    "/cdn-cgi/challenge-platform",
    "cf-chl-",
    "<title>Just a moment...</title>",
    "Attention Required! | Cloudflare",
    "px-captcha",
    "_pxCaptcha",
    "/_sec/cp_challenge",
)


def challenge_failure(url: str, status: int, html: str) -> dict | None:
    """A 200 response that is a bot-protection challenge rather than the page. Reading it as
    the page would report an empty source as read."""
    head = (html or "")[:20000]
    if not any(marker in head for marker in _CHALLENGE):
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
    return _failure(
        url,
        status,
        "remote_block",
        False,
        "The site answered with a bot-protection challenge instead of the page.",
    )

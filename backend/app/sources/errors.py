"""외부 페이지 요청 실패를 호출자가 분기할 수 있는 구조로 바꾼다."""

from __future__ import annotations

import requests

from app.integrations.http import FetchError

# 원격이 자동화 요청을 거절할 때 쓰는 비표준 코드. 다나와·제조사에서 468이 관찰된다.
_BLOCK_STATUSES = frozenset({401, 403, 406, 468})


def http_failure(url: str, status: int) -> dict:
    """2xx가 아닌 HTTP 상태를 error_type으로 구분한다."""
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
    return {
        "success": False,
        "url": url,
        "status": status,
        "error_type": error_type,
        "error_code": error_type,
        "stage": "fetch",
        "retryable": retryable,
        "checkpoint": None,
        "next_action": "retry the same url after Retry-After"
        if retryable
        else "use a different url or a client-reviewed read",
        "message": f"Remote server returned HTTP {status}.",
    }


def fetch_failure(url: str, exc: BaseException) -> dict:
    """네트워크·검증 예외를 error_type으로 구분한다. HTTP 상태 실패는 http_failure를 쓴다."""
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
    return {
        "success": False,
        "url": url,
        "status": status,
        "error_type": error_type,
        "error_code": error_type,
        "stage": "fetch",
        "retryable": retryable,
        "checkpoint": None,
        "next_action": "retry the same url"
        if retryable
        else "use a different url or a client-reviewed read",
        "message": message,
    }

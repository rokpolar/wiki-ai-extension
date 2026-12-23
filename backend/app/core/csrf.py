"""Issue one shared CSRF token per browser session without an empty or stale result."""

from __future__ import annotations

import secrets
from typing import cast

from app.core.errors import ApiError
from app.core.redis import get_redis

_ATTEMPTS = 3


def as_text(value: object) -> str:
    return value.decode() if isinstance(value, bytes) else str(value or "")


def issue_csrf_token(key: str, *, ttl: int, refresh: bool = False) -> str:
    """Return the token stored at key, creating it if missing.

    The stored token can expire between a refused SET NX and the read, so try again instead of
    returning nothing. refresh=True restarts the TTL in the same command that reads the token,
    which leaves the caller the full TTL to submit it.
    """
    client = get_redis()
    for _ in range(_ATTEMPTS):
        token = secrets.token_urlsafe(32)
        if client.set(key, token, nx=True, ex=ttl):
            return token
        known = cast(object, client.getex(key, ex=ttl) if refresh else client.get(key))
        if known:
            return as_text(known)
    raise ApiError(
        503, "CSRF_UNAVAILABLE", "보안 토큰을 발급하지 못했습니다. 잠시 후 다시 시도하세요."
    )


def csrf_token_matches(key: str, token: str) -> bool:
    known = as_text(cast(object, get_redis().get(key)))
    return bool(known and token) and secrets.compare_digest(token.encode(), known.encode())

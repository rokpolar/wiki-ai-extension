"""Redis fixed-window counters for costly document actions and login attempts per user/IP. Fail
closed if Redis is unavailable and limits cannot be checked.
"""

from __future__ import annotations

import redis
from fastapi import Request

from app.core import keys
from app.core.config import settings
from app.core.errors import ApiError
from app.core.http import client_ip as client_ip
from app.core.redis import get_redis


def consume(bucket: str, *, limit: int, window_sec: int, message: str) -> None:
    """Increment a bucket and raise ApiError(429) if the limit is exceeded."""
    key = keys.rate_limit(bucket)
    try:
        pipe = get_redis().pipeline()
        pipe.incr(key)
        pipe.expire(key, window_sec, nx=True)
        count = int(pipe.execute()[0])
    except redis.RedisError as exc:
        raise ApiError(
            503,
            "RATE_LIMIT_UNAVAILABLE",
            "요청 제한을 확인할 수 없습니다. 잠시 후 다시 시도하세요.",
        ) from exc
    if count > limit:
        raise ApiError(429, "RATE_LIMITED", message)


def check_login_ip(request: Request) -> None:
    """Limit requests per IP before parsing the body."""
    message = "로그인 시도가 너무 많습니다. 잠시 후 다시 시도하세요."
    window = settings.LOGIN_RATE_WINDOW_SEC
    consume(
        f"login:ip:{client_ip(request)}",
        limit=settings.LOGIN_IP_RATE_LIMIT,
        window_sec=window,
        message=message,
    )


def check_login_account(username: str) -> None:
    """Count login attempts only after account-size validation."""
    consume(
        f"login:user:{username.strip().lower()}",
        limit=settings.LOGIN_ACCOUNT_RATE_LIMIT,
        window_sec=settings.LOGIN_RATE_WINDOW_SEC,
        message="로그인 시도가 너무 많습니다. 잠시 후 다시 시도하세요.",
    )


def check_preview(session: dict) -> None:
    """Limit unsaved previews per user without spending the document job limit."""
    limit, window = settings.PREVIEW_RATE_LIMIT, settings.PREVIEW_RATE_WINDOW_SEC
    consume(
        f"preview:{session['username']}",
        limit=limit,
        window_sec=window,
        message=f"미리보기는 {window // 60}분당 {limit}회까지 요청할 수 있습니다.",
    )


def check_job(session: dict) -> None:
    """Limit document jobs per user; administrators have a higher limit."""
    limit = (
        settings.ADMIN_JOB_RATE_LIMIT if session.get("is_admin") else settings.USER_JOB_RATE_LIMIT
    )
    window = settings.JOB_RATE_WINDOW_SEC
    consume(
        f"job:{session['username']}",
        limit=limit,
        window_sec=window,
        message=f"문서 작업은 {window // 60}분당 {limit}회까지 요청할 수 있습니다.",
    )

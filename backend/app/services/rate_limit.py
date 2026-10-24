"""호출 횟수 제한 — Redis 고정 창 카운터.

비용이 들거나(문서 작업) 계정 탈취에 쓰일 수 있는(로그인) 요청을 사용자·IP별로 제한한다.
Redis에 닿지 않으면 제한을 확인할 수 없으므로 요청을 거부한다 (fail-closed).
"""

from __future__ import annotations

import redis
from fastapi import Request

from app.core import keys
from app.core.config import settings
from app.core.errors import ApiError
from app.core.redis import get_redis


def client_ip(request: Request) -> str:
    """nginx가 넣어 준 실제 클라이언트 IP(X-Real-IP). 없으면 직접 접속한 주소."""
    real_ip = (request.headers.get("x-real-ip") or "").strip()
    if real_ip:
        return real_ip
    return request.client.host if request.client and request.client.host else "unknown"


def consume(bucket: str, *, limit: int, window_sec: int, message: str) -> None:
    """버킷 카운터를 1 올리고 한도를 넘으면 ApiError(429)를 던진다."""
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
    """본문 파싱 전에 IP별 요청량을 제한한다."""
    message = "로그인 시도가 너무 많습니다. 잠시 후 다시 시도하세요."
    window = settings.LOGIN_RATE_WINDOW_SEC
    consume(
        f"login:ip:{client_ip(request)}",
        limit=settings.LOGIN_IP_RATE_LIMIT,
        window_sec=window,
        message=message,
    )


def check_login_account(username: str) -> None:
    """크기 검증을 통과한 계정의 로그인 시도만 센다."""
    consume(
        f"login:user:{username.strip().lower()}",
        limit=settings.LOGIN_ACCOUNT_RATE_LIMIT,
        window_sec=settings.LOGIN_RATE_WINDOW_SEC,
        message="로그인 시도가 너무 많습니다. 잠시 후 다시 시도하세요.",
    )


def check_login(request: Request, username: str) -> None:
    """동기 호출자의 호환 경로. HTTP 로그인은 파싱 전·후로 나누어 호출한다."""
    check_login_ip(request)
    check_login_account(username)


def check_job(session: dict) -> None:
    """문서 작업 등록을 사용자별로 제한한다 (운영자는 한도가 더 크다)."""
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

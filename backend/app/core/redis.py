"""앱 데이터용 Redis 클라이언트.

프로세스마다 커넥션 풀을 하나만 만들어 재사용한다. 모든 모듈은 `get_redis()`로
클라이언트를 얻고, 키 이름은 `app.core.keys`에서 가져온다.
"""

from __future__ import annotations

import redis

from app.core.config import settings

_client: redis.Redis | None = None


def get_redis() -> redis.Redis:
    """문자열 응답(decode_responses=True)으로 설정된 공유 Redis 클라이언트를 반환한다."""
    global _client
    if _client is None:
        _client = redis.Redis.from_url(
            settings.REDIS_URL,
            decode_responses=True,
            socket_connect_timeout=settings.REDIS_CONNECT_TIMEOUT_SEC,
            socket_timeout=settings.REDIS_SOCKET_TIMEOUT_SEC,
        )
    return _client


def reset_redis_client(client: redis.Redis | None = None) -> None:
    """공유 클라이언트를 교체한다 (테스트·재연결용)."""
    global _client
    _client = client

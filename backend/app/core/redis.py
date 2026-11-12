"""Shared Redis client for application data. Reuse one connection pool per process through
get_redis(); obtain key names from app.core.keys.
"""

from __future__ import annotations

from typing import cast

import redis

from app.core.config import settings

_client: redis.Redis | None = None


def get_redis() -> redis.Redis:
    """Return the shared Redis client configured with decode_responses=True."""
    global _client
    if _client is None:
        _client = redis.Redis.from_url(
            settings.REDIS_URL,
            decode_responses=True,
            socket_connect_timeout=settings.REDIS_CONNECT_TIMEOUT_SEC,
            socket_timeout=settings.REDIS_SOCKET_TIMEOUT_SEC,
        )
    return cast(redis.Redis, _client)


def reset_redis_client(client: redis.Redis | None = None) -> None:
    """Replace the shared client for tests or reconnection."""
    global _client
    _client = client

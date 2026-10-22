"""Redis 캐시 래퍼. Redis 불가 시 프로세스 메모리로 폴백한다."""

from __future__ import annotations

import json
import time

import redis

from config import settings

_redis: redis.Redis | None = None
_memory: dict[str, tuple[float, str]] = {}  # key -> (expire_ts, json)


def _client() -> redis.Redis | None:
    global _redis
    if _redis is None:
        try:
            _redis = redis.Redis.from_url(settings.REDIS_URL, decode_responses=True)
            _redis.ping()
        except Exception as exc:
            print(f"WARNING: Redis 연결 실패, 메모리 캐시 사용: {exc}")
            _redis = None
    return _redis


def cache_get(key: str) -> dict | None:
    client = _client()
    if client is not None:
        try:
            raw = client.get(key)
            return json.loads(raw) if raw else None
        except Exception:
            pass
    item = _memory.get(key)
    if item and item[0] > time.time():
        return json.loads(item[1])
    return None


def cache_set(key: str, value: dict, ttl: int | None = None) -> None:
    ttl = ttl or settings.CACHE_TTL_SEC
    payload = json.dumps(value, ensure_ascii=False)
    client = _client()
    if client is not None:
        try:
            client.setex(key, ttl, payload)
            return
        except Exception:
            pass
    _memory[key] = (time.time() + ttl, payload)


def cache_delete(key: str) -> None:
    client = _client()
    if client is not None:
        try:
            client.delete(key)
        except Exception:
            pass
    _memory.pop(key, None)

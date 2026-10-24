"""Bounded mock cache and timeout-bound Redis access for production snapshots."""

from __future__ import annotations

import json
import threading
import time
from collections import OrderedDict

import redis

from config import settings

_redis = None
_next_connect = 0.0
_lock = threading.RLock()
_memory = OrderedDict()
_MAX_ENTRIES = 128
_MAX_BYTES = 32 * 1024 * 1024


def _client():
    global _redis, _next_connect
    with _lock:
        if _redis is not None:
            return _redis
        if time.monotonic() < _next_connect:
            return None
        try:
            client = redis.Redis.from_url(
                settings.REDIS_URL,
                decode_responses=True,
                socket_connect_timeout=2,
                socket_timeout=3,
                retry_on_timeout=False,
            )
            client.ping()
            _redis = client
        except redis.RedisError:
            _next_connect = time.monotonic() + 5
        return _redis


def required_client():
    client = _client()
    if client is None:
        raise RuntimeError("Filter Redis unavailable")
    return client


def _mock_fallback():
    if not settings.is_mediawiki_mock:
        raise RuntimeError("Filter Redis unavailable")


def cache_get(key):
    client = _client()
    if client is not None:
        try:
            raw = client.get(key)
            return json.loads(raw) if raw else None
        except (redis.RedisError, ValueError):
            _mock_fallback()
    else:
        _mock_fallback()
    with _lock:
        item = _memory.get(key)
        if item and item[0] > time.time():
            _memory.move_to_end(key)
            return json.loads(item[1])
        _memory.pop(key, None)
    return None


def cache_set(key, value, ttl=None):
    ttl = ttl if ttl is not None else settings.CACHE_TTL_SEC
    payload = json.dumps(value, ensure_ascii=False, allow_nan=False)
    client = _client()
    if client is not None:
        try:
            client.setex(key, ttl, payload)
            return
        except redis.RedisError:
            _mock_fallback()
    else:
        _mock_fallback()
    with _lock:
        now = time.time()
        for old_key, item in list(_memory.items()):
            if item[0] <= now:
                del _memory[old_key]
        _memory[key] = (now + ttl, payload)
        _memory.move_to_end(key)
        size = sum(len(item[1].encode()) for item in _memory.values())
        while len(_memory) > _MAX_ENTRIES or size > _MAX_BYTES:
            _, item = _memory.popitem(last=False)
            size -= len(item[1].encode())


def cache_delete(key):
    client = _client()
    if client is not None:
        try:
            client.delete(key)
        except redis.RedisError:
            _mock_fallback()
    else:
        _mock_fallback()
    with _lock:
        _memory.pop(key, None)

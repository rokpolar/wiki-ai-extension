"""봇 ingest 서킷 브레이커."""

from __future__ import annotations

import time

import redis

from app.core.config import settings

CIRCUIT_FETCH_KEY = "ai_extension:bot:circuit:fetch"
CIRCUIT_LLM_KEY = "ai_extension:bot:circuit:llm"
FETCH_FAIL_KEY = "ai_extension:bot:fail:fetch"
LLM_FAIL_KEY = "ai_extension:bot:fail:llm"


def _redis() -> redis.Redis:
    return redis.from_url(settings.CELERY_RESULT_BACKEND, decode_responses=True)


def _record_failure(
    counter_key: str, *, window_sec: int, threshold: int, circuit_key: str, open_sec: int
) -> None:
    client = _redis()
    now = time.time()
    pipe = client.pipeline()
    member = f"{now:.6f}"
    pipe.zadd(counter_key, {member: now})
    pipe.zremrangebyscore(counter_key, 0, now - window_sec)
    pipe.zcard(counter_key)
    pipe.expire(counter_key, window_sec * 2)
    _, _, count, _ = pipe.execute()
    if int(count) >= threshold:
        client.setex(circuit_key, open_sec, "1")


def record_fetch_failure() -> None:
    _record_failure(
        FETCH_FAIL_KEY,
        window_sec=settings.BOT_CIRCUIT_WINDOW_SEC,
        threshold=settings.BOT_CIRCUIT_FETCH_THRESHOLD,
        circuit_key=CIRCUIT_FETCH_KEY,
        open_sec=settings.BOT_CIRCUIT_OPEN_SEC,
    )


def record_llm_failure() -> None:
    _record_failure(
        LLM_FAIL_KEY,
        window_sec=settings.BOT_CIRCUIT_WINDOW_SEC,
        threshold=settings.BOT_CIRCUIT_LLM_THRESHOLD,
        circuit_key=CIRCUIT_LLM_KEY,
        open_sec=settings.BOT_CIRCUIT_OPEN_SEC,
    )


def is_fetch_circuit_open() -> bool:
    return bool(_redis().get(CIRCUIT_FETCH_KEY))


def is_llm_circuit_open() -> bool:
    return bool(_redis().get(CIRCUIT_LLM_KEY))


def circuit_status() -> dict[str, bool]:
    return {
        "fetch_open": is_fetch_circuit_open(),
        "llm_open": is_llm_circuit_open(),
    }

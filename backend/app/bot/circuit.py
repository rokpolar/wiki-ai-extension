"""봇 ingest 서킷 브레이커 — 일정 시간 안에 실패가 몰리면 fetch/LLM 호출을 잠시 멈춘다."""

from __future__ import annotations

import time

from app.core import keys
from app.core.config import settings
from app.core.redis import get_redis


def _record_failure(counter_key: str, *, threshold: int, circuit_key: str) -> None:
    window = settings.BOT_CIRCUIT_WINDOW_SEC
    now = time.time()
    pipe = get_redis().pipeline()
    pipe.zadd(counter_key, {f"{now:.6f}": now})
    pipe.zremrangebyscore(counter_key, 0, now - window)
    pipe.zcard(counter_key)
    pipe.expire(counter_key, window * 2)
    _, _, count, _ = pipe.execute()
    if int(count) >= threshold:
        get_redis().setex(circuit_key, settings.BOT_CIRCUIT_OPEN_SEC, "1")


def record_fetch_failure() -> None:
    _record_failure(
        keys.BOT_FAILURES_FETCH,
        threshold=settings.BOT_CIRCUIT_FETCH_THRESHOLD,
        circuit_key=keys.BOT_CIRCUIT_FETCH,
    )


def record_llm_failure() -> None:
    _record_failure(
        keys.BOT_FAILURES_LLM,
        threshold=settings.BOT_CIRCUIT_LLM_THRESHOLD,
        circuit_key=keys.BOT_CIRCUIT_LLM,
    )


def is_fetch_circuit_open() -> bool:
    return bool(get_redis().exists(keys.BOT_CIRCUIT_FETCH))


def is_llm_circuit_open() -> bool:
    return bool(get_redis().exists(keys.BOT_CIRCUIT_LLM))


def circuit_status() -> dict[str, bool]:
    return {"fetch_open": is_fetch_circuit_open(), "llm_open": is_llm_circuit_open()}


# ─── 대량 수집 모드 ─────────────────────────────────────────────────────────


def is_bulk_mode() -> bool:
    """운영자가 '수집 시작'으로 대량 수집 모드를 켰는지 확인한다."""
    return bool(get_redis().exists(keys.BOT_BULK_MODE))


def set_bulk_mode(enabled: bool) -> None:
    if enabled:
        get_redis().set(keys.BOT_BULK_MODE, "1")
    else:
        get_redis().delete(keys.BOT_BULK_MODE)

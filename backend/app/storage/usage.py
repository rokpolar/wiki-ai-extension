"""OpenRouter 호출량·모델별 사용 통계를 Redis에 누적한다."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any

import redis

from app.core.config import settings

CALLS_KEY_PREFIX = "ai_extension:stats:calls:"
BOT_CALLS_KEY_PREFIX = "ai_extension:stats:bot_calls:"
BOT_SKIPS_KEY_PREFIX = "ai_extension:stats:bot_skips:"
MODELS_KEY_PREFIX = "ai_extension:stats:models:"
DATES_INDEX_KEY = "ai_extension:stats:dates"
TASK_MODELS_KEY_PREFIX = "ai_extension:stats:task_models:"


def _redis() -> redis.Redis:
    return redis.from_url(settings.CELERY_RESULT_BACKEND, decode_responses=True)


def _retention_sec() -> int:
    return settings.ADMIN_STATS_RETENTION_DAYS * 24 * 3600


def _today_str() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%d")


def _parse_usage(response_json: dict | None) -> tuple[int | None, int | None]:
    usage = (response_json or {}).get("usage") or {}
    prompt = usage.get("prompt_tokens")
    completion = usage.get("completion_tokens")
    return (
        int(prompt) if isinstance(prompt, (int, float)) else None,
        int(completion) if isinstance(completion, (int, float)) else None,
    )


def record_openrouter_call(
    model: str,
    *,
    ok: bool,
    rate_limited: bool = False,
    username: str | None = None,
    task_id: str | None = None,
    queue_id: str | None = None,
    job_type: str | None = None,
    prompt_tokens: int | None = None,
    completion_tokens: int | None = None,
    response_json: dict | None = None,
) -> None:
    """OpenRouter HTTP 호출 한 건을 일별·모델별 통계에 기록한다."""
    if not model:
        return

    if prompt_tokens is None and completion_tokens is None and response_json:
        prompt_tokens, completion_tokens = _parse_usage(response_json)

    day = _today_str()
    client = _redis()
    ttl = _retention_sec()

    calls_key = f"{CALLS_KEY_PREFIX}{day}"
    pipe = client.pipeline()
    pipe.hincrby(calls_key, "total", 1)
    if ok:
        pipe.hincrby(calls_key, "success", 1)
    else:
        pipe.hincrby(calls_key, "error", 1)
    if rate_limited:
        pipe.hincrby(calls_key, "rate_limit", 1)
    if prompt_tokens:
        pipe.hincrby(calls_key, "prompt_tokens", prompt_tokens)
    if completion_tokens:
        pipe.hincrby(calls_key, "completion_tokens", completion_tokens)
    pipe.expire(calls_key, ttl)

    if job_type == "bot_ingest":
        bot_key = f"{BOT_CALLS_KEY_PREFIX}{day}"
        pipe.hincrby(bot_key, "total", 1)
        if ok:
            pipe.hincrby(bot_key, "success", 1)
        else:
            pipe.hincrby(bot_key, "error", 1)
        pipe.expire(bot_key, ttl)

    models_key = f"{MODELS_KEY_PREFIX}{day}"
    pipe.hincrby(models_key, model, 1)
    pipe.expire(models_key, ttl)

    day_score = datetime.strptime(day, "%Y-%m-%d").replace(tzinfo=UTC).timestamp()
    pipe.zadd(DATES_INDEX_KEY, {day: day_score})
    pipe.expire(DATES_INDEX_KEY, ttl)
    pipe.execute()

    if task_id and ok:
        task_key = f"{TASK_MODELS_KEY_PREFIX}{task_id}"
        client.sadd(task_key, model)
        client.expire(task_key, ttl)

    from app.storage.admin_logs import append_admin_log

    status = "success" if ok else ("rate_limit" if rate_limited else "error")
    append_admin_log(
        f"OpenRouter {model} — {status}",
        level="info" if ok else "warn",
        step="openrouter",
        username=username,
        task_id=task_id,
        queue_id=queue_id,
        job_type=job_type,
        source="openrouter",
        extra={"model": model, "status": status},
    )


def get_models_for_task(task_id: str | None) -> list[str]:
    """작업에서 사용된 OpenRouter 모델 ID 목록을 반환한다."""
    if not task_id:
        return []
    members = _redis().smembers(f"{TASK_MODELS_KEY_PREFIX}{task_id}")
    return sorted(members) if members else []


def _day_calls(client: redis.Redis, day: str) -> dict[str, int]:
    raw = client.hgetall(f"{CALLS_KEY_PREFIX}{day}") or {}
    return {k: int(v) for k, v in raw.items()}


def _day_models(client: redis.Redis, day: str) -> dict[str, int]:
    raw = client.hgetall(f"{MODELS_KEY_PREFIX}{day}") or {}
    return {k: int(v) for k, v in raw.items()}


def get_bot_ingest_calls_today() -> dict[str, int]:
    """봇 ingest job_type OpenRouter 호출 수(오늘)를 반환한다."""
    raw = _redis().hgetall(f"{BOT_CALLS_KEY_PREFIX}{_today_str()}") or {}
    return {k: int(v) for k, v in raw.items()}


def bot_ingest_budget_remaining() -> int:
    """봇 ingest에 남은 일일 API 호출 예산."""
    used = get_bot_ingest_calls_today().get("total", 0)
    return max(0, settings.BOT_INGEST_DAILY_CALL_LIMIT - used)


def record_bot_ingest_skip(reason: str) -> None:
    day = _today_str()
    client = _redis()
    key = f"{BOT_SKIPS_KEY_PREFIX}{day}"
    client.hincrby(key, reason, 1)
    client.expire(key, _retention_sec())


def get_bot_ingest_stats() -> dict[str, Any]:
    """운영자 패널용 봇 ingest 통계."""
    calls = get_bot_ingest_calls_today()
    skips_raw = _redis().hgetall(f"{BOT_SKIPS_KEY_PREFIX}{_today_str()}") or {}
    from app.bot.circuit import circuit_status
    from app.bot.drafts import bot_draft_stats
    from app.bot.products import product_queue_stats
    from app.bot.sources import source_queue_stats

    used = calls.get("total", 0)
    return {
        "daily_limit": settings.BOT_INGEST_DAILY_CALL_LIMIT,
        "calls_today": used,
        "remaining": max(0, settings.BOT_INGEST_DAILY_CALL_LIMIT - used),
        "success": calls.get("success", 0),
        "error": calls.get("error", 0),
        "skips": {k: int(v) for k, v in skips_raw.items()},
        "circuits": circuit_status(),
        "drafts": bot_draft_stats(),
        "sources": source_queue_stats(),
        "products": product_queue_stats(),
        "seeds": product_queue_stats(),
    }


def get_dashboard_stats(*, days: int = 30) -> dict[str, Any]:
    """운영자 대시보드용 일별 OpenRouter 호출·모델 통계를 반환한다."""
    days = max(1, min(days, settings.ADMIN_STATS_RETENTION_DAYS))
    client = _redis()
    today = date.today()
    daily: list[dict[str, Any]] = []

    for offset in range(days - 1, -1, -1):
        day = (today - timedelta(days=offset)).isoformat()
        calls = _day_calls(client, day)
        models = _day_models(client, day)
        daily.append(
            {
                "date": day,
                "calls": calls.get("total", 0),
                "success": calls.get("success", 0),
                "error": calls.get("error", 0),
                "rate_limit": calls.get("rate_limit", 0),
                "prompt_tokens": calls.get("prompt_tokens", 0),
                "completion_tokens": calls.get("completion_tokens", 0),
                "by_model": models,
            }
        )

    today_stats = (
        daily[-1]
        if daily
        else {
            "date": today.isoformat(),
            "calls": 0,
            "success": 0,
            "error": 0,
            "rate_limit": 0,
            "by_model": {},
        }
    )

    return {
        "today": {
            "date": today_stats["date"],
            "calls": today_stats["calls"],
            "success": today_stats["success"],
            "error": today_stats["error"],
            "rate_limit": today_stats["rate_limit"],
            "by_model": today_stats["by_model"],
        },
        "daily": daily,
        "bot_ingest": get_bot_ingest_stats(),
    }

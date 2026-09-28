"""OpenRouter 호출량·모델별 사용 통계를 일 단위로 Redis에 누적한다."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any

from app.core import keys
from app.core.config import settings
from app.core.redis import get_redis
from app.storage.admin_logs import append_admin_log

BOT_JOB_TYPE = "bot_ingest"


def _retention_sec() -> int:
    return settings.ADMIN_STATS_RETENTION_DAYS * 24 * 3600


def _today() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%d")


def _int_hash(key: str) -> dict[str, int]:
    return {k: int(v) for k, v in (get_redis().hgetall(key) or {}).items()}


def _token_counts(response_json: dict | None) -> tuple[int | None, int | None]:
    usage = (response_json or {}).get("usage") or {}

    def _as_int(value) -> int | None:
        return int(value) if isinstance(value, int | float) else None

    return _as_int(usage.get("prompt_tokens")), _as_int(usage.get("completion_tokens"))


def record_openrouter_call(
    model: str,
    *,
    ok: bool,
    rate_limited: bool = False,
    username: str | None = None,
    task_id: str | None = None,
    queue_id: str | None = None,
    job_type: str | None = None,
    response_json: dict | None = None,
) -> None:
    """OpenRouter HTTP 호출 한 건을 일별·모델별 통계와 운영자 로그에 기록한다."""
    if not model:
        return

    prompt_tokens, completion_tokens = _token_counts(response_json)
    day = _today()
    ttl = _retention_sec()
    outcome = "success" if ok else "error"

    pipe = get_redis().pipeline()
    calls_key = keys.stats_calls(day)
    pipe.hincrby(calls_key, "total", 1)
    pipe.hincrby(calls_key, outcome, 1)
    if rate_limited:
        pipe.hincrby(calls_key, "rate_limit", 1)
    if prompt_tokens:
        pipe.hincrby(calls_key, "prompt_tokens", prompt_tokens)
    if completion_tokens:
        pipe.hincrby(calls_key, "completion_tokens", completion_tokens)
    pipe.expire(calls_key, ttl)

    if job_type == BOT_JOB_TYPE:
        bot_key = keys.stats_bot_calls(day)
        pipe.hincrby(bot_key, "total", 1)
        pipe.hincrby(bot_key, outcome, 1)
        pipe.expire(bot_key, ttl)

    models_key = keys.stats_models(day)
    pipe.hincrby(models_key, model, 1)
    pipe.expire(models_key, ttl)

    day_score = datetime.strptime(day, "%Y-%m-%d").replace(tzinfo=UTC).timestamp()
    pipe.zadd(keys.STATS_DATES, {day: day_score})
    pipe.expire(keys.STATS_DATES, ttl)

    if task_id and ok:
        pipe.sadd(keys.stats_task_models(task_id), model)
        pipe.expire(keys.stats_task_models(task_id), ttl)
    pipe.execute()

    status = "rate_limit" if rate_limited else outcome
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
    """작업에서 성공적으로 사용된 OpenRouter 모델 목록."""
    if not task_id:
        return []
    return sorted(get_redis().smembers(keys.stats_task_models(task_id)) or [])


# ─── 봇 ingest 예산 ────────────────────────────────────────────────────────


def get_bot_ingest_calls_today() -> dict[str, int]:
    return _int_hash(keys.stats_bot_calls(_today()))


def bot_ingest_budget_remaining() -> int:
    used = get_bot_ingest_calls_today().get("total", 0)
    return max(0, settings.BOT_INGEST_DAILY_CALL_LIMIT - used)


def record_bot_ingest_skip(reason: str) -> None:
    key = keys.stats_bot_skips(_today())
    client = get_redis()
    client.hincrby(key, reason, 1)
    client.expire(key, _retention_sec())


def get_bot_ingest_calls_summary() -> dict[str, Any]:
    """오늘의 봇 호출 수·남은 예산·건너뜀 사유 요약."""
    calls = get_bot_ingest_calls_today()
    used = calls.get("total", 0)
    return {
        "daily_limit": settings.BOT_INGEST_DAILY_CALL_LIMIT,
        "calls_today": used,
        "remaining": max(0, settings.BOT_INGEST_DAILY_CALL_LIMIT - used),
        "success": calls.get("success", 0),
        "error": calls.get("error", 0),
        "skips": _int_hash(keys.stats_bot_skips(_today())),
    }


# ─── 대시보드 ──────────────────────────────────────────────────────────────


def get_dashboard_stats(*, days: int = 30) -> dict[str, Any]:
    """운영자 대시보드용 일별 OpenRouter 호출·모델 통계."""
    days = max(1, min(days, settings.ADMIN_STATS_RETENTION_DAYS))
    today = date.today()
    daily: list[dict[str, Any]] = []

    for offset in range(days - 1, -1, -1):
        day = (today - timedelta(days=offset)).isoformat()
        calls = _int_hash(keys.stats_calls(day))
        daily.append(
            {
                "date": day,
                "calls": calls.get("total", 0),
                "success": calls.get("success", 0),
                "error": calls.get("error", 0),
                "rate_limit": calls.get("rate_limit", 0),
                "prompt_tokens": calls.get("prompt_tokens", 0),
                "completion_tokens": calls.get("completion_tokens", 0),
                "by_model": _int_hash(keys.stats_models(day)),
            }
        )

    latest = daily[-1]
    return {
        "today": {
            key: latest[key]
            for key in ("date", "calls", "success", "error", "rate_limit", "by_model")
        },
        "daily": daily,
    }

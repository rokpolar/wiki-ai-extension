"""Celery 작업 진행 로그 — 작업별 최근 로그를 Redis 리스트에 보관한다."""

from __future__ import annotations

import json
from datetime import UTC, datetime

from app.core import keys
from app.core.config import settings
from app.core.redis import get_redis

MAX_LOG_ENTRIES = 50


def append_task_log(task_id: str, message: str, *, level: str = "info", step: str = "") -> None:
    entry = {
        "ts": datetime.now(UTC).strftime("%Y-%m-%d %H:%M:%S UTC"),
        "level": level,
        "message": message,
        "step": step,
    }
    key = keys.task_logs(task_id)
    pipe = get_redis().pipeline()
    pipe.lpush(key, json.dumps(entry, ensure_ascii=False))
    pipe.ltrim(key, 0, MAX_LOG_ENTRIES - 1)
    pipe.expire(key, settings.CELERY_RESULT_EXPIRES)
    pipe.execute()


def get_task_logs(task_id: str) -> list[dict]:
    """작업 로그를 오래된 것부터 반환한다."""
    logs = []
    for raw in reversed(get_redis().lrange(keys.task_logs(task_id), 0, MAX_LOG_ENTRIES - 1)):
        try:
            logs.append(json.loads(raw))
        except json.JSONDecodeError:
            continue
    return logs

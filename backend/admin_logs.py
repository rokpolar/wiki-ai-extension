"""운영자 대시보드용 영구 로그 저장·조회."""

from __future__ import annotations

import json
import secrets
import time
from datetime import datetime, timezone
from typing import Any

import redis

from config import settings

LOG_KEY_PREFIX = "ai_extension:admin:log:"
LOGS_INDEX_KEY = "ai_extension:admin:logs:index"


def _redis() -> redis.Redis:
    return redis.from_url(settings.CELERY_RESULT_BACKEND, decode_responses=True)


def _retention_sec() -> int:
    return settings.ADMIN_STATS_RETENTION_DAYS * 24 * 3600


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")


def append_admin_log(
    message: str,
    *,
    level: str = "info",
    step: str = "",
    username: str | None = None,
    task_id: str | None = None,
    queue_id: str | None = None,
    job_type: str | None = None,
    source: str = "task",
    extra: dict[str, Any] | None = None,
) -> str:
    """운영자 로그 한 건을 Redis에 저장한다."""
    log_id = secrets.token_urlsafe(12)
    now = time.time()
    record = {
        "id": log_id,
        "ts": _now_iso(),
        "ts_unix": now,
        "level": level,
        "step": step,
        "message": message,
        "username": username,
        "task_id": task_id,
        "queue_id": queue_id,
        "job_type": job_type,
        "source": source,
        "extra": extra or {},
    }
    client = _redis()
    ttl = _retention_sec()
    client.setex(f"{LOG_KEY_PREFIX}{log_id}", ttl, json.dumps(record, ensure_ascii=False))
    client.zadd(LOGS_INDEX_KEY, {log_id: now})
    client.expire(LOGS_INDEX_KEY, ttl)
    return log_id


def _matches_filters(
    record: dict,
    *,
    username: str | None,
    level: str | None,
    step: str | None,
    source: str | None,
    from_ts: float | None,
    to_ts: float | None,
) -> bool:
    if username and record.get("username") != username:
        return False
    if level and record.get("level") != level:
        return False
    if step and record.get("step") != step:
        return False
    if source and record.get("source") != source:
        return False
    ts = float(record.get("ts_unix") or 0)
    if from_ts is not None and ts < from_ts:
        return False
    if to_ts is not None and ts > to_ts:
        return False
    return True


def list_admin_logs(
    *,
    username: str | None = None,
    level: str | None = None,
    step: str | None = None,
    source: str | None = None,
    from_ts: float | None = None,
    to_ts: float | None = None,
    limit: int = 100,
    offset: int = 0,
) -> tuple[list[dict], int]:
    """필터 조건에 맞는 운영자 로그 목록과 전체 매칭 건수를 반환한다."""
    client = _redis()
    limit = max(1, min(limit, 500))
    offset = max(0, offset)

    # 넉넉히 가져와 필터 후 페이지네이션 (Redis에 복합 인덱스 없음)
    scan_count = min(5000, offset + limit + 500)
    log_ids = client.zrevrange(LOGS_INDEX_KEY, 0, scan_count - 1)

    matched: list[dict] = []
    for log_id in log_ids:
        raw = client.get(f"{LOG_KEY_PREFIX}{log_id}")
        if not raw:
            continue
        try:
            record = json.loads(raw)
        except json.JSONDecodeError:
            continue
        if _matches_filters(
            record,
            username=username,
            level=level,
            step=step,
            source=source,
            from_ts=from_ts,
            to_ts=to_ts,
        ):
            matched.append(record)

    total = len(matched)
    page = matched[offset : offset + limit]
    return page, total

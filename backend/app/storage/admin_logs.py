"""Store and query persistent administrator dashboard logs."""

from __future__ import annotations

import secrets
import time
from datetime import UTC, datetime
from typing import Any

from app.core import keys
from app.core.config import settings
from app.core.redis import get_redis
from app.storage.common import dump_json, fields_match, in_time_range, load_json, paginate_recent


def _retention_sec() -> int:
    return settings.ADMIN_STATS_RETENTION_DAYS * 24 * 3600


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
    """Save one administrator log entry and return its ID."""
    log_id = secrets.token_urlsafe(12)
    now = time.time()
    record = {
        "id": log_id,
        "ts": datetime.fromtimestamp(now, UTC).strftime("%Y-%m-%d %H:%M:%S UTC"),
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
    client = get_redis()
    ttl = _retention_sec()
    pipe = client.pipeline()
    pipe.zremrangebyscore(keys.ADMIN_LOGS_INDEX, "-inf", now - ttl)
    pipe.setex(keys.admin_log(log_id), ttl, dump_json(record))
    pipe.zadd(keys.ADMIN_LOGS_INDEX, {log_id: now})
    pipe.expire(keys.ADMIN_LOGS_INDEX, ttl)
    pipe.execute()
    return log_id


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
    """Return one filtered log page and the total match count."""
    client = get_redis()
    now = time.time()
    cutoff = now - _retention_sec()
    client.zremrangebyscore(keys.ADMIN_LOGS_INDEX, "-inf", cutoff)
    filters = {"username": username, "level": level, "step": step, "source": source}

    def matches(record: dict) -> bool:
        ts = float(record.get("ts_unix") or 0)
        return fields_match(record, filters) and in_time_range(ts, from_ts, to_ts)

    return paginate_recent(
        client,
        keys.ADMIN_LOGS_INDEX,
        load=lambda log_id: load_json(client, keys.admin_log(log_id)),
        matches=matches,
        limit=limit,
        offset=offset,
        key_for=keys.admin_log,
        min_score=max(cutoff, from_ts) if from_ts is not None else cutoff,
        max_score=min(now, to_ts) if to_ts is not None else now,
    )

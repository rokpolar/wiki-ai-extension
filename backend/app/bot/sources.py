"""다나와 source page 상태머신 — manifest의 목록 페이지를 주기적으로 파싱 대상으로 올린다."""

from __future__ import annotations

import json
import time
from typing import Any

from app.bot.manifest import load_manifest, manifest_path, trusted_domains_for_source
from app.core import keys
from app.core.config import settings
from app.core.redis import get_redis

STATUS_PENDING = "pending"
STATUS_RUNNING = "running"
STATUS_PARSED = "parsed"
STATUS_FAILED = "failed"
STATUS_SKIPPED = "skipped"
STATUS_DEFERRED = "deferred"
SOURCE_STATUSES = frozenset(
    {STATUS_PENDING, STATUS_RUNNING, STATUS_PARSED, STATUS_FAILED, STATUS_SKIPPED, STATUS_DEFERRED}
)
PARSEABLE_STATUSES = (STATUS_PENDING, STATUS_FAILED, STATUS_DEFERRED)
DEFAULT_PRIORITY = 100
RETRY_BACKOFF_SEC = 120
STALE_RUNNING_SEC = 900

_JSON_FIELDS = ("product_filter", "trusted_domains")
_INT_FIELDS = (
    "priority",
    "attempts",
    "last_parsed_at",
    "last_run_at",
    "products_found",
    "created_at",
    "updated_at",
)


def _write_fields(source_id: str, /, **fields: Any) -> None:
    mapping = {
        k: json.dumps(v, ensure_ascii=False) if k in _JSON_FIELDS else str(v)
        for k, v in fields.items()
    }
    mapping["updated_at"] = str(time.time())
    get_redis().hset(keys.bot_source(source_id), mapping=mapping)


def get_source(source_id: str) -> dict[str, Any] | None:
    raw = get_redis().hgetall(keys.bot_source(source_id))
    if not raw:
        return None
    record: dict[str, Any] = dict(raw)
    for field in _JSON_FIELDS:
        record[field] = json.loads(record[field]) if record.get(field) else {}
    for field in _INT_FIELDS:
        if field in record:
            record[field] = int(float(record[field] or 0))
    return record


def _manifest_fields(source: dict, manifest: dict) -> dict[str, Any]:
    """manifest에서 온, 재동기화 때마다 덮어쓰는 필드."""
    return {
        "template": source["template"],
        "priority": int(source.get("priority") or DEFAULT_PRIORITY),
        "source_type": source.get("source_type", "danawa_search"),
        "url": source["url"],
        "product_filter": source.get("product_filter") or {},
        "trusted_domains": trusted_domains_for_source(source, manifest),
    }


def sync_manifest_to_redis(*, force: bool = False) -> int:
    """manifest의 source_pages를 Redis에 등록하고 새로 추가된 개수를 반환한다.

    manifest 파일이 바뀌지 않았으면(force=False) 아무것도 하지 않는다.
    """
    version = str(manifest_path().stat().st_mtime)
    client = get_redis()
    if not force and client.get(keys.BOT_MANIFEST_VERSION) == version:
        return 0

    manifest = load_manifest()
    added = 0
    for source in manifest.get("source_pages") or []:
        source_id = source["id"]
        fields = _manifest_fields(source, manifest)
        if client.exists(keys.bot_source(source_id)):
            _write_fields(source_id, **fields)
            continue
        now = time.time()
        _write_fields(
            source_id,
            source_id=source_id,
            **fields,
            status=STATUS_PENDING,
            attempts=0,
            last_error="",
            last_error_code="",
            last_parsed_at=0,
            last_run_at=0,
            products_found=0,
            created_at=now,
        )
        client.sadd(keys.BOT_SOURCES_ALL, source_id)
        client.zadd(keys.BOT_SOURCES_PENDING, {source_id: now})
        added += 1

    client.set(keys.BOT_MANIFEST_VERSION, version)
    return added


def set_source_status(
    source_id: str, status: str, *, retry_at: float | None = None, **extra: Any
) -> None:
    if status not in SOURCE_STATUSES:
        raise ValueError(f"invalid source status: {status}")
    client = get_redis()
    _write_fields(source_id, status=status, **extra)
    if status == STATUS_PENDING or retry_at is not None:
        client.zadd(keys.BOT_SOURCES_PENDING, {source_id: retry_at or time.time()})
    else:
        client.zrem(keys.BOT_SOURCES_PENDING, source_id)
    if status == STATUS_SKIPPED:
        client.zadd(keys.BOT_SOURCES_DLQ, {source_id: time.time()})


def source_needs_parse(source: dict) -> bool:
    status = source.get("status")
    if status in PARSEABLE_STATUSES:
        return True
    if status != STATUS_PARSED:
        return False
    last = int(source.get("last_parsed_at") or 0)
    return not last or time.time() - last >= settings.BOT_SOURCE_PARSE_TTL_SEC


def list_sources(*, status: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
    sources = (get_source(sid) for sid in get_redis().smembers(keys.BOT_SOURCES_ALL))
    items = [s for s in sources if s and (not status or s.get("status") == status)]
    items.sort(key=lambda s: (s.get("status", ""), s.get("source_id", "")))
    return items[:limit]


def dequeue_next_source_for_parse() -> str | None:
    """파싱할 source 중 우선순위가 가장 높은(숫자가 작은) 것을 고른다.

    대기열에 처리 가능한 것이 없으면, 파싱 결과가 만료된(parsed + TTL 경과) source를 찾는다.
    """
    sync_manifest_to_redis()
    client = get_redis()
    due_ids = client.zrangebyscore(keys.BOT_SOURCES_PENDING, "-inf", time.time(), start=0, num=50)
    due: list[dict] = []
    for source_id in due_ids:
        source = get_source(source_id)
        if source is None:
            client.zrem(keys.BOT_SOURCES_PENDING, source_id)
        elif source_needs_parse(source):
            due.append(source)

    candidates = due or [s for s in list_sources(limit=10_000) if source_needs_parse(s)]
    if not candidates:
        return None
    best = min(candidates, key=lambda s: int(s.get("priority") or DEFAULT_PRIORITY))
    return best["source_id"]


def mark_source_running(source_id: str) -> bool:
    source = get_source(source_id)
    if not source or source.get("status") == STATUS_RUNNING:
        return False
    set_source_status(
        source_id,
        STATUS_RUNNING,
        last_run_at=int(time.time()),
        last_error="",
        last_error_code="",
    )
    return True


def mark_source_parsed(source_id: str, *, products_found: int) -> None:
    set_source_status(
        source_id,
        STATUS_PARSED,
        last_parsed_at=int(time.time()),
        products_found=products_found,
        last_error="",
        last_error_code="",
        attempts=0,
    )


def mark_source_failed(source_id: str, *, code: str, message: str) -> None:
    source = get_source(source_id) or {}
    attempts = int(source.get("attempts") or 0) + 1
    give_up = attempts >= settings.BOT_MAX_ATTEMPTS
    set_source_status(
        source_id,
        STATUS_SKIPPED if give_up else STATUS_FAILED,
        retry_at=None if give_up else time.time() + attempts * RETRY_BACKOFF_SEC,
        attempts=attempts,
        last_error=message,
        last_error_code=code,
    )


def recover_stale_running_sources(*, stale_sec: int = STALE_RUNNING_SEC) -> int:
    cutoff = time.time() - stale_sec
    stale = [
        s
        for s in list_sources(status=STATUS_RUNNING, limit=500)
        if 0 < int(s.get("last_run_at") or 0) < cutoff
    ]
    for source in stale:
        set_source_status(source["source_id"], STATUS_PENDING)
    return len(stale)


def source_queue_stats() -> dict[str, Any]:
    by_status: dict[str, int] = {}
    sources = list_sources(limit=10_000)
    for source in sources:
        status = source.get("status", "unknown")
        by_status[status] = by_status.get(status, 0) + 1
    client = get_redis()
    return {
        "pending_queue_depth": client.zcard(keys.BOT_SOURCES_PENDING),
        "dlq_depth": client.zcard(keys.BOT_SOURCES_DLQ),
        "by_status": by_status,
        "total_sources": len(sources),
    }

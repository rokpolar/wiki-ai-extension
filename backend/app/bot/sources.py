"""다나와 source page 상태머신."""

from __future__ import annotations

import json
import time
from typing import Any

import redis

from app.bot.manifest import load_manifest, manifest_path, trusted_domains_for_source
from app.core.config import settings

SOURCE_KEY_PREFIX = "ai_extension:bot_source:"
SOURCE_PENDING_KEY = "ai_extension:bot_sources:pending"
SOURCE_DLQ_KEY = "ai_extension:bot_sources:dlq"
MANIFEST_VERSION_KEY = "ai_extension:bot_manifest:version"

SOURCE_STATUSES = frozenset({"pending", "running", "parsed", "failed", "skipped", "deferred"})


def _redis() -> redis.Redis:
    return redis.from_url(settings.CELERY_RESULT_BACKEND, decode_responses=True)


def _source_key(source_id: str) -> str:
    return f"{SOURCE_KEY_PREFIX}{source_id}"


def _source_record(source: dict, manifest: dict) -> dict[str, Any]:
    now = time.time()
    product_filter = source.get("product_filter") or {}
    return {
        "source_id": source["id"],
        "template": source["template"],
        "priority": int(source.get("priority") or 100),
        "source_type": source.get("source_type", "danawa_search"),
        "url": source["url"],
        "product_filter": json.dumps(product_filter, ensure_ascii=False),
        "trusted_domains": json.dumps(
            trusted_domains_for_source(source, manifest), ensure_ascii=False
        ),
        "status": "pending",
        "attempts": 0,
        "last_error": "",
        "last_error_code": "",
        "last_parsed_at": 0,
        "last_run_at": 0,
        "products_found": 0,
        "created_at": now,
        "updated_at": now,
    }


def sync_manifest_to_redis(*, force: bool = False) -> int:
    """manifest source_pages를 Redis에 등록한다."""
    manifest = load_manifest()
    version = manifest_path().stat().st_mtime
    client = _redis()
    if not force:
        stored = client.get(MANIFEST_VERSION_KEY)
        if stored and float(stored) == version:
            return 0

    added = 0
    for source in manifest.get("source_pages") or []:
        source_id = source["id"]
        key = _source_key(source_id)
        product_filter = json.dumps(source.get("product_filter") or {}, ensure_ascii=False)
        trusted = json.dumps(trusted_domains_for_source(source, manifest), ensure_ascii=False)
        if client.exists(key):
            client.hset(
                key,
                mapping={
                    "template": source["template"],
                    "priority": str(int(source.get("priority") or 100)),
                    "source_type": source.get("source_type", "danawa_search"),
                    "url": source["url"],
                    "product_filter": product_filter,
                    "trusted_domains": trusted,
                },
            )
            continue
        record = _source_record(source, manifest)
        client.hset(key, mapping={k: str(v) for k, v in record.items()})
        client.zadd(SOURCE_PENDING_KEY, {source_id: record["created_at"]})
        added += 1

    client.set(MANIFEST_VERSION_KEY, str(version))
    return added


def get_source(source_id: str) -> dict[str, Any] | None:
    raw = _redis().hgetall(_source_key(source_id))
    if not raw:
        return None
    record = dict(raw)
    for field in ("product_filter", "trusted_domains"):
        if record.get(field):
            record[field] = json.loads(record[field])
    for field in (
        "attempts",
        "last_parsed_at",
        "last_run_at",
        "products_found",
        "created_at",
        "updated_at",
    ):
        if field in record:
            record[field] = int(float(record[field] or 0))
    return record


def _update_source(source_id: str, **fields: Any) -> None:
    mapping = {k: str(v) for k, v in fields.items()}
    mapping["updated_at"] = str(time.time())
    _redis().hset(_source_key(source_id), mapping=mapping)


def set_source_status(source_id: str, status: str, **extra: Any) -> None:
    if status not in SOURCE_STATUSES:
        raise ValueError(f"invalid source status: {status}")
    client = _redis()
    _update_source(source_id, status=status, **extra)
    if status == "pending":
        client.zadd(SOURCE_PENDING_KEY, {source_id: time.time()})
    else:
        client.zrem(SOURCE_PENDING_KEY, source_id)
    if status == "skipped":
        client.zadd(SOURCE_DLQ_KEY, {source_id: time.time()})


def source_needs_parse(source: dict) -> bool:
    if source.get("status") in ("pending", "failed", "deferred"):
        return True
    if source.get("status") == "parsed":
        last = int(source.get("last_parsed_at") or 0)
        if last and time.time() - last < settings.BOT_SOURCE_PARSE_TTL_SEC:
            return False
        return True
    return False


def dequeue_next_source_for_parse() -> str | None:
    sync_manifest_to_redis()
    client = _redis()
    now = time.time()
    candidates = client.zrangebyscore(SOURCE_PENDING_KEY, "-inf", now, start=0, num=50)
    best_id: str | None = None
    best_priority = 10_000
    for source_id in candidates:
        source = get_source(source_id)
        if not source:
            client.zrem(SOURCE_PENDING_KEY, source_id)
            continue
        if source_needs_parse(source):
            priority = int(source.get("priority") or 100)
            if priority < best_priority:
                best_priority = priority
                best_id = source_id
    if best_id:
        return best_id
    # parsed but TTL expired — scan all sources by priority
    scan: list[tuple[int, str]] = []
    for key in client.keys(f"{SOURCE_KEY_PREFIX}*"):
        source_id = key.removeprefix(SOURCE_KEY_PREFIX)
        source = get_source(source_id)
        if source and source_needs_parse(source):
            scan.append((int(source.get("priority") or 100), source_id))
    if not scan:
        return None
    scan.sort(key=lambda item: item[0])
    return scan[0][1]


def mark_source_running(source_id: str) -> bool:
    source = get_source(source_id)
    if not source or source.get("status") == "running":
        return False
    _redis().zrem(SOURCE_PENDING_KEY, source_id)
    _update_source(
        source_id,
        status="running",
        last_run_at=int(time.time()),
        last_error="",
        last_error_code="",
    )
    return True


def mark_source_parsed(source_id: str, *, products_found: int) -> None:
    set_source_status(
        source_id,
        "parsed",
        last_parsed_at=int(time.time()),
        products_found=products_found,
        last_error="",
        last_error_code="",
        attempts=0,
    )


def mark_source_failed(source_id: str, *, code: str, message: str) -> None:
    source = get_source(source_id) or {}
    attempts = int(source.get("attempts") or 0) + 1
    if attempts >= settings.BOT_MAX_ATTEMPTS:
        set_source_status(
            source_id,
            "skipped",
            attempts=attempts,
            last_error=message,
            last_error_code=code,
        )
        return
    set_source_status(
        source_id,
        "failed",
        attempts=attempts,
        last_error=message,
        last_error_code=code,
    )
    _redis().zadd(SOURCE_PENDING_KEY, {source_id: time.time() + attempts * 120})


def mark_source_deferred(source_id: str, *, code: str, message: str) -> None:
    set_source_status(source_id, "deferred", last_error=message, last_error_code=code)
    _redis().zadd(SOURCE_PENDING_KEY, {source_id: time.time() + settings.BOT_SEED_DEFER_SEC})


def list_sources(*, status: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for key in _redis().keys(f"{SOURCE_KEY_PREFIX}*"):
        source_id = key.removeprefix(SOURCE_KEY_PREFIX)
        source = get_source(source_id)
        if not source:
            continue
        if status and source.get("status") != status:
            continue
        items.append(source)
    items.sort(key=lambda s: (s.get("status", ""), s.get("source_id", "")))
    return items[:limit]


def recover_stale_running_sources(*, stale_sec: int = 900) -> int:
    cutoff = time.time() - stale_sec
    recovered = 0
    for source in list_sources(status="running", limit=500):
        last_run = int(source.get("last_run_at") or 0)
        if last_run and last_run < cutoff:
            set_source_status(source["source_id"], "pending")
            recovered += 1
    return recovered


def source_queue_stats() -> dict[str, Any]:
    sources = list_sources(limit=500)
    by_status: dict[str, int] = {}
    for source in sources:
        st = source.get("status", "unknown")
        by_status[st] = by_status.get(st, 0) + 1
    client = _redis()
    return {
        "pending_queue_depth": client.zcard(SOURCE_PENDING_KEY),
        "dlq_depth": client.zcard(SOURCE_DLQ_KEY),
        "by_status": by_status,
        "total_sources": len(sources),
    }

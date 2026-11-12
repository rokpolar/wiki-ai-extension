"""Small shared helpers for Redis record stores."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any, cast

import redis

READ_BATCH_SIZE = 500
MAX_PAGE_SIZE = 500


def load_json(client: redis.Redis, key: str) -> dict | None:
    """Decode a key's JSON dictionary; return None for missing or malformed data."""
    raw = cast(str | bytes | None, client.get(key))
    if not raw:
        return None
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        return None


def dump_json(record: dict) -> str:
    return json.dumps(record, ensure_ascii=False)


def in_time_range(ts: float, from_ts: float | None, to_ts: float | None) -> bool:
    if from_ts is not None and ts < from_ts:
        return False
    return to_ts is None or ts <= to_ts


def fields_match(record: dict, filters: dict[str, Any]) -> bool:
    """Match all record fields whose filter values are set."""
    return all(record.get(field) == value for field, value in filters.items() if value)


def clamp_pagination(limit: int, offset: int) -> tuple[int, int]:
    """Clamp page size and offset to supported storage bounds."""
    return max(1, min(limit, MAX_PAGE_SIZE)), max(0, offset)


def paginate_recent(
    client: redis.Redis,
    index_key: str,
    *,
    load: Callable[[str], dict | None],
    matches: Callable[[dict], bool],
    limit: int,
    offset: int,
    key_for: Callable[[str], str] | None = None,
    min_score: float = float("-inf"),
    max_score: float = float("inf"),
) -> tuple[list[dict], int]:
    """Scan the index newest first; return one matching page and the total match count."""
    limit, offset = clamp_pagination(limit, offset)
    ids = cast(list[str], client.zrevrangebyscore(index_key, max_score, min_score))
    page, total = [], 0
    for start in range(0, len(ids), READ_BATCH_SIZE):
        group = ids[start : start + READ_BATCH_SIZE]
        if key_for:
            records = []
            for raw in cast(
                list[str | bytes | None], client.mget([key_for(item) for item in group])
            ):
                try:
                    record = json.loads(raw) if raw else None
                except (ValueError, TypeError):
                    record = None
                records.append(record if isinstance(record, dict) else None)
        else:
            records = [load(item) for item in group]
        missing = []
        for item, record in zip(group, records, strict=True):
            if record is None:
                missing.append(item)
            elif matches(record):
                if offset <= total < offset + limit:
                    page.append(record)
                total += 1
        if missing:
            client.zrem(index_key, *missing)
    return page, total

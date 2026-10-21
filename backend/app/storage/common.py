"""Redis 레코드 저장소가 공유하는 작은 헬퍼."""

from __future__ import annotations

import json
from collections.abc import Callable
from typing import Any

import redis

READ_BATCH_SIZE = 500
MAX_PAGE_SIZE = 500


def load_json(client: redis.Redis, key: str) -> dict | None:
    """키의 JSON 문자열을 dict로 읽는다. 없거나 깨졌으면 None."""
    raw = client.get(key)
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
    """값이 있는 필터만 적용해 레코드 필드가 모두 같은지 확인한다."""
    return all(record.get(field) == value for field, value in filters.items() if value)


def clamp_pagination(limit: int, offset: int) -> tuple[int, int]:
    """페이지 크기와 시작 위치를 저장소가 지원하는 범위로 보정한다."""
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
    """정렬 인덱스를 최신순으로 훑어 조건에 맞는 레코드 한 페이지와 전체 매칭 수를 반환한다."""
    limit, offset = clamp_pagination(limit, offset)
    ids = client.zrevrangebyscore(index_key, max_score, min_score)
    page, total = [], 0
    for start in range(0, len(ids), READ_BATCH_SIZE):
        group = ids[start : start + READ_BATCH_SIZE]
        if key_for:
            records = []
            for raw in client.mget([key_for(item) for item in group]):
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

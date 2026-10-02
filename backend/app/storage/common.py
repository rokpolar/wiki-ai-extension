"""Redis 레코드 저장소가 공유하는 작은 헬퍼."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable
from typing import Any

import redis

# 필터용 복합 인덱스가 없어 최근 항목을 넉넉히 훑어 메모리에서 거른다
MAX_SCAN = 5000
SCAN_MARGIN = 500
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
) -> tuple[list[dict], int]:
    """정렬 인덱스를 최신순으로 훑어 조건에 맞는 레코드 한 페이지와 전체 매칭 수를 반환한다."""
    limit, offset = clamp_pagination(limit, offset)
    scan_count = min(MAX_SCAN, offset + limit + SCAN_MARGIN)
    ids: Iterable[str] = client.zrevrange(index_key, 0, scan_count - 1)

    matched = [record for record in map(load, ids) if record and matches(record)]
    return matched[offset : offset + limit], len(matched)

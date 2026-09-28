"""제품 후보(bot product) 상태머신.

상태: pending → running → draft_ready | failed(재시도) | skipped(포기) | deferred(일시 보류)
레코드는 Redis hash, 처리 대기 순서는 정렬 집합(점수 = 처리 가능 시각)으로 관리한다.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from typing import Any

from app.core import keys
from app.core.config import settings
from app.core.redis import get_redis

STATUS_PENDING = "pending"
STATUS_RUNNING = "running"
STATUS_DRAFT_READY = "draft_ready"
STATUS_FAILED = "failed"
STATUS_SKIPPED = "skipped"
STATUS_DEFERRED = "deferred"
PRODUCT_STATUSES = frozenset(
    {
        STATUS_PENDING,
        STATUS_RUNNING,
        STATUS_DRAFT_READY,
        STATUS_FAILED,
        STATUS_SKIPPED,
        STATUS_DEFERRED,
    }
)
# 다시 집어올 수 있는 상태 (아직 초안이 없고 포기하지도 않은 것들)
RETRYABLE_STATUSES = (STATUS_PENDING, STATUS_FAILED, STATUS_DEFERRED)

PRIORITY_TEMPLATES = frozenset({"Motherboard", "GPU"})
PRIORITY_BOOST = 1_000_000.0
# 실패 후 재시도 간격 = 시도 횟수 × 이 값(초)
RETRY_BACKOFF_SEC = 60
# 한 번에 살펴볼 pending 후보 수
DEQUEUE_SCAN_SIZE = 30
MAX_SPECS_CHARS = 12_000
STALE_RUNNING_SEC = 900

DISTRIBUTOR_SUFFIXES = (
    "에즈윈",
    "대원씨티에스",
    "STCOM",
    "피씨디렉트",
    "인텍앤컴퍼니",
    "컴퓨터연구소",
    "마이피씨샵",
)

_JSON_FIELDS = ("trusted_domains", "official_spec_urls")
_INT_FIELDS = ("attempts", "last_run_at", "created_at", "updated_at")


# ─── 제목 정규화·식별자 ────────────────────────────────────────────────────


def normalize_product_title(title: str) -> str:
    """유통사 접미사와 '(중고)' 표시를 떼고 공백을 정리한다."""
    text = re.sub(r"\s+", " ", (title or "").strip())
    for suffix in DISTRIBUTOR_SUFFIXES:
        if text.endswith(suffix):
            text = text[: -len(suffix)].strip()
    return re.sub(r"\s*\(중고\)\s*$", "", text).strip()


def product_key_from_title(title: str) -> str:
    normalized = normalize_product_title(title).lower()
    normalized = re.sub(r"[^a-z0-9가-힣]+", "-", normalized).strip("-")
    digest = hashlib.sha1(normalized.encode("utf-8")).hexdigest()[:10]
    return f"{normalized[:48] or 'product'}-{digest}"


def product_id_for(source_id: str, page_title: str) -> str:
    return f"{source_id}:{product_key_from_title(page_title)}"


def _dedup_key(page_title: str) -> str:
    return normalize_product_title(page_title).lower()


def is_title_already_drafted(page_title: str) -> bool:
    """다른 source(다중 페이지·재수집)에서 이미 초안화된 제목인지 확인한다."""
    return bool(get_redis().hexists(keys.BOT_DRAFTED_TITLES, _dedup_key(page_title)))


# ─── 레코드 입출력 ─────────────────────────────────────────────────────────


def _decode(raw: dict[str, str]) -> dict[str, Any]:
    record: dict[str, Any] = dict(raw)
    for field in _JSON_FIELDS:
        record[field] = json.loads(record[field]) if record.get(field) else []
    for field in _INT_FIELDS:
        if field in record:
            record[field] = int(float(record[field] or 0))
    return record


def get_product(product_id: str) -> dict[str, Any] | None:
    raw = get_redis().hgetall(keys.bot_product(product_id))
    return _decode(raw) if raw else None


def _write_fields(product_id: str, /, **fields: Any) -> None:
    mapping = {
        k: json.dumps(v, ensure_ascii=False) if k in _JSON_FIELDS else str(v)
        for k, v in fields.items()
    }
    mapping["updated_at"] = str(time.time())
    get_redis().hset(keys.bot_product(product_id), mapping=mapping)


def upsert_product_candidate(
    *,
    source_id: str,
    template: str,
    page_title: str,
    source_title: str,
    source_specs_text: str,
    source_url: str = "",
    source_product_url: str = "",
    trusted_domains: list[str] | None = None,
) -> dict[str, Any] | None:
    """제품 후보를 등록한다. 이미 있으면 스펙만 갱신하고, 다른 곳에서 초안화된 제목이면 None."""
    product_id = product_id_for(source_id, page_title)
    client = get_redis()
    existing = get_product(product_id)
    if existing:
        _write_fields(
            product_id,
            source_title=source_title,
            source_specs_text=source_specs_text[:MAX_SPECS_CHARS],
            source_url=source_url or existing.get("source_url", ""),
            source_product_url=source_product_url or existing.get("source_product_url", ""),
        )
        return get_product(product_id)

    if is_title_already_drafted(page_title):
        return None

    now = time.time()
    _write_fields(
        product_id,
        product_id=product_id,
        source_id=source_id,
        template=template,
        page_title=normalize_product_title(page_title),
        source_title=source_title,
        source_specs_text=source_specs_text[:MAX_SPECS_CHARS],
        source_url=source_url,
        source_product_url=source_product_url,
        trusted_domains=trusted_domains or [],
        official_spec_urls=[],
        status=STATUS_PENDING,
        attempts=0,
        last_error="",
        last_error_code="",
        last_run_at=0,
        draft_id="",
        created_at=now,
    )
    client.sadd(keys.BOT_PRODUCTS_ALL, product_id)
    score = now - (PRIORITY_BOOST if template in PRIORITY_TEMPLATES else 0)
    client.zadd(keys.BOT_PRODUCTS_PENDING, {product_id: score})
    return get_product(product_id)


# ─── 상태 전이 ─────────────────────────────────────────────────────────────


def set_product_status(
    product_id: str, status: str, *, retry_at: float | None = None, **extra: Any
) -> None:
    """상태를 바꾸고 대기열·DLQ를 맞춘다. retry_at이 있으면 그 시각에 다시 대기열에 넣는다."""
    if status not in PRODUCT_STATUSES:
        raise ValueError(f"invalid product status: {status}")
    client = get_redis()
    _write_fields(product_id, status=status, **extra)
    if status == STATUS_PENDING or retry_at is not None:
        client.zadd(keys.BOT_PRODUCTS_PENDING, {product_id: retry_at or time.time()})
    else:
        client.zrem(keys.BOT_PRODUCTS_PENDING, product_id)
    if status == STATUS_SKIPPED:
        client.zadd(keys.BOT_PRODUCTS_DLQ, {product_id: time.time()})


def mark_product_running(product_id: str) -> bool:
    product = get_product(product_id)
    if not product or product.get("status") not in RETRYABLE_STATUSES:
        return False
    set_product_status(
        product_id,
        STATUS_RUNNING,
        last_run_at=int(time.time()),
        last_error="",
        last_error_code="",
    )
    return True


def mark_product_failed(product_id: str, *, code: str, message: str) -> None:
    """실패를 기록한다. 시도 한도를 넘으면 skipped로 포기하고, 아니면 재시도를 예약한다."""
    product = get_product(product_id)
    if not product:
        return
    attempts = int(product.get("attempts") or 0) + 1
    give_up = attempts >= settings.BOT_MAX_ATTEMPTS
    set_product_status(
        product_id,
        STATUS_SKIPPED if give_up else STATUS_FAILED,
        retry_at=None if give_up else time.time() + attempts * RETRY_BACKOFF_SEC,
        attempts=attempts,
        last_error=message,
        last_error_code=code,
    )


def mark_product_deferred(product_id: str, *, code: str, message: str) -> None:
    """일시적인 이유(한도·서킷)로 미뤄 두고 BOT_DEFER_SEC 뒤 다시 시도하게 한다."""
    if get_product(product_id):
        set_product_status(
            product_id,
            STATUS_DEFERRED,
            retry_at=time.time() + settings.BOT_DEFER_SEC,
            last_error=message,
            last_error_code=code,
        )


def mark_product_skipped(product_id: str, *, code: str, message: str) -> None:
    if get_product(product_id):
        set_product_status(product_id, STATUS_SKIPPED, last_error=message, last_error_code=code)


def mark_product_draft_ready(product_id: str, draft_id: str) -> None:
    """초안 생성 완료로 표시하고, 같은 제목이 다시 초안화되지 않게 등록한다."""
    product = get_product(product_id)
    if not product:
        return
    set_product_status(
        product_id, STATUS_DRAFT_READY, draft_id=draft_id, last_error="", last_error_code=""
    )
    if page_title := product.get("page_title"):
        get_redis().hset(keys.BOT_DRAFTED_TITLES, _dedup_key(page_title), draft_id)


def requeue_product(product_id: str) -> bool:
    """제품을 처음 상태(pending)로 되돌리고 초안화 기록을 지운다."""
    product = get_product(product_id)
    if not product:
        return False
    set_product_status(
        product_id, STATUS_PENDING, attempts=0, last_error="", last_error_code="", draft_id=""
    )
    if page_title := product.get("page_title"):
        get_redis().hdel(keys.BOT_DRAFTED_TITLES, _dedup_key(page_title))
    return True


# ─── 조회 ──────────────────────────────────────────────────────────────────


def dequeue_next_product() -> str | None:
    """지금 처리할 수 있는 제품 후보 하나를 고른다. 사라진 항목은 대기열에서 정리한다."""
    client = get_redis()
    candidates = client.zrangebyscore(
        keys.BOT_PRODUCTS_PENDING, "-inf", time.time(), start=0, num=DEQUEUE_SCAN_SIZE
    )
    for product_id in candidates:
        product = get_product(product_id)
        if not product:
            client.zrem(keys.BOT_PRODUCTS_PENDING, product_id)
            client.srem(keys.BOT_PRODUCTS_ALL, product_id)
            continue
        if product.get("status") in RETRYABLE_STATUSES:
            return product_id
    return None


def list_products(*, status: str | None = None, limit: int = 200) -> list[dict[str, Any]]:
    """제품 후보를 상태·제목 순으로 반환한다."""
    products = (get_product(pid) for pid in get_redis().smembers(keys.BOT_PRODUCTS_ALL))
    items = [p for p in products if p and (not status or p.get("status") == status)]
    items.sort(key=lambda p: (p.get("status", ""), p.get("page_title", "")))
    return items[:limit]


def recover_stale_running_products(*, stale_sec: int = STALE_RUNNING_SEC) -> int:
    """running 상태로 멈춘 지 오래된 제품을 pending으로 돌린다 (워커 강제 종료 대비)."""
    cutoff = time.time() - stale_sec
    stale = [
        p
        for p in list_products(status=STATUS_RUNNING, limit=500)
        if 0 < int(p.get("last_run_at") or 0) < cutoff
    ]
    for product in stale:
        requeue_product(product["product_id"])
    return len(stale)


def product_queue_stats() -> dict[str, Any]:
    by_status: dict[str, int] = {}
    products = list_products(limit=10_000)
    for product in products:
        status = product.get("status", "unknown")
        by_status[status] = by_status.get(status, 0) + 1
    client = get_redis()
    return {
        "pending_queue_depth": client.zcard(keys.BOT_PRODUCTS_PENDING),
        "dlq_depth": client.zcard(keys.BOT_PRODUCTS_DLQ),
        "by_status": by_status,
        "total_products": len(products),
    }

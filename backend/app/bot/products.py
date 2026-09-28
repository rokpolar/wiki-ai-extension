"""제품 후보(bot_product) 상태머신."""

from __future__ import annotations

import hashlib
import json
import re
import time
from typing import Any

import redis

from app.core.config import settings

PRODUCT_KEY_PREFIX = "ai_extension:bot_product:"
PRODUCT_PENDING_KEY = "ai_extension:bot_products:pending"
PRODUCT_DLQ_KEY = "ai_extension:bot_products:dlq"
DRAFTED_TITLES_KEY = "ai_extension:bot:drafted_titles"

PRIORITY_TEMPLATES = frozenset({"Motherboard", "GPU"})
PRIORITY_BOOST = 1_000_000.0

PRODUCT_STATUSES = frozenset(
    {
        "pending",
        "running",
        "draft_ready",
        "failed",
        "skipped",
        "deferred",
    }
)

# 다시 집어올 수 있는 상태 (아직 초안이 없고 포기하지도 않은 것들)
RETRYABLE_STATUSES = ("pending", "failed", "deferred")

# 실패 후 재시도 간격 = 시도 횟수 × 이 값(초)
RETRY_BACKOFF_SEC = 60

# 한 번에 살펴볼 pending 후보 수
DEQUEUE_SCAN_SIZE = 30

DISTRIBUTOR_SUFFIXES = (
    "에즈윈",
    "대원씨티에스",
    "STCOM",
    "피씨디렉트",
    "인텍앤컴퍼니",
    "컴퓨터연구소",
    "마이피씨샵",
)


def _redis() -> redis.Redis:
    return redis.from_url(settings.CELERY_RESULT_BACKEND, decode_responses=True)


def normalize_product_title(title: str) -> str:
    text = re.sub(r"\s+", " ", (title or "").strip())
    for suffix in DISTRIBUTOR_SUFFIXES:
        if text.endswith(" " + suffix):
            text = text[: -len(suffix)].strip()
        if text.endswith(suffix):
            text = text[: -len(suffix)].strip()
    text = re.sub(r"\s*\(중고\)\s*$", "", text)
    return text.strip()


def product_key_from_title(title: str) -> str:
    normalized = normalize_product_title(title).lower()
    normalized = re.sub(r"[^a-z0-9가-힣]+", "-", normalized).strip("-")
    digest = hashlib.sha1(normalized.encode("utf-8")).hexdigest()[:10]
    slug = normalized[:48] or "product"
    return f"{slug}-{digest}"


def _normalize_for_dedup(title: str) -> str:
    return normalize_product_title(title).lower().strip()


def is_title_already_drafted(page_title: str) -> bool:
    """이전에 초안이 생성된(현재도 draft_ready인) 제목인지 확인한다.

    소스 페이지가 여러 개(다중 페이지·재수집)라도 같은 제품에 대해
    중복 bot_draft가 쌓이는 것을 막기 위한 전역 체크.
    """
    return bool(_redis().hexists(DRAFTED_TITLES_KEY, _normalize_for_dedup(page_title)))


def _mark_title_drafted(page_title: str, draft_id: str) -> None:
    _redis().hset(DRAFTED_TITLES_KEY, _normalize_for_dedup(page_title), draft_id)


def _unmark_title_drafted(page_title: str) -> None:
    _redis().hdel(DRAFTED_TITLES_KEY, _normalize_for_dedup(page_title))


def _product_redis_key(source_id: str, product_key: str) -> str:
    return f"{PRODUCT_KEY_PREFIX}{source_id}:{product_key}"


def _product_id(source_id: str, product_key: str) -> str:
    return f"{source_id}:{product_key}"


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
    product_key = product_key_from_title(page_title)
    key = _product_redis_key(source_id, product_key)
    client = _redis()
    existing = client.hgetall(key)
    now = time.time()
    if existing:
        client.hset(
            key,
            mapping={
                "source_title": source_title,
                "source_specs_text": source_specs_text[:12000],
                "source_url": source_url or existing.get("source_url", ""),
                "source_product_url": source_product_url or existing.get("source_product_url", ""),
                "updated_at": str(now),
            },
        )
        return get_product(source_id, product_key) or {}

    # 다른 source_page(다중 페이지·재수집)에서 이미 초안화된 제품이면 새로 만들지 않는다.
    if is_title_already_drafted(page_title):
        return None

    record = {
        "product_id": _product_id(source_id, product_key),
        "source_id": source_id,
        "product_key": product_key,
        "template": template,
        "page_title": normalize_product_title(page_title),
        "source_title": source_title,
        "source_specs_text": source_specs_text[:12000],
        "source_url": source_url,
        "source_product_url": source_product_url,
        "trusted_domains": json.dumps(trusted_domains or [], ensure_ascii=False),
        "official_spec_urls": "[]",
        "status": "pending",
        "attempts": 0,
        "last_error": "",
        "last_error_code": "",
        "last_run_at": 0,
        "draft_id": "",
        "created_at": now,
        "updated_at": now,
    }
    client.hset(key, mapping={k: str(v) for k, v in record.items()})
    score = now - (PRIORITY_BOOST if template in PRIORITY_TEMPLATES else 0)
    client.zadd(PRODUCT_PENDING_KEY, {_product_id(source_id, product_key): score})
    return get_product(source_id, product_key) or record


def get_product(source_id: str, product_key: str) -> dict[str, Any] | None:
    raw = _redis().hgetall(_product_redis_key(source_id, product_key))
    return _decode_product(raw) if raw else None


def get_product_by_id(product_id: str) -> dict[str, Any] | None:
    if ":" not in product_id:
        return None
    source_id, product_key = product_id.split(":", 1)
    return get_product(source_id, product_key)


def _decode_product(raw: dict[str, str]) -> dict[str, Any]:
    record = dict(raw)
    for field in ("trusted_domains", "official_spec_urls"):
        if record.get(field):
            record[field] = json.loads(record[field])
    for field in ("attempts", "last_run_at", "created_at", "updated_at"):
        if field in record:
            record[field] = int(float(record[field] or 0))
    return record


def _update_product(source_id: str, product_key: str, **fields: Any) -> None:
    mapping = {k: str(v) for k, v in fields.items()}
    mapping["updated_at"] = str(time.time())
    _redis().hset(_product_redis_key(source_id, product_key), mapping=mapping)


def set_product_status(source_id: str, product_key: str, status: str, **extra: Any) -> None:
    if status not in PRODUCT_STATUSES:
        raise ValueError(f"invalid product status: {status}")
    client = _redis()
    _update_product(source_id, product_key, status=status, **extra)
    pid = _product_id(source_id, product_key)
    if status == "pending":
        client.zadd(PRODUCT_PENDING_KEY, {pid: time.time()})
    else:
        client.zrem(PRODUCT_PENDING_KEY, pid)
    if status == "skipped":
        client.zadd(PRODUCT_DLQ_KEY, {pid: time.time()})


def _apply_status(product: dict[str, Any], status: str, **extra: Any) -> bool:
    """레코드에 source_id·product_key가 있으면 상태를 갱신하고 True를 반환한다."""
    source_id = product.get("source_id", "")
    product_key = product.get("product_key", "")
    if not source_id or not product_key:
        return False
    set_product_status(source_id, product_key, status, **extra)
    return True


def mark_product_running(product_id: str) -> bool:
    product = get_product_by_id(product_id)
    if not product or product.get("status") not in RETRYABLE_STATUSES:
        return False
    _redis().zrem(PRODUCT_PENDING_KEY, product_id)
    _update_product(
        product["source_id"],
        product["product_key"],
        status="running",
        last_run_at=int(time.time()),
        last_error="",
        last_error_code="",
    )
    return True


def mark_product_failed(product_id: str, *, code: str, message: str) -> None:
    """실패를 기록한다. 시도 횟수가 한도를 넘으면 skipped로 포기하고, 아니면 재시도를 예약한다."""
    product = get_product_by_id(product_id) or {}
    attempts = int(product.get("attempts") or 0) + 1
    give_up = attempts >= settings.BOT_MAX_ATTEMPTS

    applied = _apply_status(
        product,
        "skipped" if give_up else "failed",
        attempts=attempts,
        last_error=message,
        last_error_code=code,
    )
    if applied and not give_up:
        retry_at = time.time() + attempts * RETRY_BACKOFF_SEC
        _redis().zadd(PRODUCT_PENDING_KEY, {product_id: retry_at})


def mark_product_deferred(product_id: str, *, code: str, message: str) -> None:
    """일시적인 이유(한도·서킷)로 미뤄 두고 일정 시간 뒤 다시 시도하게 한다."""
    product = get_product_by_id(product_id) or {}
    if _apply_status(product, "deferred", last_error=message, last_error_code=code):
        retry_at = time.time() + settings.BOT_SEED_DEFER_SEC
        _redis().zadd(PRODUCT_PENDING_KEY, {product_id: retry_at})


def mark_product_skipped(product_id: str, *, code: str, message: str) -> None:
    """위키에 부적합하다고 판단해 더 시도하지 않는다."""
    product = get_product_by_id(product_id) or {}
    _apply_status(product, "skipped", last_error=message, last_error_code=code)


def mark_product_draft_ready(product_id: str, draft_id: str) -> None:
    """초안 생성 완료로 표시하고, 같은 제목이 다시 초안화되지 않게 등록한다."""
    product = get_product_by_id(product_id) or {}
    applied = _apply_status(
        product,
        "draft_ready",
        draft_id=draft_id,
        last_error="",
        last_error_code="",
    )
    if applied and (page_title := product.get("page_title") or ""):
        _mark_title_drafted(page_title, draft_id)


def requeue_product(product_id: str) -> bool:
    product = get_product_by_id(product_id)
    if not product:
        return False
    set_product_status(
        product["source_id"],
        product["product_key"],
        "pending",
        attempts=0,
        last_error="",
        last_error_code="",
        draft_id="",
    )
    page_title = product.get("page_title") or ""
    if page_title:
        _unmark_title_drafted(page_title)
    return True


def dequeue_next_product() -> str | None:
    """지금 처리할 수 있는 제품 후보 하나를 고른다. 사라진 항목은 큐에서 정리한다."""
    client = _redis()
    candidates = client.zrangebyscore(
        PRODUCT_PENDING_KEY, "-inf", time.time(), start=0, num=DEQUEUE_SCAN_SIZE
    )
    for product_id in candidates:
        product = get_product_by_id(product_id)
        if not product:
            client.zrem(PRODUCT_PENDING_KEY, product_id)
            continue
        if product.get("status") in RETRYABLE_STATUSES:
            return product_id
    return None


def list_products(*, status: str | None = None, limit: int = 200) -> list[dict[str, Any]]:
    """저장된 제품 후보를 상태·제목 순으로 정렬해 반환한다."""
    client = _redis()
    items: list[dict[str, Any]] = []
    for key in client.keys(f"{PRODUCT_KEY_PREFIX}*"):
        product = _decode_product(client.hgetall(key))
        if status and product.get("status") != status:
            continue
        items.append(product)
    items.sort(key=lambda p: (p.get("status", ""), p.get("page_title", "")))
    return items[:limit]


def recover_stale_running_products(*, stale_sec: int = 900) -> int:
    """running 상태로 멈춘 지 오래된 제품을 다시 pending으로 돌린다."""
    cutoff = time.time() - stale_sec
    recovered = 0
    for product in list_products(status="running", limit=500):
        last_run = int(product.get("last_run_at") or 0)
        if last_run and last_run < cutoff:
            requeue_product(product["product_id"])
            recovered += 1
    return recovered


def product_queue_stats() -> dict[str, Any]:
    """상태별 제품 수와 큐 깊이를 반환한다."""
    products = list_products(limit=1000)
    by_status: dict[str, int] = {}
    for product in products:
        status = product.get("status", "unknown")
        by_status[status] = by_status.get(status, 0) + 1

    client = _redis()
    return {
        "pending_queue_depth": client.zcard(PRODUCT_PENDING_KEY),
        "dlq_depth": client.zcard(PRODUCT_DLQ_KEY),
        "by_status": by_status,
        "total_products": len(products),
    }

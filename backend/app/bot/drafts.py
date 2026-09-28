"""운영자 전용 봇 초안 Redis 저장소."""

from __future__ import annotations

import json
import secrets
import time
from typing import Any

import redis

from app.core.config import settings

DRAFT_KEY_PREFIX = "ai_extension:bot_draft:"
DRAFT_INDEX_KEY = "ai_extension:bot_drafts:index"
DRAFT_STATUS_PREFIX = "ai_extension:bot_drafts:status:"


def _redis() -> redis.Redis:
    return redis.from_url(settings.CELERY_RESULT_BACKEND, decode_responses=True)


def _now() -> float:
    return time.time()


def _draft_key(draft_id: str) -> str:
    return f"{DRAFT_KEY_PREFIX}{draft_id}"


def _ttl() -> int:
    return settings.BOT_DRAFT_TTL_SEC


def compute_field_coverage(fields: dict, templatedata: dict | None) -> dict[str, Any]:
    """필수·권장 필드 채움 비율을 계산한다."""
    if not templatedata or not templatedata.get("params"):
        filled = sum(1 for v in (fields or {}).values() if str(v).strip())
        total = max(len(fields or {}), 1)
        return {
            "required_filled": filled,
            "required_total": total,
            "coverage_pct": round(100 * filled / total, 1),
        }

    required: list[str] = []
    suggested: list[str] = []
    for name, spec in templatedata["params"].items():
        if spec.get("required"):
            required.append(name)
        elif spec.get("suggested"):
            suggested.append(name)

    filled_required = sum(
        1
        for name in required
        if any(
            str(fields.get(c, "")).strip()
            for c in [name, *((templatedata["params"].get(name) or {}).get("aliases") or [])]
        )
    )
    filled_suggested = sum(
        1
        for name in suggested
        if any(
            str(fields.get(c, "")).strip()
            for c in [name, *((templatedata["params"].get(name) or {}).get("aliases") or [])]
        )
    )
    req_total = len(required) or 1
    sug_total = len(suggested) or 1
    req_pct = round(100 * filled_required / req_total, 1)
    sug_pct = round(100 * filled_suggested / sug_total, 1)
    return {
        "required_filled": filled_required,
        "required_total": len(required),
        "suggested_filled": filled_suggested,
        "suggested_total": len(suggested),
        "coverage_pct": round((req_pct + sug_pct) / 2, 1) if suggested else req_pct,
    }


def save_bot_draft(
    *,
    product_id: str,
    source_id: str,
    page_title: str,
    template_name: str,
    fields: dict,
    body_wikitext: str,
    source_url: str,
    source_text: str,
    templatedata: dict | None,
    source_title: str = "",
) -> dict[str, Any]:
    draft_id = secrets.token_urlsafe(12)
    now = _now()
    coverage = compute_field_coverage(fields, templatedata)
    record = {
        "draft_id": draft_id,
        "product_id": product_id,
        "seed_id": product_id,
        "source_id": source_id,
        "page_title": page_title,
        "template_name": template_name,
        "source_title": source_title or page_title,
        "fields": fields,
        "body_wikitext": body_wikitext,
        "source_url": source_url,
        "source_text_preview": (source_text or "")[:500],
        "status": "pending_review",
        "coverage": coverage,
        "created_at": now,
        "updated_at": now,
        "published_at": 0,
        "published_url": "",
        "reject_reason": "",
    }
    client = _redis()
    ttl = _ttl()
    client.setex(_draft_key(draft_id), ttl, json.dumps(record, ensure_ascii=False))
    client.zadd(DRAFT_INDEX_KEY, {draft_id: now})
    client.expire(DRAFT_INDEX_KEY, ttl)
    client.sadd(f"{DRAFT_STATUS_PREFIX}pending_review", draft_id)
    client.expire(f"{DRAFT_STATUS_PREFIX}pending_review", ttl)
    return record


def get_bot_draft(draft_id: str) -> dict[str, Any] | None:
    raw = _redis().get(_draft_key(draft_id))
    return json.loads(raw) if raw else None


def _move_status(draft_id: str, old_status: str, new_status: str) -> None:
    client = _redis()
    if old_status:
        client.srem(f"{DRAFT_STATUS_PREFIX}{old_status}", draft_id)
    client.sadd(f"{DRAFT_STATUS_PREFIX}{new_status}", draft_id)
    client.expire(f"{DRAFT_STATUS_PREFIX}{new_status}", _ttl())


def update_bot_draft(draft_id: str, **fields: Any) -> dict[str, Any] | None:
    draft = get_bot_draft(draft_id)
    if not draft:
        return None
    old_status = draft.get("status", "")
    draft.update(fields)
    draft["updated_at"] = _now()
    client = _redis()
    client.setex(_draft_key(draft_id), _ttl(), json.dumps(draft, ensure_ascii=False))
    new_status = draft.get("status", "")
    if new_status != old_status:
        _move_status(draft_id, old_status, new_status)
    return draft


def list_bot_drafts(*, status: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
    client = _redis()
    if status:
        draft_ids = list(client.smembers(f"{DRAFT_STATUS_PREFIX}{status}"))[:limit]
    else:
        draft_ids = client.zrevrange(DRAFT_INDEX_KEY, 0, limit - 1)
    items: list[dict[str, Any]] = []
    for draft_id in draft_ids:
        draft = get_bot_draft(draft_id)
        if draft:
            items.append(bot_draft_list_item(draft))
    return items


def bot_draft_list_item(draft: dict) -> dict[str, Any]:
    coverage = draft.get("coverage") or {}
    return {
        "draft_id": draft["draft_id"],
        "seed_id": draft.get("seed_id", ""),
        "source_id": draft.get("source_id", ""),
        "page_title": draft.get("page_title", ""),
        "template_name": draft.get("template_name", ""),
        "source_url": draft.get("source_url", ""),
        "status": draft.get("status", ""),
        "coverage_pct": coverage.get("coverage_pct", 0),
        "created_at": draft.get("created_at"),
        "updated_at": draft.get("updated_at"),
    }


def bot_draft_detail(draft: dict) -> dict[str, Any]:
    item = bot_draft_list_item(draft)
    item.update(
        {
            "fields": draft.get("fields") or {},
            "body_wikitext": draft.get("body_wikitext") or "",
            "source_text_preview": draft.get("source_text_preview") or "",
            "coverage": draft.get("coverage") or {},
            "published_url": draft.get("published_url") or "",
            "reject_reason": draft.get("reject_reason") or "",
        }
    )
    return item


def reject_bot_draft(draft_id: str, reason: str = "") -> dict[str, Any] | None:
    draft = get_bot_draft(draft_id)
    if not draft:
        return None
    result = update_bot_draft(
        draft_id,
        status="rejected",
        reject_reason=reason,
    )
    product_id = draft.get("product_id") or draft.get("seed_id")
    if product_id:
        from app.bot.products import requeue_product

        requeue_product(product_id)
    return result


def requeue_products_for_rejected_drafts(*, limit: int = 500) -> int:
    """거절됐거나 없어진 초안에 묶인 draft_ready 제품을 다시 pending으로 돌린다."""
    from app.bot.products import list_products, requeue_product

    requeued = 0
    for product in list_products(status="draft_ready", limit=limit):
        draft_id = product.get("draft_id") or ""
        linked = get_bot_draft(draft_id) if draft_id else None
        if not linked or linked.get("status") == "rejected":
            if requeue_product(product["product_id"]):
                requeued += 1
    return requeued


def reject_all_pending_bot_drafts(*, reason: str = "", limit: int = 500) -> int:
    """검토 대기 중인 모든 봇 초안을 거절한다. 거절된 건수를 반환한다."""
    client = _redis()
    draft_ids = list(client.smembers(f"{DRAFT_STATUS_PREFIX}pending_review"))[:limit]
    rejected = 0
    for draft_id in draft_ids:
        if reject_bot_draft(draft_id, reason):
            rejected += 1
    return rejected


def mark_bot_draft_published(draft_id: str, *, url: str) -> dict[str, Any] | None:
    return update_bot_draft(
        draft_id,
        status="published",
        published_at=_now(),
        published_url=url,
    )


def bot_draft_stats() -> dict[str, int]:
    client = _redis()
    return {
        "pending_review": client.scard(f"{DRAFT_STATUS_PREFIX}pending_review"),
        "published": client.scard(f"{DRAFT_STATUS_PREFIX}published"),
        "rejected": client.scard(f"{DRAFT_STATUS_PREFIX}rejected"),
    }

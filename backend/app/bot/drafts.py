"""운영자 검토용 봇 초안 저장소 (Redis JSON 레코드 + 상태별 집합)."""

from __future__ import annotations

import secrets
import time
from typing import Any

from app.core import keys
from app.core.config import settings
from app.core.redis import get_redis
from app.storage.common import dump_json, load_json

STATUS_PENDING_REVIEW = "pending_review"
STATUS_PUBLISHED = "published"
STATUS_REJECTED = "rejected"


def _ttl() -> int:
    return settings.BOT_DRAFT_TTL_SEC


def _filled(fields: dict, name: str, aliases: list[str]) -> bool:
    return any(str(fields.get(candidate, "")).strip() for candidate in (name, *aliases))


def compute_field_coverage(fields: dict, templatedata: dict | None) -> dict[str, Any]:
    """TemplateData의 필수·권장 필드 채움 비율을 계산한다."""
    fields = fields or {}
    params = (templatedata or {}).get("params") or {}
    if not params:
        filled = sum(1 for v in fields.values() if str(v).strip())
        total = max(len(fields), 1)
        return {
            "required_filled": filled,
            "required_total": total,
            "coverage_pct": round(100 * filled / total, 1),
        }

    required = [n for n, spec in params.items() if spec.get("required")]
    suggested = [
        n for n, spec in params.items() if spec.get("suggested") and not spec.get("required")
    ]

    def count(names: list[str]) -> int:
        return sum(1 for n in names if _filled(fields, n, params[n].get("aliases") or []))

    filled_required, filled_suggested = count(required), count(suggested)
    req_pct = round(100 * filled_required / (len(required) or 1), 1)
    sug_pct = round(100 * filled_suggested / (len(suggested) or 1), 1)
    return {
        "required_filled": filled_required,
        "required_total": len(required),
        "suggested_filled": filled_suggested,
        "suggested_total": len(suggested),
        "coverage_pct": round((req_pct + sug_pct) / 2, 1) if suggested else req_pct,
    }


def _write(record: dict) -> None:
    get_redis().setex(keys.bot_draft(record["draft_id"]), _ttl(), dump_json(record))


def _set_status_index(draft_id: str, old_status: str, new_status: str) -> None:
    client = get_redis()
    if old_status:
        client.srem(keys.bot_drafts_by_status(old_status), draft_id)
    client.sadd(keys.bot_drafts_by_status(new_status), draft_id)
    client.expire(keys.bot_drafts_by_status(new_status), _ttl())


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
    now = time.time()
    record = {
        "draft_id": draft_id,
        "product_id": product_id,
        "source_id": source_id,
        "page_title": page_title,
        "template_name": template_name,
        "source_title": source_title or page_title,
        "fields": fields,
        "body_wikitext": body_wikitext,
        "source_url": source_url,
        "source_text_preview": (source_text or "")[:500],
        "status": STATUS_PENDING_REVIEW,
        "coverage": compute_field_coverage(fields, templatedata),
        "created_at": now,
        "updated_at": now,
        "published_at": 0,
        "published_url": "",
        "reject_reason": "",
    }
    _write(record)
    client = get_redis()
    client.zadd(keys.BOT_DRAFTS_INDEX, {draft_id: now})
    client.expire(keys.BOT_DRAFTS_INDEX, _ttl())
    _set_status_index(draft_id, "", STATUS_PENDING_REVIEW)
    return record


def get_bot_draft(draft_id: str) -> dict[str, Any] | None:
    return load_json(get_redis(), keys.bot_draft(draft_id))


def update_bot_draft(draft_id: str, **fields: Any) -> dict[str, Any] | None:
    draft = get_bot_draft(draft_id)
    if not draft:
        return None
    old_status = draft.get("status", "")
    draft.update(fields, updated_at=time.time())
    _write(draft)
    if draft.get("status", "") != old_status:
        _set_status_index(draft_id, old_status, draft["status"])
    return draft


def list_bot_drafts(*, status: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
    client = get_redis()
    if status:
        draft_ids = list(client.smembers(keys.bot_drafts_by_status(status)))[:limit]
    else:
        draft_ids = client.zrevrange(keys.BOT_DRAFTS_INDEX, 0, limit - 1)
    drafts = (get_bot_draft(draft_id) for draft_id in draft_ids)
    items = [bot_draft_list_item(draft) for draft in drafts if draft]
    return sorted(items, key=lambda item: item.get("created_at") or 0, reverse=True)


def bot_draft_list_item(draft: dict) -> dict[str, Any]:
    return {
        "draft_id": draft["draft_id"],
        "product_id": draft.get("product_id", ""),
        "source_id": draft.get("source_id", ""),
        "page_title": draft.get("page_title", ""),
        "template_name": draft.get("template_name", ""),
        "source_url": draft.get("source_url", ""),
        "status": draft.get("status", ""),
        "coverage_pct": (draft.get("coverage") or {}).get("coverage_pct", 0),
        "created_at": draft.get("created_at"),
        "updated_at": draft.get("updated_at"),
    }


def bot_draft_detail(draft: dict) -> dict[str, Any]:
    return {
        **bot_draft_list_item(draft),
        "fields": draft.get("fields") or {},
        "body_wikitext": draft.get("body_wikitext") or "",
        "source_text_preview": draft.get("source_text_preview") or "",
        "coverage": draft.get("coverage") or {},
        "published_url": draft.get("published_url") or "",
        "reject_reason": draft.get("reject_reason") or "",
    }


def mark_bot_draft_rejected(draft_id: str, reason: str = "") -> dict[str, Any] | None:
    return update_bot_draft(draft_id, status=STATUS_REJECTED, reject_reason=reason)


def mark_bot_draft_published(draft_id: str, *, url: str) -> dict[str, Any] | None:
    return update_bot_draft(
        draft_id, status=STATUS_PUBLISHED, published_at=time.time(), published_url=url
    )


def pending_review_draft_ids(*, limit: int = 500) -> list[str]:
    return list(get_redis().smembers(keys.bot_drafts_by_status(STATUS_PENDING_REVIEW)))[:limit]


def bot_draft_stats() -> dict[str, int]:
    client = get_redis()
    return {
        status: client.scard(keys.bot_drafts_by_status(status))
        for status in (STATUS_PENDING_REVIEW, STATUS_PUBLISHED, STATUS_REJECTED)
    }

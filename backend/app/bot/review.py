"""봇 초안 검토 — 운영자의 승인(위키 게시)·거절·재수집과 봇 상태 요약."""

from __future__ import annotations

from typing import Any

from app.bot import drafts, products
from app.bot.circuit import circuit_status, is_bulk_mode
from app.bot.sources import source_queue_stats
from app.content.wikitext import generate_wikitext
from app.integrations.mediawiki import (
    find_representative_image_param,
    get_template_data,
    publish_new_page,
    upload_representative_image,
)
from app.storage.usage import get_bot_ingest_calls_summary


def publish_draft(
    draft: dict,
    *,
    wiki_cookies: dict,
    wiki_username: str,
    representative_image: dict | None = None,
) -> dict:
    """승인된 초안을 운영자 권한으로 위키에 저장한다.

    대표 이미지가 있고 틀의 사진 필드가 비어 있으면 업로드해 채운다.
    """
    fields = dict(draft.get("fields") or {})
    template_name = draft["template_name"]
    page_title = draft["page_title"]
    task_id = f"bot-approve-{draft['draft_id']}"

    if representative_image:
        image_param = find_representative_image_param(get_template_data(template_name))
        if not str(fields.get(image_param) or "").strip():
            uploaded = upload_representative_image(
                representative_image,
                page_title=page_title,
                task_id=task_id,
                wiki_cookies=wiki_cookies,
                wiki_username=wiki_username,
            )
            if uploaded:
                fields[image_param] = uploaded

    result = publish_new_page(
        page_title,
        generate_wikitext(template_name, fields, draft.get("body_wikitext") or ""),
        summary_action="AI 자동 생성",
        task_id=task_id,
        wiki_cookies=wiki_cookies,
        wiki_username=wiki_username,
    )
    if result.get("saved"):
        drafts.mark_bot_draft_published(draft["draft_id"], url=result.get("url", ""))
    return result


def reject_draft(draft_id: str, reason: str = "") -> dict | None:
    """초안을 거절하고, 연결된 제품을 다시 수집 대기열에 넣는다."""
    draft = drafts.mark_bot_draft_rejected(draft_id, reason)
    if draft and (product_id := draft.get("product_id")):
        products.requeue_product(product_id)
    return draft


def reject_all_pending(*, reason: str = "") -> int:
    return sum(
        1 for draft_id in drafts.pending_review_draft_ids() if reject_draft(draft_id, reason)
    )


def requeue_products_for_rejected_drafts(*, limit: int = 500) -> int:
    """거절됐거나 사라진 초안에 묶인 draft_ready 제품을 다시 pending으로 돌린다."""
    requeued = 0
    for product in products.list_products(status=products.STATUS_DRAFT_READY, limit=limit):
        draft_id = product.get("draft_id") or ""
        linked = drafts.get_bot_draft(draft_id) if draft_id else None
        if (
            not linked or linked.get("status") == drafts.STATUS_REJECTED
        ) and products.requeue_product(product["product_id"]):
            requeued += 1
    return requeued


def recollect(draft: dict) -> bool:
    """초안을 거절 처리하고 연결된 제품을 재수집 대기열에 넣는다."""
    product_id = draft.get("product_id")
    if not product_id or not products.requeue_product(product_id):
        return False
    drafts.mark_bot_draft_rejected(draft["draft_id"], "재수집 요청")
    return True


def bot_status() -> dict[str, Any]:
    """운영자 패널용 봇 상태 — 오늘 호출량·서킷·초안·source·제품 대기열."""
    return {
        **get_bot_ingest_calls_summary(),
        "bulk_mode": is_bulk_mode(),
        "circuits": circuit_status(),
        "drafts": drafts.bot_draft_stats(),
        "sources": source_queue_stats(),
        "products": products.product_queue_stats(),
    }

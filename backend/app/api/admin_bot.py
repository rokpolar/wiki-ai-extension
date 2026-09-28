"""부품 수집 봇 운영자 엔드포인트 — 수집 상태, 초안 검토(승인·거절·재수집), 시드 동기화.

bot 패키지는 무거워서 임포트 비용이 크므로, 각 핸들러 안에서 지연 임포트한다.

라우트 등록 순서에 주의: `/admin/bot-drafts/status`·`/items` 는 `/{draft_id}` 보다
먼저 선언해야 리터럴 경로로 매칭된다.
"""

from fastapi import APIRouter, Depends, File, UploadFile

from app.api.responses import error_response, serve_html
from app.api.uploads import read_representative_image
from app.schemas import BotDraftDetail, BotDraftListItem, BotDraftRejectRequest, BotIngestStatus
from app.services.auth import require_queue_admin
from app.storage.usage import get_bot_ingest_stats

router = APIRouter()

MAX_BOT_DRAFTS = 200
BOT_DRAFT_NOT_FOUND = ("BOT_DRAFT_NOT_FOUND", "봇 초안을 찾을 수 없습니다.")


@router.get("/admin/bot-drafts")
async def serve_admin_bot_drafts_ui():
    """운영자용 봇 초안 검토 UI HTML을 제공한다."""
    return serve_html("test_index.html")


@router.get("/admin/bot-drafts/status", response_model=BotIngestStatus)
async def admin_bot_ingest_status(_session: dict = Depends(require_queue_admin)):
    """봇 ingest 일일 한도·큐·서킷 상태를 반환한다."""
    from app.bot.tasks import is_bulk_mode

    stats = get_bot_ingest_stats()
    stats["bulk_mode"] = is_bulk_mode()
    return BotIngestStatus(**stats)


@router.post("/admin/bot/start")
async def admin_bot_start(_session: dict = Depends(require_queue_admin)):
    """대량 수집 모드를 켠다 — manifest를 재동기화하고 Beat이 연속으로 product를 enqueue하게 한다."""
    from app.bot.drafts import requeue_products_for_rejected_drafts
    from app.bot.sources import sync_manifest_to_redis
    from app.bot.tasks import set_bulk_mode

    added = sync_manifest_to_redis(force=True)
    requeued = requeue_products_for_rejected_drafts()
    set_bulk_mode(True)
    return {
        "ok": True,
        "bulk_mode": True,
        "added_sources": added,
        "requeued_products": requeued,
    }


@router.post("/admin/bot/stop")
async def admin_bot_stop(_session: dict = Depends(require_queue_admin)):
    """대량 수집 모드를 끈다 — Beat은 평소처럼 2분마다 1건씩만 처리한다."""
    from app.bot.tasks import set_bulk_mode

    set_bulk_mode(False)
    return {"ok": True, "bulk_mode": False}


@router.get("/admin/bot-drafts/items", response_model=list[BotDraftListItem])
async def admin_list_bot_drafts(
    _session: dict = Depends(require_queue_admin),
    status: str | None = None,
    limit: int = 100,
):
    """운영자 전용 봇 초안 목록."""
    from app.bot.drafts import list_bot_drafts

    drafts = list_bot_drafts(status=status, limit=min(limit, MAX_BOT_DRAFTS))
    return [BotDraftListItem(**item) for item in drafts]


@router.get("/admin/bot-drafts/{draft_id}", response_model=BotDraftDetail)
async def admin_get_bot_draft(draft_id: str, _session: dict = Depends(require_queue_admin)):
    """봇 초안 상세."""
    from app.bot.drafts import bot_draft_detail, get_bot_draft

    draft = get_bot_draft(draft_id)
    if not draft:
        return error_response(404, *BOT_DRAFT_NOT_FOUND)
    return BotDraftDetail(**bot_draft_detail(draft))


@router.post("/admin/bot-drafts/{draft_id}/approve")
async def admin_approve_bot_draft(
    draft_id: str,
    session: dict = Depends(require_queue_admin),
    representative_image: UploadFile | None = File(None),
):
    """봇 초안을 승인해 위키에 publish한다."""
    from app.bot.drafts import get_bot_draft, mark_bot_draft_published
    from app.bot.tasks import publish_bot_draft_to_wiki

    representative_data, rep_code, rep_message = await read_representative_image(
        representative_image
    )
    if rep_code:
        return error_response(400, rep_code, rep_message)

    draft = get_bot_draft(draft_id)
    if not draft:
        return error_response(404, *BOT_DRAFT_NOT_FOUND)
    if draft.get("status") != "pending_review":
        return error_response(
            400, "BOT_DRAFT_NOT_REVIEWABLE", "검토 대기 상태의 초안만 승인할 수 있습니다."
        )

    try:
        result = publish_bot_draft_to_wiki(
            draft,
            wiki_cookies=session.get("wiki_cookies") or {},
            wiki_username=session.get("username") or "",
            task_id=f"bot-approve-{draft_id}",
            representative_image=representative_data,
        )
    except Exception as exc:
        return error_response(500, "WIKI_PUBLISH_FAILED", str(exc))

    mark_bot_draft_published(draft_id, url=result.get("url", ""))
    return {
        "ok": True,
        "draft_id": draft_id,
        "page_title": result.get("page_title"),
        "url": result.get("url"),
    }


@router.post("/admin/bot-drafts/{draft_id}/reject")
async def admin_reject_bot_draft(
    draft_id: str,
    body: BotDraftRejectRequest,
    _session: dict = Depends(require_queue_admin),
):
    """봇 초안을 거절한다."""
    from app.bot.drafts import get_bot_draft, reject_bot_draft

    if not get_bot_draft(draft_id):
        return error_response(404, *BOT_DRAFT_NOT_FOUND)
    reject_bot_draft(draft_id, body.reason)
    return {"ok": True, "draft_id": draft_id}


@router.post("/admin/bot-drafts/reject-all")
async def admin_reject_all_bot_drafts(
    body: BotDraftRejectRequest,
    _session: dict = Depends(require_queue_admin),
):
    """검토 대기 중인 봇 초안을 모두 거절한다."""
    from app.bot.drafts import reject_all_pending_bot_drafts

    rejected = reject_all_pending_bot_drafts(reason=body.reason or "전체 삭제")
    return {"ok": True, "rejected": rejected}


@router.post("/admin/bot-drafts/{draft_id}/recollect")
async def admin_recollect_bot_draft(draft_id: str, _session: dict = Depends(require_queue_admin)):
    """시드를 pending으로 되돌려 재수집을 예약한다."""
    from app.bot.drafts import get_bot_draft, reject_bot_draft
    from app.bot.tasks import recollect_seed_for_draft

    draft = get_bot_draft(draft_id)
    if not draft:
        return error_response(404, *BOT_DRAFT_NOT_FOUND)
    if not recollect_seed_for_draft(draft):
        return error_response(400, "SEED_NOT_FOUND", "연결된 시드를 찾을 수 없습니다.")
    reject_bot_draft(draft_id, "재수집 요청")
    return {"ok": True, "draft_id": draft_id, "seed_id": draft.get("seed_id")}


@router.post("/admin/bot-seeds/sync")
async def admin_sync_bot_seeds(_session: dict = Depends(require_queue_admin)):
    """manifest 시드를 Redis에 동기화한다."""
    from app.bot.sources import sync_manifest_to_redis

    return {"ok": True, "added": sync_manifest_to_redis(force=True)}

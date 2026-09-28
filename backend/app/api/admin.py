"""운영자 API — 실패 대기열, 대시보드(통계·작업 기록·로그), 부품 수집 봇."""

from __future__ import annotations

from fastapi import APIRouter, Depends, File, UploadFile

from app.api.uploads import read_images
from app.bot import drafts as bot_drafts
from app.bot import review
from app.bot.circuit import set_bulk_mode
from app.bot.sources import sync_manifest_to_redis
from app.core.errors import ApiError
from app.schemas import (
    AdminDashboardStats,
    AdminJobListResponse,
    AdminLogListResponse,
    AdminQueueJobInfo,
    BotDraftDetail,
    BotDraftListItem,
    BotDraftRejectRequest,
    BotIngestStatus,
    GenerateResponse,
)
from app.services.auth import require_admin
from app.services.jobs import retry_job
from app.storage.admin_logs import list_admin_logs
from app.storage.common import MAX_PAGE_SIZE
from app.storage.jobs import (
    admin_job_view,
    delete_job,
    get_job,
    list_failed_jobs,
    list_jobs_for_admin,
)
from app.storage.usage import get_dashboard_stats

router = APIRouter(prefix="/api/admin", tags=["admin"], dependencies=[Depends(require_admin)])

MAX_QUEUE_JOBS = 200
MAX_BOT_DRAFTS = 200


def _not_found(code: str, message: str) -> ApiError:
    return ApiError(404, code, message)


# ─── 실패 대기열 ───────────────────────────────────────────────────────────


@router.get("/queue/jobs", response_model=list[AdminQueueJobInfo])
def list_queue_jobs(limit: int = 100):
    return list_failed_jobs(limit=max(1, min(limit, MAX_QUEUE_JOBS)))


@router.get("/queue/jobs/{queue_id}", response_model=AdminQueueJobInfo)
def get_queue_job(queue_id: str):
    if not (job := get_job(queue_id)):
        raise _not_found("QUEUE_NOT_FOUND", "대기열 작업을 찾을 수 없습니다.")
    return admin_job_view(job)


@router.post("/queue/jobs/{queue_id}/retry", response_model=GenerateResponse)
def retry_queue_job(queue_id: str, session: dict = Depends(require_admin)):
    """실패한 작업을 저장된 입력으로 다시 실행한다 (위키 권한은 재시도한 운영자 것)."""
    return retry_job(queue_id, session)


@router.delete("/queue/jobs/{queue_id}")
def delete_queue_job(queue_id: str):
    if not delete_job(queue_id):
        raise _not_found("QUEUE_NOT_FOUND", "대기열 작업을 찾을 수 없습니다.")
    return {"ok": True, "queue_id": queue_id}


# ─── 대시보드 ──────────────────────────────────────────────────────────────


@router.get("/dashboard/stats", response_model=AdminDashboardStats)
def dashboard_stats(days: int = 30):
    stats = get_dashboard_stats(days=days)
    return {**stats, "bot_ingest": review.bot_status()}


@router.get("/dashboard/jobs", response_model=AdminJobListResponse)
def dashboard_jobs(
    username: str | None = None,
    job_type: str | None = None,
    status: str | None = None,
    from_ts: float | None = None,
    to_ts: float | None = None,
    limit: int = 100,
    offset: int = 0,
):
    limit, offset = max(1, min(limit, MAX_PAGE_SIZE)), max(0, offset)
    items, total = list_jobs_for_admin(
        username=username or None,
        job_type=job_type or None,
        status=status or None,
        from_ts=from_ts,
        to_ts=to_ts,
        limit=limit,
        offset=offset,
    )
    return {"items": items, "total": total, "limit": limit, "offset": offset}


@router.get("/dashboard/logs", response_model=AdminLogListResponse)
def dashboard_logs(
    username: str | None = None,
    level: str | None = None,
    step: str | None = None,
    source: str | None = None,
    from_ts: float | None = None,
    to_ts: float | None = None,
    limit: int = 100,
    offset: int = 0,
):
    limit, offset = max(1, min(limit, MAX_PAGE_SIZE)), max(0, offset)
    items, total = list_admin_logs(
        username=username or None,
        level=level or None,
        step=step or None,
        source=source or None,
        from_ts=from_ts,
        to_ts=to_ts,
        limit=limit,
        offset=offset,
    )
    return {"items": items, "total": total, "limit": limit, "offset": offset}


# ─── 부품 수집 봇 ──────────────────────────────────────────────────────────


def _bot_draft_or_404(draft_id: str) -> dict:
    if not (draft := bot_drafts.get_bot_draft(draft_id)):
        raise _not_found("BOT_DRAFT_NOT_FOUND", "봇 초안을 찾을 수 없습니다.")
    return draft


@router.get("/bot/status", response_model=BotIngestStatus)
def bot_status():
    """일일 한도·서킷·초안·대기열 상태."""
    return review.bot_status()


@router.post("/bot/start")
def bot_start():
    """대량 수집 모드를 켠다 — manifest를 재동기화하고 거절된 초안의 제품을 다시 대기열에 넣는다."""
    added = sync_manifest_to_redis(force=True)
    requeued = review.requeue_products_for_rejected_drafts()
    set_bulk_mode(True)
    return {"ok": True, "bulk_mode": True, "added_sources": added, "requeued_products": requeued}


@router.post("/bot/stop")
def bot_stop():
    """대량 수집 모드를 끈다 — Beat은 평소처럼 주기마다 1건씩만 처리한다."""
    set_bulk_mode(False)
    return {"ok": True, "bulk_mode": False}


@router.post("/bot/sources/sync")
def bot_sync_sources():
    return {"ok": True, "added": sync_manifest_to_redis(force=True)}


@router.get("/bot/drafts", response_model=list[BotDraftListItem])
def bot_list_drafts(status: str | None = None, limit: int = 100):
    return bot_drafts.list_bot_drafts(status=status, limit=max(1, min(limit, MAX_BOT_DRAFTS)))


@router.post("/bot/drafts/reject-all")
def bot_reject_all(body: BotDraftRejectRequest):
    return {"ok": True, "rejected": review.reject_all_pending(reason=body.reason or "전체 삭제")}


@router.get("/bot/drafts/{draft_id}", response_model=BotDraftDetail)
def bot_get_draft(draft_id: str):
    return bot_drafts.bot_draft_detail(_bot_draft_or_404(draft_id))


@router.post("/bot/drafts/{draft_id}/approve")
def bot_approve_draft(
    draft_id: str,
    session: dict = Depends(require_admin),
    representative_image: UploadFile | None = File(None),
):
    """초안을 운영자 권한으로 위키에 게시한다."""
    _, representative = read_images([], representative_image, as_base64=True)
    draft = _bot_draft_or_404(draft_id)
    if draft.get("status") != bot_drafts.STATUS_PENDING_REVIEW:
        raise ApiError(
            400, "BOT_DRAFT_NOT_REVIEWABLE", "검토 대기 상태의 초안만 승인할 수 있습니다."
        )
    result = review.publish_draft(
        draft,
        wiki_cookies=session.get("wiki_cookies") or {},
        wiki_username=session["username"],
        representative_image=representative,
    )
    return {
        "ok": True,
        "draft_id": draft_id,
        "saved": result.get("saved", False),
        "page_title": result.get("page_title"),
        "url": result.get("url"),
    }


@router.post("/bot/drafts/{draft_id}/reject")
def bot_reject_draft(draft_id: str, body: BotDraftRejectRequest):
    _bot_draft_or_404(draft_id)
    review.reject_draft(draft_id, body.reason)
    return {"ok": True, "draft_id": draft_id}


@router.post("/bot/drafts/{draft_id}/recollect")
def bot_recollect_draft(draft_id: str):
    """연결된 제품을 재수집 대기열에 넣고 초안은 거절 처리한다."""
    if not review.recollect(_bot_draft_or_404(draft_id)):
        raise ApiError(400, "PRODUCT_NOT_FOUND", "연결된 제품 후보를 찾을 수 없습니다.")
    return {"ok": True, "draft_id": draft_id}

"""운영자 API — 실패 대기열, 대시보드(통계·작업 기록·로그)."""

from __future__ import annotations

from fastapi import APIRouter, Depends

from app.core.errors import ApiError
from app.schemas import (
    AdminDashboardStats,
    AdminJobListResponse,
    AdminLogListResponse,
    AdminQueueJobInfo,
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
    return get_dashboard_stats(days=days)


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

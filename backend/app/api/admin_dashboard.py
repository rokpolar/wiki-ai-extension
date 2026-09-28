"""운영자 대시보드 엔드포인트 — 사용량 통계, 작업 기록, 운영자 로그.

작업 기록과 로그는 같은 방식으로 필터·페이지네이션한다(`_paged` 참고).
"""

from fastapi import APIRouter, Depends

from app.api.responses import serve_html
from app.schemas import (
    AdminDashboardStats,
    AdminJobListResponse,
    AdminJobRecord,
    AdminLogEntry,
    AdminLogListResponse,
)
from app.services.auth import require_queue_admin
from app.storage.admin_logs import list_admin_logs
from app.storage.job_queue import list_jobs_for_admin
from app.storage.usage import get_dashboard_stats

router = APIRouter()

MAX_PAGE_SIZE = 500


def _paged(limit: int, offset: int) -> tuple[int, int]:
    """요청한 limit/offset을 허용 범위로 맞춘다."""
    return min(limit, MAX_PAGE_SIZE), max(offset, 0)


@router.get("/admin/dashboard")
async def serve_admin_dashboard_ui():
    """운영자용 대시보드 UI HTML을 제공한다."""
    return serve_html("test_index.html")


@router.get("/admin/dashboard/stats", response_model=AdminDashboardStats)
async def admin_dashboard_stats(
    _session: dict = Depends(require_queue_admin),
    days: int = 30,
):
    """OpenRouter 호출량·모델별 사용 통계를 반환한다."""
    return AdminDashboardStats(**get_dashboard_stats(days=days))


@router.get("/admin/dashboard/jobs", response_model=AdminJobListResponse)
async def admin_dashboard_jobs(
    _session: dict = Depends(require_queue_admin),
    username: str | None = None,
    job_type: str | None = None,
    status: str | None = None,
    from_ts: float | None = None,
    to_ts: float | None = None,
    limit: int = 100,
    offset: int = 0,
):
    """문서 생성 작업 기록을 필터·페이지네이션해 반환한다."""
    page_limit, page_offset = _paged(limit, offset)
    items, total = list_jobs_for_admin(
        username=username or None,
        job_type=job_type or None,
        status=status or None,
        from_ts=from_ts,
        to_ts=to_ts,
        limit=page_limit,
        offset=page_offset,
    )
    return AdminJobListResponse(
        items=[AdminJobRecord(**job) for job in items],
        total=total,
        limit=page_limit,
        offset=page_offset,
    )


@router.get("/admin/dashboard/logs", response_model=AdminLogListResponse)
async def admin_dashboard_logs(
    _session: dict = Depends(require_queue_admin),
    username: str | None = None,
    level: str | None = None,
    step: str | None = None,
    source: str | None = None,
    from_ts: float | None = None,
    to_ts: float | None = None,
    limit: int = 100,
    offset: int = 0,
):
    """운영자 로그를 필터·페이지네이션해 반환한다."""
    page_limit, page_offset = _paged(limit, offset)
    items, total = list_admin_logs(
        username=username or None,
        level=level or None,
        step=step or None,
        source=source or None,
        from_ts=from_ts,
        to_ts=to_ts,
        limit=page_limit,
        offset=page_offset,
    )
    return AdminLogListResponse(
        items=[AdminLogEntry(**item) for item in items],
        total=total,
        limit=page_limit,
        offset=page_offset,
    )

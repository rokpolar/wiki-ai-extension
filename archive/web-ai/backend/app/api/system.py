"""서비스 상태·메타 정보 — 헬스 체크, 틀 목록, 문서 검색, 입력 제한, 작업 상태."""

from __future__ import annotations

import redis
from celery.result import AsyncResult
from fastapi import APIRouter, Depends

from app.celery_app import celery_app
from app.core.config import settings
from app.core.errors import ApiError
from app.core.redis import get_redis
from app.integrations.mediawiki import list_page_titles
from app.schemas import HealthResponse, TaskStatusResponse, TemplateInfo
from app.services.auth import require_approved_session
from app.services.task_status import build_task_status
from app.services.templates import list_templates_for_ui
from app.storage.jobs import get_job, get_queue_id_for_task

router = APIRouter(tags=["system"])

MAX_PAGE_TITLES = 100


@router.get("/health", response_model=HealthResponse)
def health_check():
    """Redis 연결을 확인한다 (외부 헬스 체크용, 인증 없음)."""
    try:
        get_redis().ping()
        redis_status = "ok"
    except redis.RedisError:
        # 내부 주소 등이 새지 않도록 오류 상세는 응답에 넣지 않는다
        redis_status = "error"
    return HealthResponse(status="ok" if redis_status == "ok" else "degraded", redis=redis_status)


@router.get("/api/templates", response_model=list[TemplateInfo])
def get_templates(_session: dict = Depends(require_approved_session)):
    """고를 수 있는 위키 틀 목록."""
    return list_templates_for_ui()


@router.get("/api/pages", response_model=list[str])
def list_pages(
    prefix: str = "", limit: int = 50, _session: dict = Depends(require_approved_session)
):
    """접두사로 위키 문서 제목을 찾는다."""
    return list_page_titles(prefix=prefix.strip(), limit=max(1, min(limit, MAX_PAGE_TITLES)))


@router.get("/api/limits")
def get_limits():
    """입력 길이·이미지 수 등 제한값."""
    return {
        "max_text_length": settings.MAX_TEXT_LENGTH,
        "max_append_text_length": settings.MAX_APPEND_TEXT_LENGTH,
        "max_images": settings.MAX_IMAGES,
        "max_image_size_mb": settings.MAX_IMAGE_SIZE_BYTES // (1024 * 1024),
        "dc_max_images": settings.DC_MAX_IMAGES,
    }


@router.get("/api/tasks/{task_id}", response_model=TaskStatusResponse)
def get_task_status(task_id: str, session: dict = Depends(require_approved_session)):
    """Celery 작업의 진행 상태와 로그. 본인 작업(운영자는 전체)만 볼 수 있다."""
    queue_id = get_queue_id_for_task(task_id)
    job = get_job(queue_id) if queue_id else None
    owner = job.get("username") if job else None
    if not session.get("is_admin") and owner != session["username"]:
        raise ApiError(404, "TASK_NOT_FOUND", "작업을 찾을 수 없습니다.")
    return build_task_status(task_id, AsyncResult(task_id, app=celery_app), celery_app)

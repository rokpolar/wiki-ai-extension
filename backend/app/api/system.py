"""서비스 상태·메타 정보 엔드포인트 — 헬스 체크, 틀 목록, 문서 검색, 입력 제한, 작업 상태."""

import redis
from celery.result import AsyncResult
from fastapi import APIRouter

from app.api.responses import serve_html
from app.core.config import settings
from app.integrations.mediawiki import list_page_titles
from app.schemas import ErrorResponse, HealthResponse, TaskStatusResponse, TemplateInfo
from app.services.task_status import build_task_status
from app.services.templates import list_templates_for_ui
from app.worker import celery_app

router = APIRouter()

MAX_PAGE_TITLES = 100


@router.get("/health", response_model=HealthResponse)
async def health_check():
    """Redis 연결과 서비스 상태를 확인하는 헬스 체크 엔드포인트이다."""
    try:
        redis.from_url(settings.CELERY_BROKER_URL, socket_connect_timeout=2).ping()
        redis_status = "ok"
    except redis.RedisError as exc:
        redis_status = f"error: {exc}"

    return HealthResponse(
        status="ok" if redis_status == "ok" else "degraded",
        redis=redis_status,
        mock_mode=settings.is_mediawiki_mock,
        write_mode="user",
    )


@router.get("/")
async def serve_test_ui():
    """문서 생성 테스트 UI HTML을 제공한다."""
    return serve_html("test_index.html")


@router.get("/templates", response_model=list[TemplateInfo])
async def get_templates():
    """사용 가능한 위키 템플릿 목록을 반환한다."""
    return [TemplateInfo(**template) for template in list_templates_for_ui()]


@router.get("/pages")
async def list_pages(prefix: str = "", limit: int = 50):
    """접두사로 위키 페이지 제목 목록을 조회한다."""
    return list_page_titles(prefix=prefix, limit=min(limit, MAX_PAGE_TITLES))


@router.get("/limits")
async def get_limits():
    """입력 길이·이미지 등 API 제한값을 반환한다."""
    return {
        "max_text_length": settings.MAX_TEXT_LENGTH,
        "max_append_text_length": settings.MAX_APPEND_TEXT_LENGTH,
        "max_images": settings.MAX_IMAGES,
        "max_image_size_mb": settings.MAX_IMAGE_SIZE_BYTES // (1024 * 1024),
        "dc_max_images": settings.DC_MAX_IMAGES,
    }


@router.get(
    "/status/{task_id}",
    response_model=TaskStatusResponse,
    responses={404: {"model": ErrorResponse}},
)
async def get_task_status(task_id: str):
    """Celery 작업 ID로 진행 상태와 로그를 조회한다."""
    task_result = AsyncResult(task_id, app=celery_app)
    return TaskStatusResponse(**build_task_status(task_id, task_result, celery_app))

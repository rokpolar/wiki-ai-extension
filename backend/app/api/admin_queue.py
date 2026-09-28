"""운영자용 실패 대기열 엔드포인트 — 실패한 작업 조회·재시도·삭제."""

import redis
from fastapi import APIRouter, Depends

from app.api.dispatch import TASK_BY_TYPE, check_template_allowed, require_openrouter
from app.api.responses import error_response, serve_html
from app.schemas import AdminQueueJobInfo, ErrorResponse, GenerateResponse
from app.services.auth import require_queue_admin
from app.storage.job_queue import (
    admin_job_view,
    celery_kwargs,
    delete_job,
    get_job,
    list_failed_jobs,
    mark_requeued,
)

router = APIRouter()

MAX_QUEUE_JOBS = 200
RETRYABLE_STATUSES = ("failed", "queued")
QUEUE_NOT_FOUND = ("QUEUE_NOT_FOUND", "대기열 작업을 찾을 수 없습니다.")


@router.get("/admin/queue")
async def serve_admin_queue_ui():
    """운영자용 실패 대기열 UI HTML을 제공한다."""
    return serve_html("test_index.html")


@router.get("/admin/queue/jobs", response_model=list[AdminQueueJobInfo])
async def list_admin_queue_jobs(_session: dict = Depends(require_queue_admin), limit: int = 100):
    """운영자용 실패 대기열 작업 목록을 반환한다."""
    return [AdminQueueJobInfo(**job) for job in list_failed_jobs(limit=min(limit, MAX_QUEUE_JOBS))]


@router.get("/admin/queue/jobs/{queue_id}", response_model=AdminQueueJobInfo)
async def get_admin_queue_job(queue_id: str, _session: dict = Depends(require_queue_admin)):
    """운영자용 대기열 작업 한 건의 상세 정보를 반환한다."""
    job = get_job(queue_id)
    if not job:
        return error_response(404, *QUEUE_NOT_FOUND)
    return AdminQueueJobInfo(**admin_job_view(job))


@router.post(
    "/admin/queue/jobs/{queue_id}/retry",
    response_model=GenerateResponse,
    responses={
        404: {"model": ErrorResponse},
        400: {"model": ErrorResponse},
        503: {"model": ErrorResponse},
    },
)
async def retry_admin_queue_job(queue_id: str, session: dict = Depends(require_queue_admin)):
    """운영자가 실패한 대기열 작업을 다시 Celery에 등록한다.

    저장해 둔 입력(payload)을 그대로 쓰고, 위키 자격 정보만 재시도한 운영자 것으로 바꾼다.
    """
    job = get_job(queue_id)
    if not job:
        return error_response(404, *QUEUE_NOT_FOUND)
    if job.get("status") not in RETRYABLE_STATUSES:
        return error_response(400, "QUEUE_NOT_RETRYABLE", "재시도할 수 없는 상태입니다.")

    task_fn = TASK_BY_TYPE.get(job.get("job_type"))
    if not task_fn:
        return error_response(400, "UNKNOWN_JOB_TYPE", "알 수 없는 작업 유형입니다.")
    if err := require_openrouter():
        return err

    payload = dict(job.get("payload") or {})
    if err := check_template_allowed(payload.get("template_name")):
        return err
    payload["wiki_cookies"] = session.get("wiki_cookies", payload.get("wiki_cookies", {}))
    payload["wiki_username"] = session.get("username")

    try:
        task = task_fn.delay(**celery_kwargs(payload))
        mark_requeued(queue_id, task.id)
    except redis.RedisError as exc:
        return error_response(503, "QUEUE_UNAVAILABLE", f"Celery 큐 연결 실패: {exc}")

    return GenerateResponse(
        task_id=task.id,
        queue_id=queue_id,
        message="대기열 작업을 다시 실행합니다.",
    )


@router.delete("/admin/queue/jobs/{queue_id}")
async def delete_admin_queue_job(queue_id: str, _session: dict = Depends(require_queue_admin)):
    """운영자가 대기열 작업을 삭제한다."""
    if not delete_job(queue_id):
        return error_response(404, *QUEUE_NOT_FOUND)
    return {"ok": True, "queue_id": queue_id}

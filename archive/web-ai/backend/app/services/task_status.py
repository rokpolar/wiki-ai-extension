"""Celery 작업 상태 조회 — AsyncResult를 화면에 보여줄 상태·로그·재시도 정보로 바꾼다."""

from __future__ import annotations

from celery.result import AsyncResult

from app.core.config import settings
from app.storage.jobs import get_queue_id_for_task
from app.storage.task_logs import get_task_logs

USER_FAILURE_MESSAGE = "임시저장 버튼을 눌러 보관함에 저장하세요"
_HIDDEN_FAILURE_STEPS = frozenset({"traceback", "error"})


def _format_error(info) -> str | None:
    if info is None:
        return None
    if isinstance(info, dict):
        return info.get("message") or info.get("exc_message") or str(info)
    return str(info)


def _retry_count(task_id: str, task_result: AsyncResult, celery_app) -> int:
    try:
        meta = celery_app.backend.get_task_meta(task_id) or {}
    except Exception:
        meta = {}
    if meta.get("retries") is not None:
        return meta["retries"]
    if isinstance(task_result.info, dict):
        return task_result.info.get("retry_count") or 0
    return 0


def _pending(payload: dict, _task_result: AsyncResult) -> None:
    payload.update(message="큐에 등록됨 — worker가 작업을 가져올 때까지 대기 중", step="pending")


def _started(payload: dict, _task_result: AsyncResult) -> None:
    payload.update(message="worker에서 작업 실행 시작", step="started")


def _progress(payload: dict, task_result: AsyncResult) -> None:
    meta = task_result.info if isinstance(task_result.info, dict) else {}
    payload.update(
        message=meta.get("message") or "처리 중...",
        step=meta.get("step"),
        level=meta.get("level", "info"),
        retry_count=meta.get("retry_count", payload["retry_count"]),
        max_retries=meta.get("max_retries", payload["max_retries"]),
    )
    if meta.get("logs"):
        payload["logs"] = meta["logs"]


def _retry(payload: dict, task_result: AsyncResult) -> None:
    err = _format_error(task_result.info)
    suffix = f" — {err}" if err else ""
    payload.update(
        last_error=err,
        error=err,
        step="retry",
        level="warn",
        message=f"오류로 인해 재시도 대기 중 ({payload['retry_count']}/{payload['max_retries']}){suffix}",
    )
    if not payload["logs"] and err:
        payload["logs"] = [{"ts": "", "level": "error", "message": err, "step": "retry"}]


def _success(payload: dict, task_result: AsyncResult) -> None:
    payload.update(message="작업 완료", step="done", level="success", result=task_result.result)


def _failure(payload: dict, _task_result: AsyncResult) -> None:
    # 사용자에게는 내부 오류 상세 대신 안내 문구만 보여 준다
    payload.update(message=USER_FAILURE_MESSAGE, step="failed", level="error", queue_id=None)
    payload["logs"] = [
        entry
        for entry in payload["logs"]
        if entry.get("step") not in _HIDDEN_FAILURE_STEPS and entry.get("level") != "error"
    ]


_STATE_HANDLERS = {
    "PENDING": _pending,
    "STARTED": _started,
    "PROGRESS": _progress,
    "RETRY": _retry,
    "SUCCESS": _success,
    "FAILURE": _failure,
}


def build_task_status(task_id: str, task_result: AsyncResult, celery_app) -> dict:
    """작업 상태·로그·재시도 정보를 담은 응답 dict를 만든다."""
    payload = {
        "task_id": task_id,
        "queue_id": get_queue_id_for_task(task_id),
        "status": task_result.status,
        "message": None,
        "step": None,
        "level": "info",
        "logs": get_task_logs(task_id),
        "retry_count": _retry_count(task_id, task_result, celery_app),
        "max_retries": settings.OPENROUTER_MAX_RETRIES,
        "last_error": None,
        "error": None,
        "result": None,
    }
    if handler := _STATE_HANDLERS.get(task_result.status):
        handler(payload, task_result)
    return payload

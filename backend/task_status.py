from celery.result import AsyncResult

from job_queue import get_queue_id_for_task
from task_progress import get_task_logs


def _format_error(info) -> str | None:
    """Celery 예외 정보를 사용자용 오류 문자열로 변환한다."""
    if info is None:
        return None
    if isinstance(info, dict):
        return info.get("message") or info.get("exc_message") or str(info)
    return str(info)


def _get_backend_meta(celery_app, task_id: str) -> dict:
    """Celery result backend에서 작업 메타데이터를 읽는다."""
    try:
        return celery_app.backend.get_task_meta(task_id) or {}
    except Exception:
        return {}


def build_task_status(task_id: str, task_result: AsyncResult, celery_app) -> dict:
    """AsyncResult로 작업 상태·로그·재시도 정보 dict를 조립한다."""
    status = task_result.status
    logs = get_task_logs(task_id)
    backend_meta = _get_backend_meta(celery_app, task_id)

    retry_count = backend_meta.get("retries")
    if retry_count is None and isinstance(task_result.info, dict):
        retry_count = task_result.info.get("retry_count")
    if retry_count is None:
        retry_count = 0

    max_retries = 3
    if isinstance(task_result.info, dict) and task_result.info.get("max_retries") is not None:
        max_retries = task_result.info["max_retries"]

    payload = {
        "task_id": task_id,
        "queue_id": get_queue_id_for_task(task_id),
        "status": status,
        "message": None,
        "step": None,
        "level": "info",
        "logs": logs,
        "retry_count": retry_count,
        "max_retries": max_retries,
        "last_error": None,
        "error": None,
        "result": None,
    }

    if status == "PENDING":
        payload["message"] = "큐에 등록됨 — worker가 작업을 가져올 때까지 대기 중"
        payload["step"] = "pending"
    elif status == "STARTED":
        payload["message"] = "worker에서 작업 실행 시작"
        payload["step"] = "started"
    elif status == "PROGRESS":
        meta = task_result.info if isinstance(task_result.info, dict) else {}
        payload["message"] = meta.get("message") or "처리 중..."
        payload["step"] = meta.get("step")
        payload["level"] = meta.get("level", "info")
        if meta.get("logs"):
            payload["logs"] = meta["logs"]
        payload["retry_count"] = meta.get("retry_count", retry_count)
        payload["max_retries"] = meta.get("max_retries", max_retries)
    elif status == "RETRY":
        err = _format_error(task_result.info)
        payload["last_error"] = err
        payload["error"] = err
        payload["step"] = "retry"
        payload["level"] = "warn"
        payload["retry_count"] = retry_count
        payload["message"] = (
            f"오류로 인해 재시도 대기 중 ({retry_count}/{max_retries})"
            + (f" — {err}" if err else "")
        )
        if not logs and err:
            payload["logs"] = [
                {
                    "ts": "",
                    "level": "error",
                    "message": err,
                    "step": "retry",
                }
            ]
    elif status == "SUCCESS":
        payload["message"] = "작업 완료"
        payload["step"] = "done"
        payload["level"] = "success"
        payload["result"] = task_result.result
    elif status == "FAILURE":
        err = _format_error(task_result.info)
        payload["last_error"] = err
        payload["error"] = err
        payload["message"] = (
            f"작업 실패 — {err}. 입력 내용은 대기열에 보관되어 있습니다. "
            "잠시 후 '다시 시도'를 눌러 재실행할 수 있습니다."
            if err else
            "작업 실패. 입력 내용은 대기열에 보관되어 있습니다."
        )
        payload["step"] = "failed"
        payload["level"] = "error"
        traceback = backend_meta.get("traceback")
        if traceback:
            payload["logs"] = logs + [
                {
                    "ts": "",
                    "level": "error",
                    "message": traceback[-2000:],
                    "step": "traceback",
                }
            ]

    return payload

"""작업 상태 응답·진행 로그 테스트."""

from unittest.mock import MagicMock

from app.services.task_status import USER_FAILURE_MESSAGE, build_task_status
from app.storage.task_logs import append_task_log, get_task_logs
from app.tasks.progress import TaskProgress


def _result(status: str, info=None, result=None) -> MagicMock:
    task_result = MagicMock()
    task_result.status = status
    task_result.info = info
    task_result.result = result
    return task_result


def _celery(retries=0) -> MagicMock:
    celery_app = MagicMock()
    celery_app.backend.get_task_meta.return_value = {"retries": retries}
    return celery_app


def test_retry_status_reports_error_and_count():
    payload = build_task_status("tid", _result("RETRY", "HTTPError('429')"), _celery(retries=2))
    assert payload["status"] == "RETRY"
    assert payload["retry_count"] == 2
    assert "429" in payload["last_error"]
    assert "재시도" in payload["message"]
    assert payload["logs"][0]["level"] == "error"


def test_progress_status_uses_task_meta():
    meta = {"message": "AI 호출 중", "step": "ai", "level": "info", "logs": [{"message": "x"}]}
    payload = build_task_status("tid", _result("PROGRESS", meta), _celery())
    assert payload["message"] == "AI 호출 중"
    assert payload["step"] == "ai"
    assert payload["logs"] == [{"message": "x"}]


def test_failure_hides_error_logs():
    append_task_log("tid", "시작", step="start")
    append_task_log("tid", "Traceback...", level="error", step="error")
    payload = build_task_status("tid", _result("FAILURE", ValueError("boom")), _celery())
    assert payload["message"] == USER_FAILURE_MESSAGE
    assert [entry["message"] for entry in payload["logs"]] == ["시작"]


def test_success_returns_result():
    payload = build_task_status("tid", _result("SUCCESS", result={"url": "u"}), _celery())
    assert payload["level"] == "success"
    assert payload["result"] == {"url": "u"}


def test_task_progress_logs_and_updates_state():
    task = MagicMock()
    task.request.id = "task-1"
    task.request.retries = 0
    task.max_retries = 3
    progress = TaskProgress(task, task_label="generate")
    progress.set_context(username="u", job_type="generate")

    progress.log("시작", step="start")

    assert get_task_logs("task-1")[0]["message"] == "[generate] 시작"
    meta = task.update_state.call_args.kwargs["meta"]
    assert meta["step"] == "start"
    assert meta["max_retries"] == 3

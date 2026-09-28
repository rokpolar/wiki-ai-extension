from unittest.mock import MagicMock, patch

import fakeredis

import app.tasks.progress as task_progress
from app.services.task_status import build_task_status

_shared_fake = fakeredis.FakeRedis(decode_responses=True)


@patch.object(task_progress, "_redis_client", lambda: _shared_fake)
def test_append_and_get_task_logs():
    """작업 로그를 Redis에 추가·조회하는지 검증한다."""
    task_id = "test-log-task-001"
    task_progress.append_task_log(task_id, "첫 로그", level="info", step="start")
    task_progress.append_task_log(task_id, "에러 발생", level="error", step="ai")
    logs = task_progress.get_task_logs(task_id)
    assert len(logs) == 2
    assert logs[0]["message"] == "첫 로그"
    assert logs[1]["level"] == "error"


@patch.object(task_progress, "_redis_client", lambda: _shared_fake)
def test_build_task_status_retry():
    """RETRY 상태 작업의 상태 페이로드와 재시도 메시지를 검증한다."""
    task_result = MagicMock()
    task_result.status = "RETRY"
    task_result.info = "HTTPError('429 Too Many Requests')"
    celery_app = MagicMock()
    celery_app.backend.get_task_meta.return_value = {"retries": 2}

    payload = build_task_status("tid", task_result, celery_app)
    assert payload["status"] == "RETRY"
    assert payload["retry_count"] == 2
    assert "429" in (payload["last_error"] or "")
    assert "재시도" in (payload["message"] or "")

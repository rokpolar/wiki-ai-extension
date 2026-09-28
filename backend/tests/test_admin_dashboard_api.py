from unittest.mock import patch

from fastapi.testclient import TestClient

from app.main import app
from app.services.auth import require_queue_admin

client = TestClient(app)


def _as_queue_admin():
    app.dependency_overrides[require_queue_admin] = lambda: {
        "username": "AdminUser",
        "wiki_cookies": {},
    }


def _clear_overrides():
    app.dependency_overrides.pop(require_queue_admin, None)


@patch("app.api.admin_dashboard.get_dashboard_stats")
def test_admin_dashboard_stats_requires_admin(mock_stats):
    """비관리자는 대시보드 통계 API에 접근할 수 없다."""
    mock_stats.return_value = {
        "today": {
            "date": "2026-06-24",
            "calls": 0,
            "success": 0,
            "error": 0,
            "rate_limit": 0,
            "by_model": {},
        },
        "daily": [],
        "bot_ingest": {
            "daily_limit": 600,
            "calls_today": 0,
            "remaining": 600,
            "success": 0,
            "error": 0,
            "skips": {},
            "circuits": {},
            "drafts": {},
            "seeds": {},
        },
    }
    _clear_overrides()
    response = client.get("/admin/dashboard/stats")
    assert response.status_code in (401, 403)
    _as_queue_admin()
    response = client.get("/admin/dashboard/stats")
    assert response.status_code == 200
    _clear_overrides()


@patch("app.api.admin_dashboard.list_jobs_for_admin")
def test_admin_dashboard_jobs_filter(mock_list_jobs):
    """작업 목록 API가 필터 파라미터를 전달하는지 검증한다."""
    mock_list_jobs.return_value = ([], 0)
    _as_queue_admin()
    response = client.get(
        "/admin/dashboard/jobs",
        params={"username": "Alice", "job_type": "generate", "status": "completed"},
    )
    assert response.status_code == 200
    mock_list_jobs.assert_called_once()
    kwargs = mock_list_jobs.call_args.kwargs
    assert kwargs["username"] == "Alice"
    assert kwargs["job_type"] == "generate"
    assert kwargs["status"] == "completed"
    _clear_overrides()


@patch("app.api.admin_dashboard.list_admin_logs")
def test_admin_dashboard_logs_filter(mock_list_logs):
    """로그 목록 API가 필터 파라미터를 전달하는지 검증한다."""
    mock_list_logs.return_value = ([], 0)
    _as_queue_admin()
    response = client.get(
        "/admin/dashboard/logs",
        params={"username": "Bob", "level": "error", "source": "openrouter"},
    )
    assert response.status_code == 200
    mock_list_logs.assert_called_once()
    kwargs = mock_list_logs.call_args.kwargs
    assert kwargs["username"] == "Bob"
    assert kwargs["level"] == "error"
    assert kwargs["source"] == "openrouter"
    _clear_overrides()

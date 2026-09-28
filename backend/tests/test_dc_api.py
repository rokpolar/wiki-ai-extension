from unittest.mock import patch

from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.main import app
from app.services.auth import require_queue_admin

client = TestClient(app)


def _admin_session():
    app.dependency_overrides[require_queue_admin] = lambda: {
        "username": "AdminUser",
        "wiki_cookies": {},
    }


def _clear_overrides():
    app.dependency_overrides.pop(require_queue_admin, None)


def test_dcimport_ui_served():
    """디시 import UI 페이지가 정상 서빙되는지 검증한다."""
    response = client.get("/dcimport")
    assert response.status_code == 200
    assert "AI Extension" in response.text
    assert 'id="app"' in response.text


def test_import_dcinside_rejects_non_admin():
    """일반 사용자(비운영자)는 디시 import API를 호출할 수 없다."""

    def _deny():
        raise HTTPException(status_code=403, detail="대기열 관리 권한이 없습니다.")

    app.dependency_overrides[require_queue_admin] = _deny
    try:
        response = client.post(
            "/import/dcinside",
            json={"url": "https://gall.dcinside.com/mgallery/board/view/?id=sff&no=1"},
        )
        assert response.status_code == 403
    finally:
        _clear_overrides()


def test_import_dcinside_rejects_invalid_url():
    """잘못된 DC URL은 INVALID_DC_URL 오류를 반환하는지 검증한다."""
    _admin_session()
    try:
        response = client.post(
            "/import/dcinside",
            json={"url": "https://example.com/not-dc"},
        )
        assert response.status_code == 400
        assert response.json()["code"] == "INVALID_DC_URL"
    finally:
        _clear_overrides()


@patch("app.api.dispatch.is_queue_admin", return_value=True)
@patch("app.worker.import_dcinside_task.delay")
def test_import_dcinside_queues_task(mock_delay, _mock_admin, monkeypatch):
    """운영자의 유효한 DC import 요청이 Celery 작업을 큐잉하는지 검증한다."""
    monkeypatch.setattr(
        "app.core.config.settings.OPENROUTER_API_KEY", "sk-or-v1-test-key-for-unit-tests"
    )
    mock_delay.return_value.id = "dc-task-id"
    _admin_session()
    try:
        response = client.post(
            "/import/dcinside",
            json={
                "url": "https://gall.dcinside.com/mgallery/board/view/?id=sff&no=1626743",
                "instruction": "표로 정리",
                "template_name": "그래픽카드",
                "page_title": "테스트 문서",
            },
        )
        assert response.status_code == 200
        assert response.json()["task_id"] == "dc-task-id"
        mock_delay.assert_called_once()
    finally:
        _clear_overrides()

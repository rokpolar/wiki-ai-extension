from unittest.mock import patch

from fastapi.testclient import TestClient

from main import app

client = TestClient(app)


def test_dcimport_ui_served():
    """디시 import UI 페이지가 정상 서빙되는지 검증한다."""
    response = client.get("/dcimport")
    assert response.status_code == 200
    assert "AI Extension" in response.text
    assert 'id="app"' in response.text


def test_import_dcinside_rejects_invalid_url():
    """잘못된 DC URL은 INVALID_DC_URL 오류를 반환하는지 검증한다."""
    response = client.post(
        "/import/dcinside",
        json={"url": "https://example.com/not-dc"},
    )
    assert response.status_code == 400
    assert response.json()["code"] == "INVALID_DC_URL"


@patch("main.import_dcinside_task.delay")
def test_import_dcinside_queues_task(mock_delay, monkeypatch):
    """유효한 DC import 요청이 Celery 작업을 큐잉하는지 검증한다."""
    monkeypatch.setattr("main.settings.OPENROUTER_API_KEY", "sk-or-v1-test-key-for-unit-tests")
    mock_delay.return_value.id = "dc-task-id"
    response = client.post(
        "/import/dcinside",
        json={
            "url": "https://gall.dcinside.com/mgallery/board/view/?id=sff&no=1626743",
            "instruction": "표로 정리",
        },
    )
    assert response.status_code == 200
    assert response.json()["task_id"] == "dc-task-id"
    mock_delay.assert_called_once()

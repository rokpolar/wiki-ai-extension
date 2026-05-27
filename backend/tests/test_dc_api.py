from unittest.mock import patch

from fastapi.testclient import TestClient

from main import app

client = TestClient(app)


def test_dcimport_ui_served():
    response = client.get("/dcimport")
    assert response.status_code == 200
    assert "디시인사이드" in response.text


def test_import_dcinside_rejects_invalid_url():
    response = client.post(
        "/import/dcinside",
        json={"url": "https://example.com/not-dc"},
    )
    assert response.status_code == 400
    assert response.json()["code"] == "INVALID_DC_URL"


@patch("main.import_dcinside_task.delay")
def test_import_dcinside_queues_task(mock_delay, monkeypatch):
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

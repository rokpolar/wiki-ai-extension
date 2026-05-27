from unittest.mock import patch

from fastapi.testclient import TestClient

from main import app


client = TestClient(app)


def test_health_endpoint():
    response = client.get("/health")
    assert response.status_code == 200
    data = response.json()
    assert "status" in data
    assert "redis" in data
    assert "mock_mode" in data


def test_templates_endpoint():
    response = client.get("/templates")
    assert response.status_code == 200
    data = response.json()
    assert isinstance(data, list)
    if data:
        assert "name" in data[0]
        assert "source" in data[0]


def test_generate_rejects_empty_text():
    response = client.post(
        "/generate",
        data={"text": "  ", "template_name": "인물정보", "page_title": "테스트"},
    )
    assert response.status_code == 400
    assert response.json()["code"] == "EMPTY_TEXT"


def test_generate_rejects_empty_page_title():
    response = client.post(
        "/generate",
        data={"text": "내용", "template_name": "인물정보", "page_title": "  "},
    )
    assert response.status_code == 400
    assert response.json()["code"] == "EMPTY_PAGE_TITLE"


@patch("main.generate_wiki_doc_task.delay")
def test_generate_queues_task(mock_delay, monkeypatch):
    monkeypatch.setattr("main.settings.OPENROUTER_API_KEY", "sk-or-v1-test-key-for-unit-tests")
    mock_delay.return_value.id = "test-task-id"
    response = client.post(
        "/generate",
        data={
            "text": "테스트 내용",
            "template_name": "인물정보",
            "page_title": "홍길동",
        },
    )
    assert response.status_code == 200
    assert response.json()["task_id"] == "test-task-id"
    mock_delay.assert_called_once()
    kwargs = mock_delay.call_args.kwargs
    assert kwargs["page_title"] == "홍길동"
    assert kwargs["template_name"] == "인물정보"

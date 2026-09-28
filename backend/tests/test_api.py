from unittest.mock import patch

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_health_endpoint():
    """헬스 엔드포인트가 상태·Redis·mock 모드를 반환하는지 검증한다."""
    response = client.get("/health")
    assert response.status_code == 200
    data = response.json()
    assert "status" in data
    assert "redis" in data
    assert "mock_mode" in data


def test_templates_endpoint():
    """템플릿 목록 API가 배열 형태로 응답하는지 검증한다."""
    response = client.get("/templates")
    assert response.status_code == 200
    data = response.json()
    assert isinstance(data, list)
    if data:
        assert "name" in data[0]
        assert "source" in data[0]


def test_generate_rejects_no_input():
    """입력이 없으면 generate가 NO_INPUT 오류를 반환하는지 검증한다."""
    response = client.post(
        "/generate",
        data={"text": "  ", "template_name": "인물정보", "page_title": "테스트"},
    )
    assert response.status_code == 400
    assert response.json()["code"] == "NO_INPUT"


@patch("app.worker.generate_wiki_doc_task.delay")
def test_generate_allows_empty_text_with_images(mock_delay, monkeypatch):
    """AI 전송 이미지만 있어도 generate 작업을 큐에 넣을 수 있는지 검증한다."""
    monkeypatch.setattr(
        "app.core.config.settings.OPENROUTER_API_KEY", "sk-or-v1-test-key-for-unit-tests"
    )
    mock_delay.return_value.id = "test-task-id"
    png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
    response = client.post(
        "/generate",
        data={
            "text": "",
            "template_name": "인물정보",
            "page_title": "테스트",
        },
        files={"images": ("spec.png", png, "image/png")},
    )
    assert response.status_code == 200
    assert mock_delay.call_args.kwargs["text"] == ""
    assert len(mock_delay.call_args.kwargs["images"]) == 1


def test_generate_rejects_empty_page_title():
    """페이지 제목이 비어 있으면 EMPTY_PAGE_TITLE 오류를 반환하는지 검증한다."""
    response = client.post(
        "/generate",
        data={"text": "내용", "template_name": "인물정보", "page_title": "  "},
    )
    assert response.status_code == 400
    assert response.json()["code"] == "EMPTY_PAGE_TITLE"


def test_generate_rejects_blocked_template(monkeypatch):
    """차단된 후기 틀로는 문서 생성을 요청할 수 없어야 한다."""
    monkeypatch.setattr(
        "app.core.config.settings.OPENROUTER_API_KEY", "sk-or-v1-test-key-for-unit-tests"
    )
    response = client.post(
        "/generate",
        data={"text": "내용", "template_name": "후기", "page_title": "테스트"},
    )
    assert response.status_code == 400
    assert response.json()["code"] == "TEMPLATE_BLOCKED"


@patch("app.worker.generate_wiki_doc_task.delay")
def test_generate_queues_task(mock_delay, monkeypatch):
    """유효한 generate 요청이 Celery 작업을 큐잉하는지 검증한다."""
    monkeypatch.setattr(
        "app.core.config.settings.OPENROUTER_API_KEY", "sk-or-v1-test-key-for-unit-tests"
    )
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


def test_append_rejects_no_input():
    """입력이 없으면 append가 NO_INPUT 오류를 반환하는지 검증한다."""
    response = client.post(
        "/append",
        data={"page_title": "테스트 문서", "text": "", "instruction": ""},
    )
    assert response.status_code == 400
    assert response.json()["code"] == "NO_INPUT"


@patch("app.worker.append_to_page_task.delay")
def test_append_allows_instruction_only(mock_delay, monkeypatch):
    """지시사항만 있어도 append 작업을 큐에 넣을 수 있는지 검증한다."""
    monkeypatch.setattr(
        "app.core.config.settings.OPENROUTER_API_KEY", "sk-or-v1-test-key-for-unit-tests"
    )
    mock_delay.return_value.id = "append-task-id"
    response = client.post(
        "/append",
        data={
            "page_title": "테스트 문서",
            "text": "",
            "instruction": "본문을 요약해 개요 섹션을 추가해줘",
        },
    )
    assert response.status_code == 200
    assert response.json()["task_id"] == "append-task-id"
    mock_delay.assert_called_once()
    kwargs = mock_delay.call_args.kwargs
    assert kwargs["page_title"] == "테스트 문서"
    assert kwargs["instruction"] == "본문을 요약해 개요 섹션을 추가해줘"
    assert kwargs["text"] == ""

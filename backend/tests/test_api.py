"""문서 작업 API·시스템 API 테스트."""

from unittest.mock import MagicMock, patch

from app.core import keys
from app.storage.jobs import create_job, get_job, link_task

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32


def _fake_task(task_id: str) -> MagicMock:
    task = MagicMock()
    task.delay.return_value.id = task_id
    return task


def test_health_reports_redis(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "redis": "ok"}


def test_generate_requires_login(client):
    response = client.post("/api/generate", data={"template_name": "인물", "page_title": "x"})
    assert response.status_code == 401
    assert response.json()["code"] == "LOGIN_REQUIRED"


def test_generate_rejects_no_input(user_client):
    response = user_client.post(
        "/api/generate", data={"text": "  ", "template_name": "인물정보", "page_title": "테스트"}
    )
    assert response.status_code == 400
    assert response.json() == {
        "error": "텍스트 또는 AI 전송 이미지 중 하나 이상이 필요합니다.",
        "code": "NO_INPUT",
    }


def test_generate_rejects_empty_page_title(user_client):
    response = user_client.post(
        "/api/generate", data={"text": "내용", "template_name": "인물정보", "page_title": "  "}
    )
    assert response.status_code == 400
    assert response.json()["code"] == "EMPTY_PAGE_TITLE"


def test_generate_rejects_blocked_template(user_client):
    response = user_client.post(
        "/api/generate", data={"text": "내용", "template_name": "후기", "page_title": "테스트"}
    )
    assert response.status_code == 400
    assert response.json()["code"] == "TEMPLATE_BLOCKED"


def test_generate_requires_openrouter_key(user_client, monkeypatch):
    monkeypatch.setattr("app.core.config.settings.OPENROUTER_API_KEY", "")
    response = user_client.post(
        "/api/generate", data={"text": "내용", "template_name": "인물정보", "page_title": "테스트"}
    )
    assert response.status_code == 503
    assert response.json()["code"] == "MISSING_API_KEY"


def test_generate_queues_task_and_records_job(user_client):
    task = _fake_task("task-1")
    with patch.dict("app.services.jobs.TASK_BY_TYPE", {"generate": task}):
        response = user_client.post(
            "/api/generate",
            data={"text": "테스트 내용", "template_name": "인물정보", "page_title": " 홍길동 "},
            files={"images": ("spec.png", PNG, "image/png")},
        )
    assert response.status_code == 200
    body = response.json()
    assert body["task_id"] == "task-1"

    kwargs = task.delay.call_args.kwargs
    assert kwargs["page_title"] == "홍길동"
    assert kwargs["wiki_username"] == "TestUser"
    assert len(kwargs["images"]) == 1
    job = get_job(body["queue_id"])
    assert job["status"] == "processing"
    assert job["task_id"] == "task-1"


def test_append_allows_instruction_only(user_client):
    task = _fake_task("append-1")
    with patch.dict("app.services.jobs.TASK_BY_TYPE", {"append": task}):
        response = user_client.post(
            "/api/append",
            data={"page_title": "테스트 문서", "text": "", "instruction": "요약 섹션 추가"},
        )
    assert response.status_code == 200
    kwargs = task.delay.call_args.kwargs
    assert kwargs["instruction"] == "요약 섹션 추가"
    assert kwargs["text"] == ""


def test_append_rejects_no_input(user_client):
    response = user_client.post("/api/append", data={"page_title": "문서"})
    assert response.status_code == 400
    assert response.json()["code"] == "NO_INPUT"


def test_dcimport_is_admin_only(user_client):
    response = user_client.post(
        "/api/dcimport",
        json={"url": "https://gall.dcinside.com/mgallery/board/view/?id=sff&no=1"},
    )
    assert response.status_code == 403


def test_dcimport_rejects_invalid_url(admin_client):
    response = admin_client.post("/api/dcimport", json={"url": "https://example.com/not-dc"})
    assert response.status_code == 400
    assert response.json()["code"] == "INVALID_DC_URL"


def test_dcimport_queues_task(admin_client):
    task = _fake_task("dc-1")
    with patch.dict("app.services.jobs.TASK_BY_TYPE", {"dcimport": task}):
        response = admin_client.post(
            "/api/dcimport",
            json={
                "url": "https://gall.dcinside.com/mgallery/board/view/?id=sff&no=1626743",
                "template_name": "그래픽카드",
                "page_title": "테스트 문서",
            },
        )
    assert response.status_code == 200
    assert task.delay.call_args.kwargs["wiki_username"] == "AdminUser"


def test_validation_errors_use_error_shape(user_client):
    response = user_client.post("/api/generate", data={"text": "x"})
    assert response.status_code == 422
    assert response.json()["code"] == "VALIDATION_ERROR"


def test_task_status_hidden_from_other_users(user_client):
    queue_id = create_job(username="SomeoneElse", job_type="generate", payload={})
    link_task(queue_id, "foreign-task")
    response = user_client.get("/api/tasks/foreign-task")
    assert response.status_code == 404


def test_task_status_visible_to_owner(user_client, fake_redis):
    queue_id = create_job(username="TestUser", job_type="generate", payload={})
    link_task(queue_id, "own-task")
    fake_redis.lpush(keys.task_logs("own-task"), '{"message": "시작", "level": "info"}')
    response = user_client.get("/api/tasks/own-task")
    assert response.status_code == 200
    body = response.json()
    assert body["queue_id"] == queue_id
    assert body["logs"][0]["message"] == "시작"


def test_templates_endpoint_uses_template_service(user_client):
    items = [
        {
            "name": "Case",
            "description": "",
            "required": [],
            "optional": [],
            "source": "wiki",
            "has_template_data": False,
        }
    ]
    with patch("app.api.system.list_templates_for_ui", return_value=items):
        response = user_client.get("/api/templates")
    assert response.status_code == 200
    assert response.json()[0]["name"] == "Case"


def test_wiki_unavailable_maps_to_503(user_client):
    from app.integrations.mediawiki import WikiUnavailableError

    with patch("app.api.system.list_page_titles", side_effect=WikiUnavailableError("down")):
        response = user_client.get("/api/pages?prefix=DAN")
    assert response.status_code == 503
    assert response.json()["code"] == "WIKI_UNAVAILABLE"

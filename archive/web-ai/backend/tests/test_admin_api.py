"""운영자 API 테스트 — 권한, 실패 대기열 재시도, 대시보드."""

from unittest.mock import MagicMock, patch

import pytest

from app.storage.jobs import create_job, get_job, link_task, mark_failed

ADMIN_GET_ROUTES = [
    "/api/admin/queue/jobs",
    "/api/admin/dashboard/stats",
    "/api/admin/dashboard/jobs",
    "/api/admin/dashboard/logs",
]


@pytest.mark.parametrize("path", ADMIN_GET_ROUTES)
def test_admin_routes_reject_regular_users(user_client, path):
    assert user_client.get(path).status_code == 403


@pytest.mark.parametrize("path", ADMIN_GET_ROUTES)
def test_admin_routes_require_login(client, path):
    assert client.get(path).status_code == 401


def test_failed_job_retry_uses_admin_credentials(admin_client):
    queue_id = create_job(
        username="TestUser",
        job_type="generate",
        payload={
            "job_type": "generate",
            "text": "t",
            "template_name": "인물정보",
            "page_title": "p",
            "wiki_cookies": {"old": "1"},
            "wiki_username": "TestUser",
        },
    )
    link_task(queue_id, "t-1")
    mark_failed(queue_id, "HTTPError: 429")

    listed = admin_client.get("/api/admin/queue/jobs").json()
    assert [job["queue_id"] for job in listed] == [queue_id]
    assert listed[0]["payload"]["wiki_cookies"] == {"_keys": ["old"]}

    task = MagicMock()
    task.delay.return_value.id = "t-2"
    with patch.dict("app.services.jobs.TASK_BY_TYPE", {"generate": task}):
        response = admin_client.post(f"/api/admin/queue/jobs/{queue_id}/retry")
    assert response.status_code == 200
    kwargs = task.delay.call_args.kwargs
    assert kwargs["wiki_username"] == "AdminUser"
    assert kwargs["wiki_cookies"] == {"wikisession": "admin"}
    job = get_job(queue_id)
    assert job["task_id"] == "t-2"
    assert job["user_retry_count"] == 1
    assert admin_client.get("/api/admin/queue/jobs").json() == []


def test_retry_rejects_completed_job(admin_client):
    queue_id = create_job(username="u", job_type="generate", payload={})
    from app.storage.jobs import mark_completed

    mark_completed(queue_id, {"page_title": "x"})
    response = admin_client.post(f"/api/admin/queue/jobs/{queue_id}/retry")
    assert response.status_code == 400
    assert response.json()["code"] == "QUEUE_NOT_RETRYABLE"


def test_delete_job(admin_client):
    queue_id = create_job(username="u", job_type="generate", payload={})
    assert admin_client.delete(f"/api/admin/queue/jobs/{queue_id}").status_code == 200
    assert admin_client.delete(f"/api/admin/queue/jobs/{queue_id}").status_code == 404


def test_dashboard_jobs_filters(admin_client):
    create_job(username="Alice", job_type="generate", payload={})
    create_job(username="Bob", job_type="append", payload={})
    body = admin_client.get("/api/admin/dashboard/jobs", params={"username": "Alice"}).json()
    assert body["total"] == 1
    assert body["items"][0]["username"] == "Alice"


@pytest.mark.parametrize("path", ["/api/admin/dashboard/jobs", "/api/admin/dashboard/logs"])
@pytest.mark.parametrize(
    ("limit", "offset", "expected_limit", "expected_offset"),
    [(0, -1, 1, 0), (999, 7, 500, 7)],
)
def test_dashboard_pagination_is_clamped(
    admin_client, path, limit, offset, expected_limit, expected_offset
):
    body = admin_client.get(path, params={"limit": limit, "offset": offset}).json()
    assert body["limit"] == expected_limit
    assert body["offset"] == expected_offset


def test_dashboard_stats(admin_client):
    body = admin_client.get("/api/admin/dashboard/stats?days=3").json()
    assert len(body["daily"]) == 3
    assert "bot_ingest" not in body

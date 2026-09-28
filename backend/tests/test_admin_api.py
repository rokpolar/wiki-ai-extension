"""운영자 API 테스트 — 권한, 실패 대기열 재시도, 대시보드, 봇 초안 검토."""

from unittest.mock import MagicMock, patch

import pytest

from app.bot import drafts as bot_drafts
from app.bot import products
from app.storage.jobs import create_job, get_job, link_task, mark_failed

ADMIN_GET_ROUTES = [
    "/api/admin/queue/jobs",
    "/api/admin/dashboard/stats",
    "/api/admin/dashboard/jobs",
    "/api/admin/dashboard/logs",
    "/api/admin/bot/status",
    "/api/admin/bot/drafts",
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


def test_dashboard_stats_includes_bot_status(admin_client):
    body = admin_client.get("/api/admin/dashboard/stats?days=3").json()
    assert len(body["daily"]) == 3
    assert body["bot_ingest"]["products"]["total_products"] == 0


def _pending_draft(title="MSI RTX 5070") -> tuple[dict, dict]:
    product = products.upsert_product_candidate(
        source_id="danawa-gpu-p1",
        template="GPU",
        page_title=title,
        source_title=title,
        source_specs_text="RTX 5070",
    )
    draft = bot_drafts.save_bot_draft(
        product_id=product["product_id"],
        source_id="danawa-gpu-p1",
        page_title=title,
        template_name="GPU",
        fields={"제조사": "MSI"},
        body_wikitext="",
        source_url="https://example.com",
        source_text="",
        templatedata=None,
    )
    products.mark_product_draft_ready(product["product_id"], draft["draft_id"])
    return product, draft


def test_bot_draft_list_and_detail(admin_client):
    _, draft = _pending_draft()
    items = admin_client.get("/api/admin/bot/drafts?status=pending_review").json()
    assert [item["draft_id"] for item in items] == [draft["draft_id"]]
    detail = admin_client.get(f"/api/admin/bot/drafts/{draft['draft_id']}").json()
    assert detail["fields"] == {"제조사": "MSI"}


def test_bot_draft_approve_publishes_with_admin_session(admin_client):
    _, draft = _pending_draft()
    with patch(
        "app.bot.review.publish_new_page",
        return_value={"page_title": "MSI RTX 5070", "url": "https://wiki.test/x", "saved": True},
    ) as publish:
        response = admin_client.post(f"/api/admin/bot/drafts/{draft['draft_id']}/approve")
    assert response.status_code == 200
    assert response.json()["saved"] is True
    assert publish.call_args.kwargs["wiki_username"] == "AdminUser"
    assert bot_drafts.get_bot_draft(draft["draft_id"])["status"] == "published"


def test_bot_draft_reject_requeues_product(admin_client):
    product, draft = _pending_draft()
    response = admin_client.post(
        f"/api/admin/bot/drafts/{draft['draft_id']}/reject", json={"reason": "품질"}
    )
    assert response.status_code == 200
    assert bot_drafts.get_bot_draft(draft["draft_id"])["status"] == "rejected"
    assert products.get_product(product["product_id"])["status"] == "pending"


def test_bot_reject_all(admin_client):
    _pending_draft("A")
    _pending_draft("B")
    assert admin_client.post("/api/admin/bot/drafts/reject-all", json={}).json() == {
        "ok": True,
        "rejected": 2,
    }
    assert admin_client.get("/api/admin/bot/drafts?status=pending_review").json() == []


def test_bot_start_and_stop(admin_client):
    body = admin_client.post("/api/admin/bot/start").json()
    assert body["bulk_mode"] is True
    assert body["added_sources"] >= 1
    assert admin_client.get("/api/admin/bot/status").json()["bulk_mode"] is True
    admin_client.post("/api/admin/bot/stop")
    assert admin_client.get("/api/admin/bot/status").json()["bulk_mode"] is False

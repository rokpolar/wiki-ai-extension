"""봇 admin API 테스트."""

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


@patch("app.api.admin_bot.get_bot_ingest_stats")
def test_bot_drafts_status_admin_only(mock_stats):
    mock_stats.return_value = {
        "daily_limit": 600,
        "calls_today": 0,
        "remaining": 600,
        "success": 0,
        "error": 0,
        "skips": {},
        "circuits": {"fetch_open": False, "llm_open": False},
        "drafts": {"pending_review": 0},
        "seeds": {"total_products": 0},
        "sources": {"total_sources": 1},
        "products": {"total_products": 0},
    }
    _clear_overrides()
    assert client.get("/admin/bot-drafts/status").status_code in (401, 403)
    _as_queue_admin()
    response = client.get("/admin/bot-drafts/status")
    assert response.status_code == 200
    assert response.json()["daily_limit"] == 600
    _clear_overrides()


@patch("app.bot.drafts.list_bot_drafts", return_value=[])
def test_list_bot_drafts(_mock_list):
    _as_queue_admin()
    response = client.get("/admin/bot-drafts/items")
    assert response.status_code == 200
    assert response.json() == []
    _clear_overrides()


@patch("app.bot.drafts.reject_all_pending_bot_drafts", return_value=3)
def test_reject_all_bot_drafts(mock_reject_all):
    _as_queue_admin()
    response = client.post(
        "/admin/bot-drafts/reject-all",
        json={"reason": "전체 삭제"},
    )
    assert response.status_code == 200
    assert response.json() == {"ok": True, "rejected": 3}
    mock_reject_all.assert_called_once_with(reason="전체 삭제")
    _clear_overrides()


@patch("app.bot.tasks.publish_bot_draft_to_wiki")
@patch("app.bot.drafts.get_bot_draft")
@patch("app.bot.drafts.mark_bot_draft_published")
def test_approve_bot_draft_with_representative_image(
    mock_published,
    mock_get_draft,
    mock_publish,
):
    mock_get_draft.return_value = {
        "draft_id": "draft-1",
        "status": "pending_review",
        "page_title": "Test Board",
        "template_name": "Motherboard",
        "fields": {"이름": "Test Board"},
        "body_wikitext": "== 개요 ==",
    }
    mock_publish.return_value = {
        "page_title": "Test Board",
        "url": "https://sffwiki.org/wiki/Test_Board",
    }
    _as_queue_admin()
    response = client.post(
        "/admin/bot-drafts/draft-1/approve",
        files={"representative_image": ("board.jpg", b"fake-image-bytes", "image/jpeg")},
    )
    assert response.status_code == 200
    assert response.json()["ok"] is True
    mock_publish.assert_called_once()
    assert mock_publish.call_args.kwargs["representative_image"] is not None
    _clear_overrides()

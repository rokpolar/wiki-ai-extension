from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.storage.drafts import can_access_draft, draft_list_item, save_generate_draft

client = TestClient(app)


def test_can_access_draft_owner_and_admin():
    """소유자와 관리자만 임시저장에 접근할 수 있는지 검증한다."""
    draft = {"username": "alice"}
    assert can_access_draft({"username": "alice"}, draft) is True
    with patch("app.storage.drafts.is_queue_admin", return_value=True):
        assert can_access_draft({"username": "admin"}, draft) is True
    with patch("app.storage.drafts.is_queue_admin", return_value=False):
        assert can_access_draft({"username": "bob"}, draft) is False


@patch("app.storage.drafts._redis")
def test_save_generate_draft_writes_files(mock_redis, tmp_path, monkeypatch):
    """임시저장 시 Redis 메타데이터와 이미지 파일이 생성되는지 검증한다."""
    monkeypatch.setattr("app.storage.drafts.settings.DRAFT_STORAGE_ROOT", str(tmp_path / "drafts"))

    fake = mock_redis.return_value
    fake.zcard.return_value = 0

    saved = save_generate_draft(
        {"username": "alice"},
        draft_id=None,
        template_name="인물정보",
        template_custom="",
        page_title="테스트",
        text="본문",
        label="테스트",
        ai_images=[{"filename": "a.png", "mime": "image/png", "content": b"png"}],
        representative_image=None,
    )

    assert saved["page_title"] == "테스트"
    assert saved["image_count"] == 1
    assert fake.setex.called
    assert (tmp_path / "drafts" / "alice").exists()


@pytest.mark.real_auth
def test_list_drafts_requires_auth(monkeypatch):
    """로그인 없이 임시저장 목록을 조회하면 401이어야 한다."""
    monkeypatch.setattr("app.core.config.settings.MOCK_MODE", False)
    monkeypatch.setattr("app.core.config.settings.MW_SITE_URL", "https://wiki.example.com/w/")

    response = client.get("/drafts")

    assert response.status_code == 401


@patch(
    "app.api.drafts_routes.list_drafts_for_session",
    return_value=[
        draft_list_item(
            {
                "draft_id": "d1",
                "draft_type": "generate",
                "label": "테스트",
                "page_title": "테스트",
                "template_name": "인물정보",
                "images": [],
                "created_at": 1.0,
                "updated_at": 2.0,
                "username": "MockUser",
            }
        )
    ],
)
def test_list_drafts_endpoint(mock_list):
    """임시저장 목록 API가 배열을 반환하는지 검증한다."""
    response = client.get("/drafts")
    assert response.status_code == 200
    data = response.json()
    assert len(data) == 1
    assert data[0]["label"] == "테스트"

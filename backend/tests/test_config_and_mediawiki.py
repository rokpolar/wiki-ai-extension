from unittest.mock import MagicMock

import pytest

from config import Settings
from mediawiki_client import (
    PageConflictError,
    _assert_can_edit,
    _resolve_title,
    find_representative_image_param,
    sanitize_upload_filename,
    upload_representative_image,
    upload_to_mediawiki,
)


def test_settings_mediawiki_mock_when_placeholder():
    """플레이스홀더 위키 URL이면 mock 모드로 간주되는지 검증한다."""
    s = Settings(
        MW_SITE_URL="https://your-wiki-site.com/w/",
        MOCK_MODE=False,
    )
    assert s.is_mediawiki_mock is True


def test_settings_mediawiki_mock_explicit():
    """MOCK_MODE가 켜져 있으면 mock 모드로 간주되는지 검증한다."""
    s = Settings(
        MW_SITE_URL="https://real-wiki.example.com/w/",
        MOCK_MODE=True,
    )
    assert s.is_mediawiki_mock is True


def test_validate_conflict_policy_rejects_invalid():
    """잘못된 PAGE_CONFLICT_POLICY 설정을 거부하는지 검증한다."""
    with pytest.raises(ValueError):
        Settings(PAGE_CONFLICT_POLICY="invalid")


def _mock_site(pages: dict[str, MagicMock]) -> MagicMock:
    """테스트용 미디어위키 site 객체를 만든다."""
    site = MagicMock()
    site.pages = pages
    return site


def test_resolve_title_no_conflict():
    """충돌 없을 때 원래 제목과 위키텍스트를 그대로 반환하는지 검증한다."""
    page = MagicMock()
    page.exists = False
    site = _mock_site({"새문서": page})
    title, text = _resolve_title(site, "새문서", "{{틀|a=1}}")
    assert title == "새문서"
    assert text == "{{틀|a=1}}"


def test_resolve_title_reject_on_conflict(monkeypatch):
    """reject 정책에서 기존 문서와 충돌하면 예외를 발생시키는지 검증한다."""
    monkeypatch.setattr("mediawiki_client.settings.PAGE_CONFLICT_POLICY", "reject")
    page = MagicMock()
    page.exists = True
    site = _mock_site({"기존문서": page})
    with pytest.raises(PageConflictError):
        _resolve_title(site, "기존문서", "{{틀|a=1}}")


def test_resolve_title_suffix_on_conflict(monkeypatch):
    """suffix 정책에서 충돌 시 (2) 등 접미사 제목을 선택하는지 검증한다."""
    monkeypatch.setattr("mediawiki_client.settings.PAGE_CONFLICT_POLICY", "suffix")
    existing = MagicMock()
    existing.exists = True
    free = MagicMock()
    free.exists = False
    site = _mock_site({"문서": existing, "문서 (2)": free})
    title, _ = _resolve_title(site, "문서", "{{틀}}")
    assert title == "문서 (2)"


def test_upload_to_mediawiki_without_session_returns_draft(monkeypatch):
    """위키 세션 없이 업로드하면 초안(draft) 결과를 반환하는지 검증한다."""
    monkeypatch.setattr("mediawiki_client.settings.MOCK_MODE", False)
    monkeypatch.setattr("mediawiki_client.settings.MW_SITE_URL", "https://wiki.example.com/w/")

    result = upload_to_mediawiki(
        doc_title="초안문서",
        template_name="인물정보",
        fields={"이름": "홍길동"},
        body_wikitext="== 개요 ==\n사진과 텍스트를 종합한 본문입니다.",
        task_id="tid",
    )

    assert result["draft"] is True
    assert result["saved"] is False
    assert "사진과 텍스트를 종합한 본문입니다." in result["wikitext"]
    assert result["url"].endswith("title=%EC%B4%88%EC%95%88%EB%AC%B8%EC%84%9C&action=edit")


def test_assert_can_edit_uses_query_userinfo():
    """편집 권한 확인 시 action=query&meta=userinfo를 사용하는지 검증한다."""
    site = MagicMock()
    site.logged_in = True
    site.get.return_value = {"query": {"userinfo": {"rights": ["edit", "read"]}}}

    _assert_can_edit(site)

    site.get.assert_called_once_with("query", meta="userinfo", uiprop="rights")


def test_assert_can_edit_raises_without_edit_right():
    """edit 권한이 없으면 PermissionError를 발생시키는지 검증한다."""
    site = MagicMock()
    site.logged_in = True
    site.get.return_value = {"query": {"userinfo": {"rights": ["read"]}}}

    with pytest.raises(PermissionError, match="편집 권한"):
        _assert_can_edit(site)


def test_find_representative_image_param_prefers_photo_field():
    """TemplateData에서 사진 파라미터를 찾는지 검증한다."""
    templatedata = {
        "params": {
            "이름": {"label": "이름"},
            "사진": {"label": "대표 사진"},
            "출시일": {"label": "출시일"},
        }
    }
    assert find_representative_image_param(templatedata) == "사진"


def test_sanitize_upload_filename_uses_page_title():
    """페이지 제목 기반 업로드 파일명을 만드는지 검증한다."""
    assert sanitize_upload_filename("갤럭시 S25", "image/jpeg", task_id="t1") == "ai_doc_t1.jpg"


def test_sanitize_upload_filename_ascii_fallback_for_korean_title():
    """한글 제목은 업로드용 ASCII 안전 파일명으로 대체된다."""
    assert sanitize_upload_filename("DAN C4-SFX", "image/jpeg", task_id="abcd1234") == "DAN_C4-SFX.jpg"


def test_upload_representative_image_uses_site_upload(monkeypatch):
    """대표 이미지 업로드가 mwclient Site.upload를 사용하는지 검증한다."""
    import base64

    monkeypatch.setattr("mediawiki_client.settings.MOCK_MODE", False)
    monkeypatch.setattr("mediawiki_client.settings.MW_SITE_URL", "https://sffwiki.org/")
    uploaded = {}

    def fake_connect(_cookies):
        site = MagicMock()
        site.upload = MagicMock(side_effect=lambda file, **kwargs: uploaded.update(kwargs) or {"result": "ok"})
        return site, MagicMock()

    monkeypatch.setattr("mediawiki_client._connect_site_with_cookies", fake_connect)

    name = upload_representative_image(
        {
            "mime": "image/jpeg",
            "base64": base64.b64encode(b"fake-image").decode("utf-8"),
            "filename": "photo.jpg",
        },
        page_title="테스트 문서",
        task_id="task-1",
        wiki_cookies={"sffwiki_session": "x"},
        wiki_username="TestUser",
    )

    assert name == "photo.jpg"
    assert uploaded["filename"] == "photo.jpg"
    assert uploaded["ignore"] is True
    assert "TestUser" in uploaded["comment"]

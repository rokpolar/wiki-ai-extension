from unittest.mock import patch

from fastapi import HTTPException

from app.services.auth import is_ai_extension_approved, require_approved_session, wiki_api_url


def _disable_mock_mode(monkeypatch):
    monkeypatch.setattr("app.services.auth.settings.MOCK_MODE", False)
    monkeypatch.setattr("app.services.auth.settings.MW_SITE_URL", "https://wiki.example.com/w/")


def test_is_ai_extension_approved_does_not_raise_for_regular_user(monkeypatch):
    """is_ai_extension_approved가 NameError 없이 동작하는지 검증한다."""
    _disable_mock_mode(monkeypatch)
    monkeypatch.setattr("app.services.auth.settings.QUEUE_ADMIN_USERNAMES", "")
    monkeypatch.setattr("app.services.auth.fetch_wiki_user_groups", lambda _cookies: ["user"])
    assert is_ai_extension_approved("RegularUser", wiki_cookies={"sffwikisession": "x"}) is True


def test_is_ai_extension_approved_blocks_pending(monkeypatch):
    """pending 그룹 사용자는 AI Extension 사용이 차단된다."""
    _disable_mock_mode(monkeypatch)
    with patch("app.services.auth.fetch_wiki_user_groups", return_value=["pending"]):
        assert is_ai_extension_approved("NewUser", wiki_cookies={"s": "1"}) is False


def test_is_ai_extension_approved_allows_user_group(monkeypatch):
    """user 그룹이 있으면 AI Extension을 사용할 수 있다."""
    _disable_mock_mode(monkeypatch)
    with patch("app.services.auth.fetch_wiki_user_groups", return_value=["user"]):
        assert is_ai_extension_approved("ApprovedUser", wiki_cookies={"s": "1"}) is True


def test_is_ai_extension_approved_allows_queue_admin(monkeypatch):
    """대기열 관리자는 pending이어도 사용할 수 있다."""
    _disable_mock_mode(monkeypatch)
    with (
        patch("app.services.auth.fetch_wiki_user_groups", return_value=["pending"]),
        patch("app.services.auth.is_queue_admin", return_value=True),
    ):
        assert is_ai_extension_approved("AdminUser", wiki_cookies={"s": "1"}) is True


def test_require_approved_session_rejects_pending(monkeypatch):
    """승인되지 않은 세션은 403을 반환한다."""
    _disable_mock_mode(monkeypatch)
    with patch("app.services.auth.is_ai_extension_approved", return_value=False):
        try:
            require_approved_session({"username": "PendingUser", "wiki_cookies": {}})
        except HTTPException as exc:
            assert exc.status_code == 403
        else:
            raise AssertionError("expected HTTPException")


def test_wiki_api_url_uses_https_public_when_internal_http(monkeypatch):
    """ForceHTTPS 위키에서 내부 HTTP URL 대신 공개 HTTPS API를 사용한다."""
    monkeypatch.setattr("app.services.auth.settings.MW_SITE_URL", "http://sffwiki/")
    monkeypatch.setattr("app.services.auth.settings.MW_PUBLIC_URL", "https://sffwiki.org/")
    assert wiki_api_url() == "https://sffwiki.org/api.php"

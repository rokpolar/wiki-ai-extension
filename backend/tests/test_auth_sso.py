from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


@pytest.fixture(autouse=True)
def real_wiki_config(monkeypatch):
    """이 모듈은 실제 인증 흐름을 검증하므로 mock 위키 모드를 끈다."""
    monkeypatch.setattr("app.core.config.settings.MOCK_MODE", False)
    monkeypatch.setattr("app.core.config.settings.MW_SITE_URL", "https://wiki.example.com/w/")


@patch("app.api.auth_routes.bootstrap_session_from_wiki_cookies")
def test_auth_me_bootstraps_from_wiki_cookies(mock_bootstrap):
    """위키 쿠키로 /auth/me 세션을 부트스트랩하는지 검증한다."""
    mock_bootstrap.return_value = {"username": "WikiUser", "wiki_cookies": {}}

    with patch(
        "app.api.auth_routes.user_auth_info",
        return_value={"username": "WikiUser", "is_queue_admin": False, "is_approved": True},
    ):
        response = client.get("/auth/me", cookies={"sffwikisession": "abc123"})

    assert response.status_code == 200
    assert response.json()["username"] == "WikiUser"
    mock_bootstrap.assert_called_once()


@patch("app.api.auth_routes.user_auth_info")
@patch("app.api.auth_routes.maybe_refresh_wiki_cookies")
@patch("app.api.auth_routes.get_session")
@patch("app.api.auth_routes.bootstrap_session_from_wiki_cookies")
def test_auth_me_uses_existing_wiki_ai_extension_session(
    mock_bootstrap, mock_get_session, mock_refresh, mock_user_info
):
    """기존 ai_extension 세션 쿠키가 있으면 위키 부트스트랩을 건너뛰는지 검증한다."""
    session = {"username": "ExistingUser", "wiki_cookies": {}}
    mock_get_session.return_value = session
    mock_refresh.return_value = session
    mock_user_info.return_value = {
        "username": "ExistingUser",
        "is_queue_admin": False,
        "is_approved": True,
    }

    response = client.get("/auth/me", cookies={"wiki_ai_extension_session": "sid-1"})

    assert response.status_code == 200
    assert response.json()["username"] == "ExistingUser"
    mock_bootstrap.assert_not_called()


@patch("app.api.auth_routes.bootstrap_session_from_wiki_cookies")
def test_auth_me_returns_401_when_not_logged_in(mock_bootstrap):
    """로그인되지 않았을 때 /auth/me가 401을 반환하는지 검증한다."""
    mock_bootstrap.return_value = None

    response = client.get("/auth/me")

    assert response.status_code == 401


@patch("app.api.auth_routes.bootstrap_session_from_wiki_cookies")
def test_auth_me_bootstrap_false_skips_wiki_sso(mock_bootstrap):
    """bootstrap=false이면 위키 쿠키만으로는 세션을 만들지 않는다."""
    mock_bootstrap.return_value = {"username": "WikiUser", "wiki_cookies": {}}

    response = client.get("/auth/me?bootstrap=false", cookies={"sffwikisession": "abc123"})

    assert response.status_code == 401
    mock_bootstrap.assert_not_called()


@patch("app.api.auth_routes.user_auth_info")
@patch("app.api.auth_routes.maybe_refresh_wiki_cookies")
@patch("app.api.auth_routes.get_session")
@patch("app.api.auth_routes.bootstrap_session_from_wiki_cookies")
def test_auth_me_bootstrap_false_uses_existing_session(
    mock_bootstrap,
    mock_get_session,
    mock_refresh,
    mock_user_info,
):
    """bootstrap=false여도 기존 ai_extension 세션이 있으면 200을 반환한다."""
    mock_get_session.return_value = {"username": "ExistingUser", "wiki_cookies": {}}
    mock_refresh.return_value = {
        "username": "ExistingUser",
        "wiki_cookies": {"sffwikisession": "new"},
    }
    mock_user_info.return_value = {
        "username": "ExistingUser",
        "is_queue_admin": False,
        "is_approved": True,
    }

    response = client.get(
        "/auth/me?bootstrap=false",
        cookies={"ai_extension_session": "sid-1", "sffwikisession": "abc123"},
    )

    assert response.status_code == 200
    assert response.json()["username"] == "ExistingUser"
    mock_bootstrap.assert_not_called()
    mock_refresh.assert_called_once()


@patch("app.services.auth.requests.utils.dict_from_cookiejar", return_value={"sffwikisession": "x"})
@patch("app.services.auth.requests.Session")
def test_resolve_wiki_session_from_browser_logged_in(mock_session_cls, _mock_cookiejar):
    """위키 API가 로그인 사용자를 반환하면 세션 정보를 해석하는지 검증한다."""
    from app.services.auth import resolve_wiki_session_from_browser

    session = MagicMock()
    mock_session_cls.return_value = session
    response = MagicMock()
    response.raise_for_status.return_value = None
    response.json.return_value = {
        "query": {"userinfo": {"name": "TestUser", "id": 1, "anon": False}}
    }
    session.cookies = {}
    session.get.return_value = response

    result = resolve_wiki_session_from_browser({"sffwikisession": "x"})

    assert result is not None
    assert result[0] == "TestUser"


@patch("app.services.auth.requests.Session")
def test_resolve_wiki_session_from_browser_anon(mock_session_cls):
    """익명 사용자면 위키 세션 해석 결과가 None인지 검증한다."""
    from app.services.auth import resolve_wiki_session_from_browser

    session = MagicMock()
    mock_session_cls.return_value = session
    response = MagicMock()
    response.raise_for_status.return_value = None
    response.json.return_value = {"query": {"userinfo": {"anon": True}}}
    session.cookies = {}
    session.get.return_value = response

    assert resolve_wiki_session_from_browser({"sffwikisession": "x"}) is None

from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from main import app

client = TestClient(app)


@patch("main.bootstrap_session_from_wiki_cookies")
def test_auth_me_bootstraps_from_wiki_cookies(mock_bootstrap):
    """위키 쿠키로 /auth/me 세션을 부트스트랩하는지 검증한다."""
    mock_bootstrap.return_value = {"username": "WikiUser"}

    response = client.get("/auth/me", cookies={"sffwikisession": "abc123"})

    assert response.status_code == 200
    assert response.json()["username"] == "WikiUser"
    mock_bootstrap.assert_called_once()


@patch("main.get_session")
@patch("main.bootstrap_session_from_wiki_cookies")
def test_auth_me_uses_existing_wiki_ai_extension_session(mock_bootstrap, mock_get_session):
    """기존 ai_extension 세션 쿠키가 있으면 위키 부트스트랩을 건너뛰는지 검증한다."""
    mock_get_session.return_value = {"username": "ExistingUser"}

    response = client.get("/auth/me", cookies={"wiki_ai_extension_session": "sid-1"})

    assert response.status_code == 200
    assert response.json()["username"] == "ExistingUser"
    mock_bootstrap.assert_not_called()


@patch("main.bootstrap_session_from_wiki_cookies")
def test_auth_me_returns_401_when_not_logged_in(mock_bootstrap):
    """로그인되지 않았을 때 /auth/me가 401을 반환하는지 검증한다."""
    mock_bootstrap.return_value = None

    response = client.get("/auth/me")

    assert response.status_code == 401


@patch("auth.requests.Session")
def test_resolve_wiki_session_from_browser_logged_in(mock_session_cls):
    """위키 API가 로그인 사용자를 반환하면 세션 정보를 해석하는지 검증한다."""
    from auth import resolve_wiki_session_from_browser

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


@patch("auth.requests.Session")
def test_resolve_wiki_session_from_browser_anon(mock_session_cls):
    """익명 사용자면 위키 세션 해석 결과가 None인지 검증한다."""
    from auth import resolve_wiki_session_from_browser

    session = MagicMock()
    mock_session_cls.return_value = session
    response = MagicMock()
    response.raise_for_status.return_value = None
    response.json.return_value = {"query": {"userinfo": {"anon": True}}}
    session.cookies = {}
    session.get.return_value = response

    assert resolve_wiki_session_from_browser({"sffwikisession": "x"}) is None

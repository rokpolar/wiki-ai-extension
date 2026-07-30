import pytest

from auth import require_session
from main import app


@pytest.fixture(autouse=True)
def enable_mock_auth(request, monkeypatch):
    """대부분의 API 테스트에 mock 인증 세션을 자동 주입한다."""
    if "test_auth_sso" in str(request.fspath):
        yield
        return
    if "test_admin_dashboard_api" in str(request.fspath):
        yield
        return
    monkeypatch.setattr("config.settings.MOCK_MODE", True)
    monkeypatch.setattr("main.settings.MOCK_MODE", True)
    app.dependency_overrides[require_session] = lambda: {
        "username": "TestUser",
        "wiki_cookies": {},
    }
    yield
    app.dependency_overrides.pop(require_session, None)

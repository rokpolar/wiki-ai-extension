import pytest

from auth import require_session
from main import app

MOCK_SESSION = {"username": "TestUser", "wiki_cookies": {}}

# 실제 인증·권한 흐름을 직접 검증하는 테스트 모듈 — mock 세션을 주입하지 않는다
REAL_AUTH_MODULES = ("test_auth_sso", "test_admin_dashboard_api")


def _uses_real_auth(request) -> bool:
    """이 테스트가 mock 세션 없이 실제 인증 흐름을 써야 하는지 판단한다."""
    if request.node.get_closest_marker("real_auth"):
        return True
    return any(name in str(request.fspath) for name in REAL_AUTH_MODULES)


@pytest.fixture(autouse=True)
def enable_mock_auth(request, monkeypatch):
    """대부분의 API 테스트에 mock 인증 세션을 자동 주입한다.

    인증 자체를 검증하는 테스트는 모듈 이름(REAL_AUTH_MODULES)이나
    `@pytest.mark.real_auth` 마커로 이 주입을 건너뛴다.
    """
    if _uses_real_auth(request):
        yield
        return

    monkeypatch.setattr("config.settings.MOCK_MODE", True)
    app.dependency_overrides[require_session] = lambda: dict(MOCK_SESSION)
    yield
    app.dependency_overrides.pop(require_session, None)

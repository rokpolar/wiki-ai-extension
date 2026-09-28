import fakeredis
import pytest
import redis
import requests

from app.main import app
from app.services.auth import require_session

MOCK_SESSION = {"username": "TestUser", "wiki_cookies": {}}

# 실제 인증·권한 흐름을 직접 검증하는 테스트 모듈 — mock 세션을 주입하지 않는다
REAL_AUTH_MODULES = ("test_auth_sso", "test_admin_dashboard_api")


@pytest.fixture(autouse=True)
def fake_redis(monkeypatch):
    """모든 테스트가 실제 Redis 대신 테스트마다 새로 만든 fakeredis를 쓰게 한다."""
    server = fakeredis.FakeServer()

    def _from_url(_url, **kwargs):
        return fakeredis.FakeRedis(
            server=server, decode_responses=kwargs.get("decode_responses", False)
        )

    monkeypatch.setattr(redis, "from_url", _from_url)
    monkeypatch.setattr(redis.Redis, "from_url", staticmethod(_from_url))
    return fakeredis.FakeRedis(server=server, decode_responses=True)


@pytest.fixture(autouse=True)
def block_network(monkeypatch):
    """테스트 중 실제 HTTP 요청이 나가면 즉시 실패시킨다 (가짜 세션/응답은 영향 없음)."""

    def _blocked(self, request, *args, **kwargs):
        raise RuntimeError(f"테스트에서 실제 네트워크 요청 시도: {request.method} {request.url}")

    monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", _blocked)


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

    monkeypatch.setattr("app.core.config.settings.MOCK_MODE", True)
    app.dependency_overrides[require_session] = lambda: dict(MOCK_SESSION)
    yield
    app.dependency_overrides.pop(require_session, None)

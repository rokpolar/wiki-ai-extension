"""테스트 공통 설정 — 외부 의존성(Redis·위키·네트워크·Celery broker)을 모두 격리한다."""

import os

# Deployment must set the public MCP origin; tests use the old production default.
os.environ.setdefault("PLUGIN_PUBLIC_URL", "https://sffwiki.org")

import fakeredis  # noqa: E402
import pytest  # noqa: E402
import requests  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.celery_app import celery_app  # noqa: E402
from app.core.config import settings  # noqa: E402
from app.core.redis import reset_redis_client  # noqa: E402
from app.integrations import http  # noqa: E402
from app.integrations.mediawiki.site import reset_readonly_site  # noqa: E402
from app.main import app  # noqa: E402
from app.services.auth import require_admin, require_approved_session, require_session  # noqa: E402
from tests.support.image_upload_e2e import setup_image_pipeline  # noqa: E402
from tests.support.login_security import open_oauth_client  # noqa: E402
from tests.support.photo_acquisition import setup_photo_wiki  # noqa: E402
from tests.support.plugin import setup_revision_wiki_api  # noqa: E402
from tests.support.web_documents import setup_document_wiki  # noqa: E402

# Celery는 실제 broker/result backend 대신 메모리를 쓴다
celery_app.conf.update(broker_url="memory://", result_backend="cache+memory://")

USER_SESSION = {
    "username": "TestUser",
    "wiki_cookies": {"wikisession": "user"},
    "groups": ["*", "user"],
    "is_admin": False,
}
ADMIN_SESSION = {
    "username": "AdminUser",
    "wiki_cookies": {"wikisession": "admin"},
    "groups": ["*", "user", "sysop"],
    "is_admin": True,
}


@pytest.fixture(autouse=True)
def test_settings(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "PLUGIN_DB_PATH", str(tmp_path / "plugin.sqlite3"))
    monkeypatch.setattr(settings, "MW_SITE_URL", "https://wiki.test/w/")
    monkeypatch.setattr(settings, "MW_PUBLIC_URL", "https://wiki.test/w/")
    monkeypatch.setattr(settings, "ADMIN_USERNAMES", "")
    reset_readonly_site()


@pytest.fixture(autouse=True)
def fake_redis():
    """테스트마다 비어 있는 fakeredis를 공유 클라이언트로 쓴다."""
    client = fakeredis.FakeRedis(decode_responses=True)
    reset_redis_client(client)
    yield client
    reset_redis_client(None)


@pytest.fixture(autouse=True)
def block_network(monkeypatch):
    """실제 HTTP 요청·DNS 조회가 나가면 즉시 실패시킨다."""

    def _blocked(self, request, *args, **kwargs):
        raise RuntimeError(f"테스트에서 실제 네트워크 요청 시도: {request.method} {request.url}")

    monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", _blocked)
    # 기본은 모든 호스트를 공인 IP로 해석한다 (SSRF 테스트에서 개별로 바꾼다)
    monkeypatch.setattr(http, "resolve_host", lambda _host: ["93.184.216.34"])


@pytest.fixture(autouse=True)
def no_existing_product_page(monkeypatch):
    """New document preparation searches the wiki; tests opt in to a match."""
    from app.documents import pipeline as document_pipeline

    monkeypatch.setattr(
        document_pipeline,
        "find_product_pages",
        lambda **_kwargs: {
            "exact_match": None,
            "probable_matches": [],
            "search_complete": True,
            "match_status": "no_match",
        },
    )


def _override(session: dict | None) -> None:
    app.dependency_overrides.clear()
    if session is None:
        return
    app.dependency_overrides[require_session] = lambda: dict(session)
    app.dependency_overrides[require_approved_session] = lambda: dict(session)
    if session.get("is_admin"):
        app.dependency_overrides[require_admin] = lambda: dict(session)


@pytest.fixture
def client():
    """로그인하지 않은 상태의 API 클라이언트 (실제 인증 의존성을 그대로 쓴다)."""
    _override(None)
    yield TestClient(app)
    app.dependency_overrides.clear()


@pytest.fixture
def user_client():
    """승인된 일반 사용자로 인증된 API 클라이언트."""
    _override(USER_SESSION)
    yield TestClient(app)
    app.dependency_overrides.clear()


@pytest.fixture
def admin_client():
    """운영자로 인증된 API 클라이언트."""
    _override(ADMIN_SESSION)
    yield TestClient(app)
    app.dependency_overrides.clear()


@pytest.fixture
def document_wiki(monkeypatch):
    return setup_document_wiki(monkeypatch)


@pytest.fixture
def photo_wiki(monkeypatch):
    return setup_photo_wiki(monkeypatch)


@pytest.fixture
def image_pipeline(monkeypatch):
    return setup_image_pipeline(monkeypatch)


@pytest.fixture
def revision_wiki_api(monkeypatch):
    return setup_revision_wiki_api(monkeypatch)


@pytest.fixture
def oauth_client():
    yield from open_oauth_client()


@pytest.fixture
def wiki(document_wiki):
    return document_wiki


@pytest.fixture
def pipeline(image_pipeline):
    return image_pipeline


@pytest.fixture
def fake_wiki_api(revision_wiki_api):
    return revision_wiki_api

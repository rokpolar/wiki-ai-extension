"""호출 횟수 제한 테스트 — 로그인(IP/계정), 문서 작업(사용자/운영자), Redis 장애 시 거부."""

from unittest.mock import MagicMock, patch

import pytest
import redis
from starlette.testclient import TestClient

from app.core.errors import ApiError
from app.main import app
from app.services import rate_limit
from app.services.auth import WikiLogin
from tests.login_helpers import login_request
from tests.support.plugin import TRUSTED_PEER


@pytest.fixture
def limits(monkeypatch):
    monkeypatch.setattr("app.core.config.settings.LOGIN_IP_RATE_LIMIT", 3)
    monkeypatch.setattr("app.core.config.settings.LOGIN_ACCOUNT_RATE_LIMIT", 2)
    monkeypatch.setattr("app.core.config.settings.USER_JOB_RATE_LIMIT", 2)
    monkeypatch.setattr("app.core.config.settings.ADMIN_JOB_RATE_LIMIT", 4)


def test_consume_sets_window_and_limits(fake_redis):
    for _ in range(2):
        rate_limit.consume("b", limit=2, window_sec=60, message="too many")
    assert 0 < fake_redis.ttl("ai_extension:ratelimit:b") <= 60
    with pytest.raises(ApiError) as exc_info:
        rate_limit.consume("b", limit=2, window_sec=60, message="too many")
    assert exc_info.value.status_code == 429
    assert exc_info.value.message == "too many"


def test_consume_fails_closed_when_redis_is_down():
    broken = MagicMock()
    broken.pipeline.return_value.execute.side_effect = redis.ConnectionError("down")
    with (
        patch("app.services.rate_limit.get_redis", return_value=broken),
        pytest.raises(ApiError) as exc_info,
    ):
        rate_limit.consume("b", limit=1, window_sec=60, message="x")
    assert exc_info.value.status_code == 503


def test_job_limit_is_higher_for_admins(limits):
    for _ in range(2):
        rate_limit.check_job({"username": "u", "is_admin": False})
    with pytest.raises(ApiError):
        rate_limit.check_job({"username": "u", "is_admin": False})
    for _ in range(4):
        rate_limit.check_job({"username": "boss", "is_admin": True})
    with pytest.raises(ApiError):
        rate_limit.check_job({"username": "boss", "is_admin": True})


def test_login_is_limited_per_account_case_insensitively(client, limits, monkeypatch):
    monkeypatch.setattr("app.api.auth.wiki_clientlogin", lambda u, p: WikiLogin("Kim", {}))
    monkeypatch.setattr("app.api.auth.user_auth_info", lambda session: {"username": "Kim"})
    for name in ("kim", "KIM "):
        assert login_request(client, data={"username": name, "password": "pw"}).status_code == 200
    response = login_request(client, data={"username": "Kim", "password": "pw"})
    assert response.status_code == 429
    assert response.json()["code"] == "RATE_LIMITED"


def _stub_wiki_login(monkeypatch):
    monkeypatch.setattr("app.api.auth.wiki_clientlogin", lambda u, p: WikiLogin(u, {}))
    monkeypatch.setattr(
        "app.api.auth.user_auth_info", lambda session: {"username": session["username"]}
    )


def test_login_is_limited_per_real_ip_behind_a_trusted_proxy(limits, monkeypatch):
    _stub_wiki_login(monkeypatch)
    client = TestClient(app, client=TRUSTED_PEER)
    headers = {"X-Real-IP": "203.0.113.9"}
    for i in range(3):
        response = login_request(
            client, data={"username": f"u{i}", "password": "pw"}, headers=headers
        )
        assert response.status_code == 200
    blocked = login_request(client, data={"username": "u9", "password": "pw"}, headers=headers)
    assert blocked.status_code == 429
    other_ip = login_request(
        client,
        data={"username": "u9", "password": "pw"},
        headers={"X-Real-IP": "198.51.100.1"},
    )
    assert other_ip.status_code == 200


def test_untrusted_peer_cannot_escape_the_login_limit_with_x_real_ip(limits, monkeypatch):
    _stub_wiki_login(monkeypatch)
    client = TestClient(app, client=("203.0.113.50", 50000))
    statuses = [
        login_request(
            client,
            data={"username": f"u{i}", "password": "pw"},
            headers={"X-Real-IP": f"198.51.100.{i}"},
        ).status_code
        for i in range(4)
    ]
    assert statuses == [200, 200, 200, 429]


def test_previews_do_not_spend_the_job_limit(limits, monkeypatch):
    monkeypatch.setattr("app.core.config.settings.PREVIEW_RATE_LIMIT", 3)
    session = {"username": "u", "is_admin": False}
    for _ in range(3):
        rate_limit.check_preview(session)
    with pytest.raises(ApiError) as caught:
        rate_limit.check_preview(session)
    assert caught.value.code == "RATE_LIMITED"
    for _ in range(2):
        rate_limit.check_job(session)

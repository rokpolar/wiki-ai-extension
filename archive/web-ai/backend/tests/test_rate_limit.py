"""호출 횟수 제한 테스트 — 로그인(IP·계정), 문서 작업(사용자·운영자), Redis 장애 시 거부."""

from unittest.mock import MagicMock, patch

import pytest
import redis

from app.core.errors import ApiError
from app.services import rate_limit
from app.services.auth import WikiLogin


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
        assert (
            client.post("/api/auth/login", data={"username": name, "password": "pw"}).status_code
            == 200
        )
    response = client.post("/api/auth/login", data={"username": "Kim", "password": "pw"})
    assert response.status_code == 429
    assert response.json()["code"] == "RATE_LIMITED"


def test_login_is_limited_per_real_ip(client, limits, monkeypatch):
    monkeypatch.setattr("app.api.auth.wiki_clientlogin", lambda u, p: WikiLogin(u, {}))
    monkeypatch.setattr(
        "app.api.auth.user_auth_info", lambda session: {"username": session["username"]}
    )
    headers = {"X-Real-IP": "203.0.113.9"}
    for i in range(3):
        response = client.post(
            "/api/auth/login", data={"username": f"u{i}", "password": "pw"}, headers=headers
        )
        assert response.status_code == 200
    blocked = client.post(
        "/api/auth/login", data={"username": "u9", "password": "pw"}, headers=headers
    )
    assert blocked.status_code == 429
    other_ip = client.post(
        "/api/auth/login",
        data={"username": "u9", "password": "pw"},
        headers={"X-Real-IP": "198.51.100.1"},
    )
    assert other_ip.status_code == 200


def test_generate_is_rate_limited(user_client, limits):
    task = MagicMock()
    task.delay.return_value.id = "t"
    data = {"text": "내용", "template_name": "인물정보", "page_title": "문서"}
    with patch.dict("app.services.jobs.TASK_BY_TYPE", {"generate": task}):
        codes = [user_client.post("/api/generate", data=data).status_code for _ in range(3)]
    assert codes == [200, 200, 429]
    assert task.delay.call_count == 2

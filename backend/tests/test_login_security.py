"""Public login boundaries, accurate OAuth consent, and nonblocking Redis."""

import asyncio
import re
import threading
from contextvars import ContextVar
from html import unescape
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import anyio
import pytest
from starlette.testclient import TestClient

from app.core.config import settings
from app.core.login_security import (
    LOGIN_MAX_BODY_BYTES,
    LOGIN_MAX_IDENTITY_BYTES,
    LOGIN_MAX_PASSWORD_BYTES,
    LOGIN_MAX_USERNAME_BYTES,
    bounded_login_form,
)
from app.plugin.auth_provider import LOGIN_PATH, provider
from app.services.auth import WikiLogin
from tests.login_helpers import login_request


def oauth_transaction(client, *, name="Third Party", scopes="wiki:read"):
    callback = "https://other.test/callback"
    info = client.post(
        "/register",
        json={
            "redirect_uris": [callback],
            "client_name": name,
            "token_endpoint_auth_method": "none",
            "grant_types": ["authorization_code", "refresh_token"],
            "response_types": ["code"],
            "scope": scopes,
        },
    ).json()
    response = client.get(
        "/authorize",
        params={
            "response_type": "code",
            "client_id": info["client_id"],
            "redirect_uri": callback,
            "code_challenge": "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM",
            "code_challenge_method": "S256",
            "state": "kept-state",
            "scope": scopes,
            "resource": settings.plugin_resource_url,
        },
        follow_redirects=False,
    )
    assert response.status_code == 302, response.text
    return parse_qs(urlsplit(response.headers["location"]).query)["transaction"][0], info


def oauth_form(client, transaction):
    response = client.get("/oauth/wiki-login", params={"transaction": transaction})
    assert response.status_code == 200
    return {
        name: unescape(value)
        for name, value in re.findall(
            r'name="(transaction|csrf_token)" value="([^"]*)"', response.text
        )
    }


@pytest.fixture
def oauth_client():
    from app.plugin.main import create_app

    with TestClient(create_app(), base_url=settings.plugin_public_url) as client:
        yield client


def _stub_login(monkeypatch):
    calls = []

    def login(username, password):
        calls.append((username, password))
        return WikiLogin(username, {})

    monkeypatch.setattr("app.api.auth.wiki_clientlogin", login)
    monkeypatch.setattr(
        "app.api.auth.user_auth_info", lambda session: {"username": session["username"]}
    )
    return calls


@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"Origin": "https://other.test"},
        {"Origin": "https://wiki.test", "Sec-Fetch-Site": "cross-site"},
        {"Origin": "https://wiki.test", "Sec-Fetch-Site": "same-site"},
        {"Origin": "null"},
        {"Origin": "https://wiki.test.attacker.invalid"},
    ],
)
def test_external_login_cannot_set_session_cookie(client, monkeypatch, headers):
    calls = _stub_login(monkeypatch)
    response = client.post(
        "/api/auth/login", data={"username": "attacker", "password": "pw"}, headers=headers
    )
    assert response.status_code == 403
    assert "ai_extension_session" not in response.cookies
    assert not calls


def test_login_csrf_is_browser_bound_and_expires(client, monkeypatch, fake_redis):
    from app.main import app

    calls = _stub_login(monkeypatch)
    client.base_url = "https://wiki.test"
    response = client.get("/api/auth/csrf")
    token = response.json()["csrf_token"]
    assert "HttpOnly" in response.headers["set-cookie"]
    assert "Secure" in response.headers["set-cookie"]
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["referrer-policy"] == "no-referrer"
    headers = {"Origin": "https://wiki.test", "X-CSRF-Token": token}
    body = {"username": "u", "password": "pw"}
    with TestClient(app, base_url="https://wiki.test") as other:
        assert other.post("/api/auth/login", data=body, headers=headers).status_code == 403
    assert (
        client.post(
            "/api/auth/login", data=body, headers={"Origin": "https://wiki.test"}
        ).status_code
        == 403
    )
    fake_redis.flushall()
    assert client.post("/api/auth/login", data=body, headers=headers).status_code == 403
    assert not calls
    assert login_request(client, data=body).status_code == 200


def test_web_login_csrf_survives_bad_password_but_is_consumed_on_success(client, monkeypatch):
    from app.services.auth import WikiAuthError

    client.base_url = "https://wiki.test"
    token = client.get("/api/auth/csrf").json()["csrf_token"]
    headers = {"Origin": "https://wiki.test", "X-CSRF-Token": token}
    body = {"username": "u", "password": "pw"}

    def rejected(*args):
        raise WikiAuthError("wrong password")

    monkeypatch.setattr("app.api.auth.wiki_clientlogin", rejected)
    assert client.post("/api/auth/login", data=body, headers=headers).status_code == 401
    assert client.get("/api/auth/csrf").json()["csrf_token"] == token
    calls = _stub_login(monkeypatch)
    assert client.post("/api/auth/login", data=body, headers=headers).status_code == 200
    assert client.post("/api/auth/login", data=body, headers=headers).status_code == 403
    assert len(calls) == 1
    assert client.get("/api/auth/csrf").json()["csrf_token"] != token


@pytest.mark.parametrize(
    "kind", ["declared", "streamed", "fields", "multipart_fields", "file", "duplicate"]
)
def test_web_login_bounds_before_credentials_and_recovers(client, monkeypatch, kind):
    calls = _stub_login(monkeypatch)
    client.base_url = "https://wiki.test"
    token = client.get("/api/auth/csrf").json()["csrf_token"]
    headers = {"Origin": "https://wiki.test", "X-CSRF-Token": token}
    kwargs = {}
    if kind in {"declared", "streamed"}:
        headers["Content-Type"] = "application/x-www-form-urlencoded"
        payload = b"username=u&password=" + b"x" * LOGIN_MAX_BODY_BYTES
        kwargs["content"] = payload if kind == "declared" else iter([payload[:100], payload[100:]])
    elif kind == "fields":
        kwargs["data"] = {f"f{i}": "x" for i in range(9)}
    elif kind == "multipart_fields":
        kwargs["files"] = [(f"f{i}", (None, "x")) for i in range(9)]
    elif kind == "file":
        kwargs["files"] = {"password": ("pw.txt", b"pw")}
    else:
        kwargs["content"] = "username=u&username=v&password=pw"
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    rejected = client.post("/api/auth/login", headers=headers, **kwargs)
    assert rejected.status_code in {400, 413}, rejected.text
    assert not calls
    assert login_request(client, data={"username": "u", "password": "pw"}).status_code == 200


@pytest.mark.parametrize("scopes", ["wiki:read", "wiki:read wiki:write"])
def test_oauth_consent_shows_actual_unverified_client_and_scopes(oauth_client, scopes):
    transaction, info = oauth_transaction(
        oauth_client, name="ChatGPT <script>alert(1)</script>", scopes=scopes
    )
    response = oauth_client.get("/oauth/wiki-login", params={"transaction": transaction})
    assert "ChatGPT &lt;script&gt;" in response.text
    assert "<script>" not in response.text
    assert info["client_id"] in response.text
    assert "other.test" in response.text
    assert "https://other.test/callback" in response.text
    assert "검증한 이름이 아닙니다" in response.text
    assert "wiki:read" in response.text
    assert ("wiki:write" in response.text) == ("wiki:write" in scopes)
    assert 'value="cancel"' in response.text
    assert response.headers["referrer-policy"] == "strict-origin"


def test_native_oauth_form_and_retry_keep_origin_without_exposing_query(oauth_client, monkeypatch):
    transaction, _ = oauth_transaction(oauth_client)
    response = oauth_client.get(LOGIN_PATH, params={"transaction": transaction})
    assert response.headers.get_list("referrer-policy") == ["strict-origin"]
    assert response.headers["cache-control"] == "no-store"
    assert f'<form method="post" action="{LOGIN_PATH}">' in response.text
    assert 'name="referrer"' not in response.text
    form = oauth_form(oauth_client, transaction)
    monkeypatch.setattr(
        "app.plugin.auth_provider.wiki_clientlogin",
        lambda *_: pytest.fail("empty form must not authenticate"),
    )
    retry = oauth_client.post(
        LOGIN_PATH,
        data={**form, "username": "", "password": ""},
        headers={"Origin": settings.plugin_public_url, "Sec-Fetch-Site": "same-origin"},
    )
    assert retry.status_code == 400
    assert retry.headers.get_list("referrer-policy") == ["strict-origin"]
    assert retry.headers["cache-control"] == "no-store"
    assert f'<form method="post" action="{LOGIN_PATH}">' in retry.text
    assert provider.has_login_transaction(transaction)


@pytest.mark.parametrize("origin", [None, "null", "https://other.test"])
def test_invalid_oauth_origin_stays_rejected_with_no_referrer(oauth_client, monkeypatch, origin):
    transaction, _ = oauth_transaction(oauth_client)
    form = oauth_form(oauth_client, transaction)
    monkeypatch.setattr(
        "app.plugin.auth_provider.wiki_clientlogin",
        lambda *_: pytest.fail("invalid Origin must not authenticate"),
    )
    response = oauth_client.post(
        LOGIN_PATH,
        data={**form, "username": "Alice", "password": "pw"},
        headers={"Origin": origin} if origin is not None else {},
    )
    assert response.status_code == 403
    assert response.headers.get_list("referrer-policy") == ["no-referrer"]
    assert response.headers["cache-control"] == "no-store"
    assert "<form" not in response.text
    assert provider.has_login_transaction(transaction)


def test_expired_oauth_page_keeps_no_referrer(oauth_client):
    response = oauth_client.get(LOGIN_PATH, params={"transaction": "expired"})
    assert response.status_code == 400
    assert response.headers.get_list("referrer-policy") == ["no-referrer"]
    assert response.headers["cache-control"] == "no-store"
    assert "<form" not in response.text


@pytest.mark.parametrize(
    "name", ["nginx-chatgpt-plugin.conf.example", "nginx-main-routes.conf.example"]
)
def test_nginx_oauth_location_bounds_actual_form_route_and_preserves_app_policy(name):
    text = (Path(__file__).resolve().parents[2] / "ops" / name).read_text()
    block = re.search(r"location\s*=\s*" + re.escape(LOGIN_PATH) + r"\s*\{([^}]+)\}", text)
    assert block is not None
    assert re.search(r"client_max_body_size\s+16k\s*;", block[1])
    assert "proxy_pass http://127.0.0.1:49218;" in block[1]
    assert not re.search(r"(?:add_header|proxy_hide_header)\s+Referrer-Policy", block[1])
    assert "location = /oauth/login" not in text


def test_oauth_cancel_consumes_transaction_without_credentials(oauth_client, monkeypatch):
    transaction, _ = oauth_transaction(oauth_client)
    form = oauth_form(oauth_client, transaction)
    monkeypatch.setattr(
        "app.plugin.auth_provider.wiki_clientlogin",
        lambda *_: pytest.fail("cancel must not authenticate"),
    )
    response = oauth_client.post(
        "/oauth/wiki-login",
        data={**form, "action": "cancel"},
        headers={"Origin": settings.plugin_public_url},
        follow_redirects=False,
    )
    assert response.status_code == 302
    assert response.headers["referrer-policy"] == "no-referrer"
    assert response.headers["cache-control"] == "no-store"
    redirect = urlsplit(response.headers["location"])
    assert redirect.hostname == "other.test"
    assert parse_qs(redirect.query) == {"error": ["access_denied"], "state": ["kept-state"]}
    assert not provider.has_login_transaction(transaction)
    replay = oauth_client.post(
        LOGIN_PATH,
        data={**form, "action": "cancel"},
        headers={"Origin": settings.plugin_public_url},
        follow_redirects=False,
    )
    assert replay.status_code == 403
    assert (
        oauth_client.get("/oauth/wiki-login", params={"transaction": transaction}).status_code
        == 400
    )


def test_oauth_requires_origin_and_browser_csrf_and_preserves_pkce(oauth_client, monkeypatch):
    transaction, info = oauth_transaction(oauth_client)
    form = oauth_form(oauth_client, transaction)
    body = {**form, "username": "Alice", "password": "pw"}
    monkeypatch.setattr(
        "app.plugin.auth_provider.wiki_clientlogin", lambda *_: WikiLogin("Alice", {"s": "cookie"})
    )
    monkeypatch.setattr("app.plugin.auth_provider.fetch_user_groups", lambda *_: ["*", "user"])
    for headers, changes in [
        ({}, {}),
        ({"Origin": "https://other.test"}, {}),
        ({"Origin": "null"}, {}),
        ({"Origin": settings.plugin_public_url}, {"csrf_token": "wrong"}),
        ({"Origin": settings.plugin_public_url}, {"csrf_token": "비밀값"}),
    ]:
        response = oauth_client.post("/oauth/wiki-login", data={**body, **changes}, headers=headers)
        assert response.status_code == 403
        assert provider.has_login_transaction(transaction)
    response = oauth_client.post(
        "/oauth/wiki-login",
        data=body,
        headers={"Origin": settings.plugin_public_url},
        follow_redirects=False,
    )
    assert response.status_code == 302
    assert response.headers["referrer-policy"] == "no-referrer"
    redirect = parse_qs(urlsplit(response.headers["location"]).query)
    code = asyncio.run(
        provider.load_authorization_code(
            type("Client", (), {"client_id": info["client_id"]})(), redirect["code"][0]
        )
    )
    assert code.scopes == ["wiki:read"]
    assert code.code_challenge == "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"
    assert str(code.redirect_uri) == "https://other.test/callback"
    assert redirect["state"] == ["kept-state"]
    assert not provider.has_login_transaction(transaction)
    replay = oauth_client.post(
        LOGIN_PATH,
        data=body,
        headers={"Origin": settings.plugin_public_url},
        follow_redirects=False,
    )
    assert replay.status_code == 403


def test_oauth_csrf_retry_and_other_transaction_survive_success(oauth_client, monkeypatch):
    from app.services.auth import WikiAuthError

    transaction, _ = oauth_transaction(oauth_client)
    form = oauth_form(oauth_client, transaction)
    other, _ = oauth_transaction(oauth_client)
    other_form = oauth_form(oauth_client, other)
    headers = {"Origin": settings.plugin_public_url}
    body = {**form, "username": "Alice", "password": "pw"}

    def rejected(*args):
        raise WikiAuthError("wrong password")

    monkeypatch.setattr("app.plugin.auth_provider.wiki_clientlogin", rejected)
    assert oauth_client.post(LOGIN_PATH, data=body, headers=headers).status_code == 400
    assert oauth_form(oauth_client, transaction)["csrf_token"] == form["csrf_token"]
    monkeypatch.setattr(
        "app.plugin.auth_provider.wiki_clientlogin", lambda *_: WikiLogin("Alice", {"s": "cookie"})
    )
    monkeypatch.setattr("app.plugin.auth_provider.fetch_user_groups", lambda *_: ["*", "user"])
    success = oauth_client.post(LOGIN_PATH, data=body, headers=headers, follow_redirects=False)
    assert success.status_code == 302
    assert oauth_client.post(LOGIN_PATH, data=body, headers=headers).status_code == 403
    cancelled = oauth_client.post(
        LOGIN_PATH, data={**other_form, "action": "cancel"}, headers=headers, follow_redirects=False
    )
    assert cancelled.status_code == 302 and not provider.has_login_transaction(other)


def test_oauth_form_limits_before_credentials(oauth_client, monkeypatch):
    transaction, _ = oauth_transaction(oauth_client)
    form = oauth_form(oauth_client, transaction)
    monkeypatch.setattr(
        "app.plugin.auth_provider.wiki_clientlogin",
        lambda *_: pytest.fail("oversized form authenticated"),
    )
    for kwargs in [
        {"data": {**form, "password": "x" * LOGIN_MAX_BODY_BYTES}},
        {"files": [(f"f{i}", (None, "x")) for i in range(9)]},
        {"files": {"password": ("pw.txt", b"pw")}},
    ]:
        response = oauth_client.post(
            "/oauth/wiki-login", headers={"Origin": settings.plugin_public_url}, **kwargs
        )
        assert response.status_code in {400, 413}
        assert provider.has_login_transaction(transaction)


def test_oauth_slow_redis_leaves_event_loop_available(monkeypatch, fake_redis):
    started, release = threading.Event(), threading.Event()
    original = fake_redis.get

    def slow(key):
        started.set()
        assert release.wait(2)
        return original(key)

    monkeypatch.setattr(fake_redis, "get", slow)

    async def run():
        task = asyncio.create_task(provider.get_client("slow-client"))
        for _ in range(100):
            await asyncio.sleep(0.001)
            if started.is_set():
                break
        try:
            assert started.is_set()
            assert not task.done()
        finally:
            release.set()
        assert await task is None

    asyncio.run(run())


@pytest.mark.parametrize(
    ("field", "limit"),
    [
        ("username", LOGIN_MAX_USERNAME_BYTES),
        ("password", LOGIN_MAX_PASSWORD_BYTES),
        ("csrf_token", LOGIN_MAX_IDENTITY_BYTES),
        ("transaction", LOGIN_MAX_IDENTITY_BYTES),
        ("action", LOGIN_MAX_IDENTITY_BYTES),
    ],
)
@pytest.mark.parametrize("multipart", [False, True])
def test_login_field_byte_limits(client, monkeypatch, field, limit, multipart):
    calls = _stub_login(monkeypatch)
    client.base_url = "https://wiki.test"
    token = client.get("/api/auth/csrf").json()["csrf_token"]
    body = {"username": "u", "password": "pw", field: "가" * (limit // 3 + 1)}
    kwargs = (
        {"files": {name: (None, value) for name, value in body.items()}}
        if multipart
        else {"data": body}
    )
    response = client.post(
        "/api/auth/login",
        headers={"Origin": "https://wiki.test", "X-CSRF-Token": token},
        **kwargs,
    )
    assert response.status_code == 400
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["referrer-policy"] == "no-referrer"
    assert "ai_extension_session" not in response.cookies
    assert not calls


@pytest.mark.parametrize("declared_size", [None, "1"])
def test_streamed_login_uses_actual_bytes_before_parser(declared_size, monkeypatch):
    from starlette.exceptions import HTTPException
    from starlette.requests import Request

    chunks = iter([b"x" * 8192, b"x" * 8192, b"x"])
    received = []

    async def receive():
        chunk = next(chunks)
        received.append(len(chunk))
        return {"type": "http.request", "body": chunk, "more_body": True}

    async def must_not_parse(*args, **kwargs):
        pytest.fail("oversized body reached multipart parser")

    monkeypatch.setattr(Request, "form", must_not_parse)
    headers = [(b"content-type", b"multipart/form-data; boundary=test")]
    if declared_size:
        headers.append((b"content-length", declared_size.encode()))
    request = Request({"type": "http", "headers": headers}, receive)
    with pytest.raises(HTTPException) as caught:
        asyncio.run(bounded_login_form(request))
    assert caught.value.status_code == 413
    assert sum(received) == LOGIN_MAX_BODY_BYTES + 1


@pytest.mark.parametrize("oauth", [False, True])
def test_login_ip_throttle_runs_before_form_parser(client, oauth_client, monkeypatch, oauth):
    monkeypatch.setattr(settings, "LOGIN_IP_RATE_LIMIT", 1)
    if oauth:
        transaction, _ = oauth_transaction(oauth_client)
        form = oauth_form(oauth_client, transaction)
        target, path, origin = oauth_client, "/oauth/wiki-login", settings.plugin_public_url
        headers = {"Origin": origin}
        module = "app.plugin.login"
        body = {**form, "username": "u", "password": "pw"}
    else:
        client.base_url = "https://wiki.test"
        token = client.get("/api/auth/csrf").json()["csrf_token"]
        target, path = client, "/api/auth/login"
        headers = {"Origin": "https://wiki.test", "X-CSRF-Token": token}
        module = "app.api.auth"
        body = {"username": "u", "password": "pw"}
    # Rejected input still consumes the IP budget without calling the wiki.
    assert (
        target.post(path, data={**body, "password": "x" * 5000}, headers=headers).status_code == 400
    )

    async def must_not_parse(_request):
        pytest.fail("IP-limited login reached form parser")

    monkeypatch.setattr(f"{module}.bounded_login_form", must_not_parse)
    assert target.post(path, data=body, headers=headers).status_code == 429


def test_oauth_csrf_cannot_be_reused_for_another_transaction(oauth_client, monkeypatch):
    first, _ = oauth_transaction(oauth_client)
    first_form = oauth_form(oauth_client, first)
    second, _ = oauth_transaction(oauth_client)
    second_form = oauth_form(oauth_client, second)
    monkeypatch.setattr(
        "app.plugin.auth_provider.wiki_clientlogin",
        lambda *_: pytest.fail("mismatched transaction authenticated"),
    )
    response = oauth_client.post(
        "/oauth/wiki-login",
        data={**second_form, "csrf_token": first_form["csrf_token"], "action": "cancel"},
        headers={"Origin": settings.plugin_public_url},
        follow_redirects=False,
    )
    assert response.status_code == 403
    assert provider.has_login_transaction(first)
    assert provider.has_login_transaction(second)


def test_redis_timeouts_are_bounded_and_passed_to_client(monkeypatch):
    from pydantic import ValidationError

    from app.core.config import Settings
    from app.core.redis import get_redis, reset_redis_client

    for values in [
        {"REDIS_CONNECT_TIMEOUT_SEC": 0},
        {"REDIS_CONNECT_TIMEOUT_SEC": 31},
        {"REDIS_SOCKET_TIMEOUT_SEC": -1},
        {"REDIS_SOCKET_TIMEOUT_SEC": 61},
    ]:
        with pytest.raises(ValidationError):
            Settings(_env_file=None, **values)
    calls = []
    monkeypatch.setattr("redis.Redis.from_url", lambda *args, **kwargs: calls.append(kwargs))
    reset_redis_client()
    get_redis()
    assert calls[0]["socket_connect_timeout"] == settings.REDIS_CONNECT_TIMEOUT_SEC
    assert calls[0]["socket_timeout"] == settings.REDIS_SOCKET_TIMEOUT_SEC


def test_oauth_redis_write_finishes_on_cancellation_and_keeps_context(monkeypatch, fake_redis):
    from mcp.shared.auth import OAuthClientInformationFull

    from app.core import keys
    from app.plugin.auth_provider import _digest

    marker = ContextVar("oauth-request-context")
    started, release, completed = threading.Event(), threading.Event(), threading.Event()
    original_pipeline = fake_redis.pipeline
    observed = []

    def pipeline(*args, **kwargs):
        pipe = original_pipeline(*args, **kwargs)
        execute = pipe.execute

        def slow_execute():
            observed.append(marker.get())
            started.set()
            assert release.wait(2)
            result = execute()
            completed.set()
            return result

        pipe.execute = slow_execute
        return pipe

    monkeypatch.setattr(fake_redis, "pipeline", pipeline)
    info = OAuthClientInformationFull(
        client_id="cancel-safe", redirect_uris=["https://other.test/callback"]
    )

    async def run():
        marker.set("request-123")
        async with anyio.create_task_group() as group:
            group.start_soon(provider.register_client, info)
            for _ in range(100):
                await anyio.sleep(0.001)
                if started.is_set():
                    break
            try:
                assert started.is_set()
                assert not completed.is_set()
                group.cancel_scope.cancel()
            finally:
                release.set()
        assert completed.is_set()

    anyio.run(run)
    assert observed == ["request-123"]
    assert fake_redis.exists(keys.plugin_oauth_client(_digest("cancel-safe")))

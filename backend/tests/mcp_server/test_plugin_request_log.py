"""ChatGPT MCP 플러그인 요청 진단 로그 — 기록 내용과 비밀값 마스킹."""

import base64
import json
import logging

import pytest
from starlette.testclient import TestClient

from app.core.config import settings
from app.core.redaction import fingerprint, mask, redact_text
from app.mcp_server import request_log

CHATGPT_UA = "Python/3.14 aiohttp/3.13.5"
PUBLIC_IP = "4.218.24.64"


@pytest.fixture
def log_path(tmp_path, monkeypatch):
    path = tmp_path / "logs" / "requests.jsonl"
    monkeypatch.setattr(settings, "PLUGIN_REQUEST_LOG_PATH", str(path))
    return path


@pytest.fixture
def plugin_client(log_path):
    from app.mcp_server.main import create_app

    with TestClient(create_app(), base_url=settings.plugin_public_url) as client:
        client.headers.update({"User-Agent": CHATGPT_UA, "X-Real-IP": PUBLIC_IP})
        yield client


def _records(path) -> list[dict]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def _register(client, **overrides):
    body = {
        "redirect_uris": ["https://chatgpt.com/connector_platform_oauth_redirect"],
        "client_name": "ChatGPT",
        "grant_types": ["authorization_code", "refresh_token"],
        "response_types": ["code"],
        "token_endpoint_auth_method": "client_secret_post",
        "scope": "wiki:read wiki:write",
    }
    body.update(overrides)
    return client.post("/register", json=body)


def test_issuer_matches_the_configured_public_url_exactly(plugin_client):
    """issuer·authorization_servers가 설정값과 문자 단위로 같아야 한다 (끝 "/" 없음)."""
    metadata = plugin_client.get("/.well-known/oauth-authorization-server").json()
    resource = plugin_client.get("/.well-known/oauth-protected-resource/mcp").json()

    assert metadata["issuer"] == settings.plugin_public_url
    assert resource["authorization_servers"] == [settings.plugin_public_url]
    assert resource["resource"] == settings.plugin_resource_url


def test_discovery_requests_are_logged_with_headers_and_bodies(plugin_client, log_path):
    plugin_client.get("/.well-known/oauth-protected-resource/mcp")
    plugin_client.get("/.well-known/openid-configuration")

    first, second = _records(log_path)
    assert first["method"] == "GET"
    assert first["path"] == "/.well-known/oauth-protected-resource/mcp"
    assert first["status"] == 200
    assert first["ip"] == PUBLIC_IP
    assert first["request"]["headers"]["user-agent"] == CHATGPT_UA
    assert first["response"]["body"]["json"]["resource"] == settings.plugin_resource_url
    assert second["path"] == "/.well-known/openid-configuration"
    assert second["status"] == 404


def test_unauthenticated_mcp_call_logs_the_challenge_and_jsonrpc_method(plugin_client, log_path):
    plugin_client.post(
        "/mcp",
        json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
        headers={"Accept": "application/json, text/event-stream"},
    )

    record = _records(log_path)[-1]
    assert record["status"] == 401
    assert "resource_metadata=" in record["response"]["headers"]["www-authenticate"]
    assert record["request"]["body"]["json"]["method"] == "initialize"
    assert "notes" not in record


def test_client_registration_masks_the_issued_secret(plugin_client, log_path):
    response = _register(plugin_client)
    assert response.status_code == 201
    secret = response.json()["client_secret"]
    client_id = response.json()["client_id"]

    raw = log_path.read_text(encoding="utf-8")
    assert secret not in raw
    record = _records(log_path)[-1]
    body = record["response"]["body"]["json"]
    assert body["client_id"] == client_id
    assert body["client_secret"] == fingerprint(secret)
    assert record["request"]["body"]["json"]["redirect_uris"] == [
        "https://chatgpt.com/connector_platform_oauth_redirect"
    ]


def test_authorize_logs_the_redirect_without_the_transaction(plugin_client, log_path):
    client_id = _register(plugin_client).json()["client_id"]
    response = plugin_client.get(
        "/authorize",
        params={
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": "https://chatgpt.com/connector_platform_oauth_redirect",
            "code_challenge": "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM",
            "code_challenge_method": "S256",
            "scope": "wiki:read wiki:write",
            "state": "xyz",
            "resource": settings.plugin_resource_url,
        },
        follow_redirects=False,
    )
    assert response.status_code == 302
    transaction = response.headers["location"].split("transaction=", 1)[1]

    raw = log_path.read_text(encoding="utf-8")
    assert transaction not in raw
    record = _records(log_path)[-1]
    assert record["path"] == "/authorize"
    assert record["query"]["state"] == "xyz"
    assert "/oauth/wiki-login" in record["response"]["headers"]["location"]
    assert record["notes"] == [
        {
            "event": "authorize",
            "result": "login_page",
            "client_id": client_id,
            "redirect_uri": "https://chatgpt.com/connector_platform_oauth_redirect",
            "scopes": ["wiki:read", "wiki:write"],
            "resource": settings.plugin_resource_url,
        }
    ]


def test_authorize_notes_why_a_foreign_resource_is_rejected(plugin_client, log_path):
    client_id = _register(plugin_client).json()["client_id"]
    plugin_client.get(
        "/authorize",
        params={
            "response_type": "code",
            "client_id": client_id,
            "redirect_uri": "https://chatgpt.com/connector_platform_oauth_redirect",
            "code_challenge": "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM",
            "code_challenge_method": "S256",
            "state": "xyz",
            "resource": "https://evil.example/mcp",
        },
        follow_redirects=False,
    )

    note = _records(log_path)[-1]["notes"][0]
    assert note["result"] == "invalid_target"
    assert note["resource"] == "https://evil.example/mcp"
    assert note["expected"] == settings.plugin_resource_url


def test_login_form_never_logs_the_password(plugin_client, log_path, monkeypatch):
    def reject(transaction, username, password):
        raise ValueError("로그인 요청이 만료되었습니다. ChatGPT에서 다시 연결해 주세요.")

    monkeypatch.setattr("app.mcp_server.auth.provider.provider.complete_wiki_login", reject)
    from tests.mcp_server.test_login_security import oauth_form, oauth_transaction

    transaction, _ = oauth_transaction(plugin_client)
    form = oauth_form(plugin_client, transaction)
    plugin_client.post(
        "/oauth/wiki-login",
        data={**form, "username": "alice", "password": "hunter2-pw"},
        headers={"Origin": settings.plugin_public_url},
    )

    raw = log_path.read_text(encoding="utf-8")
    assert "hunter2-pw" not in raw
    assert transaction not in raw
    record = _records(log_path)[-1]
    form = record["request"]["body"]["form"]
    assert form["password"] == "[redacted]"
    assert form["username"] == "alice"
    assert form["transaction"] == fingerprint(transaction)
    assert record["response"]["body"]["error"].startswith("로그인 요청이 만료")
    assert record["notes"][0] == {
        "event": "wiki_login",
        "result": "rejected",
        "username": "alice",
        "error_type": "ValueError",
        "error": "로그인 요청이 만료되었습니다. ChatGPT에서 다시 연결해 주세요.",
    }


@pytest.mark.parametrize("succeeds", [False, True])
def test_login_emit_masks_referer_and_location_secrets(
    plugin_client, log_path, monkeypatch, succeeds
):
    from tests.mcp_server.test_login_security import oauth_form, oauth_transaction

    transaction, _ = oauth_transaction(plugin_client)
    form = oauth_form(plugin_client, transaction)
    sentinel = "authorization-code-sentinel"

    def complete(*_):
        if not succeeds:
            raise ValueError("Login rejected")
        return f"https://other.test/callback?code={sentinel}&state=kept"

    monkeypatch.setattr("app.mcp_server.auth.provider.provider.complete_wiki_login", complete)
    response = plugin_client.post(
        "/oauth/wiki-login",
        data={**form, "username": "alice", "password": "private-password"},
        headers={
            "Origin": settings.plugin_public_url,
            "Referer": (
                f"{settings.plugin_public_url}/oauth/wiki-login?transaction={transaction}"
                "&access_token=referer-access-secret#refresh_token=fragment-refresh-secret"
            ),
        },
        follow_redirects=False,
    )
    assert response.status_code == (302 if succeeds else 400)
    assert response.headers["referrer-policy"] == ("no-referrer" if succeeds else "strict-origin")
    assert response.headers["cache-control"] == "no-store"
    raw = log_path.read_text()
    for secret in (
        transaction,
        sentinel,
        "referer-access-secret",
        "fragment-refresh-secret",
        "private-password",
        form["csrf_token"],
    ):
        assert secret not in raw
    record = _records(log_path)[-1]
    assert "[sha256:" in record["request"]["headers"]["referer"]
    if succeeds:
        assert "[sha256:" in record["response"]["headers"]["location"]


def test_token_request_masks_code_verifier_secret_and_tokens(plugin_client, log_path):
    basic = base64.b64encode(b"client-abc:secret-xyz").decode()
    plugin_client.post(
        "/token",
        data={
            "grant_type": "authorization_code",
            "code": "sff_code_value",
            "code_verifier": "verifier-value",
            "redirect_uri": "https://chatgpt.com/connector_platform_oauth_redirect",
        },
        headers={"Authorization": f"Basic {basic}"},
    )

    raw = log_path.read_text(encoding="utf-8")
    for secret in ("sff_code_value", "verifier-value", "secret-xyz", basic):
        assert secret not in raw
    record = _records(log_path)[-1]
    assert record["request"]["auth"] == {
        "scheme": "Basic",
        "client_id": "client-abc",
        "client_secret": fingerprint("secret-xyz"),
    }
    assert record["request"]["body"]["form"]["grant_type"] == "authorization_code"


def test_bearer_token_is_fingerprinted_and_rejection_reason_noted(plugin_client, log_path):
    plugin_client.post(
        "/mcp",
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
        headers={
            "Authorization": "Bearer sff_at_not_issued",
            "Accept": "application/json, text/event-stream",
        },
    )

    raw = log_path.read_text(encoding="utf-8")
    assert "sff_at_not_issued" not in raw
    record = _records(log_path)[-1]
    assert record["status"] == 401
    assert record["request"]["auth"] == {
        "scheme": "Bearer",
        "credential": fingerprint("sff_at_not_issued"),
    }
    assert record["notes"] == [{"event": "access_token", "result": "unknown_or_expired"}]


def test_only_in_container_requests_without_a_proxy_header_are_skipped():
    def scope(host):
        return {"type": "http", "client": (host, 50000)}

    # docker healthcheck: 컨테이너 안 127.0.0.1, nginx 헤더 없음
    assert request_log.should_skip(scope("127.0.0.1"), {})
    # nginx(호스트)에서 온 요청은 X-Real-IP가 있으므로 남긴다
    assert not request_log.should_skip(scope("127.0.0.1"), {"x-real-ip": PUBLIC_IP})
    assert not request_log.should_skip(scope("172.18.0.1"), {})


def test_requests_are_still_served_when_the_log_file_cannot_be_opened(
    tmp_path, monkeypatch, caplog
):
    blocker = tmp_path / "not-a-dir"
    blocker.write_text("x")
    monkeypatch.setattr(settings, "PLUGIN_REQUEST_LOG_PATH", str(blocker / "requests.jsonl"))
    from app.mcp_server.main import create_app

    with caplog.at_level(logging.INFO, logger="app.plugin.requests"):
        with TestClient(create_app()) as client:
            response = client.get("/.well-known/oauth-authorization-server")
    assert response.status_code == 200
    messages = [r.getMessage() for r in caplog.records]
    assert any("요청 로그 파일을 열지 못했습니다" in m for m in messages)
    assert any("GET /.well-known/oauth-authorization-server 200" in m for m in messages)


def test_large_bodies_are_truncated_and_still_redacted():
    capture = request_log._Capture(40)
    capture.add(b'{"client_secret":"abcdefghijklmnopqrstuvwxyz0123456789","x":1}')
    rendered = request_log._render_body(capture, "application/json")
    assert rendered["truncated"] is True
    assert "abcdefghij" not in rendered["text"]
    assert '"client_secret":"[redacted]"' in rendered["text"]


def test_mask_and_redact_text_helpers():
    assert mask({"password": "p", "nested": {"refresh_token": "rt"}, "code": -32600}) == {
        "password": "[redacted]",
        "nested": {"refresh_token": fingerprint("rt")},
        "code": -32600,
    }
    assert mask({"wiki_cookies": {"session": "abc"}}) == {"wiki_cookies": {"session": "[redacted]"}}
    assert redact_text("grant_type=refresh_token&refresh_token=sff_rt_x&x=1") == (
        "grant_type=refresh_token&refresh_token=[redacted]&x=1"
    )


HOST_META = {
    "openai/userLocation": {"city": "Test City", "country": "KR"},
    "openai/userAgent": "Mozilla/5.0 Secret Browser",
    "openai/locale": "ko-KR",
}


def test_host_metadata_is_not_kept_in_parsed_bodies():
    body = {"method": "tools/call", "params": {"name": "get_profile", "_meta": HOST_META}}
    logged = json.dumps(mask(body), ensure_ascii=False)
    assert "get_profile" in logged
    assert "Test City" not in logged and "Secret Browser" not in logged


@pytest.mark.parametrize("cut", [None, 70, 95])
def test_host_metadata_is_removed_from_truncated_bodies(cut):
    text = json.dumps({"params": {"_meta": HOST_META, "name": "get_profile"}})
    redacted = redact_text(text[:cut])
    assert "Test City" not in redacted and "Secret Browser" not in redacted
    if cut is None:
        assert "get_profile" in redacted

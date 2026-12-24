"""ChatGPT MCP 플러그인 요청 진단 로그 — 기록 내용과 비밀값 마스킹."""

import asyncio
import base64
import json
import logging
import threading
import time
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from app.core.config import settings
from app.core.redaction import fingerprint, mask, redact_text
from app.mcp_server import request_log
from tests.support.plugin import TRUSTED_PEER

CHATGPT_UA = "Python/3.14 aiohttp/3.13.5"
PUBLIC_IP = "203.0.113.42"


class _LogPath(type(Path())):
    """기록은 별도 스레드가 쓰므로, 읽기 전에 대기 중인 줄을 모두 파일로 내보낸다."""

    writers: list = []

    def read_text(self, *args, **kwargs):
        for writer in self.writers:
            writer.flush()
        return super().read_text(*args, **kwargs)


@pytest.fixture
def log_path(tmp_path, monkeypatch):
    path = _LogPath(tmp_path / "logs" / "requests.jsonl")
    writers = []

    class Writer(request_log._JsonlWriter):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            writers.append(self)

    monkeypatch.setattr(_LogPath, "writers", writers)
    monkeypatch.setattr(request_log, "_JsonlWriter", Writer)
    monkeypatch.setattr(settings, "PLUGIN_REQUEST_LOG_PATH", str(path))
    yield path
    for writer in writers:
        writer.close()


@pytest.fixture
def plugin_client(log_path):
    from app.mcp_server.main import create_app

    with TestClient(
        create_app(), base_url=settings.plugin_public_url, client=TRUSTED_PEER
    ) as client:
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
    """issuer와 authorization_servers가 설정값과 문자 단위로 같아야 한다 (끝 "/" 없음)."""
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
        raise ValueError("로그인 요청이 만료되었습니다. MCP 클라이언트에서 다시 연결해 주세요.")

    monkeypatch.setattr("app.mcp_server.auth.provider.provider.complete_wiki_login", reject)
    from tests.support.login_security import oauth_form, oauth_transaction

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
        "error": "로그인 요청이 만료되었습니다. MCP 클라이언트에서 다시 연결해 주세요.",
    }


@pytest.mark.parametrize("succeeds", [False, True])
def test_login_emit_masks_referer_and_location_secrets(
    plugin_client, log_path, monkeypatch, succeeds
):
    from tests.support.login_security import oauth_form, oauth_transaction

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


TOKEN_BODY = "Zq7-_wVu9876543210Zq7-_wVu9876543210Zq7-_wV"
ISSUED_TOKENS = [f"sff_{kind}_{TOKEN_BODY}" for kind in ("upl", "pat", "at", "rt", "code")]
BODY_LIMIT = 16 * 1024


def _tool_result(data: dict) -> dict:
    """FastMCP처럼 결과를 content[0].text의 JSON 문자열과 structuredContent에 함께 싣는다."""
    return {
        "jsonrpc": "2.0",
        "id": 1,
        "result": {
            "content": [{"type": "text", "text": json.dumps(data, indent=2)}],
            "structuredContent": data,
        },
    }


def _serve(body: bytes, content_type: str, *, notes=(), error=None, path="/mcp", **request):
    """주어진 응답을 돌려주는 앱을 요청 로그 미들웨어로 감싸 한 번 호출한다."""
    from app.core.request_context import note

    async def app(scope, receive, send):
        while (await receive()).get("more_body"):
            pass
        for event, fields in notes:
            note(event, **fields)
        if error:
            raise error
        headers = [(b"content-type", content_type.encode())]
        await send({"type": "http.response.start", "status": 200, "headers": headers})
        await send({"type": "http.response.body", "body": body})

    client = TestClient(
        request_log.RequestLogMiddleware(app), raise_server_exceptions=False, client=TRUSTED_PEER
    )
    request.setdefault("json", {"jsonrpc": "2.0", "id": 1, "method": "tools/call"})
    headers = {"X-Real-IP": PUBLIC_IP, **request.pop("headers", {})}
    response = client.post(path, headers=headers, **request)
    if not error:
        assert response.content == body


@pytest.fixture
def logged(log_path, caplog):
    """파일과 콘솔 양쪽에 비밀값이 없는지 확인하고 마지막 기록을 돌려준다."""
    caplog.set_level(logging.INFO, logger="app.plugin.requests")

    def check(*secrets):
        raw = log_path.read_text(encoding="utf-8")
        console = "\n".join(
            r.getMessage() for r in caplog.records if r.name == "app.plugin.requests"
        )
        assert "POST" in console
        for secret in (TOKEN_BODY[:4], *secrets):
            assert secret not in raw
            assert secret not in console
        return _records(log_path)[-1], console

    return check


@pytest.mark.parametrize("token", ISSUED_TOKENS)
@pytest.mark.parametrize("sse", [False, True])
def test_tool_results_never_log_issued_tokens(logged, token, sse):
    result = _tool_result(
        {
            "sessionId": "session-1",
            "token": token,
            "instructions": f"curl -H 'Authorization: Bearer {token}'",
            "outcome": "saved",
            "page_title": "Example Case",
            "revision_id": 4321,
        }
    )
    body = json.dumps(result)
    if sse:
        _serve(f"event: message\r\ndata: {body}\r\n\r\n".encode(), "text/event-stream")
    else:
        _serve(body.encode(), "application/json")

    record, _ = logged()
    logged_body = record["response"]["body"]
    if sse:
        data = json.loads(logged_body["text"].split("data: ", 1)[1])
        assert data["result"]["structuredContent"]["token"] == "[redacted]"
    else:
        data = logged_body["json"]
        assert data["result"]["structuredContent"]["token"] == fingerprint(token)
    text = json.loads(data["result"]["content"][0]["text"])
    assert text == {
        "sessionId": "session-1",
        "token": "[redacted]",
        "instructions": "curl -H 'Authorization: Bearer [redacted]'",
        "outcome": "saved",
        "page_title": "Example Case",
        "revision_id": 4321,
    }


@pytest.mark.parametrize("sse", [False, True])
def test_redacted_records_still_feed_the_request_report(logged, log_path, sse):
    from app.cli.request_report import read_calls, summarize

    data = {"token": ISSUED_TOKENS[0], "outcome": "saved", "revision_id": 4321}
    body = json.dumps(_tool_result(data))
    _serve(
        f"data: {body}\n\n".encode() if sse else body.encode(),
        "text/event-stream" if sse else "application/json",
        json={"method": "tools/call", "params": {"name": "submit_document", "arguments": {}}},
    )
    logged()
    summary = summarize(read_calls(log_path))
    assert summary["revisions"] == [4321]
    assert [item["outcome"] for item in summary["outcomes"]] == ["saved"]


@pytest.mark.parametrize("sse", [False, True])
@pytest.mark.parametrize("secret", [ISSUED_TOKENS[0], "opaque-secret-value"])
def test_secrets_across_the_capture_limit_are_redacted(logged, secret, sse):
    """토큰 앞, 안, 뒤, 그리고 닫는 따옴표 바로 앞에서 16 KiB 한도에 걸리는 경우."""
    assert settings.PLUGIN_REQUEST_LOG_MAX_BODY_BYTES == BODY_LIMIT
    prefix = "data: " if sse else ""
    content_type = "text/event-stream" if sse else "application/json"

    def body(padding: int) -> str:
        data = {"revision_id": 4321, "pad": "x" * padding, "token": secret, "saved": True}
        return prefix + json.dumps(
            {"result": {"content": [{"type": "text", "text": json.dumps(data)}]}}
        )

    start = body(0).index(secret)
    # kept: 한도 안에 들어오는 비밀값 글자 수. 길이 이상이면 \" 일부 또는 전부가 남는다.
    for kept in (-3, 0, 1, 9, len(secret) - 1, len(secret), len(secret) + 1, len(secret) + 2):
        text = body(BODY_LIMIT - start - kept)
        assert text.index(secret) + kept == BODY_LIMIT
        _serve(text.encode(), content_type)
        record, _ = logged(secret[:9])
        rendered = record["response"]["body"]
        assert rendered["truncated"] is True
        assert "4321" in rendered["text"]
        if kept > 0:
            assert '\\"token\\": \\"[redacted]\\"' in rendered["text"]


def test_truncated_form_body_is_redacted(logged):
    form = "grant_type=refresh_token&pad=" + "x" * (BODY_LIMIT - 60) + "&refresh_token="
    _serve(
        b"{}",
        "application/json",
        json=None,
        content=form + ISSUED_TOKENS[3],
        headers={"Content-Type": "application/x-www-form-urlencoded"},
    )
    record, _ = logged()
    assert record["request"]["body"]["truncated"] is True
    assert record["request"]["body"]["text"].endswith("&refresh_token=[redacted]")


@pytest.mark.parametrize("token", ISSUED_TOKENS)
def test_notes_are_redacted_in_the_file_and_console(logged, token):
    notes = [
        ("upload", {"detail": f"session {token}", "body": json.dumps({"secret": "opaque-value"})}),
        # 콘솔 요약이 잘리는 위치에 토큰이 걸친다.
        ("padding", {"detail": "y" * (request_log.SUMMARY_NOTES_MAX_CHARS - 170) + " " + token}),
        ("direct", {"token": token}),
    ]
    _serve(b"{}", "application/json", notes=notes)
    record, console = logged("opaque-value")
    assert record["notes"][0]["detail"] == "session [redacted]"
    assert record["notes"][2]["token"] == fingerprint(token)
    assert "session [redacted]" in console


@pytest.mark.parametrize("token", ISSUED_TOKENS)
def test_errors_are_redacted_in_the_file_and_console(logged, token):
    detail = json.dumps({"text": json.dumps({"token": "opaque-value", "status": "denied"})})
    _serve(b"", "text/plain", error=RuntimeError(f"upstream rejected {token}: {detail}"))
    record, console = logged("opaque-value")
    assert record["status"] == 500
    assert record["error"]["message"].startswith("upstream rejected [redacted]: ")
    assert "denied" in record["error"]["message"]
    assert "error=RuntimeError: upstream rejected [redacted]" in console


def test_paths_queries_and_headers_never_log_issued_tokens(logged):
    token = ISSUED_TOKENS[0]
    _serve(
        f'<title>{token}</title><p class="error">{token}</p>'.encode(),
        "text/html",
        path=f"/upload/{token}?next={token}&{token}",
        headers={
            "User-Agent": f"agent {token}",
            "Referer": f"https://a.test/{token}",
            "Authorization": token,
        },
    )
    record, _ = logged()
    assert record["path"] == "/upload/[redacted]"
    assert record["request"]["headers"]["user-agent"] == "agent [redacted]"
    assert record["request"]["auth"]["credential"] == fingerprint(token)


# ─── 파일 쓰기 스레드 ──────────────────────────────────────────────────────


def _lines(path) -> list[str]:
    return path.read_text(encoding="utf-8").splitlines()


def test_writer_keeps_order_across_rotation_and_flushes_on_close(tmp_path):
    path = tmp_path / "requests.jsonl"
    writer = request_log._JsonlWriter(str(path), 2000, 50)
    expected = [f"line-{number:04d}" for number in range(900)]
    for line in expected:
        writer.write(line)
    writer.close()
    rotated = sorted(tmp_path.glob("requests.jsonl.*"), key=lambda p: -int(p.suffix[1:]))
    assert rotated
    assert [line for file in [*rotated, path] for line in _lines(file)] == expected
    # 같은 앱을 다시 시작하면 이어서 쓴다.
    writer.write("after-restart")
    writer.close()
    assert _lines(path)[-1] == "after-restart"
    writer.close()


def _blocked_writer(tmp_path, monkeypatch, **kwargs):
    writer = request_log._JsonlWriter(str(tmp_path / "requests.jsonl"), 10**6, 1, **kwargs)
    started, release, threads = threading.Event(), threading.Event(), []
    handle = writer._handler.handle

    def slow(record):
        threads.append(threading.current_thread())
        started.set()
        assert release.wait(5)
        return handle(record)

    monkeypatch.setattr(writer._handler, "handle", slow)
    return writer, started, release, threads


def test_slow_disk_does_not_hold_up_the_caller(tmp_path, monkeypatch):
    writer, started, release, threads = _blocked_writer(tmp_path, monkeypatch)
    begin = time.perf_counter()
    writer.write("first")
    writer.write("second")
    assert time.perf_counter() - begin < 1
    assert started.wait(5)
    release.set()
    writer.close()
    assert _lines(tmp_path / "requests.jsonl") == ["first", "second"]
    assert threading.current_thread() not in threads


def test_full_queue_drops_new_lines_and_reports_how_many(tmp_path, monkeypatch, caplog):
    writer, started, release, _ = _blocked_writer(tmp_path, monkeypatch, queue_size=2)
    writer.write("0")
    assert started.wait(5)
    for number in range(1, 6):
        writer.write(str(number))
    release.set()
    writer.flush()
    writer.write("later")
    writer.close()
    assert _lines(tmp_path / "requests.jsonl") == ["0", "1", "2", "later"]
    assert "요청 로그 3건을 기록하지 못했습니다" in caplog.text


def test_shutdown_is_reported_only_after_the_log_is_written(log_path):
    order = []

    async def app(scope, receive, send):
        await receive()
        await send({"type": "lifespan.startup.complete"})
        middleware.writer.write("last request")
        await receive()
        await send({"type": "lifespan.shutdown.complete"})

    middleware = request_log.RequestLogMiddleware(app)

    async def receive():
        return {"type": "lifespan"}

    async def send(message):
        written = Path(log_path).exists() and Path(str(log_path)).read_text() == "last request\n"
        order.append((message["type"], written, middleware.writer._thread is None))

    asyncio.run(middleware({"type": "lifespan"}, receive, send))
    assert order[-1] == ("lifespan.shutdown.complete", True, True)


def test_first_sse_chunk_is_sent_before_the_stream_ends(log_path):
    from app.core.http import SecurityHeadersMiddleware

    sent = []

    async def app(scope, receive, send):
        headers = [(b"content-type", b"text/event-stream")]
        await send({"type": "http.response.start", "status": 200, "headers": headers})
        await send({"type": "http.response.body", "body": b"data: 1\n\n", "more_body": True})
        assert [message["type"] for message in sent] == [
            "http.response.start",
            "http.response.body",
        ]
        await send({"type": "http.response.body", "body": b"data: 2\n\n"})

    async def receive():
        return {"type": "http.request"}

    async def send(message):
        sent.append(message)

    scope = {"type": "http", "method": "GET", "path": "/mcp", "headers": [], "client": None}
    stack = request_log.RequestLogMiddleware(SecurityHeadersMiddleware(app))
    asyncio.run(stack(scope, receive, send))
    assert [message.get("body") for message in sent[1:]] == [b"data: 1\n\n", b"data: 2\n\n"]
    assert (b"x-content-type-options", b"nosniff") in sent[0]["headers"]


def test_log_uses_the_peer_when_the_proxy_is_not_trusted():
    headers = {"x-real-ip": PUBLIC_IP}
    assert request_log._client_ip({"client": ("172.18.0.1", 1)}, headers) == "172.18.0.1"
    assert request_log._client_ip({"client": ("127.0.0.1", 1)}, headers) == PUBLIC_IP

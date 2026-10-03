"""ChatGPT MCP 플러그인 — OAuth 세션, 앱 기동, 쓰기 제한."""

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from mcp.server.auth.provider import TokenError
from starlette.testclient import TestClient

from app.core import keys
from app.core.config import settings
from app.core.errors import ApiError
from app.plugin import tools
from app.plugin.auth_provider import _digest, provider
from app.plugin.sessions import WikiSessionRejected

CLIENT = SimpleNamespace(client_id="chatgpt")
SCOPES = ["wiki:read", "wiki:write"]
ROOT = Path(__file__).resolve().parents[2]


def _groups(monkeypatch, groups: list[str] | None = None, error: ApiError | None = None) -> None:
    def fetch(username: str, cookies: dict) -> list[str]:
        if error:
            raise error
        return list(groups or ["*", "user"])

    monkeypatch.setattr("app.plugin.sessions.fetch_user_groups", fetch)


def _mint_access(**overrides):
    fields = {
        "client_id": "chatgpt",
        "scopes": SCOPES,
        "resource": settings.plugin_resource_url,
        "subject": "alice",
        "wiki_cookies": {"session": "abc"},
    }
    fields.update(overrides)
    return provider._mint_access_token(**fields)


def _mint_refresh(**overrides):
    fields = {
        "client_id": "chatgpt",
        "scopes": SCOPES,
        "resource": settings.plugin_resource_url,
        "subject": "alice",
        "wiki_cookies": {"session": "abc"},
    }
    fields.update(overrides)
    return provider._mint_refresh_token(**fields)


def _stub_tool_auth(
    monkeypatch, groups: list[str] | None = None, rejected: str | None = None
) -> None:
    from mcp.server.auth.provider import AccessToken

    access = AccessToken(
        token="sff_at_test",
        client_id="chatgpt",
        scopes=SCOPES,
        resource=settings.plugin_resource_url,
    )
    monkeypatch.setattr(tools, "get_access_token", lambda: access)
    monkeypatch.setattr(
        tools.provider,
        "wiki_session_for_access_token",
        lambda token: {"username": "alice", "wiki_cookies": {"session": "abc"}},
    )

    def live(username: str, cookies: dict):
        if rejected:
            raise WikiSessionRejected(rejected)
        return list(groups or ["*", "user"])

    monkeypatch.setattr(tools, "live_wiki_groups", live)


def test_mcp_descriptor_uses_streamable_http():
    payload = json.loads((ROOT / "chatgpt-plugin" / ".mcp.json").read_text())
    assert payload["mcpServers"]["sffwiki"]["type"] == "streamable-http"


def test_plugin_app_serves_oauth_metadata_and_login():
    from app.plugin.main import create_app

    app = create_app()

    paths = [getattr(route, "path", None) for route in app.routes]
    assert "/oauth/wiki-login" in paths
    assert "/mcp" in paths

    with TestClient(app) as client:
        metadata = client.get("/.well-known/oauth-authorization-server")
        assert metadata.status_code == 200
        assert metadata.json()["issuer"].rstrip("/") == settings.plugin_public_url.rstrip("/")
        login = client.get("/oauth/wiki-login")
        assert login.status_code == 400


def test_refresh_rotates_tokens_for_an_approved_session(monkeypatch):
    _groups(monkeypatch)
    old_token, refresh = _mint_refresh()
    assert "resource" not in type(refresh).model_fields

    issued = asyncio.run(provider.exchange_refresh_token(CLIENT, refresh, SCOPES))

    assert issued.access_token
    assert issued.refresh_token != old_token
    loaded = asyncio.run(provider.load_access_token(issued.access_token))
    assert loaded is not None
    assert loaded.resource == settings.plugin_resource_url
    assert provider.wiki_session_for_access_token(issued.access_token)["username"] == "alice"


def test_access_token_rejects_a_different_resource(monkeypatch):
    _groups(monkeypatch)
    token, _access = _mint_access(resource="https://evil.example/mcp")
    assert asyncio.run(provider.load_access_token(token)) is None


def test_access_token_is_revoked_when_the_account_is_no_longer_approved(monkeypatch, fake_redis):
    _groups(monkeypatch, ["*", "user", "pending"])
    token, _access = _mint_access()
    assert asyncio.run(provider.load_access_token(token)) is None
    assert fake_redis.get(keys.plugin_oauth_access(_digest(token))) is None


def test_refresh_rejects_an_expired_wiki_session(monkeypatch, fake_redis):
    _groups(
        monkeypatch,
        error=ApiError(401, "WIKI_SESSION_EXPIRED", "위키 로그인이 만료되었습니다."),
    )
    token, refresh = _mint_refresh()

    with pytest.raises(TokenError) as caught:
        asyncio.run(provider.exchange_refresh_token(CLIENT, refresh, SCOPES))

    assert caught.value.error == "invalid_grant"
    assert fake_redis.get(keys.plugin_oauth_refresh(_digest(token))) is None


def test_refresh_still_rotates_when_the_wiki_is_down(monkeypatch):
    _groups(
        monkeypatch,
        error=ApiError(503, "WIKI_UNAVAILABLE", "위키에서 계정 상태를 확인하지 못했습니다."),
    )
    _old, refresh = _mint_refresh()
    issued = asyncio.run(provider.exchange_refresh_token(CLIENT, refresh, SCOPES))
    assert issued.access_token
    assert issued.refresh_token


def test_write_tools_share_the_job_rate_limit(monkeypatch):
    _stub_tool_auth(monkeypatch)
    for _ in range(settings.USER_JOB_RATE_LIMIT):
        tools._write_session()
    with pytest.raises(ApiError) as caught:
        tools._write_session()
    assert caught.value.code == "RATE_LIMITED"


def test_read_tools_do_not_consume_the_write_limit(monkeypatch):
    _stub_tool_auth(monkeypatch)
    for _ in range(settings.USER_JOB_RATE_LIMIT + 5):
        session = tools._session()
    assert session.username == "alice"
    tools._write_session()


def test_pending_account_cannot_use_tools(monkeypatch):
    _stub_tool_auth(monkeypatch, rejected="승인된 SFFWiki 계정만 플러그인을 사용할 수 있습니다.")
    with pytest.raises(PermissionError):
        tools._session()


# ─── 회귀 테스트: 코드 리뷰 보안·무결성 수정 ───────────────────────────────


def _auth_code(code_value: str, client_id: str = "chatgpt"):
    from mcp.server.auth.provider import AuthorizationCode
    from pydantic import AnyUrl

    return AuthorizationCode(
        code=code_value,
        client_id=client_id,
        scopes=SCOPES,
        expires_at=9_999_999_999,
        code_challenge="x",
        redirect_uri=AnyUrl("https://chatgpt.com/cb"),
        redirect_uri_provided_explicitly=True,
        resource=settings.plugin_resource_url,
        subject="alice",
    )


def _store_code(fake_redis, code_value: str) -> None:
    fake_redis.setex(
        keys.plugin_oauth_code(_digest(code_value)),
        300,
        json.dumps(
            {
                "code": _auth_code(code_value).model_dump(mode="json"),
                "wiki_username": "alice",
                "wiki_cookies": {"session": "abc"},
            }
        ),
    )


async def _race(coro_factory, count: int = 5):
    return await asyncio.gather(*(coro_factory() for _ in range(count)), return_exceptions=True)


def test_authorization_code_cannot_be_redeemed_twice_concurrently(monkeypatch, fake_redis):
    _groups(monkeypatch)
    _store_code(fake_redis, "sff_code_race")
    code = _auth_code("sff_code_race")

    results = asyncio.run(_race(lambda: provider.exchange_authorization_code(CLIENT, code)))

    issued = [r for r in results if not isinstance(r, BaseException)]
    rejected = [r for r in results if isinstance(r, TokenError)]
    assert len(issued) == 1
    assert len(rejected) == len(results) - 1
    assert all(r.error == "invalid_grant" for r in rejected)


def test_refresh_token_cannot_be_rotated_twice_concurrently(monkeypatch):
    _groups(monkeypatch)
    _token, refresh = _mint_refresh()

    results = asyncio.run(_race(lambda: provider.exchange_refresh_token(CLIENT, refresh, SCOPES)))

    assert len([r for r in results if not isinstance(r, BaseException)]) == 1
    assert all(isinstance(r, TokenError) for r in results if isinstance(r, BaseException))


def test_refresh_token_of_another_client_is_rejected_and_consumed(monkeypatch, fake_redis):
    _groups(monkeypatch)
    token, refresh = _mint_refresh(client_id="other-client")
    with pytest.raises(TokenError):
        asyncio.run(provider.exchange_refresh_token(CLIENT, refresh, SCOPES))
    assert fake_redis.get(keys.plugin_oauth_refresh(_digest(token))) is None


def _register(client_id: str = "dcr-client"):
    from mcp.shared.auth import OAuthClientInformationFull

    info = OAuthClientInformationFull(
        client_id=client_id,
        redirect_uris=["https://chatgpt.com/cb"],
        token_endpoint_auth_method="none",
    )
    asyncio.run(provider.register_client(info))
    return info


def test_registered_clients_expire_unless_they_obtain_tokens(monkeypatch, fake_redis):
    _register("unused")
    key = keys.plugin_oauth_client(_digest("unused"))
    assert 0 < fake_redis.ttl(key) <= settings.PLUGIN_UNUSED_CLIENT_TTL_SEC
    assert fake_redis.zscore(keys.PLUGIN_OAUTH_CLIENT_INDEX, _digest("unused")) is not None

    _register("chatgpt")
    _groups(monkeypatch)
    _store_code(fake_redis, "sff_code_keep")
    asyncio.run(provider.exchange_authorization_code(CLIENT, _auth_code("sff_code_keep")))
    assert fake_redis.ttl(keys.plugin_oauth_client(_digest("chatgpt"))) > (
        settings.PLUGIN_REFRESH_TOKEN_TTL_SEC
    )


def _register_request(client, ip: str = "203.0.113.7"):
    return client.post(
        "/register",
        json={"redirect_uris": ["https://chatgpt.com/cb"], "token_endpoint_auth_method": "none"},
        headers={"X-Real-IP": ip},
    )


def test_client_registration_is_rate_limited_per_ip(monkeypatch):
    from app.plugin.main import create_app

    app = create_app()

    monkeypatch.setattr(settings, "PLUGIN_REGISTER_IP_RATE_LIMIT", 2)
    with TestClient(app) as client:
        assert _register_request(client).status_code == 201
        assert _register_request(client).status_code == 201
        blocked = _register_request(client)
        assert blocked.status_code == 429
        assert blocked.json()["error"] == "slow_down"
        assert _register_request(client, ip="198.51.100.9").status_code == 201


def test_client_registration_stops_at_the_total_cap(monkeypatch, fake_redis):
    from app.plugin.main import create_app

    app = create_app()

    monkeypatch.setattr(settings, "PLUGIN_MAX_OAUTH_CLIENTS", 1)
    with TestClient(app) as client:
        assert _register_request(client).status_code == 201
        full = _register_request(client, ip="198.51.100.9")
        assert full.status_code == 503
        assert full.json()["error"] == "temporarily_unavailable"
    assert fake_redis.zcard(keys.PLUGIN_OAUTH_CLIENT_INDEX) == 1


def test_expired_clients_do_not_count_toward_the_cap(monkeypatch, fake_redis):
    from app.plugin.main import create_app

    app = create_app()

    monkeypatch.setattr(settings, "PLUGIN_MAX_OAUTH_CLIENTS", 1)
    fake_redis.zadd(keys.PLUGIN_OAUTH_CLIENT_INDEX, {"stale": 1})
    with TestClient(app) as client:
        assert _register_request(client).status_code == 201


def _mcp_headers(token: str, session_id: str | None = None) -> dict:
    headers = {
        "Authorization": f"Bearer {token}",
        "Accept": "application/json, text/event-stream",
        "MCP-Protocol-Version": "2025-06-18",
    }
    if session_id:
        headers["Mcp-Session-Id"] = session_id
    return headers


def _mcp_tools_list(client, token: str):
    """세션 스트림 모드라 initialize로 세션을 연 뒤에 tools/list를 보낸다."""
    init = client.post(
        "/mcp",
        json={
            "jsonrpc": "2.0",
            "id": 0,
            "method": "initialize",
            "params": {
                "protocolVersion": "2025-06-18",
                "capabilities": {"elicitation": {}},
                "clientInfo": {"name": "test", "version": "0"},
            },
        },
        headers=_mcp_headers(token),
    )
    assert init.status_code == 200, init.text
    session_id = init.headers.get("mcp-session-id")
    assert session_id
    client.post(
        "/mcp",
        json={"jsonrpc": "2.0", "method": "notifications/initialized"},
        headers=_mcp_headers(token, session_id),
    )
    return client.post(
        "/mcp",
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
        headers=_mcp_headers(token, session_id),
    )


def test_tools_list_without_a_session_is_rejected(monkeypatch):
    """세션 스트림에서는 initialize 없는 호출을 받지 않는다 (확인 창 왕복 채널이 없으므로)."""
    from app.plugin.main import create_app

    _groups(monkeypatch)
    token, _ = _mint_access(scopes=["wiki:read"])
    with TestClient(create_app()) as client:
        response = client.post(
            "/mcp",
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
            headers=_mcp_headers(token),
        )
    assert response.status_code == 400


def test_read_only_token_can_reach_mcp_and_metadata_advertises_both_scopes(monkeypatch):
    from app.plugin.main import create_app

    app = create_app()

    _groups(monkeypatch)
    token, _ = _mint_access(scopes=["wiki:read"])
    with TestClient(app) as client:
        assert _mcp_tools_list(client, token).status_code == 200
        metadata = client.get("/.well-known/oauth-protected-resource/mcp").json()
    assert metadata["scopes_supported"] == SCOPES


def test_read_only_token_cannot_use_write_tools(monkeypatch):
    from mcp.server.auth.provider import AccessToken

    _stub_tool_auth(monkeypatch)
    read_only = AccessToken(
        token="sff_at_ro",
        client_id="chatgpt",
        scopes=["wiki:read"],
        resource=settings.plugin_resource_url,
    )
    monkeypatch.setattr(tools, "get_access_token", lambda: read_only)
    assert tools._session().username == "alice"
    with pytest.raises(PermissionError, match="wiki:write"):
        tools._write_session()


class _FakeWikiApi:
    """mediawiki.revisions가 쓰는 WikiApi 대역 — 편집 요청 파라미터를 기록한다."""

    edits: list[dict] = []
    revision = 7
    exists = True
    error = None

    def __init__(self, **_kwargs):
        pass

    def token(self, _kind):
        return "csrf"

    def get(self, **_params):
        if not type(self).exists:
            return {"query": {"pages": [{"missing": True}]}}
        return {
            "query": {
                "pages": [
                    {
                        "pageid": 1,
                        "title": "문서",
                        "revisions": [
                            {
                                "revid": type(self).revision,
                                "slots": {"main": {"content": "기존"}},
                            }
                        ],
                    }
                ]
            }
        }

    def post(self, **params):
        if type(self).error:
            raise type(self).error
        type(self).edits.append(params)
        return {"edit": {"result": "Success", "title": "문서"}}


@pytest.fixture
def fake_wiki_api(monkeypatch):
    from app.integrations.mediawiki import revisions

    _FakeWikiApi.edits = []
    _FakeWikiApi.revision = 7
    _FakeWikiApi.exists = True
    _FakeWikiApi.error = None
    monkeypatch.setattr(revisions, "WikiApi", _FakeWikiApi)
    return _FakeWikiApi


def test_update_saves_wikitext_verbatim_and_asserts_the_user(fake_wiki_api):
    from app.integrations.mediawiki.revisions import update_page

    text = (
        "{{틀}}\n== 개요 ==\n- 원래 불릿\n**별표 유지**\n## 마크다운 아님\n"
        "<nowiki>[a](https://x.example)</nowiki>\n"
    )
    update_page(
        "문서",
        text,
        base_revision_id=7,
        summary="s",
        wiki_cookies={"s": "1"},
        wiki_username="alice",
    )
    edit = fake_wiki_api.edits[0]
    assert edit["text"] == text
    assert edit["assert"] == "user"
    assert edit["assertuser"] == "alice"
    assert edit["baserevid"] == 7
    assert edit["nocreate"] == 1


def test_update_tool_does_not_rewrite_existing_content(monkeypatch, fake_wiki_api):
    from app.plugin.main import mcp

    _stub_tool_auth(monkeypatch)
    text = "== 개요 ==\n- 원래 불릿\n**별표 유지**\n"
    asyncio.run(
        mcp.call_tool(
            "update_wiki_page",
            {"page_title": "문서", "base_revision_id": 7, "new_wikitext": text},
        )
    )
    assert fake_wiki_api.edits[0]["text"] == text


def test_edit_assertion_failure_becomes_permission_error(fake_wiki_api):
    from app.integrations.mediawiki import WikiApiError, WikiPermissionError
    from app.integrations.mediawiki.revisions import create_page

    fake_wiki_api.error = WikiApiError("x", code="assertnameduserfailed")
    with pytest.raises(WikiPermissionError):
        create_page("새 문서", "본문", summary="s", wiki_cookies={"s": "1"}, wiki_username="alice")


@pytest.mark.parametrize(
    ("body", "content_type"),
    [
        (b"<html><script>alert(1)</script></html>", "image/png"),
        (b"<svg onload=alert(1)>", "image/jpeg"),
    ],
)
def test_chatgpt_image_is_validated_by_bytes_not_headers(monkeypatch, body, content_type):
    from app.integrations.http import FetchResult
    from app.plugin import files

    monkeypatch.setattr(
        files,
        "fetch",
        lambda url, **kw: FetchResult(url, 200, {"content-type": content_type}, body),
    )
    with pytest.raises(ValueError, match="지원하지 않는 이미지"):
        files.download_chatgpt_image(
            {"download_url": "https://files.example/x", "mime_type": "image/png"}
        )


def test_chatgpt_image_mime_comes_from_signature(monkeypatch):
    from app.integrations.http import FetchResult
    from app.plugin import files

    png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 8
    monkeypatch.setattr(
        files,
        "fetch",
        lambda url, **kw: FetchResult(url, 200, {"content-type": "image/jpeg"}, png),
    )
    image = files.download_chatgpt_image({"download_url": "https://files.example/x"})
    assert image["mime"] == "image/png"


def test_photos_allowed_follows_the_confirmation_dialog():
    from mcp.server.elicitation import AcceptedElicitation, DeclinedElicitation

    from app.plugin.tools import PhotoConsent, _photos_allowed

    class Ctx:
        def __init__(self, result):
            self.result = result

        async def elicit(self, message, schema):
            assert schema is PhotoConsent
            assert "2장" in message
            return self.result

    allowed = asyncio.run(
        _photos_allowed(Ctx(AcceptedElicitation(data=PhotoConsent(decision="allow"))), 2, "갤러리")
    )
    skipped = asyncio.run(_photos_allowed(Ctx(DeclinedElicitation()), 2, "갤러리"))
    assert allowed["decision"] == "allow"
    assert allowed["error_code"] is None
    assert skipped["decision"] == "user_declined"
    assert skipped["error_code"] == "user_declined"
    assert skipped["decision"] != "approval_unavailable"


def test_elicit_failure_is_not_a_user_decline():
    from mcp.shared.exceptions import MCPError

    from app.plugin.tools import _photos_allowed

    class Ctx:
        async def elicit(self, message, schema):
            raise MCPError(-32603, "no back channel")

    result = asyncio.run(_photos_allowed(Ctx(), 1, "정보 상자"))
    assert result["decision"] == "approval_unavailable"
    assert result["error_code"] == "approval_unavailable"
    assert result["correlation_id"]


def test_chatgpt_file_schema_matches_the_server_object():
    """모델 화면의 경로 문자열과 서버 스키마의 파일 객체는 다른 층이다.

    서버 inputSchema는 download_url과 file_id를 가진 객체여야 한다.
    """
    from app.plugin.main import mcp

    parameters = mcp._tool_manager._tools["upload_wiki_images"].parameters
    file_schema = parameters["$defs"]["ChatGPTFile"]
    assert file_schema["type"] == "object"
    assert "download_url" in file_schema["properties"]
    assert "file_id" in file_schema["properties"]
    assert parameters["properties"]["images"]["items"]["$ref"].endswith("ChatGPTFile")
    create = mcp._tool_manager._tools["create_wiki_page"].parameters
    assert create["$defs"]["ChatGPTFile"]["type"] == "object"


def test_create_does_not_upload_anything_when_the_page_exists(monkeypatch):
    from app.integrations.mediawiki.revisions import PageSnapshot
    from app.plugin.main import mcp

    _stub_tool_auth(monkeypatch)
    uploads: list = []
    monkeypatch.setattr(tools, "is_template_allowed", lambda name: True)
    monkeypatch.setattr(tools, "get_template_data", lambda name: {"params": {"사진": {}}})
    monkeypatch.setattr(
        tools,
        "get_page_snapshot",
        lambda title, **kw: PageSnapshot(title, True, 3, None, "기존", "https://wiki.test/x"),
    )
    monkeypatch.setattr(tools, "download_chatgpt_image", lambda info: uploads.append(info))
    monkeypatch.setattr(
        tools, "upload_representative_image", lambda *a, **kw: uploads.append("rep")
    )
    monkeypatch.setattr(tools, "upload_gallery_images", lambda *a, **kw: uploads.append("gal"))

    with pytest.raises(Exception, match="이미 있습니다"):
        asyncio.run(
            mcp.call_tool(
                "create_wiki_page",
                {
                    "page_title": "기존 문서",
                    "template_name": "틀",
                    "fields": {},
                    "body_wikitext": "본문",
                    "representative_image": {"download_url": "https://f/x", "file_id": "1"},
                },
            )
        )
    assert uploads == []


def test_extract_dcinside_post_returns_title_and_body(monkeypatch):
    from pathlib import Path

    from app.integrations.dcinside import InvalidDcUrlError
    from app.plugin.sources import extract_dcinside_post

    html = (Path(__file__).parent / "fixtures" / "dcinside" / "sff_1626743.html").read_text(
        encoding="utf-8"
    )
    monkeypatch.setattr("app.plugin.sources.DcClient.get_html", lambda self, url, params=None: html)
    post = extract_dcinside_post("https://gall.dcinside.com/mgallery/board/view/?id=sff&no=1626743")
    assert post["title"] == "흰둥이 슬림팬 3종 비교"
    assert "신분증랭각 구형 TF-12015-W" in post["body_text"]
    assert post["image_count"] == 4
    assert post["truncated"] is False

    with pytest.raises(InvalidDcUrlError):
        extract_dcinside_post("https://example.com/not-dc")

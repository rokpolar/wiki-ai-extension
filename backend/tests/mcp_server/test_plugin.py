"""ChatGPT MCP 플러그인 — OAuth 세션, 앱 기동, 쓰기 제한."""

import asyncio

import pytest
from mcp.server.auth.provider import TokenError
from starlette.testclient import TestClient

from app.core import keys
from app.core.config import settings
from app.core.errors import ApiError
from app.mcp_server import context as tools
from app.mcp_server.auth.provider import _digest, provider
from tests.support.mcp_tools import tool_definition
from tests.support.plugin import (
    CLIENT,
    SCOPES,
    _auth_code,
    _groups,
    _mcp_headers,
    _mcp_tools_list,
    _mint_access,
    _mint_refresh,
    _race,
    _register,
    _register_request,
    _store_code,
    _stub_tool_auth,
)
from tests.support.tool_dependencies import patch_tool_dependency


def test_plugin_app_serves_oauth_metadata_and_login():
    from app.mcp_server.main import create_app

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
    assert refresh.resource == settings.plugin_resource_url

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


def test_refresh_token_of_another_client_is_rejected_without_consuming(monkeypatch, fake_redis):
    _groups(monkeypatch)
    token, refresh = _mint_refresh(client_id="other-client")
    with pytest.raises(TokenError):
        asyncio.run(provider.exchange_refresh_token(CLIENT, refresh, SCOPES))
    assert fake_redis.get(keys.plugin_oauth_refresh(_digest(token))) is not None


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


def test_client_registration_is_rate_limited_per_ip(monkeypatch):
    from app.mcp_server.main import create_app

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
    from app.mcp_server.main import create_app

    app = create_app()

    monkeypatch.setattr(settings, "PLUGIN_MAX_OAUTH_CLIENTS", 1)
    with TestClient(app) as client:
        assert _register_request(client).status_code == 201
        full = _register_request(client, ip="198.51.100.9")
        assert full.status_code == 503
        assert full.json()["error"] == "temporarily_unavailable"
    assert fake_redis.zcard(keys.PLUGIN_OAUTH_CLIENT_INDEX) == 1


def test_expired_clients_do_not_count_toward_the_cap(monkeypatch, fake_redis):
    from app.mcp_server.main import create_app

    app = create_app()

    monkeypatch.setattr(settings, "PLUGIN_MAX_OAUTH_CLIENTS", 1)
    fake_redis.zadd(keys.PLUGIN_OAUTH_CLIENT_INDEX, {"stale": 1})
    with TestClient(app) as client:
        assert _register_request(client).status_code == 201


def test_tools_list_without_a_session_is_rejected(monkeypatch):
    """세션 스트림에서는 initialize 없는 호출을 받지 않는다 (확인 창 왕복 채널이 없으므로)."""
    from app.mcp_server.main import create_app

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
    from app.mcp_server.main import create_app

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
    patch_tool_dependency(monkeypatch, "get_access_token", lambda: read_only)
    assert tools._session().username == "alice"
    with pytest.raises(PermissionError, match="wiki:write"):
        tools._write_session()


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


def test_text_update_is_retired_and_writes_nothing(monkeypatch, fake_wiki_api):
    from app.mcp_server.main import mcp

    _stub_tool_auth(monkeypatch)
    text = "== 개요 ==\n- 원래 불릿\n**별표 유지**\n"
    result = asyncio.run(
        mcp.call_tool(
            "update_wiki_page",
            {"page_title": "문서", "base_revision_id": 7, "new_wikitext": text},
        )
    )
    assert fake_wiki_api.edits == []
    assert '"document_workflow_required"' in str(result)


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
    from app.images import files
    from app.integrations.http import FetchResult

    monkeypatch.setattr(
        files,
        "fetch",
        lambda url, **kw: FetchResult(url, 200, {"content-type": content_type}, body),
    )
    with pytest.raises(files.ImageRejected) as exc_info:
        files.download_chatgpt_image(
            {"download_url": "https://files.example/x", "mime_type": "image/png"}
        )
    assert exc_info.value.error_code == "invalid_image"


def test_chatgpt_image_mime_comes_from_signature(monkeypatch):
    from app.images import files
    from app.integrations.http import FetchResult
    from tests.image_samples import png

    monkeypatch.setattr(
        files,
        "fetch",
        lambda url, **kw: FetchResult(url, 200, {"content-type": "image/jpeg"}, png()),
    )
    image = files.download_chatgpt_image({"download_url": "https://files.example/x"})
    assert image["mime"] == "image/png"
    assert (image["width"], image["height"]) == (2, 2)


def test_chatgpt_file_schema_matches_the_server_object():
    """모델 화면의 경로 문자열과 서버 스키마의 파일 객체는 다른 층이다.

    서버 inputSchema는 download_url과 file_id를 가진 객체여야 한다.
    """
    from app.mcp_server.main import mcp

    parameters = tool_definition(mcp, "create_wiki_page").parameters
    file_schema = parameters["$defs"]["ChatGPTFile"]
    assert file_schema["type"] == "object"
    assert "download_url" in file_schema["properties"]
    assert "file_id" in file_schema["properties"]
    assert "ChatGPTFile" in str(parameters["properties"]["representative_image"])
    create = tool_definition(mcp, "create_wiki_page").parameters
    assert create["$defs"]["ChatGPTFile"]["type"] == "object"


def test_retired_create_uploads_nothing(monkeypatch):
    from app.integrations.mediawiki.revisions import PageSnapshot
    from app.mcp_server.main import mcp
    from app.products import wiki_inputs

    _stub_tool_auth(monkeypatch)
    uploads: list = []
    monkeypatch.setattr(wiki_inputs, "is_template_allowed", lambda name: True)
    patch_tool_dependency(monkeypatch, "get_template_data", lambda name: {"params": {"사진": {}}})
    patch_tool_dependency(
        monkeypatch,
        "get_page_snapshot",
        lambda title, **kw: PageSnapshot(title, True, 3, None, "기존", "https://wiki.test/x"),
    )
    monkeypatch.setattr(
        "app.images.files.download_chatgpt_image", lambda info: uploads.append(info)
    )
    monkeypatch.setattr(
        "app.images.flow.upload_representative_image",
        lambda *a, **kw: uploads.append("rep"),
    )
    patch_tool_dependency(
        monkeypatch, "upload_gallery_reports", lambda *a, **kw: uploads.append("gal")
    )

    result = asyncio.run(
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
    assert '"document_workflow_required"' in str(result)
    assert uploads == []

"""Shared plugin test support."""

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace

from app.core import keys
from app.core.config import settings
from app.core.errors import ApiError
from app.mcp_server import context as tools
from app.mcp_server.auth.provider import _digest, provider
from app.mcp_server.auth.sessions import WikiSessionRejected
from tests.support.fake_wiki import make_support_plugin_fakewikiapi
from tests.support.tool_dependencies import patch_tool_dependency

CLIENT = SimpleNamespace(client_id="chatgpt")

# TestClient's default peer is not an address. X-Real-IP counts only behind a trusted proxy.
TRUSTED_PEER = ("127.0.0.1", 50000)


SCOPES = ["wiki:read", "wiki:write"]


ROOT = Path(__file__).resolve().parents[3]


def _groups(monkeypatch, groups: list[str] | None = None, error: ApiError | None = None) -> None:
    def fetch(username: str, cookies: dict) -> list[str]:
        if error:
            raise error
        return list(groups or ["*", "user"])

    monkeypatch.setattr("app.mcp_server.auth.sessions.fetch_user_groups", fetch)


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
    patch_tool_dependency(monkeypatch, "get_access_token", lambda: access)
    monkeypatch.setattr(
        tools.provider,
        "wiki_session_for_access_token",
        lambda token: {"username": "alice", "wiki_cookies": {"session": "abc"}},
    )

    def live(username: str, cookies: dict):
        if rejected:
            raise WikiSessionRejected(rejected)
        return list(groups or ["*", "user"])

    patch_tool_dependency(monkeypatch, "live_wiki_groups", live)
    from app.core.principal import DraftPrincipal

    patch_tool_dependency(
        monkeypatch,
        "_draft_principal",
        lambda session: DraftPrincipal(session.username, "test-wiki", 1, "test-account"),
    )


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


def _register(client_id: str = "dcr-client"):
    from mcp.shared.auth import OAuthClientInformationFull

    info = OAuthClientInformationFull(
        client_id=client_id,
        redirect_uris=["https://chatgpt.com/cb"],
        token_endpoint_auth_method="none",
    )
    asyncio.run(provider.register_client(info))
    return info


def _register_request(client, ip: str = "203.0.113.7"):
    return client.post(
        "/register",
        json={"redirect_uris": ["https://chatgpt.com/cb"], "token_endpoint_auth_method": "none"},
        headers={"X-Real-IP": ip},
    )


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


_FakeWikiApi = make_support_plugin_fakewikiapi()


def setup_revision_wiki_api(monkeypatch):
    from app.integrations.mediawiki import revisions

    _FakeWikiApi.edits = []
    _FakeWikiApi.revision = 7
    _FakeWikiApi.exists = True
    _FakeWikiApi.error = None
    monkeypatch.setattr(revisions, "WikiApi", _FakeWikiApi)
    return _FakeWikiApi

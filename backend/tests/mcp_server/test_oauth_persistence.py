"""Renewable connections keep current wiki cookies; tokens never contain passwords."""

import asyncio
import contextvars
import json
from urllib.parse import parse_qs, urlsplit

import pytest
from mcp.server import MCPServer
from mcp.server.auth.provider import TokenError

import app.mcp_server.tools as _deps_mcp_server_tools
from app.core import keys
from app.core.config import settings
from app.core.errors import ApiError
from app.mcp_server.auth import oauth_sessions, request_auth
from app.mcp_server.auth.login import LOGIN_PATH, OAUTH_SESSION_COOKIE
from app.mcp_server.auth.provider import WikiOAuthProvider, _digest, provider
from app.mcp_server.auth.sessions import WikiSessionRejected
from app.services import auth
from tests.support.fake_wiki import (
    make_mcp_server_expired_session_is_renewed_and_shared_after_token_refresh_and_provider_restart,
    make_mcp_server_profile_uses_stable_account_id_and_official_connection_schema,
)
from tests.support.login_security import oauth_form, oauth_transaction
from tests.support.plugin import CLIENT, SCOPES, _groups, _mint_refresh, _stub_tool_auth
from tests.support.policy_drafts import _fn
from tests.support.tool_dependencies import patch_tool_dependency


def pending(fake_redis, transaction, **changes):
    fields = {
        "client_id": CLIENT.client_id,
        "scopes": SCOPES,
        "redirect_uri": "https://chatgpt.com/callback",
        "state": "unique-state",
        "code_challenge": "challenge",
        "redirect_uri_provided_explicitly": True,
        "resource": settings.plugin_resource_url,
    }
    fields.update(changes)
    fake_redis.setex(keys.plugin_oauth_transaction(_digest(transaction)), 600, json.dumps(fields))


def remembered():
    return oauth_sessions.create(
        CLIENT.client_id,
        "alice",
        {"session": "s", "UserToken": "remember"},
        scopes=SCOPES,
        redirect_uri="https://chatgpt.com/callback",
    )


def issue():
    return provider._issue_token_pair(
        client_id=CLIENT.client_id,
        scopes=SCOPES,
        resource=settings.plugin_resource_url,
        subject="alice",
        wiki_cookies={"session": "initial", "UserToken": "remembered"},
    )


def test_expired_session_is_renewed_and_shared_after_token_refresh_and_provider_restart(
    monkeypatch, fake_redis
):
    generation = [0]

    Wiki = make_mcp_server_expired_session_is_renewed_and_shared_after_token_refresh_and_provider_restart(
        generation
    )

    monkeypatch.setattr(auth, "WikiApi", Wiki)
    pair = issue()
    loaded = asyncio.run(provider.load_access_token(pair.access_token))
    assert (
        loaded
        and provider.wiki_session_for_access_token(pair.access_token)["wiki_cookies"]["session"]
        == "renewed-1"
    )
    # Rebuilding the provider models a service restart. The connection lives in Redis.
    restarted = WikiOAuthProvider()
    fake_redis.delete(keys.plugin_oauth_access(_digest(pair.access_token)))
    refresh = asyncio.run(restarted.load_refresh_token(CLIENT, pair.refresh_token))
    next_pair = asyncio.run(restarted.exchange_refresh_token(CLIENT, refresh, SCOPES))
    assert (
        restarted.wiki_session_for_access_token(next_pair.access_token)["wiki_cookies"]["session"]
        == "renewed-2"
    )
    next_refresh = asyncio.run(restarted.load_refresh_token(CLIENT, next_pair.refresh_token))
    final = asyncio.run(restarted.exchange_refresh_token(CLIENT, next_refresh, SCOPES))
    assert (
        restarted.wiki_session_for_access_token(final.access_token)["wiki_cookies"]["session"]
        == "renewed-3"
    )
    for key in fake_redis.scan_iter(match="ai_extension:plugin:oauth:*"):
        if fake_redis.type(key) == "string":
            assert "password" not in fake_redis.get(key).casefold()


def test_revoking_connection_invalidates_its_access_and_refresh_tokens_only(monkeypatch):
    _groups(monkeypatch)
    a, b = issue(), issue()
    refresh = asyncio.run(provider.load_refresh_token(CLIENT, a.refresh_token))
    asyncio.run(provider.revoke_token(refresh))
    assert asyncio.run(provider.load_access_token(a.access_token)) is None
    with pytest.raises(TokenError) as caught:
        asyncio.run(provider.exchange_refresh_token(CLIENT, refresh, SCOPES))
    assert caught.value.error == "invalid_grant"
    assert asyncio.run(provider.load_access_token(b.access_token)) is not None


def test_invalid_scope_and_temporary_validation_failure_keep_refresh_token(monkeypatch, fake_redis):
    _groups(monkeypatch)
    token, refresh = _mint_refresh()
    with pytest.raises(TokenError) as caught:
        asyncio.run(provider.exchange_refresh_token(CLIENT, refresh, [*SCOPES, "wiki:admin"]))
    assert caught.value.error == "invalid_scope"
    assert fake_redis.exists(keys.plugin_oauth_refresh(_digest(token)))

    def busy(*args):
        raise ApiError(503, "OAUTH_SESSION_BUSY", "retry")

    with monkeypatch.context() as patch:
        patch.setattr(oauth_sessions, "validate", busy)
        with pytest.raises(ApiError):
            asyncio.run(provider.exchange_refresh_token(CLIENT, refresh, SCOPES))
    assert fake_redis.exists(keys.plugin_oauth_refresh(_digest(token)))
    assert asyncio.run(provider.exchange_refresh_token(CLIENT, refresh, SCOPES)).refresh_token


def test_stale_cookie_update_does_not_replace_a_newer_set(monkeypatch, fake_redis):
    pair = issue()
    payload = json.loads(fake_redis.get(keys.plugin_oauth_access(_digest(pair.access_token))))
    session_key = oauth_sessions._key(payload["wiki_session_id"])
    calls = []

    def concurrent(username, cookies):
        calls.append(dict(cookies))
        if len(calls) == 1:
            current = json.loads(fake_redis.get(session_key))
            current["wiki_cookies"]["session"] = "newer"
            fake_redis.set(session_key, json.dumps(current), keepttl=True)
            cookies["session"] = "stale"
        return ["*", "user"]

    monkeypatch.setattr(oauth_sessions, "live_wiki_groups", concurrent)
    assert oauth_sessions.validate(payload, CLIENT.client_id)["wiki_cookies"]["session"] == "newer"
    assert len(calls) == 2


def test_connection_session_cannot_cross_clients_or_resurrect_after_expiry(monkeypatch, fake_redis):
    _groups(monkeypatch)
    pair = issue()
    payload = json.loads(fake_redis.get(keys.plugin_oauth_access(_digest(pair.access_token))))
    with pytest.raises(WikiSessionRejected):
        oauth_sessions.resolve(payload, "other-client")
    fake_redis.delete(oauth_sessions._key(payload["wiki_session_id"]))
    assert asyncio.run(provider.load_access_token(pair.access_token)) is None


def test_profile_uses_stable_account_id_and_official_connection_schema(monkeypatch):
    _stub_tool_auth(monkeypatch)
    info = {"id": 123, "name": "alice"}

    Wiki = make_mcp_server_profile_uses_stable_account_id_and_official_connection_schema(info)

    patch_tool_dependency(monkeypatch, "WikiApi", Wiki)
    first = _fn("get_connected_profile")().model_dump()
    assert first == {"id": _fn("get_profile")()["account_id"], "name": "alice"}
    assert _fn("get_connected_profile")().model_dump() == first
    server = MCPServer("profile-contract")
    _deps_mcp_server_tools.register_legacy_tools(server)
    descriptors = {t.name: t for t in asyncio.run(server.list_tools())}
    profile = descriptors["get_connected_profile"]
    assert profile.meta["openai/profile"] is True
    assert profile.output_schema["additionalProperties"] is False
    assert profile.output_schema["required"] == ["id", "name"]
    assert not (descriptors["get_profile"].meta or {}).get("openai/profile")
    info["id"] = 456
    assert _fn("get_connected_profile")().id != first["id"]


def test_browser_reauthorization_reuses_same_consent_without_password(monkeypatch, fake_redis):
    from starlette.testclient import TestClient

    from app.mcp_server.main import create_app

    _groups(monkeypatch)
    monkeypatch.setattr(
        "app.mcp_server.auth.provider.wiki_clientlogin",
        lambda *args: pytest.fail("SSO must not ask for a password"),
    )
    session_id = remembered()
    with TestClient(create_app(), base_url=settings.plugin_public_url) as client:
        client.cookies.set(OAUTH_SESSION_COOKIE, session_id, path="/oauth/")
        for transaction in ("first-run", "another-chat"):
            pending(fake_redis, transaction)
            response = client.get(
                LOGIN_PATH, params={"transaction": transaction}, follow_redirects=False
            )
            assert response.status_code == 302
            query = parse_qs(urlsplit(response.headers["location"]).query)
            assert query["state"] == ["unique-state"] and query["code"][0].startswith("sff_code_")
            assert not provider.has_login_transaction(transaction)
            assert "HttpOnly" in response.headers["set-cookie"]
            assert "SameSite=lax" in response.headers["set-cookie"]
            assert "Path=/oauth/" in response.headers["set-cookie"]
            if settings.plugin_public_url.startswith("https://"):
                assert "Secure" in response.headers["set-cookie"]


def test_first_password_login_sets_browser_cookie_and_next_authorization_skips_password(
    monkeypatch,
):
    from starlette.testclient import TestClient

    from app.mcp_server.main import create_app

    _groups(monkeypatch)
    monkeypatch.setattr(
        "app.mcp_server.auth.provider.fetch_user_groups", lambda *args: ["*", "user"]
    )
    calls = []

    def login(username, password):
        calls.append(username)
        assert password == "test-password"
        return auth.WikiLogin("alice", {"session": "s", "UserToken": "remember"})

    monkeypatch.setattr("app.mcp_server.auth.provider.wiki_clientlogin", login)
    with TestClient(create_app(), base_url=settings.plugin_public_url) as client:
        transaction, info = oauth_transaction(client)
        form = oauth_form(client, transaction)
        response = client.post(
            LOGIN_PATH,
            data={**form, "username": "alice", "password": "test-password"},
            headers={"Origin": settings.plugin_public_url, "Sec-Fetch-Site": "same-origin"},
            follow_redirects=False,
        )
        assert response.status_code == 302 and response.cookies.get(OAUTH_SESSION_COOKIE)
        start = client.get(
            "/authorize",
            params={
                "response_type": "code",
                "client_id": info["client_id"],
                "redirect_uri": "https://other.test/callback",
                "scope": "wiki:read",
                "state": "next-chat-state",
                "resource": settings.plugin_resource_url,
                "code_challenge": "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM",
                "code_challenge_method": "S256",
            },
            follow_redirects=False,
        )
        resume = client.get(start.headers["location"], follow_redirects=False)
        assert resume.status_code == 302
        query = parse_qs(urlsplit(resume.headers["location"]).query)
        assert query["state"] == ["next-chat-state"]
        token = client.post(
            "/token",
            data={
                "grant_type": "authorization_code",
                "code": query["code"][0],
                "client_id": info["client_id"],
                "redirect_uri": "https://other.test/callback",
                "resource": settings.plugin_resource_url,
                "code_verifier": "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk",
            },
        )
        assert token.status_code == 200
        assert token.json()["refresh_token"]
        assert calls == ["alice"]


@pytest.mark.parametrize(
    "changes",
    [
        {"client_id": "untrusted"},
        {"redirect_uri": "https://other.test/callback"},
        {"scopes": [*SCOPES, "wiki:admin"]},
    ],
)
def test_browser_cookie_does_not_grant_a_new_client_callback_or_scope(
    monkeypatch, fake_redis, changes
):
    _groups(monkeypatch)
    pending(fake_redis, "changed-request", **changes)
    assert provider.complete_remembered_login("changed-request", remembered()) is None
    assert provider.has_login_transaction("changed-request")


def test_expired_or_unapproved_browser_session_requires_login(monkeypatch, fake_redis):
    _groups(monkeypatch, ["*", "user", "pending"])
    pending(fake_redis, "pending-user")
    session_id = remembered()
    assert provider.complete_remembered_login("pending-user", session_id) is None
    fake_redis.delete(oauth_sessions._key(session_id))
    assert provider.complete_remembered_login("pending-user", session_id) is None
    assert provider.complete_remembered_login("pending-user", "forged") is None


@pytest.mark.parametrize("remember", [False, True])
def test_losing_the_transaction_race_removes_only_a_new_session(monkeypatch, fake_redis, remember):
    _groups(monkeypatch)
    pending(fake_redis, "raced")
    existing = remembered()
    monkeypatch.setattr(
        "app.mcp_server.auth.provider.wiki_clientlogin",
        lambda *args: auth.WikiLogin("alice", {"session": "s"}),
    )
    monkeypatch.setattr(
        "app.mcp_server.auth.provider.fetch_user_groups", lambda *args: ["*", "user"]
    )
    complete = provider._complete_login

    def lose(transaction, *args):
        # Another tab finishes first, after this login has stored or validated its session.
        fake_redis.delete(keys.plugin_oauth_transaction(_digest(transaction)))
        return complete(transaction, *args)

    monkeypatch.setattr(provider, "_complete_login", lose)
    with pytest.raises(ValueError):
        if remember:
            provider.complete_remembered_login("raced", existing)
        else:
            provider.complete_wiki_login("raced", "alice", "pw")
    assert fake_redis.keys("ai_extension:plugin:oauth:wiki_session:*") == [
        oauth_sessions._key(existing)
    ]


# In-request reuse of the authentication check.


@pytest.fixture
def live_checks(monkeypatch):
    """Record every live wiki check; tests change the answer between requests."""
    state = {"calls": 0, "groups": ["*", "user"]}

    def fetch(username, cookies):
        state["calls"] += 1
        return list(state["groups"])

    monkeypatch.setattr("app.mcp_server.auth.sessions.fetch_user_groups", fetch)
    monkeypatch.setattr("app.mcp_server.tools.wiki_pages.list_page_titles", lambda *args: ["Page"])
    return state


@pytest.fixture
def mcp_call():
    from starlette.testclient import TestClient

    from app.mcp_server.main import create_app
    from tests.support.plugin import _mcp_headers, _mcp_tools_list

    with TestClient(create_app(), base_url=settings.plugin_public_url) as client:
        sessions = {}

        def call(token):
            if token not in sessions:
                listed = _mcp_tools_list(client, token)
                sessions[token] = listed.request.headers["mcp-session-id"]
            return client.post(
                "/mcp",
                json={
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {"name": "search_wiki", "arguments": {"query": "p"}},
                },
                headers=_mcp_headers(token, sessions[token]),
            )

        yield call


def test_tool_call_reuses_the_check_of_its_own_request_only(live_checks, mcp_call):
    token = issue().access_token
    assert "Page" in mcp_call(token).text
    for _ in range(2):
        before = live_checks["calls"]
        assert "Page" in mcp_call(token).text
        assert live_checks["calls"] == before + 1
    # Same MCP session: a new restriction applies to the very next request.
    live_checks["groups"] = ["*", "user", "pending"]
    assert mcp_call(token).status_code == 401


def test_tool_asks_the_wiki_when_authentication_could_not(monkeypatch, live_checks, mcp_call):
    token = issue().access_token
    assert "Page" in mcp_call(token).text

    def down(username, cookies):
        live_checks["calls"] += 1
        raise ApiError(503, "WIKI_UNAVAILABLE", "down")

    monkeypatch.setattr("app.mcp_server.auth.sessions.fetch_user_groups", down)
    before = live_checks["calls"]
    assert "Page" not in mcp_call(token).text
    assert live_checks["calls"] == before + 2


def _in_request(check):
    async def app(scope, receive, send):
        check()

    asyncio.run(request_auth.RequestAuthMiddleware(app)({"type": "http"}, None, None))


def test_verified_groups_need_the_same_token_and_session_and_are_used_once():
    session = {"username": "alice", "wiki_cookies": {"s": "1"}}

    def check():
        for token, other in [
            ("b", session),
            ("a", {**session, "username": "bob"}),
            ("a", {**session, "wiki_cookies": {"s": "2"}}),
        ]:
            request_auth.remember("a", session, ["user"])
            assert request_auth.take(token, other) is None
        request_auth.remember("a", session, None)
        assert request_auth.take("a", session) is None
        request_auth.remember("a", session, ["user"])
        assert request_auth.take("a", dict(session)) == ["user"]
        assert request_auth.take("a", session) is None

    _in_request(check)


def test_verified_groups_do_not_outlive_the_request_even_in_a_copied_context():
    session = {"username": "alice", "wiki_cookies": {}}
    leaked = []

    def check():
        request_auth.remember("a", session, ["user"])
        leaked.append(contextvars.copy_context())

    _in_request(check)
    assert leaked[0].run(request_auth.take, "a", session) is None
    leaked[0].run(request_auth.remember, "a", session, ["user"])
    assert leaked[0].run(request_auth.take, "a", session) is None
    # Without the middleware nothing is kept at all.
    request_auth.remember("a", session, ["user"])
    assert request_auth.take("a", session) is None

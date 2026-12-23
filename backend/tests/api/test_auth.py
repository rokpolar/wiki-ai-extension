"""인증/권한 테스트 — pending 무조건 차단, fail-closed, 익명 쿠키 거부, 세션 흐름."""

import json
from http.cookies import SimpleCookie
from unittest.mock import MagicMock

import pytest

from app.core.errors import ApiError
from app.services import auth
from app.services.auth import (
    WikiLogin,
    create_session,
    fetch_user_groups,
    is_admin,
    is_approved,
    require_admin,
    require_approved_session,
)
from tests.login_helpers import login_request
from tests.support.fake_wiki import make_api_auth_fakewikiapi

FakeWikiApi = make_api_auth_fakewikiapi()


@pytest.fixture
def wiki(monkeypatch):
    FakeWikiApi.responses = []
    FakeWikiApi.calls = []
    monkeypatch.setattr(auth, "WikiApi", FakeWikiApi)
    return FakeWikiApi


def _userinfo(name="NewUser", groups=("*", "user"), user_id=5):
    return {"id": user_id, "name": name, "groups": list(groups)}


# ─── 승인 판단 ─────────────────────────────────────────────────────────────


def test_pending_is_blocked_even_with_user_group():
    """MediaWiki는 pending 사용자에게도 user 그룹을 준다 — pending이면 무조건 차단."""
    assert is_approved(["*", "user", "autoconfirmed"]) is True
    assert is_approved(["*", "user", "pending"]) is False


def test_pending_is_blocked_even_for_admins(monkeypatch):
    monkeypatch.setattr("app.core.config.settings.ADMIN_USERNAMES", "Boss")
    assert is_admin("Boss", ["*", "user"]) is True
    assert is_admin("Boss", ["*", "user", "pending"]) is False
    assert is_admin("Sysop", ["*", "user", "sysop"]) is True
    assert is_approved(["*", "user", "sysop", "pending"]) is False


def test_anonymous_groups_are_not_approved():
    assert is_approved(["*"]) is False
    assert is_approved([]) is False


def test_fetch_user_groups_rechecks_block_status(wiki):
    member = _userinfo(groups=("*", "user"))
    wiki.responses = [member, {**member, "blockreason": ""}]
    assert fetch_user_groups("NewUser", {"s": "1"}) == ["*", "user"]
    with pytest.raises(ApiError) as exc_info:
        fetch_user_groups("NewUser", {"s": "1"})
    assert exc_info.value.status_code == 403
    assert wiki.calls == [("groups", "blockinfo")] * 2


def test_fetch_user_groups_fails_closed_when_wiki_down(wiki):
    from app.integrations.mediawiki import WikiUnavailableError

    wiki.responses = [WikiUnavailableError("down")]
    with pytest.raises(ApiError) as exc_info:
        fetch_user_groups("NewUser", {"s": "1"})
    assert exc_info.value.status_code == 503


def test_fetch_user_groups_rejects_expired_or_other_account(wiki):
    wiki.responses = [{"id": 0, "name": "1.2.3.4", "anon": True}, _userinfo(name="Other")]
    for _ in range(2):
        with pytest.raises(ApiError) as exc_info:
            fetch_user_groups("NewUser", {"s": "1"})
        assert exc_info.value.code == "WIKI_SESSION_EXPIRED"


def test_fetch_user_groups_without_cookies_is_expired(wiki):
    with pytest.raises(ApiError) as exc_info:
        fetch_user_groups("NewUser", {})
    assert exc_info.value.status_code == 401
    assert wiki.calls == []


def test_require_approved_session_rejects_pending(wiki):
    wiki.responses = [_userinfo(groups=("*", "user", "pending"))]
    with pytest.raises(ApiError) as exc_info:
        require_approved_session({"username": "NewUser", "wiki_cookies": {"s": "1"}})
    assert exc_info.value.status_code == 403
    assert exc_info.value.code == "APPROVAL_PENDING"


def test_require_approved_session_attaches_groups(wiki):
    wiki.responses = [_userinfo(groups=("*", "user", "sysop"))]
    session = require_approved_session({"username": "NewUser", "wiki_cookies": {"s": "1"}})
    assert session["is_admin"] is True
    assert require_admin(session) is session


def test_require_admin_rejects_regular_user():
    with pytest.raises(ApiError) as exc_info:
        require_admin({"username": "u", "is_admin": False})
    assert exc_info.value.status_code == 403


# ─── 브라우저 위키 쿠키 SSO ────────────────────────────────────────────────


def test_resolve_wiki_login_rejects_anonymous(wiki):
    """익명 userinfo(formatversion=2: anon=true, id=0)는 로그인으로 보지 않는다."""
    wiki.responses = [{"id": 0, "name": "203.0.113.5", "anon": True}]
    assert auth.resolve_wiki_login({"cf_clearance": "x"}) is None


def test_resolve_wiki_login_returns_refreshed_cookies(wiki):
    wiki.responses = [_userinfo(name="WikiUser")]
    login = auth.resolve_wiki_login({"wikisession": "abc"})
    assert login == WikiLogin("WikiUser", {"wikisession": "abc", "refreshed": "1"})


def test_auth_me_requires_login(client, wiki):
    response = client.get("/api/auth/me?bootstrap=false")
    assert response.status_code == 401


def test_auth_me_bootstraps_session_from_wiki_cookies(client, wiki):
    wiki.responses = [_userinfo(name="WikiUser"), _userinfo(name="WikiUser")]
    client.cookies.set("wikisession", "abc")
    response = client.get("/api/auth/me")
    assert response.status_code == 200
    assert response.json() == {"username": "WikiUser", "is_approved": True, "is_admin": False}
    assert "ai_extension_session" in response.cookies


def test_auth_me_uses_existing_session(client, wiki):
    sid = create_session(WikiLogin("ExistingUser", {"wikisession": "old"}))
    # 브라우저에 위키 쿠키가 없으니 쿠키 갱신 확인은 건너뛰고 그룹만 조회한다
    wiki.responses = [_userinfo(name="ExistingUser", groups=("*", "user", "pending"))]
    client.cookies.set("ai_extension_session", sid)
    response = client.get("/api/auth/me?bootstrap=false")
    assert response.status_code == 200
    assert response.json()["is_approved"] is False


def test_auth_me_reports_browser_account_mismatch_without_switching_session(client, wiki):
    sid = create_session(WikiLogin("ExtensionUser", {"wikisession": "old"}))
    client.cookies.set("ai_extension_session", sid)
    client.cookies.set("wikisession", "browser")
    wiki.responses = [_userinfo(name="WikiUser"), _userinfo(name="ExtensionUser")]
    response = client.get("/api/auth/me")
    assert response.status_code == 200
    assert response.json() == {
        "username": "ExtensionUser",
        "is_approved": True,
        "is_admin": False,
        "wiki_username": "WikiUser",
        "account_mismatch": True,
    }
    assert auth.get_session(sid)["username"] == "ExtensionUser"


def test_login_success_sets_cookie(client, monkeypatch, wiki):
    monkeypatch.setattr(
        "app.api.auth.wiki_clientlogin", lambda u, p: WikiLogin("Kim", {"wikisession": "k"})
    )
    wiki.responses = [_userinfo(name="Kim")]
    response = login_request(client, data={"username": "kim", "password": "pw"})
    assert response.status_code == 200
    assert response.json()["username"] == "Kim"
    assert "ai_extension_session" in response.cookies


def test_login_failure_returns_401(client, monkeypatch):
    def _fail(*_args):
        raise auth.WikiAuthError("비밀번호가 틀렸습니다.")

    monkeypatch.setattr("app.api.auth.wiki_clientlogin", _fail)
    response = login_request(client, data={"username": "kim", "password": "bad"})
    assert response.status_code == 401
    assert response.json() == {"error": "비밀번호가 틀렸습니다.", "code": "LOGIN_FAILED"}


def test_wiki_clientlogin_parses_pass(monkeypatch):
    api = MagicMock()
    api.token.return_value = "tok"
    api.post.return_value = {"clientlogin": {"status": "PASS", "username": "Kim"}}
    api.cookies.return_value = {"wikisession": "k"}
    monkeypatch.setattr(auth, "WikiApi", lambda **_kw: api)
    assert auth.wiki_clientlogin("kim", "pw") == WikiLogin("Kim", {"wikisession": "k"})
    assert api.post.call_args.kwargs["logintoken"] == "tok"
    assert api.post.call_args.kwargs["rememberMe"] is True


def test_wiki_clientlogin_raises_on_fail(monkeypatch):
    api = MagicMock()
    api.post.return_value = {"clientlogin": {"status": "FAIL", "message": "잘못된 비밀번호"}}
    monkeypatch.setattr(auth, "WikiApi", lambda **_kw: api)
    with pytest.raises(auth.WikiAuthError, match="잘못된 비밀번호"):
        auth.wiki_clientlogin("kim", "pw")


def test_logout_deletes_session(client, fake_redis):
    sid = create_session(WikiLogin("Kim", {}))
    client.cookies.set("ai_extension_session", sid)
    assert client.post("/api/auth/logout").json() == {"ok": True}
    assert fake_redis.get(f"ai_extension:session:{sid}") is None


@pytest.mark.parametrize(
    "headers",
    [
        {"Origin": "https://evil.test"},
        {"Origin": "null"},
        {"Sec-Fetch-Site": "cross-site"},
        {"Origin": "https://wiki.test", "Sec-Fetch-Site": "cross-site"},
    ],
)
def test_other_sites_cannot_log_the_user_out(client, headers):
    sid = create_session(WikiLogin("Kim", {}))
    client.cookies.set("ai_extension_session", sid)
    response = client.post("/api/auth/logout", headers=headers)
    assert response.status_code == 403
    assert response.json()["code"] == "CSRF_ORIGIN_DENIED"
    assert "set-cookie" not in response.headers
    assert auth.get_session(sid) is not None


def test_same_site_logout_clears_the_cookie_with_its_original_attributes(client):
    sid = create_session(WikiLogin("Kim", {}))
    client.cookies.set("ai_extension_session", sid)
    response = client.post(
        "/api/auth/logout",
        headers={"Origin": "https://wiki.test", "Sec-Fetch-Site": "same-origin"},
    )
    assert response.status_code == 200
    assert auth.get_session(sid) is None
    cookie = SimpleCookie(response.headers["set-cookie"])["ai_extension_session"]
    assert cookie["httponly"] and cookie["secure"]
    assert (cookie["path"], cookie["samesite"], cookie["max-age"]) == ("/", "lax", "0")


# ─── 갱신된 위키 쿠키 저장 ─────────────────────────────────────────────────


def test_renewed_wiki_cookies_are_stored_for_the_next_request(wiki, fake_redis):
    sid = create_session(WikiLogin("Kim", {"wikisession": "old"}))
    fake_redis.expire(f"ai_extension:session:{sid}", 500)
    wiki.responses = [_userinfo(name="Kim")]
    approved = require_approved_session({**auth.get_session(sid), "session_id": sid})
    assert approved["wiki_cookies"] == {"wikisession": "old", "refreshed": "1"}
    stored = auth.get_session(sid)
    assert stored["wiki_cookies"] == approved["wiki_cookies"]
    # 요청 안에서만 쓰는 값은 저장하지 않는다.
    assert set(stored) == {"username", "wiki_cookies", "created_at"}


def test_logout_during_a_request_is_not_undone_by_renewed_cookies(monkeypatch, wiki, fake_redis):
    sid = create_session(WikiLogin("Kim", {"wikisession": "old"}))
    session = {**auth.get_session(sid), "session_id": sid}

    def userinfo(self, *props):
        auth.delete_session(sid)
        return _userinfo(name="Kim")

    monkeypatch.setattr(wiki, "userinfo", userinfo)
    require_approved_session(session)
    assert auth.get_session(sid) is None
    # 브라우저 위키 쿠키로 갱신하는 경로도 삭제된 세션을 되살리지 않는다.
    auth.refresh_session_from_browser(sid, session, {"wikisession": "browser"})
    assert fake_redis.keys("ai_extension:session:*") == []


def test_logout_between_read_and_write_is_not_undone(monkeypatch, fake_redis):
    sid = create_session(WikiLogin("Kim", {"wikisession": "old"}))
    original = json.dumps

    def dumps(value, *args, **kwargs):
        # WATCH와 읽기는 끝났고 저장은 아직 하지 않은 시점이다.
        fake_redis.delete(f"ai_extension:session:{sid}")
        return original(value, *args, **kwargs)

    monkeypatch.setattr(auth.json, "dumps", dumps)
    assert not auth.update_session_cookies(sid, "Kim", {"wikisession": "old"}, {"new": "1"})
    assert auth.get_session(sid) is None


def test_stale_renewal_keeps_newer_cookies(fake_redis):
    sid = create_session(WikiLogin("Kim", {"wikisession": "newer"}))
    assert not auth.update_session_cookies(sid, "Kim", {"wikisession": "old"}, {"late": "1"})
    assert not auth.update_session_cookies(sid, "Lee", {"wikisession": "newer"}, {"late": "1"})
    assert auth.get_session(sid)["wiki_cookies"] == {"wikisession": "newer"}


def test_draft_api_asks_the_wiki_once_and_sees_a_block_on_the_next_request(client, wiki):
    sid = create_session(WikiLogin("Kim", {"wikisession": "k"}))
    client.cookies.set("ai_extension_session", sid)
    member = _userinfo(name="Kim")
    wiki.responses = [member, {**member, "groups": ["*", "user", "pending"]}]
    assert client.get("/api/mcp-drafts/metadata").status_code == 200
    assert wiki.calls == [("groups", "blockinfo")]
    pending = client.get("/api/mcp-drafts/metadata")
    assert (pending.status_code, pending.json()["code"]) == (403, "APPROVAL_PENDING")
    wiki.responses = [{**member, "blockid": 1}]
    blocked = client.get("/api/mcp-drafts/metadata")
    assert (blocked.status_code, blocked.json()["code"]) == (403, "WIKI_BLOCKED")

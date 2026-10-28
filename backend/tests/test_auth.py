"""인증·권한 테스트 — pending 무조건 차단, fail-closed, 익명 쿠키 거부, 세션 흐름."""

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


class FakeWikiApi:
    """WikiApi 대역 — userinfo 응답이나 예외를 미리 정해 둔다."""

    responses: list = []
    calls: list = []

    def __init__(self, *, cookies=None, **_kwargs):
        self._cookies = dict(cookies or {})

    def userinfo(self, *props):
        FakeWikiApi.calls.append(props)
        result = FakeWikiApi.responses.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    def cookies(self):
        return {**self._cookies, "refreshed": "1"}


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


def test_fetch_user_groups_caches_result(wiki):
    wiki.responses = [_userinfo(groups=("*", "user"))]
    assert fetch_user_groups("NewUser", {"s": "1"}) == ["*", "user"]
    assert fetch_user_groups("NewUser", {"s": "1"}) == ["*", "user"]
    assert len(wiki.calls) == 1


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

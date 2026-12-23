"""Authentication and authorization. Use Wiki clientlogin or browser Wiki cookies (SSO). Store
server-side Redis sessions with a sliding SESSION_TTL_SEC. Wiki groups control access:
always deny pending users, even listed admins; require logged-in user membership; fail
closed when groups cannot be verified. Administrators are ADMIN_USERNAMES entries or
sysop/bureaucrat members.
"""

from __future__ import annotations

import json
import secrets
import time
from dataclasses import dataclass
from typing import cast

from fastapi import Cookie, Depends, Response
from redis.exceptions import WatchError

from app.core import keys
from app.core.access import is_admin, is_approved
from app.core.config import settings
from app.core.errors import ApiError
from app.core.redis import get_redis
from app.integrations.mediawiki import WikiApi, WikiApiError, is_logged_in

COOKIE_NAME = "ai_extension_session"


@dataclass(frozen=True)
class WikiLogin:
    username: str
    cookies: dict


class WikiAuthError(Exception):
    """Credentials are invalid or the Wiki refused login."""


# Wiki API.


def wiki_clientlogin(username: str, password: str) -> WikiLogin:
    """Authenticate with Wiki clientlogin. Raise WikiAuthError for authentication failure or
    WikiApiError for server failure.
    """
    api = WikiApi(timeout=10)
    result = api.post(
        action="clientlogin",
        username=username,
        password=password,
        rememberMe=True,
        loginreturnurl=settings.MW_PUBLIC_URL or settings.MW_SITE_URL,
        logintoken=api.token("login"),
    ).get("clientlogin", {})
    if result.get("status") != "PASS":
        raise WikiAuthError(
            result.get("message")
            or result.get("messagecode")
            or "아이디 또는 비밀번호가 올바르지 않습니다."
        )
    return WikiLogin(result.get("username") or username, api.cookies())


def resolve_wiki_login(cookies: dict) -> WikiLogin | None:
    """Return a logged-in browser Wiki user and refreshed cookies, otherwise None."""
    if not cookies:
        return None
    api = WikiApi(cookies=cookies, timeout=10)
    try:
        userinfo = api.userinfo()
    except WikiApiError:
        return None
    if not is_logged_in(userinfo):
        return None
    return WikiLogin(userinfo["name"], api.cookies())


def fetch_user_info(username: str, wiki_cookies: dict) -> dict:
    """Check the live session so a new block takes effect on the next request.

    wiki_cookies is updated in place when the wiki renews the session.
    """
    expired = ApiError(
        401, "WIKI_SESSION_EXPIRED", "위키 로그인이 만료되었습니다. 다시 로그인하세요."
    )
    if not wiki_cookies:
        raise expired
    try:
        api = WikiApi(cookies=wiki_cookies, timeout=10)
        userinfo = api.userinfo("groups", "blockinfo")
    except WikiApiError as exc:
        raise ApiError(
            503,
            "WIKI_UNAVAILABLE",
            "위키에서 계정 상태를 확인하지 못했습니다. 잠시 후 다시 시도하세요.",
        ) from exc
    if not is_logged_in(userinfo) or userinfo.get("name") != username:
        raise expired

    if any(key in userinfo for key in ("blockid", "blockedby", "blockreason", "blockexpiry")):
        raise ApiError(403, "WIKI_BLOCKED", "차단된 위키 계정입니다.")

    # MediaWiki can restore a session through rememberMe and return new cookies.
    # OAuth persists this updated dictionary in its shared connection session.
    wiki_cookies.clear()
    wiki_cookies.update(api.cookies())

    return userinfo


def _groups(userinfo: dict) -> list[str]:
    return [g for g in userinfo.get("groups") or [] if isinstance(g, str)]


def fetch_user_groups(username: str, wiki_cookies: dict) -> list[str]:
    return _groups(fetch_user_info(username, wiki_cookies))


# Authorization.


def user_auth_info(session: dict) -> dict:
    """Return login-user information for the client."""
    groups = _groups(_live_user_info(session))
    return {
        "username": session["username"],
        "is_approved": is_approved(groups),
        "is_admin": is_admin(session["username"], groups),
    }


# Sessions.


def create_session(login: WikiLogin) -> str:
    sid = secrets.token_urlsafe(32)
    save_session(
        sid, {"username": login.username, "wiki_cookies": login.cookies, "created_at": time.time()}
    )
    return sid


def save_session(sid: str, session: dict) -> None:
    get_redis().setex(keys.session(sid), settings.SESSION_TTL_SEC, json.dumps(session))


def update_session_cookies(sid: str, username: str, known: dict, renewed: dict) -> bool:
    """Replace a live session's Wiki cookies if they are still the ones this request read.

    A session deleted in the meantime (logout) stays deleted, and cookies stored by a newer
    request are kept.
    """
    if renewed == known:
        return False
    key = keys.session(sid)
    for _ in range(5):
        with get_redis().pipeline() as pipe:
            try:
                pipe.watch(key)
                raw = pipe.get(key)
                stored = json.loads(cast(str, raw)) if raw else None
                if (
                    not stored
                    or stored.get("username") != username
                    or stored.get("wiki_cookies") != known
                ):
                    return False
                pipe.multi()
                pipe.set(
                    key, json.dumps({**stored, "wiki_cookies": renewed}), xx=True, keepttl=True
                )
                return bool(pipe.execute()[0])
            except WatchError:
                # Extending the sliding TTL also trips WATCH; read the session again.
                continue
    return False


def _live_user_info(session: dict) -> dict:
    """Read live userinfo and keep renewed Wiki cookies in the stored session."""
    cookies = session.get("wiki_cookies") or {}
    known = dict(cookies)
    userinfo = fetch_user_info(session["username"], cookies)
    if sid := session.get("session_id"):
        update_session_cookies(sid, session["username"], known, dict(cookies))
    return userinfo


def get_session(sid: str | None) -> dict | None:
    """Read a session and extend its sliding TTL."""
    if not sid:
        return None
    client = get_redis()
    raw = client.get(keys.session(sid))
    if not raw:
        return None
    client.expire(keys.session(sid), settings.SESSION_TTL_SEC)
    return json.loads(cast(str, raw))


def delete_session(sid: str) -> None:
    get_redis().delete(keys.session(sid))


def set_session_cookie(response: Response, sid: str) -> None:
    response.set_cookie(
        key=COOKIE_NAME,
        value=sid,
        max_age=settings.SESSION_TTL_SEC,
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
        path="/",
    )


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(
        key=COOKIE_NAME, path="/", samesite="lax", httponly=True, secure=settings.cookie_secure
    )


def wiki_cookies_from_browser(request_cookies: dict) -> dict:
    """Keep browser cookies needed for Wiki session checks; exclude our session cookie."""
    return {k: v for k, v in request_cookies.items() if k != COOKIE_NAME}


def refresh_session_from_browser(sid: str, session: dict, request_cookies: dict) -> dict:
    """Refresh session Wiki cookies only when the browser is logged in as the same user."""
    login = resolve_wiki_login(wiki_cookies_from_browser(request_cookies))
    if not login:
        return session
    if login.username != session.get("username"):
        return {**session, "wiki_username": login.username, "account_mismatch": True}
    update_session_cookies(sid, login.username, session.get("wiki_cookies") or {}, login.cookies)
    return {**session, "wiki_cookies": login.cookies}


def bootstrap_session(request_cookies: dict, response: Response) -> dict | None:
    """Issue a new session from valid browser Wiki login cookies (SSO)."""
    login = resolve_wiki_login(wiki_cookies_from_browser(request_cookies))
    if not login:
        return None
    sid = create_session(login)
    set_session_cookie(response, sid)
    return {"username": login.username, "wiki_cookies": login.cookies, "session_id": sid}


# FastAPI dependencies.


def require_session(
    ai_extension_session: str | None = Cookie(default=None, alias=COOKIE_NAME),
) -> dict:
    """Require a login session; otherwise return 401."""
    if not ai_extension_session:
        raise ApiError(401, "LOGIN_REQUIRED", "로그인이 필요합니다.")
    session = get_session(ai_extension_session)
    if not session:
        raise ApiError(401, "SESSION_EXPIRED", "세션이 만료되었습니다. 다시 로그인하세요.")
    return {**session, "session_id": ai_extension_session}


def require_approved_session(session: dict = Depends(require_session)) -> dict:
    """Require approval and pass the checked account on to this request's later dependencies."""
    userinfo = _live_user_info(session)
    groups = _groups(userinfo)
    if not is_approved(groups):
        raise ApiError(
            403,
            "APPROVAL_PENDING",
            "계정 승인 대기 중입니다. 운영자 승인 후 AI Extension을 사용할 수 있습니다.",
        )
    return {
        **session,
        "userinfo": userinfo,
        "groups": groups,
        "is_admin": is_admin(session["username"], groups),
    }


def require_admin(session: dict = Depends(require_approved_session)) -> dict:
    """Require administrator access."""
    if not session.get("is_admin"):
        raise ApiError(403, "FORBIDDEN", "운영자 권한이 필요합니다.")
    return session

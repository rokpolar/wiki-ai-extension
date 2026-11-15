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


def fetch_user_groups(username: str, wiki_cookies: dict) -> list[str]:
    """Fetch Wiki groups with USER_GROUPS_CACHE_SEC caching. Fail closed: raise 503 when the
    Wiki is unavailable, or 401 for an expired/different-account session. On success,
    replace wiki_cookies with refreshed MediaWiki values.
    """
    cache_key = keys.user_groups_cache(username)
    client = get_redis()
    if cached := client.get(cache_key):
        return json.loads(cast(str, cached))

    expired = ApiError(
        401, "WIKI_SESSION_EXPIRED", "위키 로그인이 만료되었습니다. 다시 로그인하세요."
    )
    if not wiki_cookies:
        raise expired
    try:
        api = WikiApi(cookies=wiki_cookies, timeout=10)
        userinfo = api.userinfo("groups")
    except WikiApiError as exc:
        raise ApiError(
            503,
            "WIKI_UNAVAILABLE",
            "위키에서 계정 상태를 확인하지 못했습니다. 잠시 후 다시 시도하세요.",
        ) from exc
    if not is_logged_in(userinfo) or userinfo.get("name") != username:
        raise expired

    # MediaWiki can restore a session through rememberMe and return new cookies.
    # OAuth persists this updated dictionary in its shared connection session.
    wiki_cookies.clear()
    wiki_cookies.update(api.cookies())

    groups = [g for g in userinfo.get("groups") or [] if isinstance(g, str)]
    if settings.USER_GROUPS_CACHE_SEC:
        client.setex(cache_key, settings.USER_GROUPS_CACHE_SEC, json.dumps(groups))
    return groups


# Authorization.


def user_auth_info(session: dict) -> dict:
    """Return login-user information for the client."""
    groups = fetch_user_groups(session["username"], session.get("wiki_cookies") or {})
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
    response.delete_cookie(key=COOKIE_NAME, path="/", samesite="lax")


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
    updated = {**session, "wiki_cookies": login.cookies}
    save_session(sid, updated)
    return updated


def bootstrap_session(request_cookies: dict, response: Response) -> dict | None:
    """Issue a new session from valid browser Wiki login cookies (SSO)."""
    login = resolve_wiki_login(wiki_cookies_from_browser(request_cookies))
    if not login:
        return None
    sid = create_session(login)
    set_session_cookie(response, sid)
    return {"username": login.username, "wiki_cookies": login.cookies}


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
    return session


def require_approved_session(session: dict = Depends(require_session)) -> dict:
    """Require approval and cache checked groups in the session for later dependencies."""
    groups = fetch_user_groups(session["username"], session.get("wiki_cookies") or {})
    if not is_approved(groups):
        raise ApiError(
            403,
            "APPROVAL_PENDING",
            "계정 승인 대기 중입니다. 운영자 승인 후 AI Extension을 사용할 수 있습니다.",
        )
    return {**session, "groups": groups, "is_admin": is_admin(session["username"], groups)}


def require_admin(session: dict = Depends(require_approved_session)) -> dict:
    """Require administrator access."""
    if not session.get("is_admin"):
        raise ApiError(403, "FORBIDDEN", "운영자 권한이 필요합니다.")
    return session

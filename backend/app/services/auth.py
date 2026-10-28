"""인증·권한.

- 로그인: 미디어위키 clientlogin(아이디·비밀번호) 또는 브라우저의 위키 로그인 쿠키(SSO).
- 세션: Redis에 서버 사이드 세션을 SESSION_TTL_SEC 슬라이딩 TTL로 보관한다.
- 권한: 위키 사용자 그룹으로 판단한다.
  * pending 그룹이면 무조건 차단한다 (운영자 목록에 있어도 예외 없음).
  * 로그인 사용자(user 그룹)만 승인된 사용자로 본다.
  * 그룹을 확인할 수 없으면(위키 장애 등) 차단한다 (fail-closed).
  * 운영자 = ADMIN_USERNAMES에 있거나 sysop·bureaucrat 그룹.
"""

from __future__ import annotations

import json
import secrets
import time
from dataclasses import dataclass

from fastapi import Cookie, Depends, Response

from app.core import keys
from app.core.config import settings
from app.core.errors import ApiError
from app.core.redis import get_redis
from app.integrations.mediawiki import WikiApi, WikiApiError, is_logged_in

COOKIE_NAME = "ai_extension_session"
PENDING_GROUP = "pending"
MEMBER_GROUP = "user"
ADMIN_GROUPS = frozenset({"sysop", "bureaucrat"})


@dataclass(frozen=True)
class WikiLogin:
    username: str
    cookies: dict


class WikiAuthError(Exception):
    """아이디·비밀번호가 틀렸거나 위키가 로그인을 거부했다."""


# ─── 위키 API ──────────────────────────────────────────────────────────────


def wiki_clientlogin(username: str, password: str) -> WikiLogin:
    """위키 clientlogin으로 아이디·비밀번호 인증한다.

    Raises:
        WikiAuthError: 인증 실패. WikiApiError: 위키 서버 오류.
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
    """브라우저 위키 쿠키가 로그인 상태이면 사용자와 갱신된 쿠키를, 아니면 None을 반환한다."""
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
    """위키 사용자 그룹을 조회한다 (USER_GROUPS_CACHE_SEC 동안 캐시).

    fail-closed: 위키에 물어볼 수 없으면 503, 위키 세션이 만료됐거나 다른 계정이면 401을 던진다.
    실제 조회가 성공하면 wiki_cookies를 MediaWiki가 갱신한 값으로 바꾼다.
    """
    cache_key = keys.user_groups_cache(username)
    client = get_redis()
    if cached := client.get(cache_key):
        return json.loads(cached)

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


# ─── 권한 판단 ─────────────────────────────────────────────────────────────


def is_approved(groups: list[str]) -> bool:
    """AI Extension 사용 승인 여부 — 로그인 사용자이고 pending이 아니어야 한다."""
    return PENDING_GROUP not in groups and MEMBER_GROUP in groups


def is_admin(username: str | None, groups: list[str]) -> bool:
    if not username or PENDING_GROUP in groups:
        return False
    return username in settings.admin_usernames or any(g in ADMIN_GROUPS for g in groups)


def user_auth_info(session: dict) -> dict:
    """클라이언트에 돌려줄 로그인 사용자 정보."""
    groups = fetch_user_groups(session["username"], session.get("wiki_cookies") or {})
    return {
        "username": session["username"],
        "is_approved": is_approved(groups),
        "is_admin": is_admin(session["username"], groups),
    }


# ─── 세션 ──────────────────────────────────────────────────────────────────


def create_session(login: WikiLogin) -> str:
    sid = secrets.token_urlsafe(32)
    save_session(
        sid, {"username": login.username, "wiki_cookies": login.cookies, "created_at": time.time()}
    )
    return sid


def save_session(sid: str, session: dict) -> None:
    get_redis().setex(keys.session(sid), settings.SESSION_TTL_SEC, json.dumps(session))


def get_session(sid: str | None) -> dict | None:
    """세션을 읽고 슬라이딩 TTL을 갱신한다."""
    if not sid:
        return None
    client = get_redis()
    raw = client.get(keys.session(sid))
    if not raw:
        return None
    client.expire(keys.session(sid), settings.SESSION_TTL_SEC)
    return json.loads(raw)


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
        path=settings.cookie_path,
    )


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(key=COOKIE_NAME, path=settings.cookie_path, samesite="lax")


def wiki_cookies_from_browser(request_cookies: dict) -> dict:
    """브라우저 쿠키 중 위키 세션 확인에 쓸 것만 남긴다 (우리 세션 쿠키 제외)."""
    return {k: v for k, v in request_cookies.items() if k != COOKIE_NAME}


def refresh_session_from_browser(sid: str, session: dict, request_cookies: dict) -> dict:
    """브라우저 위키 쿠키가 같은 사용자로 로그인 중이면 세션의 위키 쿠키를 새것으로 바꾼다."""
    login = resolve_wiki_login(wiki_cookies_from_browser(request_cookies))
    if not login:
        return session
    if login.username != session.get("username"):
        return {**session, "wiki_username": login.username, "account_mismatch": True}
    updated = {**session, "wiki_cookies": login.cookies}
    save_session(sid, updated)
    return updated


def bootstrap_session(request_cookies: dict, response: Response) -> dict | None:
    """브라우저 위키 로그인 쿠키가 유효하면 새 세션을 발급한다 (SSO)."""
    login = resolve_wiki_login(wiki_cookies_from_browser(request_cookies))
    if not login:
        return None
    sid = create_session(login)
    set_session_cookie(response, sid)
    return {"username": login.username, "wiki_cookies": login.cookies}


# ─── FastAPI 의존성 ────────────────────────────────────────────────────────


def require_session(
    ai_extension_session: str | None = Cookie(default=None, alias=COOKIE_NAME),
) -> dict:
    """로그인 세션이 없으면 401."""
    if not ai_extension_session:
        raise ApiError(401, "LOGIN_REQUIRED", "로그인이 필요합니다.")
    session = get_session(ai_extension_session)
    if not session:
        raise ApiError(401, "SESSION_EXPIRED", "세션이 만료되었습니다. 다시 로그인하세요.")
    return session


def require_approved_session(session: dict = Depends(require_session)) -> dict:
    """승인된 사용자만 통과시킨다. 이후 의존성이 재조회하지 않도록 그룹을 세션에 담는다."""
    groups = fetch_user_groups(session["username"], session.get("wiki_cookies") or {})
    if not is_approved(groups):
        raise ApiError(
            403,
            "APPROVAL_PENDING",
            "계정 승인 대기 중입니다. 운영자 승인 후 AI Extension을 사용할 수 있습니다.",
        )
    return {**session, "groups": groups, "is_admin": is_admin(session["username"], groups)}


def require_admin(session: dict = Depends(require_approved_session)) -> dict:
    """운영자만 통과시킨다."""
    if not session.get("is_admin"):
        raise ApiError(403, "FORBIDDEN", "운영자 권한이 필요합니다.")
    return session

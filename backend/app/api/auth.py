"""로그인·로그아웃·현재 사용자 조회."""

from __future__ import annotations

from fastapi import APIRouter, Cookie, Form, Request, Response

from app.core.errors import ApiError
from app.integrations.mediawiki import WikiApiError
from app.services import rate_limit
from app.services.auth import (
    COOKIE_NAME,
    WikiAuthError,
    bootstrap_session,
    clear_session_cookie,
    create_session,
    delete_session,
    get_session,
    refresh_session_from_browser,
    set_session_cookie,
    user_auth_info,
    wiki_clientlogin,
)

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.post("/login")
def login(
    request: Request,
    response: Response,
    username: str = Form(...),
    password: str = Form(...),
):
    """위키 계정으로 로그인하고 세션 쿠키를 발급한다. 시도 횟수는 IP·계정별로 제한한다."""
    rate_limit.check_login(request, username)
    try:
        wiki_login = wiki_clientlogin(username, password)
    except WikiAuthError as exc:
        raise ApiError(401, "LOGIN_FAILED", str(exc)) from exc
    except WikiApiError as exc:
        raise ApiError(503, "WIKI_UNAVAILABLE", f"위키 서버 오류: {exc}") from exc

    session = {"username": wiki_login.username, "wiki_cookies": wiki_login.cookies}
    set_session_cookie(response, create_session(wiki_login))
    return user_auth_info(session)


@router.post("/logout")
def logout(response: Response, session_id: str | None = Cookie(default=None, alias=COOKIE_NAME)):
    if session_id:
        delete_session(session_id)
    clear_session_cookie(response)
    return {"ok": True}


@router.get("/me")
def me(
    request: Request,
    response: Response,
    bootstrap: bool = True,
    session_id: str | None = Cookie(default=None, alias=COOKIE_NAME),
):
    """현재 사용자 정보. 세션 쿠키 → (bootstrap=true면) 브라우저의 위키 로그인 쿠키 순으로 확인한다."""
    if session_id and (session := get_session(session_id)):
        session = refresh_session_from_browser(session_id, session, dict(request.cookies))
        return user_auth_info(session)
    if bootstrap and (session := bootstrap_session(dict(request.cookies), response)):
        return user_auth_info(session)
    raise ApiError(401, "LOGIN_REQUIRED", "로그인이 필요합니다.")

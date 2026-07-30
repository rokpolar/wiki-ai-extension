"""로그인·로그아웃·현재 사용자 조회 엔드포인트."""

from typing import Optional

from fastapi import APIRouter, Cookie, Form, Request, Response
from fastapi.responses import JSONResponse

from api.responses import serve_html
from auth import (
    bootstrap_session_from_wiki_cookies,
    clear_session_cookie,
    create_session,
    delete_session,
    get_session,
    maybe_refresh_wiki_cookies,
    resolve_session_id,
    set_session_cookie,
    user_auth_info,
    wiki_clientlogin,
)
from config import settings

router = APIRouter()


@router.get("/login")
async def serve_login():
    """로그인 페이지 HTML을 제공한다."""
    return serve_html("login.html")


@router.post("/auth/login")
async def auth_login(response: Response, username: str = Form(...), password: str = Form(...)):
    """위키 계정으로 로그인하고 세션 쿠키를 발급한다."""
    try:
        wiki_username, wiki_cookies = wiki_clientlogin(username, password)
    except ValueError as exc:
        return JSONResponse(status_code=401, content={"detail": str(exc)})
    except Exception as exc:
        return JSONResponse(status_code=503, content={"detail": f"위키 서버 오류: {exc}"})

    set_session_cookie(response, create_session(wiki_username, wiki_cookies))
    return user_auth_info(wiki_username, wiki_cookies)


@router.post("/auth/logout")
async def auth_logout(
    response: Response,
    ai_extension_session: Optional[str] = Cookie(default=None, alias="ai_extension_session"),
    wiki_ai_extension_session: Optional[str] = Cookie(
        default=None, alias="wiki_ai_extension_session"
    ),
):
    """세션을 삭제하고 로그인 쿠키를 지운다."""
    if sid := resolve_session_id(ai_extension_session, wiki_ai_extension_session):
        delete_session(sid)
    clear_session_cookie(response)
    return {"ok": True}


@router.get("/auth/me")
async def auth_me(
    request: Request,
    response: Response,
    bootstrap: bool = True,
    ai_extension_session: Optional[str] = Cookie(default=None, alias="ai_extension_session"),
    wiki_ai_extension_session: Optional[str] = Cookie(
        default=None, alias="wiki_ai_extension_session"
    ),
):
    """현재 로그인 사용자 정보를 반환한다.

    ai_extension 세션 쿠키 → (bootstrap=true면) 브라우저의 위키 로그인 쿠키 순으로 확인한다.
    """
    if settings.is_mediawiki_mock:
        return user_auth_info("MockUser")

    if sid := resolve_session_id(ai_extension_session, wiki_ai_extension_session):
        if session := get_session(sid):
            session = maybe_refresh_wiki_cookies(sid, session, dict(request.cookies))
            return user_auth_info(session["username"], session.get("wiki_cookies", {}))

    if bootstrap:
        if bootstrapped := bootstrap_session_from_wiki_cookies(dict(request.cookies), response):
            return user_auth_info(
                bootstrapped["username"],
                bootstrapped.get("wiki_cookies", {}),
            )

    return JSONResponse(status_code=401, content={"detail": "로그인이 필요합니다."})

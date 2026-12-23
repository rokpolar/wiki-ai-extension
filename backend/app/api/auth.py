"""Login, logout and current-user queries."""

from __future__ import annotations

from fastapi import APIRouter, Cookie, Request, Response
from starlette.exceptions import HTTPException

from app.api.errors import error_json
from app.core.async_io import run_sync
from app.core.config import settings
from app.core.errors import ApiError
from app.core.login_security import (
    LOGIN_RESPONSE_HEADERS,
    bounded_login_form,
    clear_login_csrf,
    issue_login_csrf,
    require_login_csrf,
    require_login_origin,
)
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


@router.get("/csrf")
def login_csrf(request: Request, response: Response):
    return {"csrf_token": issue_login_csrf(request, response)}


@router.post("/login")
async def login(request: Request, response: Response):
    """Authenticate with a Wiki account and issue a session cookie; limit attempts per
    IP/account.
    """
    response.headers.update(LOGIN_RESPONSE_HEADERS)
    try:
        await run_sync(rate_limit.check_login_ip, request)
        require_login_origin(request)
        await run_sync(require_login_csrf, request, request.headers.get("x-csrf-token", ""))
        form = await bounded_login_form(request)
        username = str(form.get("username", "")).strip()
        password = str(form.get("password", ""))
        if not username or not password:
            raise ApiError(400, "LOGIN_FIELDS_REQUIRED", "사용자명과 비밀번호를 입력하세요.")
        return await run_sync(_login, request, response, username, password)
    except (ApiError, HTTPException) as exc:
        result = error_json(
            exc.status_code,
            exc.code
            if isinstance(exc, ApiError)
            else ("PAYLOAD_TOO_LARGE" if exc.status_code == 413 else "BAD_REQUEST"),
            exc.message if isinstance(exc, ApiError) else str(exc.detail),
        )
        result.headers.update(LOGIN_RESPONSE_HEADERS)
        return result


def _login(request: Request, response: Response, username: str, password: str):
    rate_limit.check_login_account(username)
    try:
        wiki_login = wiki_clientlogin(username, password)
    except WikiAuthError as exc:
        raise ApiError(401, "LOGIN_FAILED", str(exc)) from exc
    except WikiApiError as exc:
        raise ApiError(503, "WIKI_UNAVAILABLE", f"위키 서버 오류: {exc}") from exc

    session = {"username": wiki_login.username, "wiki_cookies": wiki_login.cookies}
    info = user_auth_info(session)
    set_session_cookie(response, create_session(wiki_login))
    clear_login_csrf(request)
    return info


@router.post("/logout")
def logout(
    request: Request,
    response: Response,
    session_id: str | None = Cookie(default=None, alias=COOKIE_NAME),
):
    """End the session. Browsers send Origin on every POST, so only other clients omit it."""
    origin = request.headers.get("origin")
    if (origin is not None and origin != settings.web_public_url) or request.headers.get(
        "sec-fetch-site"
    ) == "cross-site":
        raise ApiError(403, "CSRF_ORIGIN_DENIED", "같은 SFFWiki 화면에서 로그아웃해 주세요.")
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
    """Return the current user from the session cookie, then the browser's Wiki cookie when
    bootstrap=true.
    """
    if session_id and (session := get_session(session_id)):
        session = refresh_session_from_browser(session_id, session, dict(request.cookies))
        session["session_id"] = session_id
        info = user_auth_info(session)
        if session.get("account_mismatch"):
            info.update(wiki_username=session["wiki_username"], account_mismatch=True)
        return info
    if bootstrap and (session := bootstrap_session(dict(request.cookies), response)):
        return user_auth_info(session)
    raise ApiError(401, "LOGIN_REQUIRED", "로그인이 필요합니다.")

"""Login page for SFFWiki credentials during OAuth authorization."""

from __future__ import annotations

from html import escape
from urllib.parse import urlsplit

from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import HTMLResponse, RedirectResponse, Response

from app.core.async_io import run_sync
from app.core.errors import ApiError
from app.core.login_security import (
    LOGIN_MAX_IDENTITY_BYTES,
    LOGIN_RESPONSE_HEADERS,
    OAUTH_LOGIN_FORM_HEADERS,
    bounded_login_form,
    clear_login_csrf,
    issue_login_csrf,
    require_login_csrf,
    require_login_origin,
)
from app.core.request_context import note
from app.integrations.mediawiki import WikiApiError
from app.mcp_server.auth.provider import LOGIN_EXPIRED_MESSAGE, LOGIN_PATH, provider
from app.services import rate_limit
from app.services.auth import WikiAuthError

# Errors safe to show directly on the login page; treat others as server errors.
_SHOWN_ERRORS = (WikiAuthError, WikiApiError, ApiError, PermissionError, ValueError)
OAUTH_SESSION_COOKIE = "sffwiki_oauth_session"


def _connected_redirect(redirect_uri: str, session_id: str | None) -> Response:
    response = RedirectResponse(
        redirect_uri,
        status_code=302,
        headers={"Referrer-Policy": "no-referrer", "Cache-Control": "no-store"},
    )
    if session_id:
        from app.core.config import settings

        response.set_cookie(
            OAUTH_SESSION_COOKIE,
            session_id,
            max_age=settings.PLUGIN_REFRESH_TOKEN_TTL_SEC,
            path="/oauth/",
            httponly=True,
            secure=settings.plugin_public_url.startswith("https://"),
            samesite="lax",
        )
    return response


def _login_html(
    transaction: str, error: str | None = None, *, details: dict | None = None, csrf_token: str = ""
) -> str:
    error_html = f'<p class="error">{escape(error)}</p>' if error else ""
    tx = escape(transaction, quote=True)
    details = details or {}
    client = escape(details.get("client_name") or details.get("client_id") or "알 수 없는 앱")
    client_id = escape(details.get("client_id", ""))
    callback = escape(details.get("redirect_uri", ""))
    host = escape(urlsplit(details.get("redirect_uri", "")).hostname or "")
    scopes = "".join(
        f"<li>{escape(scope)} — {'위키 읽기' if scope == 'wiki:read' else '위키 문서/사진 쓰기'}</li>"
        for scope in details.get("scopes", [])
    )
    csrf = escape(csrf_token, quote=True)
    return f"""<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>SFFWiki 연결</title>
<style>
body{{font-family:system-ui,sans-serif;max-width:420px;margin:64px auto;padding:0 20px;line-height:1.5}}
label{{display:block;margin:16px 0 6px}}input{{box-sizing:border-box;width:100%;padding:10px}}
button{{margin-top:20px;width:100%;padding:11px;font-weight:600}}.error{{color:#b00020}}
small{{color:#666}}
</style>
</head>
<body>
<h1>SFFWiki 연결</h1>
<p><strong>{client}</strong> 앱에 다음 SFFWiki 권한을 부여합니다.</p>
<p><small>앱 이름은 등록자가 제공했으며 SFFWiki가 검증한 이름이 아닙니다.</small></p>
<p>클라이언트 ID: <code>{client_id}</code><br>돌아갈 호스트: <strong>{host}</strong><br>Callback: <code>{callback}</code></p>
<ul>{scopes}</ul>
{error_html}
<form method="post" action="{LOGIN_PATH}">
<input type="hidden" name="transaction" value="{tx}">
<input type="hidden" name="csrf_token" value="{csrf}">
<label for="username">SFFWiki 사용자명</label>
<input id="username" name="username" autocomplete="username" required>
<label for="password">비밀번호</label>
<input id="password" name="password" type="password" autocomplete="current-password" required>
<button type="submit" name="action" value="connect">연결</button>
<button type="submit" name="action" value="cancel" formnovalidate>취소</button>
</form>
<p><small>최초 연결 후 로그인은 자동 갱신됩니다. 비밀번호는 저장하지 않습니다.
연결 해제, 권한 취소, 장기간 미사용 또는 위키 로그인 만료 시에는 다시 연결해야 합니다.</small></p>
</body></html>"""


def _response(content: str, status_code: int = 200) -> HTMLResponse:
    return HTMLResponse(
        content,
        status_code=status_code,
        headers=LOGIN_RESPONSE_HEADERS,
    )


async def _page(
    request: Request,
    transaction: str,
    details: dict,
    error: str | None = None,
    status_code: int = 200,
) -> Response:
    response = _response("", status_code)
    try:
        csrf_token = await run_sync(
            issue_login_csrf, request, response, oauth=True, transaction=transaction
        )
    except ApiError as exc:
        return _response(escape(exc.message), exc.status_code)
    # Native form POSTs under no-referrer serialize Origin as null (Fetch).
    # Keep the exact Origin/CSRF checks, while withholding URL paths and queries.
    response.headers.update(OAUTH_LOGIN_FORM_HEADERS)
    response.body = _login_html(transaction, error, details=details, csrf_token=csrf_token).encode(
        "utf-8"
    )
    response.headers["Content-Length"] = str(len(response.body))
    return response


async def wiki_login_get(request: Request) -> Response:
    transaction = request.query_params.get("transaction", "")
    if not transaction or len(transaction.encode("utf-8")) > LOGIN_MAX_IDENTITY_BYTES:
        note("wiki_login_page", result="missing_transaction")
        return _response("잘못된 OAuth 요청입니다.", 400)
    details = await run_sync(provider.login_transaction, transaction)
    if not details:
        note("wiki_login_page", result="expired_transaction")
        return _response(LOGIN_EXPIRED_MESSAGE, 400)
    session_id = request.cookies.get(OAUTH_SESSION_COOKIE, "")
    if session_id:
        try:
            redirect_uri = await run_sync(
                provider.complete_remembered_login, transaction, session_id
            )
        except ApiError as exc:
            return _response(escape(exc.message), exc.status_code)
        except ValueError as exc:
            return _response(escape(str(exc)), 400)
        if redirect_uri:
            note("wiki_login", result="remembered_connection")
            return _connected_redirect(redirect_uri, session_id)
    return await _page(request, transaction, details)


async def wiki_login_post(request: Request) -> Response:
    try:
        await run_sync(rate_limit.check_login_ip, request)
        require_login_origin(request, oauth=True)
        form = await bounded_login_form(request)
        await run_sync(
            require_login_csrf,
            request,
            str(form.get("csrf_token") or ""),
            oauth=True,
            transaction=str(form.get("transaction") or ""),
        )
    except (ApiError, HTTPException) as exc:
        note("wiki_login", result="csrf_rejected", error_type=type(exc).__name__)
        message = exc.message if isinstance(exc, ApiError) else str(exc.detail)
        return _response(escape(message), exc.status_code)
    transaction = str(form.get("transaction") or "")
    username = str(form.get("username") or "").strip()
    password = str(form.get("password") or "")
    details = await run_sync(provider.login_transaction, transaction)
    if not details:
        note("wiki_login", result="expired_transaction")
        return _response(LOGIN_EXPIRED_MESSAGE, 400)
    if form.get("action") == "cancel":
        try:
            redirect_uri = await run_sync(provider.cancel_login, transaction)
        except ValueError as exc:
            return _response(escape(str(exc)), 400)
        await run_sync(clear_login_csrf, request, oauth=True, transaction=transaction)
        return RedirectResponse(
            redirect_uri,
            status_code=302,
            headers={"Referrer-Policy": "no-referrer", "Cache-Control": "no-store"},
        )
    if not transaction or not username or not password:
        note("wiki_login", result="missing_fields", username=username)
        return await _page(request, transaction, details, "사용자명과 비밀번호를 입력하세요.", 400)

    try:
        await run_sync(rate_limit.check_login_account, username)
        redirect_uri = await run_sync(provider.complete_wiki_login, transaction, username, password)
    except _SHOWN_ERRORS as exc:
        note(
            "wiki_login",
            result="rejected",
            username=username,
            error_type=type(exc).__name__,
            error=str(exc),
        )
        return await _page(request, transaction, details, str(exc), 400)
    await run_sync(clear_login_csrf, request, oauth=True, transaction=transaction)
    note("wiki_login", result="ok", username=username)
    session_id = await run_sync(provider.browser_session_for_redirect, redirect_uri)
    return _connected_redirect(redirect_uri, session_id)


def register_login_routes(server) -> None:
    """Register Wiki login routes on the MCP server. MCP 2.0.1 streamable_http_app() does not
    accept custom_starlette_routes; register routes in advance with custom_route.
    """
    server.custom_route(LOGIN_PATH, methods=["GET"])(wiki_login_get)
    server.custom_route(LOGIN_PATH, methods=["POST"])(wiki_login_post)

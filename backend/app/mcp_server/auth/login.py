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


_BRAND_LOGO_SVG = (
    '<svg class="brand-icon" viewBox="0 0 64 64" width="36" height="36" aria-hidden="true">'
    '<rect width="64" height="64" fill="#032f40"/>'
    '<path d="M10 20.5L43.5 15.5V17.9L10 22.3Z" fill="#fff"/>'
    '<path d="M10 41.7L43.5 46.1V48.5L10 43.5Z" fill="#fff"/>'
    '<rect x="10" y="20.5" width="1" height="23" fill="#fff"/>'
    '<path d="M44.2 15.5L54 18.3V45.7L44.2 48.5Z" fill="#fff"/>'
    '<path d="M44.2 38L54 36.4" stroke="#f24405" stroke-width="2" fill="none"/>'
    "</svg>"
)

_PAGE_STYLE = """
:root{
color-scheme:light dark;
--bg:#f4f7f9;--surface:#fff;--surface-soft:#eef3f6;
--text:#202122;--muted:#4f5d63;--faint:#667278;
--line:#c5d0d6;--line-strong:#9aadb6;
--teal:#032f40;--teal-soft:#dce8ed;
--orange:#f24405;--orange-hover:#c93604;--orange-soft:#fdeee8;
--danger:#b32424;--danger-soft:#fdf1f1;
--shadow:0 18px 48px rgba(3,47,64,.12)
}
@media (prefers-color-scheme:dark){
:root{
--bg:#021820;--surface:#032f40;--surface-soft:#043548;
--text:#eaecf0;--muted:#b8c5cb;--faint:#93a4ad;
--line:#1f5163;--line-strong:#2d6778;
--teal:#6ecde0;--teal-soft:#043548;
--orange:#f24405;--orange-hover:#ff5a1f;--orange-soft:#4a2318;
--danger:#ff8f88;--danger-soft:#35191c;
--shadow:0 18px 48px rgba(0,0,0,.32)
}
}
*{box-sizing:border-box}
html,body{margin:0;min-height:100%;background:var(--bg);color:var(--text);
font-family:"Noto Sans",-apple-system,BlinkMacSystemFont,"Apple SD Gothic Neo","Malgun Gothic",system-ui,sans-serif;
line-height:1.55;-webkit-font-smoothing:antialiased}
.page{min-height:100vh;display:grid;place-items:center;padding:24px 16px}
.panel{width:min(460px,100%);background:var(--surface);border:1px solid var(--line);
border-top:3px solid var(--orange);box-shadow:var(--shadow);padding:28px}
.brand{display:flex;align-items:center;gap:10px;margin-bottom:18px}
.brand-icon{display:block;flex:none;border:1px solid var(--line)}
.brand-name{font-size:22px;font-weight:600;letter-spacing:-.02em;color:var(--text)}
.brand-tag{margin-left:auto;padding:2px 8px;border:1px solid var(--line);
background:var(--teal-soft);color:var(--teal);font-size:11px;font-weight:700;letter-spacing:.04em}
h1{margin:0 0 8px;font-size:22px;font-weight:600;line-height:1.3}
.lede{margin:0 0 6px;font-size:15px}
.unverified{margin:0 0 16px;font-size:12.5px;color:var(--muted)}
.meta-box{margin:0 0 16px;padding:12px 14px;background:var(--surface-soft);border:1px solid var(--line)}
.meta{margin:0;display:grid;gap:6px;font-size:13px}
.meta-row{display:grid;grid-template-columns:86px minmax(0,1fr);gap:8px;align-items:baseline}
.meta dt{color:var(--muted);font-weight:500}
.meta dd{margin:0;min-width:0;overflow-wrap:anywhere}
code{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;font-size:12px;
background:var(--surface);border:1px solid var(--line);padding:1px 5px}
.meta code{display:inline-block;max-width:100%;padding:2px 6px;line-height:1.45}
.scopes{list-style:none;margin:10px 0 0;padding:10px 0 0;border-top:1px solid var(--line);
display:grid;gap:6px;font-size:13.5px}
.scopes li{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.error{margin:0 0 16px;padding:10px 12px;border:1px solid var(--line);border-left:4px solid var(--danger);
background:var(--danger-soft);color:var(--danger);font-size:13.5px;font-weight:500}
label{display:block;margin:14px 0 6px;font-size:13.5px;font-weight:500}
input[type="text"],input[type="password"],input:not([type]){display:block;width:100%;min-height:42px;
padding:9px 12px;border:1px solid var(--line-strong);border-radius:0;background:var(--surface);
color:var(--text);font:inherit;outline:none;transition:border-color 150ms ease,box-shadow 150ms ease}
input:focus{border-color:var(--orange);box-shadow:0 0 0 3px color-mix(in srgb,var(--orange) 22%,transparent)}
.actions{display:grid;gap:8px;margin-top:20px}
button{width:100%;min-height:44px;padding:10px 16px;border-radius:0;font:inherit;font-size:14.5px;
cursor:pointer;transition:background 150ms ease,border-color 150ms ease,color 150ms ease}
.btn-primary{border:1px solid var(--orange);background:var(--orange);color:#fff;font-weight:700}
.btn-primary:hover{border-color:var(--orange-hover);background:var(--orange-hover)}
.btn-secondary{border:1px solid var(--line-strong);background:var(--surface);color:var(--text);font-weight:600}
.btn-secondary:hover{border-color:var(--orange);color:var(--orange)}
.fineprint{margin:18px 0 0;padding-top:14px;border-top:1px solid var(--line);
font-size:12.5px;color:var(--muted)}
@media (max-width:480px){.panel{padding:22px 18px;box-shadow:none}.meta-row{grid-template-columns:1fr;gap:2px}}
""".strip()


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
        f"<li><code>{escape(scope)}</code><span>{'위키 읽기' if scope == 'wiki:read' else '위키 문서/사진 쓰기'}</span></li>"
        for scope in details.get("scopes", [])
    )
    csrf = escape(csrf_token, quote=True)
    return f"""<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>SFFWiki 연결</title>
<style>{_PAGE_STYLE}</style>
</head>
<body>
<main class="page">
<section class="panel">
<div class="brand">{_BRAND_LOGO_SVG}<span class="brand-name">sffwiki</span><span class="brand-tag">MCP</span></div>
<h1>SFFWiki 연결</h1>
<p class="lede"><strong>{client}</strong> 앱에 다음 SFFWiki 권한을 부여합니다.</p>
<p class="unverified">앱 이름은 등록자가 제공했으며 SFFWiki가 검증한 이름이 아닙니다.</p>
<div class="meta-box">
<dl class="meta">
<div class="meta-row"><dt>클라이언트 ID</dt><dd><code>{client_id}</code></dd></div>
<div class="meta-row"><dt>돌아갈 호스트</dt><dd><strong>{host}</strong></dd></div>
<div class="meta-row"><dt>Callback</dt><dd><code>{callback}</code></dd></div>
</dl>
<ul class="scopes">{scopes}</ul>
</div>
{error_html}
<form method="post" action="{LOGIN_PATH}">
<input type="hidden" name="transaction" value="{tx}">
<input type="hidden" name="csrf_token" value="{csrf}">
<label for="username">SFFWiki 사용자명</label>
<input id="username" name="username" autocomplete="username" placeholder="위키 사용자 이름" required>
<label for="password">비밀번호</label>
<input id="password" name="password" type="password" autocomplete="current-password" placeholder="비밀번호" required>
<div class="actions">
<button class="btn-primary" type="submit" name="action" value="connect">연결</button>
<button class="btn-secondary" type="submit" name="action" value="cancel" formnovalidate>취소</button>
</div>
</form>
<p class="fineprint">최초 연결 후 로그인은 자동 갱신됩니다. 비밀번호는 저장하지 않습니다.
연결 해제, 권한 취소, 장기간 미사용 또는 위키 로그인 만료 시에는 다시 연결해야 합니다.</p>
</section>
</main>
</body></html>"""


def _message_html(message: str) -> str:
    return f"""<!doctype html>
<html lang="ko">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>SFFWiki 연결</title>
<style>{_PAGE_STYLE}</style>
</head>
<body>
<main class="page">
<section class="panel">
<div class="brand">{_BRAND_LOGO_SVG}<span class="brand-name">sffwiki</span><span class="brand-tag">MCP</span></div>
<h1>SFFWiki 연결</h1>
<p class="error">{escape(message)}</p>
</section>
</main>
</body></html>"""


def _response(content: str, status_code: int = 200) -> HTMLResponse:
    return HTMLResponse(
        content,
        status_code=status_code,
        headers=LOGIN_RESPONSE_HEADERS,
    )


def _error_response(message: str, status_code: int) -> HTMLResponse:
    return _response(_message_html(message), status_code)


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
        return _error_response(exc.message, exc.status_code)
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
        return _error_response("잘못된 OAuth 요청입니다.", 400)
    details = await run_sync(provider.login_transaction, transaction)
    if not details:
        note("wiki_login_page", result="expired_transaction")
        return _error_response(LOGIN_EXPIRED_MESSAGE, 400)
    session_id = request.cookies.get(OAUTH_SESSION_COOKIE, "")
    if session_id:
        try:
            redirect_uri = await run_sync(
                provider.complete_remembered_login, transaction, session_id
            )
        except ApiError as exc:
            return _error_response(exc.message, exc.status_code)
        except ValueError as exc:
            return _error_response(str(exc), 400)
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
        return _error_response(message, exc.status_code)
    transaction = str(form.get("transaction") or "")
    username = str(form.get("username") or "").strip()
    password = str(form.get("password") or "")
    details = await run_sync(provider.login_transaction, transaction)
    if not details:
        note("wiki_login", result="expired_transaction")
        return _error_response(LOGIN_EXPIRED_MESSAGE, 400)
    if form.get("action") == "cancel":
        try:
            redirect_uri = await run_sync(provider.cancel_login, transaction)
        except ValueError as exc:
            return _error_response(str(exc), 400)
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

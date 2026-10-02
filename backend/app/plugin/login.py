"""OAuth 인가 중 사용자가 SFFWiki 아이디·비밀번호를 입력하는 로그인 화면."""

from __future__ import annotations

from html import escape

import anyio.to_thread
from starlette.requests import Request
from starlette.responses import HTMLResponse, RedirectResponse, Response

from app.core.errors import ApiError
from app.integrations.mediawiki import WikiApiError
from app.plugin.auth_provider import LOGIN_EXPIRED_MESSAGE, LOGIN_PATH, provider
from app.plugin.request_log import note
from app.services import rate_limit
from app.services.auth import WikiAuthError

# 로그인 화면에 그대로 보여 줄 수 있는 오류 (나머지는 서버 오류로 남긴다)
_SHOWN_ERRORS = (WikiAuthError, WikiApiError, ApiError, PermissionError, ValueError)


def _login_html(transaction: str, error: str | None = None) -> str:
    error_html = f'<p class="error">{escape(error)}</p>' if error else ""
    tx = escape(transaction, quote=True)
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
<p>ChatGPT가 사용자의 권한으로 SFFWiki 문서를 읽고 저장할 수 있도록 연결합니다.</p>
{error_html}
<form method="post" action="{LOGIN_PATH}">
<input type="hidden" name="transaction" value="{tx}">
<label for="username">SFFWiki 사용자명</label>
<input id="username" name="username" autocomplete="username" required>
<label for="password">비밀번호</label>
<input id="password" name="password" type="password" autocomplete="current-password" required>
<button type="submit">연결</button>
</form>
<p><small>비밀번호는 SFFWiki clientlogin 검증에만 사용하며 저장하지 않습니다.</small></p>
</body></html>"""


async def wiki_login_get(request: Request) -> Response:
    transaction = request.query_params.get("transaction", "")
    if not transaction:
        note("wiki_login_page", result="missing_transaction")
        return HTMLResponse("잘못된 OAuth 요청입니다.", status_code=400)
    if not provider.has_login_transaction(transaction):
        note("wiki_login_page", result="expired_transaction")
        return HTMLResponse(LOGIN_EXPIRED_MESSAGE, status_code=400)
    return HTMLResponse(_login_html(transaction))


async def wiki_login_post(request: Request) -> Response:
    form = await request.form()
    transaction = str(form.get("transaction") or "")
    username = str(form.get("username") or "").strip()
    password = str(form.get("password") or "")
    if not transaction or not username or not password:
        note("wiki_login", result="missing_fields", username=username)
        return HTMLResponse(
            _login_html(transaction, "사용자명과 비밀번호를 입력하세요."), status_code=400
        )

    try:
        rate_limit.check_login(request, username)
        redirect_uri = await anyio.to_thread.run_sync(
            provider.complete_wiki_login, transaction, username, password
        )
    except _SHOWN_ERRORS as exc:
        note(
            "wiki_login",
            result="rejected",
            username=username,
            error_type=type(exc).__name__,
            error=str(exc),
        )
        return HTMLResponse(_login_html(transaction, str(exc)), status_code=400)
    note("wiki_login", result="ok", username=username)
    return RedirectResponse(redirect_uri, status_code=302)


def register_login_routes(server) -> None:
    """위키 로그인 화면을 MCP 서버에 등록한다.

    mcp 2.0.1의 MCPServer.streamable_http_app()은 custom_starlette_routes를 받지 않고,
    custom_route로 미리 등록된 경로만 앱에 넣는다.
    """
    server.custom_route(LOGIN_PATH, methods=["GET"])(wiki_login_get)
    server.custom_route(LOGIN_PATH, methods=["POST"])(wiki_login_post)

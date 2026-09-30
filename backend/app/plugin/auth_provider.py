"""OAuth authorization server bridge for the ChatGPT MCP plugin.

ChatGPT authenticates to this server with OAuth 2.1. The user enters their
SFFWiki credentials only on this server's HTTPS login page; the credentials are
sent directly to MediaWiki clientlogin and are never exposed as MCP tool input.
Only the resulting MediaWiki session cookies are kept in Redis with the OAuth
session.
"""

from __future__ import annotations

import hashlib
import json
import secrets
import time
from html import escape
from urllib.parse import urlencode

import anyio.to_thread
from mcp.server.auth.provider import (
    AccessToken,
    AuthorizationCode,
    AuthorizationParams,
    OAuthAuthorizationServerProvider,
    RefreshToken,
    TokenError,
    construct_redirect_uri,
)
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken
from pydantic import AnyUrl
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from starlette.types import ASGIApp, Receive, Scope, Send

from app.core import keys
from app.core.config import settings
from app.core.errors import ApiError
from app.core.redis import get_redis
from app.integrations.mediawiki import WikiApiError
from app.plugin.request_log import note
from app.services import rate_limit
from app.services.auth import WikiAuthError, fetch_user_groups, is_approved, wiki_clientlogin

READ_SCOPE = "wiki:read"
WRITE_SCOPE = "wiki:write"
SCOPES = [READ_SCOPE, WRITE_SCOPE]


class WikiSessionRejected(Exception):
    """위키 세션이 만료됐거나 계정이 더 이상 승인 상태가 아니다."""


def _same_resource(resource: str | None) -> bool:
    return (resource or "").rstrip("/") == settings.plugin_resource_url.rstrip("/")


def live_wiki_groups(username: str, cookies: dict) -> list[str] | None:
    """현재 위키 세션의 그룹을 반환한다.

    위키에 닿지 못하면 None이다. 세션이 만료됐거나 승인되지 않았으면 WikiSessionRejected.
    """
    try:
        groups = fetch_user_groups(username, cookies)
    except ApiError as exc:
        if exc.code == "WIKI_UNAVAILABLE":
            return None
        raise WikiSessionRejected(_error_message(exc)) from exc
    if not is_approved(groups):
        raise WikiSessionRejected("승인된 SFFWiki 계정만 플러그인을 사용할 수 있습니다.")
    return groups


async def _live_wiki_groups_async(username: str, cookies: dict) -> list[str] | None:
    """위키 HTTP 호출이 이벤트 루프를 막지 않도록 스레드에서 실행한다."""
    return await anyio.to_thread.run_sync(live_wiki_groups, username, cookies)


def _digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _now() -> int:
    return int(time.time())


def _dump(payload: dict) -> str:
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


def _load(raw: str | bytes | None) -> dict | None:
    if not raw:
        return None
    if isinstance(raw, bytes):
        raw = raw.decode("utf-8")
    return json.loads(raw)


def _error_message(exc: Exception) -> str:
    if isinstance(exc, ApiError):
        return str(getattr(exc, "message", None) or exc)
    return str(exc)


class WikiOAuthProvider(
    OAuthAuthorizationServerProvider[AuthorizationCode, RefreshToken, AccessToken]
):
    """Redis-backed OAuth provider that binds OAuth tokens to a wiki session."""

    async def get_client(self, client_id: str) -> OAuthClientInformationFull | None:
        raw = get_redis().get(keys.plugin_oauth_client(_digest(client_id)))
        if not raw:
            return None
        if isinstance(raw, bytes):
            raw = raw.decode("utf-8")
        return OAuthClientInformationFull.model_validate_json(raw)

    async def register_client(self, client_info: OAuthClientInformationFull) -> None:
        # 인증 없이 누구나 부를 수 있다 — IP 빈도·전체 개수는 RegistrationLimitMiddleware가 막고,
        # 여기서는 토큰을 받지 않은 클라이언트가 PLUGIN_UNUSED_CLIENT_TTL_SEC 뒤 사라지게 한다.
        if not client_info.client_id:
            raise ValueError("OAuth client_id is required")
        client_hash = _digest(client_info.client_id)
        ttl = settings.PLUGIN_UNUSED_CLIENT_TTL_SEC
        pipe = get_redis().pipeline()
        pipe.setex(keys.plugin_oauth_client(client_hash), ttl, client_info.model_dump_json())
        pipe.zadd(keys.PLUGIN_OAUTH_CLIENT_INDEX, {client_hash: _now() + ttl})
        pipe.execute()

    def _keep_client(self, client_id: str | None) -> None:
        """토큰을 발급받은 클라이언트는 refresh token보다 오래 남긴다."""
        if not client_id:
            return
        client_hash = _digest(client_id)
        ttl = settings.PLUGIN_REFRESH_TOKEN_TTL_SEC + settings.PLUGIN_UNUSED_CLIENT_TTL_SEC
        client = get_redis()
        if client.expire(keys.plugin_oauth_client(client_hash), ttl):
            client.zadd(keys.PLUGIN_OAUTH_CLIENT_INDEX, {client_hash: _now() + ttl})

    async def authorize(
        self, client: OAuthClientInformationFull, params: AuthorizationParams
    ) -> str:
        if not client.client_id:
            raise ValueError("OAuth client_id is required")
        request_info = {
            "client_id": client.client_id,
            "redirect_uri": str(params.redirect_uri),
            "scopes": params.scopes,
            "resource": params.resource,
        }
        if params.resource and params.resource.rstrip("/") != settings.plugin_resource_url.rstrip(
            "/"
        ):
            note(
                "authorize",
                result="invalid_target",
                expected=settings.plugin_resource_url,
                **request_info,
            )
            return construct_redirect_uri(
                str(params.redirect_uri),
                error="invalid_target",
                state=params.state,
            )

        requested = params.scopes or SCOPES
        if any(scope not in SCOPES for scope in requested):
            note("authorize", result="invalid_scope", allowed=SCOPES, **request_info)
            return construct_redirect_uri(
                str(params.redirect_uri),
                error="invalid_scope",
                state=params.state,
            )

        transaction = secrets.token_urlsafe(32)
        payload = {
            "client_id": client.client_id,
            "state": params.state,
            "scopes": requested,
            "code_challenge": params.code_challenge,
            "redirect_uri": str(params.redirect_uri),
            "redirect_uri_provided_explicitly": params.redirect_uri_provided_explicitly,
            "resource": params.resource or settings.plugin_resource_url,
        }
        get_redis().setex(
            keys.plugin_oauth_transaction(_digest(transaction)),
            settings.PLUGIN_AUTH_TRANSACTION_TTL_SEC,
            _dump(payload),
        )
        note("authorize", result="login_page", **request_info)
        return f"{settings.plugin_public_url}/oauth/wiki-login?{urlencode({'transaction': transaction})}"

    async def load_authorization_code(
        self, client: OAuthClientInformationFull, authorization_code: str
    ) -> AuthorizationCode | None:
        raw = get_redis().get(keys.plugin_oauth_code(_digest(authorization_code)))
        payload = _load(raw)
        if not payload:
            return None
        code = AuthorizationCode.model_validate(payload["code"])
        if client.client_id != code.client_id:
            return None
        return code

    def _mint_access_token(
        self,
        *,
        client_id: str,
        scopes: list[str],
        resource: str | None,
        subject: str,
        wiki_cookies: dict,
    ) -> tuple[str, AccessToken]:
        token = "sff_at_" + secrets.token_urlsafe(32)
        access = AccessToken(
            token=token,
            client_id=client_id,
            scopes=scopes,
            expires_at=_now() + settings.PLUGIN_ACCESS_TOKEN_TTL_SEC,
            resource=resource or settings.plugin_resource_url,
            subject=subject,
            claims={"iss": settings.plugin_public_url},
        )
        payload = {
            "access": access.model_dump(mode="json"),
            "wiki_username": subject,
            "wiki_cookies": wiki_cookies,
        }
        get_redis().setex(
            keys.plugin_oauth_access(_digest(token)),
            settings.PLUGIN_ACCESS_TOKEN_TTL_SEC,
            _dump(payload),
        )
        return token, access

    def _mint_refresh_token(
        self,
        *,
        client_id: str,
        scopes: list[str],
        resource: str | None,
        subject: str,
        wiki_cookies: dict,
    ) -> tuple[str, RefreshToken]:
        token = "sff_rt_" + secrets.token_urlsafe(32)
        # mcp 2.0.1 RefreshToken에는 resource 필드가 없다. 리소스는 payload에 따로 둔다.
        refresh = RefreshToken(
            token=token,
            client_id=client_id,
            scopes=scopes,
            expires_at=_now() + settings.PLUGIN_REFRESH_TOKEN_TTL_SEC,
            subject=subject,
        )
        payload = {
            "refresh": refresh.model_dump(mode="json"),
            "wiki_username": subject,
            "wiki_cookies": wiki_cookies,
            "resource": resource or settings.plugin_resource_url,
        }
        get_redis().setex(
            keys.plugin_oauth_refresh(_digest(token)),
            settings.PLUGIN_REFRESH_TOKEN_TTL_SEC,
            _dump(payload),
        )
        return token, refresh

    async def exchange_authorization_code(
        self, client: OAuthClientInformationFull, authorization_code: AuthorizationCode
    ) -> OAuthToken:
        key = keys.plugin_oauth_code(_digest(authorization_code.code))
        if client.client_id != authorization_code.client_id:
            raise TokenError(
                error="invalid_grant",
                error_description="authorization code belongs to another client",
            )
        # GETDEL로 먼저 소비한다 — 같은 code로 동시에 요청해도 하나만 토큰을 받는다 (RFC 6749 §4.1.2)
        payload = _load(get_redis().getdel(key))
        if not payload:
            raise TokenError(error="invalid_grant", error_description="authorization code expired")
        if authorization_code.resource and not _same_resource(authorization_code.resource):
            raise TokenError(
                error="invalid_target", error_description="authorization code resource mismatch"
            )
        username = payload["wiki_username"]
        cookies = payload["wiki_cookies"]
        try:
            await _live_wiki_groups_async(username, cookies)
        except WikiSessionRejected as exc:
            raise TokenError(error="invalid_grant", error_description=str(exc)) from exc

        self._keep_client(authorization_code.client_id)

        access_token, _ = self._mint_access_token(
            client_id=authorization_code.client_id,
            scopes=authorization_code.scopes,
            resource=authorization_code.resource,
            subject=username,
            wiki_cookies=cookies,
        )
        refresh_token, _ = self._mint_refresh_token(
            client_id=authorization_code.client_id,
            scopes=authorization_code.scopes,
            resource=authorization_code.resource,
            subject=username,
            wiki_cookies=cookies,
        )
        return OAuthToken(
            access_token=access_token,
            refresh_token=refresh_token,
            token_type="Bearer",
            expires_in=settings.PLUGIN_ACCESS_TOKEN_TTL_SEC,
            scope=" ".join(authorization_code.scopes),
        )

    async def load_access_token(self, token: str) -> AccessToken | None:
        payload = _load(get_redis().get(keys.plugin_oauth_access(_digest(token))))
        if not payload:
            note("access_token", result="unknown_or_expired")
            return None
        access = AccessToken.model_validate(payload["access"])
        if access.expires_at and access.expires_at <= _now():
            note("access_token", result="expired", subject=access.subject)
            return None
        if not _same_resource(access.resource):
            note(
                "access_token",
                result="resource_mismatch",
                resource=access.resource,
                expected=settings.plugin_resource_url,
            )
            return None
        try:
            await _live_wiki_groups_async(payload["wiki_username"], payload["wiki_cookies"])
        except WikiSessionRejected as exc:
            get_redis().delete(keys.plugin_oauth_access(_digest(token)))
            note("access_token", result="wiki_rejected", subject=access.subject, reason=str(exc))
            return None
        note("access_token", result="ok", subject=access.subject, scopes=access.scopes)
        return access

    async def load_refresh_token(
        self, client: OAuthClientInformationFull, refresh_token: str
    ) -> RefreshToken | None:
        payload = _load(get_redis().get(keys.plugin_oauth_refresh(_digest(refresh_token))))
        if not payload:
            return None
        refresh = RefreshToken.model_validate(payload["refresh"])
        if refresh.client_id != client.client_id:
            return None
        if refresh.expires_at and refresh.expires_at <= _now():
            return None
        return refresh

    async def exchange_refresh_token(
        self,
        client: OAuthClientInformationFull,
        refresh_token: RefreshToken,
        scopes: list[str],
    ) -> OAuthToken:
        old_key = keys.plugin_oauth_refresh(_digest(refresh_token.token))
        # GETDEL로 먼저 소비한다 — 같은 refresh token으로 동시에 요청해도 하나만 새 토큰을 받는다
        payload = _load(get_redis().getdel(old_key))
        if not payload:
            raise TokenError(error="invalid_grant", error_description="refresh token expired")
        if payload.get("refresh", {}).get("client_id") != (
            client.client_id or refresh_token.client_id
        ):
            raise TokenError(
                error="invalid_grant", error_description="refresh token belongs to another client"
            )

        final_scopes = scopes or refresh_token.scopes
        if any(scope not in refresh_token.scopes for scope in final_scopes):
            raise TokenError(
                error="invalid_scope", error_description="refresh token cannot gain new scopes"
            )
        resource = payload.get("resource") or settings.plugin_resource_url
        if not _same_resource(resource):
            raise TokenError(
                error="invalid_target", error_description="refresh token resource mismatch"
            )
        username = payload["wiki_username"]
        cookies = payload["wiki_cookies"]
        try:
            await _live_wiki_groups_async(username, cookies)
        except WikiSessionRejected as exc:
            raise TokenError(error="invalid_grant", error_description=str(exc)) from exc

        self._keep_client(client.client_id or refresh_token.client_id)

        access_token, _ = self._mint_access_token(
            client_id=client.client_id or refresh_token.client_id,
            scopes=final_scopes,
            resource=resource,
            subject=username,
            wiki_cookies=cookies,
        )
        new_refresh_token, _ = self._mint_refresh_token(
            client_id=client.client_id or refresh_token.client_id,
            scopes=final_scopes,
            resource=resource,
            subject=username,
            wiki_cookies=cookies,
        )
        return OAuthToken(
            access_token=access_token,
            refresh_token=new_refresh_token,
            token_type="Bearer",
            expires_in=settings.PLUGIN_ACCESS_TOKEN_TTL_SEC,
            scope=" ".join(final_scopes),
        )

    async def revoke_token(self, token: AccessToken | RefreshToken) -> None:
        if isinstance(token, RefreshToken):
            get_redis().delete(keys.plugin_oauth_refresh(_digest(token.token)))
        else:
            get_redis().delete(keys.plugin_oauth_access(_digest(token.token)))

    def wiki_session_for_access_token(self, token: str) -> dict | None:
        payload = _load(get_redis().get(keys.plugin_oauth_access(_digest(token))))
        if not payload:
            return None
        return {
            "username": payload["wiki_username"],
            "wiki_cookies": payload["wiki_cookies"],
        }

    def complete_wiki_login(self, transaction: str, username: str, password: str) -> str:
        tx_key = keys.plugin_oauth_transaction(_digest(transaction))
        payload = _load(get_redis().get(tx_key))
        if not payload:
            raise ValueError("로그인 요청이 만료되었습니다. ChatGPT에서 다시 연결해 주세요.")

        login = wiki_clientlogin(username, password)
        groups = fetch_user_groups(login.username, login.cookies)
        if not is_approved(groups):
            raise PermissionError("승인된 SFFWiki 계정만 플러그인에 연결할 수 있습니다.")
        # 비밀번호를 틀리면 같은 화면에서 다시 시도할 수 있게, 로그인이 성공한 뒤에 GETDEL로 소비한다.
        # 동시에 두 번 성공해도 authorization code는 하나만 만들어진다.
        payload = _load(get_redis().getdel(tx_key))
        if not payload:
            raise ValueError("로그인 요청이 만료되었습니다. ChatGPT에서 다시 연결해 주세요.")

        code_value = "sff_code_" + secrets.token_urlsafe(32)
        code = AuthorizationCode(
            code=code_value,
            client_id=payload["client_id"],
            scopes=payload["scopes"],
            expires_at=time.time() + settings.PLUGIN_AUTH_CODE_TTL_SEC,
            code_challenge=payload["code_challenge"],
            redirect_uri=AnyUrl(payload["redirect_uri"]),
            redirect_uri_provided_explicitly=payload["redirect_uri_provided_explicitly"],
            resource=payload["resource"],
            subject=login.username,
        )
        get_redis().setex(
            keys.plugin_oauth_code(_digest(code_value)),
            settings.PLUGIN_AUTH_CODE_TTL_SEC,
            _dump(
                {
                    "code": code.model_dump(mode="json"),
                    "wiki_username": login.username,
                    "wiki_cookies": login.cookies,
                }
            ),
        )
        return construct_redirect_uri(
            payload["redirect_uri"],
            code=code_value,
            state=payload.get("state"),
        )


provider = WikiOAuthProvider()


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
<form method="post" action="/oauth/wiki-login">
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
    if not get_redis().exists(keys.plugin_oauth_transaction(_digest(transaction))):
        note("wiki_login_page", result="expired_transaction")
        return HTMLResponse(
            "로그인 요청이 만료되었습니다. ChatGPT에서 다시 연결해 주세요.", status_code=400
        )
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
    except (WikiAuthError, WikiApiError, ApiError, PermissionError, ValueError) as exc:
        note(
            "wiki_login",
            result="rejected",
            username=username,
            error_type=type(exc).__name__,
            error=_error_message(exc),
        )
        return HTMLResponse(_login_html(transaction, _error_message(exc)), status_code=400)
    note("wiki_login", result="ok", username=username)
    return RedirectResponse(redirect_uri, status_code=302)


def check_client_registration(request: Request) -> None:
    """동적 클라이언트 등록(POST /register)을 IP별 빈도와 전체 개수로 제한한다."""
    client = get_redis()
    client.zremrangebyscore(keys.PLUGIN_OAUTH_CLIENT_INDEX, "-inf", _now())
    if client.zcard(keys.PLUGIN_OAUTH_CLIENT_INDEX) >= settings.PLUGIN_MAX_OAUTH_CLIENTS:
        raise ApiError(
            503,
            "OAUTH_CLIENT_LIMIT",
            "등록된 OAuth 클라이언트가 너무 많습니다. 잠시 후 다시 시도하세요.",
        )
    rate_limit.consume(
        f"plugin:register:ip:{rate_limit.client_ip(request)}",
        limit=settings.PLUGIN_REGISTER_IP_RATE_LIMIT,
        window_sec=settings.PLUGIN_REGISTER_RATE_WINDOW_SEC,
        message="OAuth 클라이언트 등록 요청이 너무 많습니다. 잠시 후 다시 시도하세요.",
    )


class RegistrationLimitMiddleware:
    """mcp 프레임워크의 /register 처리기 앞에서 등록 제한을 건다 (처리기에는 요청이 전달되지 않는다)."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if (
            scope["type"] == "http"
            and scope.get("path") == "/register"
            and scope.get("method") == "POST"
        ):
            try:
                check_client_registration(Request(scope))
            except ApiError as exc:
                error = "temporarily_unavailable" if exc.status_code == 503 else "slow_down"
                response = JSONResponse(
                    {"error": error, "error_description": exc.message},
                    status_code=exc.status_code,
                    headers={
                        "Cache-Control": "no-store",
                        "Retry-After": str(settings.PLUGIN_REGISTER_RATE_WINDOW_SEC),
                    },
                )
                await response(scope, receive, send)
                return
        await self.app(scope, receive, send)


def register_oauth_routes(server) -> None:
    """위키 로그인 화면을 MCP 서버에 등록한다.

    mcp 2.0.1의 MCPServer.streamable_http_app()은 custom_starlette_routes를 받지 않고,
    custom_route로 미리 등록된 경로만 앱에 넣는다.
    """
    server.custom_route("/oauth/wiki-login", methods=["GET"])(wiki_login_get)
    server.custom_route("/oauth/wiki-login", methods=["POST"])(wiki_login_post)

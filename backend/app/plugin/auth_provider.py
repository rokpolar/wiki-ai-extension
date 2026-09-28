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

from pydantic import AnyUrl
from starlette.requests import Request
from starlette.responses import HTMLResponse, RedirectResponse, Response
from starlette.routing import Route

from mcp.server.auth.provider import (
    AccessToken,
    AuthorizationCode,
    AuthorizationParams,
    OAuthAuthorizationServerProvider,
    RefreshToken,
    construct_redirect_uri,
)
from mcp.shared.auth import OAuthClientInformationFull, OAuthToken

from app.core import keys
from app.core.config import settings
from app.core.errors import ApiError
from app.core.redis import get_redis
from app.integrations.mediawiki import WikiApiError
from app.services import rate_limit
from app.services.auth import WikiAuthError, fetch_user_groups, is_approved, wiki_clientlogin

SCOPES = ["wiki:read", "wiki:write"]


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
        if not client_info.client_id:
            raise ValueError("OAuth client_id is required")
        get_redis().set(
            keys.plugin_oauth_client(_digest(client_info.client_id)),
            client_info.model_dump_json(),
        )

    async def authorize(self, client: OAuthClientInformationFull, params: AuthorizationParams) -> str:
        if not client.client_id:
            raise ValueError("OAuth client_id is required")
        if params.resource and params.resource.rstrip("/") != settings.plugin_resource_url.rstrip("/"):
            return construct_redirect_uri(
                str(params.redirect_uri),
                error="invalid_target",
                state=params.state,
            )

        requested = params.scopes or SCOPES
        if any(scope not in SCOPES for scope in requested):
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
        refresh = RefreshToken(
            token=token,
            client_id=client_id,
            scopes=scopes,
            expires_at=_now() + settings.PLUGIN_REFRESH_TOKEN_TTL_SEC,
            resource=resource or settings.plugin_resource_url,
            subject=subject,
        )
        payload = {
            "refresh": refresh.model_dump(mode="json"),
            "wiki_username": subject,
            "wiki_cookies": wiki_cookies,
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
        payload = _load(get_redis().get(key))
        if not payload:
            raise ValueError("authorization code expired")
        if client.client_id != authorization_code.client_id:
            raise ValueError("authorization code belongs to another client")
        get_redis().delete(key)

        username = payload["wiki_username"]
        cookies = payload["wiki_cookies"]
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
            return None
        access = AccessToken.model_validate(payload["access"])
        if access.expires_at and access.expires_at <= _now():
            return None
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
        payload = _load(get_redis().get(old_key))
        if not payload:
            raise ValueError("refresh token expired")
        get_redis().delete(old_key)

        final_scopes = scopes or refresh_token.scopes
        if any(scope not in refresh_token.scopes for scope in final_scopes):
            raise ValueError("refresh token cannot gain new scopes")
        username = payload["wiki_username"]
        cookies = payload["wiki_cookies"]
        access_token, _ = self._mint_access_token(
            client_id=client.client_id or refresh_token.client_id,
            scopes=final_scopes,
            resource=refresh_token.resource,
            subject=username,
            wiki_cookies=cookies,
        )
        new_refresh_token, _ = self._mint_refresh_token(
            client_id=client.client_id or refresh_token.client_id,
            scopes=final_scopes,
            resource=refresh_token.resource,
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
        get_redis().delete(tx_key)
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
        return HTMLResponse("잘못된 OAuth 요청입니다.", status_code=400)
    if not get_redis().exists(keys.plugin_oauth_transaction(_digest(transaction))):
        return HTMLResponse("로그인 요청이 만료되었습니다. ChatGPT에서 다시 연결해 주세요.", status_code=400)
    return HTMLResponse(_login_html(transaction))


async def wiki_login_post(request: Request) -> Response:
    form = await request.form()
    transaction = str(form.get("transaction") or "")
    username = str(form.get("username") or "").strip()
    password = str(form.get("password") or "")
    if not transaction or not username or not password:
        return HTMLResponse(_login_html(transaction, "사용자명과 비밀번호를 입력하세요."), status_code=400)

    try:
        rate_limit.check_login(request, username)
        redirect_uri = provider.complete_wiki_login(transaction, username, password)
    except (WikiAuthError, WikiApiError, ApiError, PermissionError, ValueError) as exc:
        return HTMLResponse(_login_html(transaction, _error_message(exc)), status_code=400)
    return RedirectResponse(redirect_uri, status_code=302)


def oauth_ui_routes() -> list[Route]:
    return [
        Route("/oauth/wiki-login", wiki_login_get, methods=["GET"]),
        Route("/oauth/wiki-login", wiki_login_post, methods=["POST"]),
    ]

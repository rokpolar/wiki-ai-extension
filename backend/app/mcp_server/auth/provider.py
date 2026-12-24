"""OAuth authorization server bridge for the ChatGPT MCP plugin.

ChatGPT authenticates to this server with OAuth 2.1. The user enters their
SFFWiki credentials only on this server's HTTPS login page (`app.mcp_server.auth.login`);
the credentials are sent directly to MediaWiki clientlogin and are never exposed
as MCP tool input. Only the resulting MediaWiki session cookies are kept in Redis
with the OAuth session.
"""

from __future__ import annotations

import json
import secrets
import time
from urllib.parse import parse_qs, urlencode, urlsplit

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

from app.core import keys, timeutil
from app.core.async_io import run_sync
from app.core.config import settings
from app.core.hashing import sha256_text as _digest
from app.core.redis import get_redis
from app.core.request_context import note
from app.mcp_server.auth import oauth_sessions, request_auth
from app.mcp_server.auth.sessions import WikiSessionRejected, live_wiki_groups_async
from app.services.auth import fetch_user_groups, is_approved, wiki_clientlogin

READ_SCOPE = "wiki:read"
WRITE_SCOPE = "wiki:write"
SCOPES = [READ_SCOPE, WRITE_SCOPE]

LOGIN_PATH = "/oauth/wiki-login"
LOGIN_EXPIRED_MESSAGE = "로그인 요청이 만료되었습니다. MCP 클라이언트에서 다시 연결해 주세요."


def _now() -> int:
    return int(timeutil.now())


def _load(raw: str | bytes | None) -> dict | None:
    if not raw:
        return None
    if isinstance(raw, bytes):
        raw = raw.decode("utf-8")
    return json.loads(raw)


def _put(key: str, ttl: int, payload: dict) -> None:
    get_redis().setex(key, ttl, json.dumps(payload, ensure_ascii=False, separators=(",", ":")))


def _get(key: str) -> dict | None:
    return _load(get_redis().get(key))


def _take(key: str) -> dict | None:
    """Consume with GETDEL so only one concurrent request succeeds (RFC 6749 section 4.1.2)."""
    return _load(get_redis().getdel(key))


def _same_resource(resource: str | None) -> bool:
    return (resource or "").rstrip("/") == settings.plugin_resource_url.rstrip("/")


async def _require_live_session(username: str, cookies: dict) -> None:
    """Refuse tokens for expired/revoked Wiki sessions; allow a Wiki outage."""
    try:
        await live_wiki_groups_async(username, cookies)
    except WikiSessionRejected as exc:
        raise TokenError(error="invalid_grant", error_description=str(exc)) from exc


class WikiOAuthProvider(
    OAuthAuthorizationServerProvider[AuthorizationCode, RefreshToken, AccessToken]
):
    """Redis-backed OAuth provider that binds OAuth tokens to a wiki session."""

    # Clients.

    async def get_client(self, client_id: str) -> OAuthClientInformationFull | None:
        raw = await run_sync(get_redis().get, keys.plugin_oauth_client(_digest(client_id)))
        if not raw:
            return None
        if isinstance(raw, bytes):
            raw = raw.decode("utf-8")
        return OAuthClientInformationFull.model_validate_json(raw)

    async def register_client(self, client_info: OAuthClientInformationFull) -> None:
        await run_sync(self._register_client, client_info)

    def _register_client(self, client_info: OAuthClientInformationFull) -> None:
        # Public registration is bounded by IP rate and total count in RegistrationLimitMiddleware;
        # expire clients without issued tokens after PLUGIN_UNUSED_CLIENT_TTL_SEC here.
        if not client_info.client_id:
            raise ValueError("OAuth client_id is required")
        client_hash = _digest(client_info.client_id)
        ttl = settings.PLUGIN_UNUSED_CLIENT_TTL_SEC
        pipe = get_redis().pipeline()
        pipe.setex(keys.plugin_oauth_client(client_hash), ttl, client_info.model_dump_json())
        pipe.zadd(keys.PLUGIN_OAUTH_CLIENT_INDEX, {client_hash: _now() + ttl})
        pipe.execute()

    def _keep_client(self, client_id: str | None) -> None:
        """Retain clients that received tokens longer than their refresh-token lifetime."""
        if not client_id:
            return
        client_hash = _digest(client_id)
        ttl = settings.PLUGIN_REFRESH_TOKEN_TTL_SEC + settings.PLUGIN_UNUSED_CLIENT_TTL_SEC
        client = get_redis()
        if client.expire(keys.plugin_oauth_client(client_hash), ttl):
            client.zadd(keys.PLUGIN_OAUTH_CLIENT_INDEX, {client_hash: _now() + ttl})

    # Authorization request, Wiki login and authorization code.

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
        if params.resource and not _same_resource(params.resource):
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
        await run_sync(
            _put,
            keys.plugin_oauth_transaction(_digest(transaction)),
            settings.PLUGIN_AUTH_TRANSACTION_TTL_SEC,
            {
                "client_id": client.client_id,
                "client_name": client.client_name or client.client_id,
                "state": params.state,
                "scopes": requested,
                "code_challenge": params.code_challenge,
                "redirect_uri": str(params.redirect_uri),
                "redirect_uri_provided_explicitly": params.redirect_uri_provided_explicitly,
                "resource": params.resource or settings.plugin_resource_url,
            },
        )
        note("authorize", result="login_page", **request_info)
        return f"{settings.plugin_public_url}{LOGIN_PATH}?{urlencode({'transaction': transaction})}"

    def has_login_transaction(self, transaction: str) -> bool:
        return bool(get_redis().exists(keys.plugin_oauth_transaction(_digest(transaction))))

    def login_transaction(self, transaction: str) -> dict | None:
        return _get(keys.plugin_oauth_transaction(_digest(transaction)))

    def cancel_login(self, transaction: str) -> str:
        payload = _take(keys.plugin_oauth_transaction(_digest(transaction)))
        if not payload:
            raise ValueError(LOGIN_EXPIRED_MESSAGE)
        return construct_redirect_uri(
            payload["redirect_uri"], error="access_denied", state=payload.get("state")
        )

    def complete_wiki_login(self, transaction: str, username: str, password: str) -> str:
        """Create an authorization code after Wiki login and return the ChatGPT redirect URL."""
        tx_key = keys.plugin_oauth_transaction(_digest(transaction))
        if not _get(tx_key):
            raise ValueError(LOGIN_EXPIRED_MESSAGE)

        login = wiki_clientlogin(username, password)
        groups = fetch_user_groups(login.username, login.cookies)
        if not is_approved(groups):
            raise PermissionError("승인된 SFFWiki 계정만 플러그인에 연결할 수 있습니다.")
        pending = _get(tx_key)
        if not pending:
            raise ValueError(LOGIN_EXPIRED_MESSAGE)
        session_id = oauth_sessions.create(
            pending["client_id"],
            login.username,
            login.cookies,
            scopes=pending["scopes"],
            redirect_uri=pending["redirect_uri"],
        )
        try:
            return self._complete_login(transaction, login.username, session_id)
        except Exception:
            # A concurrent login consumed the transaction, so no code will ever carry this
            # session. complete_remembered_login reuses an existing one and must keep it.
            oauth_sessions.revoke({"wiki_session_id": session_id})
            raise

    def complete_remembered_login(self, transaction: str, session_id: str) -> str | None:
        """Reuse only this browser's prior consent to the SAME client/callback/scopes."""
        pending = self.login_transaction(transaction)
        if not pending or not session_id or len(session_id) > 128:
            return None
        payload = {"wiki_session_id": session_id, "wiki_username": ""}
        raw = get_redis().get(oauth_sessions._key(session_id))
        remembered = _load(raw)
        if (
            not remembered
            or remembered.get("client_id") != pending["client_id"]
            or remembered.get("redirect_uri") != pending["redirect_uri"]
            or remembered.get("authorized_scopes") is None
            or not set(pending["scopes"]).issubset(remembered["authorized_scopes"])
        ):
            return None
        payload["wiki_username"] = remembered["username"]
        try:
            oauth_sessions.validate(payload, pending["client_id"])
        except WikiSessionRejected:
            return None
        oauth_sessions.extend(session_id)
        return self._complete_login(transaction, remembered["username"], session_id)

    def browser_session_for_redirect(self, redirect_uri: str) -> str | None:
        code = parse_qs(urlsplit(redirect_uri).query).get("code", [""])[0]
        payload = _get(keys.plugin_oauth_code(_digest(code))) if code else None
        return payload.get("wiki_session_id") if payload else None

    def _complete_login(self, transaction: str, username: str, session_id: str) -> str:
        # Consume only after successful login so users can retry a wrong password on the same screen.
        # Even concurrent successful logins must create only one authorization code.
        payload = _take(keys.plugin_oauth_transaction(_digest(transaction)))
        if not payload:
            raise ValueError(LOGIN_EXPIRED_MESSAGE)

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
            subject=username,
        )
        _put(
            keys.plugin_oauth_code(_digest(code_value)),
            settings.PLUGIN_AUTH_CODE_TTL_SEC,
            {
                "code": code.model_dump(mode="json"),
                "wiki_username": username,
                "wiki_session_id": session_id,
            },
        )
        return construct_redirect_uri(
            payload["redirect_uri"],
            code=code_value,
            state=payload.get("state"),
        )

    async def load_authorization_code(
        self, client: OAuthClientInformationFull, authorization_code: str
    ) -> AuthorizationCode | None:
        payload = await run_sync(_get, keys.plugin_oauth_code(_digest(authorization_code)))
        if not payload:
            return None
        code = AuthorizationCode.model_validate(payload["code"])
        if client.client_id != code.client_id:
            return None
        return code

    # Token issuance.

    def _mint_access_token(
        self,
        *,
        client_id: str,
        scopes: list[str],
        resource: str | None,
        subject: str,
        wiki_cookies: dict,
        wiki_session_id: str = "",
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
        _put(
            keys.plugin_oauth_access(_digest(token)),
            settings.PLUGIN_ACCESS_TOKEN_TTL_SEC,
            {
                "access": access.model_dump(mode="json"),
                "wiki_username": subject,
                **(
                    {"wiki_session_id": wiki_session_id}
                    if wiki_session_id
                    else {"wiki_cookies": wiki_cookies}
                ),
            },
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
        wiki_session_id: str = "",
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
        _put(
            keys.plugin_oauth_refresh(_digest(token)),
            settings.PLUGIN_REFRESH_TOKEN_TTL_SEC,
            {
                "refresh": refresh.model_dump(mode="json"),
                "wiki_username": subject,
                **(
                    {"wiki_session_id": wiki_session_id}
                    if wiki_session_id
                    else {"wiki_cookies": wiki_cookies}
                ),
                "resource": resource or settings.plugin_resource_url,
            },
        )
        return token, refresh

    def _issue_token_pair(
        self,
        *,
        client_id: str,
        scopes: list[str],
        resource: str | None,
        subject: str,
        wiki_cookies: dict,
        wiki_session_id: str = "",
    ) -> OAuthToken:
        """Issue an access/refresh token pair bound to the same Wiki session."""
        self._keep_client(client_id)
        if wiki_session_id:
            oauth_sessions.extend(wiki_session_id)
        else:
            wiki_session_id = oauth_sessions.create(client_id, subject, wiki_cookies)
        grant = {
            "client_id": client_id,
            "scopes": scopes,
            "resource": resource,
            "subject": subject,
            "wiki_cookies": wiki_cookies,
            "wiki_session_id": wiki_session_id,
        }
        access_token, _ = self._mint_access_token(**grant)
        refresh_token, _ = self._mint_refresh_token(**grant)
        return OAuthToken(
            access_token=access_token,
            refresh_token=refresh_token,
            token_type="Bearer",
            expires_in=settings.PLUGIN_ACCESS_TOKEN_TTL_SEC,
            scope=" ".join(scopes),
        )

    async def exchange_authorization_code(
        self, client: OAuthClientInformationFull, authorization_code: AuthorizationCode
    ) -> OAuthToken:
        if client.client_id != authorization_code.client_id:
            raise TokenError(
                error="invalid_grant",
                error_description="authorization code belongs to another client",
            )
        payload = await run_sync(_take, keys.plugin_oauth_code(_digest(authorization_code.code)))
        if not payload:
            raise TokenError(error="invalid_grant", error_description="authorization code expired")
        if authorization_code.resource and not _same_resource(authorization_code.resource):
            raise TokenError(
                error="invalid_target", error_description="authorization code resource mismatch"
            )
        if payload.get("wiki_session_id"):
            try:
                session = await run_sync(
                    oauth_sessions.validate, payload, authorization_code.client_id
                )
            except WikiSessionRejected as exc:
                raise TokenError(error="invalid_grant", error_description=str(exc)) from exc
            username, cookies = session["username"], session["wiki_cookies"]
        else:
            username, cookies = payload["wiki_username"], payload["wiki_cookies"]
            await _require_live_session(username, cookies)

        return await run_sync(
            lambda: self._issue_token_pair(
                client_id=authorization_code.client_id,
                scopes=authorization_code.scopes,
                resource=authorization_code.resource,
                subject=username,
                wiki_cookies=cookies,
                wiki_session_id=payload.get("wiki_session_id", ""),
            )
        )

    async def load_refresh_token(
        self, client: OAuthClientInformationFull, refresh_token: str
    ) -> RefreshToken | None:
        payload = await run_sync(_get, keys.plugin_oauth_refresh(_digest(refresh_token)))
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
        client_id = client.client_id or refresh_token.client_id
        key = keys.plugin_oauth_refresh(_digest(refresh_token.token))
        payload = await run_sync(_get, key)
        if not payload:
            raise TokenError(error="invalid_grant", error_description="refresh token expired")
        if payload.get("refresh", {}).get("client_id") != client_id:
            raise TokenError(
                error="invalid_grant", error_description="refresh token belongs to another client"
            )

        stored_refresh = RefreshToken.model_validate(payload["refresh"])
        if stored_refresh.expires_at and stored_refresh.expires_at <= _now():
            raise TokenError(error="invalid_grant", error_description="refresh token expired")
        final_scopes = scopes or stored_refresh.scopes
        if any(scope not in stored_refresh.scopes for scope in final_scopes):
            raise TokenError(
                error="invalid_scope", error_description="refresh token cannot gain new scopes"
            )
        resource = payload.get("resource") or settings.plugin_resource_url
        if not _same_resource(resource):
            raise TokenError(
                error="invalid_target", error_description="refresh token resource mismatch"
            )
        try:
            session = await run_sync(oauth_sessions.validate, payload, client_id)
        except WikiSessionRejected as exc:
            await run_sync(get_redis().delete, key)
            await run_sync(oauth_sessions.revoke, payload)
            raise TokenError(error="invalid_grant", error_description=str(exc)) from exc
        # Invalid scope/client requests or transient validation failures must not
        # destroy a still-usable refresh credential. Consume only at rotation.
        if not await run_sync(_take, key):
            raise TokenError(error="invalid_grant", error_description="refresh token already used")

        return await run_sync(
            lambda: self._issue_token_pair(
                client_id=client_id,
                scopes=final_scopes,
                resource=resource,
                subject=session["username"],
                wiki_cookies=session["wiki_cookies"],
                wiki_session_id=payload.get("wiki_session_id", ""),
            )
        )

    # Token validation and revocation.

    async def load_access_token(self, token: str) -> AccessToken | None:
        key = keys.plugin_oauth_access(_digest(token))
        payload = await run_sync(_get, key)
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
            session, groups = await run_sync(oauth_sessions.verify, payload, access.client_id)
        except WikiSessionRejected as exc:
            await run_sync(get_redis().delete, key)
            await run_sync(oauth_sessions.revoke, payload)
            note("access_token", result="wiki_rejected", subject=access.subject, reason=str(exc))
            return None
        request_auth.remember(token, session, groups)
        note("access_token", result="ok", subject=access.subject, scopes=access.scopes)
        return access

    async def revoke_token(self, token: AccessToken | RefreshToken) -> None:
        key = (
            keys.plugin_oauth_refresh
            if isinstance(token, RefreshToken)
            else keys.plugin_oauth_access
        )(_digest(token.token))
        payload = await run_sync(_take, key)
        if payload:
            await run_sync(oauth_sessions.revoke, payload)

    def wiki_session_for_access_token(self, token: str) -> dict | None:
        payload = _get(keys.plugin_oauth_access(_digest(token)))
        if not payload:
            return None
        try:
            return oauth_sessions.resolve(payload, payload["access"]["client_id"])
        except WikiSessionRejected:
            return None


provider = WikiOAuthProvider()

"""Caller identity, origin/CSRF checks, and rate-limit guards for the Studio submission API."""

from __future__ import annotations

import hmac
import re
from dataclasses import dataclass, field
from typing import Callable
from urllib.parse import unquote

from fastapi import HTTPException, Request

from ..adapters.wiki_auth import (
    WikiAuthUnavailable,
    WikiSessionAuth,
    WikiUser,
    login_url,
    origin_of,
    signup_url,
    site_url,
    wiki_cookies,
)

_ON_BEHALF_RE = re.compile(r"^[^\x00-\x1f\x7f-\x9f#<>\[\]|{}/]{1,80}$")
AUTH_MESSAGES = {
    "login_required": "3D 모델을 업로드하려면 SFFWiki에 로그인해야 합니다.",
    "approval_pending": (
        "SFFWiki 가입 승인 대기 중입니다. 검수 제출만 가능하며, "
        "DCinside upza 갤러리 가입 신청 승인 완료 후 즉시 게시할 수 있습니다."
    ),
    "account_blocked": "차단된 SFFWiki 계정은 3D 모델을 업로드할 수 없습니다.",
    "auth_unavailable": "SFFWiki 로그인 상태를 확인할 수 없습니다. 잠시 후 다시 시도하세요.",
    "csrf_failed": "허용되지 않은 출처의 업로드 요청입니다. Build Studio 화면에서 다시 시도하세요.",
}


@dataclass
class Actor:
    """Who is calling: admin token, MCP service token (on behalf of a wiki account),
    a browser SFFWiki session, or anyone when STUDIO_REQUIRE_AUTH is off."""

    kind: str  # "admin" | "service" | "browser" | "anonymous"
    username: str = ""
    user_id: int | None = None
    pending: bool = False
    cookies: dict = field(default_factory=dict)

    @property
    def verified(self) -> bool:
        return self.kind in ("service", "browser") or (self.kind == "admin" and bool(self.username))


def _token_matches(secret: str, token: str) -> bool:
    return bool(secret and token and hmac.compare_digest(secret.encode(), token.encode()))


def _check_limit(limiter, key: str, detail="too many requests") -> None:
    retry = limiter.check(key)
    if retry is not None:
        raise HTTPException(429, detail, headers={"Retry-After": str(retry)})


class SubmissionAuthContext:
    """Bundles the settings, wiki session auth, and limiters the routes need to authorize callers."""

    def __init__(self, settings, wiki_auth: WikiSessionAuth, *, client_ip: Callable[[Request], str] | None = None,
                 wiki_limiter=None, read_limiter=None, auth_miss_limiter=None, render_limiter=None):
        self.settings = settings
        self.wiki_auth = wiki_auth
        self._client_ip = client_ip
        self.wiki_limiter = wiki_limiter
        self.read_limiter = read_limiter
        self.auth_miss_limiter = auth_miss_limiter
        self.render_limiter = render_limiter

    # --- errors / origin ------------------------------------------------------------------

    def auth_error(self, status: int, code: str) -> HTTPException:
        return HTTPException(
            status,
            dict(
                code=code,
                message=AUTH_MESSAGES[code],
                loginUrl=login_url(self.settings),
                signupUrl=signup_url(self.settings),
            ),
        )

    def allowed_origins(self) -> set[str]:
        origins = {origin_of(o) for o in self.settings.cors_origins if o != "*"}
        origins.add(origin_of(site_url(self.settings)))
        return {o for o in origins if o}

    def check_csrf(self, request: Request) -> None:
        origin = (request.headers.get("origin") or "").strip()
        source = origin_of(origin) if origin and origin != "null" else None
        if not origin:
            source = origin_of(request.headers.get("referer") or "")
        client = (request.headers.get("x-studio-client") or "").strip().lower()
        requested_with = (request.headers.get("x-requested-with") or "").strip()
        if source not in self.allowed_origins() or not (client == "web" or requested_with):
            raise self.auth_error(403, "csrf_failed")

    # --- wiki users -----------------------------------------------------------------------

    def resolve_user(self, request: Request) -> WikiUser:
        try:
            return self.wiki_auth.resolve(request.headers.get("cookie") or "")
        except WikiAuthUnavailable as exc:
            raise self.auth_error(503, "auth_unavailable") from exc

    def require_uploader(self, request: Request) -> WikiUser:
        self.check_csrf(request)
        user = self.resolve_user(request)
        if not user.authenticated:
            raise self.auth_error(401, "login_required")
        if user.blocked:
            raise self.auth_error(403, "account_blocked")
        if user.pending:
            raise self.auth_error(403, "approval_pending")
        return user

    def require_service_publisher(self, username: str) -> None:
        try:
            user = self.wiki_auth.service_user(username)
        except WikiAuthUnavailable as exc:
            raise self.auth_error(503, "auth_unavailable") from exc
        if not user.can_upload:
            raise self.auth_error(403, "account_blocked" if user.blocked else "approval_pending")

    def session_status(self, cookie_header: str) -> dict:
        """Payload for GET /me: who the browser session is and what it may do."""
        result = dict(
            authenticated=False,
            username=None,
            userId=None,
            groups=[],
            canUpload=not self.settings.STUDIO_REQUIRE_AUTH,
            canPublishImmediately=not self.settings.STUDIO_REQUIRE_AUTH,
            pending=False,
            blocked=False,
            reason=None,
            authRequired=self.settings.STUDIO_REQUIRE_AUTH,
            authUnavailable=False,
            loginUrl=login_url(self.settings),
            signupUrl=signup_url(self.settings),
        )
        try:
            user = self.wiki_auth.resolve(cookie_header)
        except WikiAuthUnavailable:
            result.update(authUnavailable=True, reason="auth_unavailable")
            if self.settings.STUDIO_REQUIRE_AUTH:
                result["canUpload"] = result["canPublishImmediately"] = False
            return result
        if not user.authenticated:
            if self.settings.STUDIO_REQUIRE_AUTH:
                result["reason"] = "login_required"
            return result
        reason = "account_blocked" if user.blocked else "approval_pending" if user.pending else None
        result.update(
            authenticated=True,
            username=user.username,
            userId=user.user_id,
            groups=list(user.groups),
            pending=user.pending,
            blocked=user.blocked,
            reason=reason,
            # Pending accounts may submit to the review queue; approved members publish immediately.
            canUpload=not user.blocked or not self.settings.STUDIO_REQUIRE_AUTH,
            canPublishImmediately=user.can_upload or not self.settings.STUDIO_REQUIRE_AUTH,
        )
        return result

    # --- tokens ---------------------------------------------------------------------------

    def has_valid_service(self, token: str) -> bool:
        return _token_matches(self.settings.STUDIO_SERVICE_TOKEN, token)

    def has_valid_admin(self, token: str) -> bool:
        return _token_matches(self.settings.STUDIO_ADMIN_TOKEN, token)

    def check_admin(self, token: str) -> None:
        secret = self.settings.STUDIO_ADMIN_TOKEN
        if not secret:
            raise HTTPException(503, "admin token not configured")
        if not hmac.compare_digest(secret.encode(), token.encode()):
            raise HTTPException(403, "invalid admin token")

    @staticmethod
    def on_behalf_name(raw: str) -> str:
        name = unquote((raw or "").strip()).strip()
        if name and not _ON_BEHALF_RE.fullmatch(name):
            raise HTTPException(422, "invalid X-Studio-On-Behalf-Of")
        return name

    def resolve_actor(self, request: Request, admin_token: str, service_token: str, behalf_raw: str,
                      *, browser: bool) -> Actor:
        """Admin token > service token (+On-Behalf-Of) > browser SFFWiki session."""
        behalf = self.on_behalf_name(behalf_raw)
        if admin_token:
            self.check_admin(admin_token)
            return Actor("admin", behalf)
        if service_token:
            if not self.has_valid_service(service_token):
                raise HTTPException(403, "invalid service token")
            if not behalf:
                raise HTTPException(422, "X-Studio-On-Behalf-Of required")
            return Actor("service", behalf)
        if not browser:
            self.check_admin("")
            raise HTTPException(403, "invalid admin token")
        if not self.settings.STUDIO_REQUIRE_AUTH:
            return Actor("anonymous")
        self.check_csrf(request)
        user = self.resolve_user(request)
        if not user.authenticated:
            raise self.auth_error(401, "login_required")
        if user.blocked:
            raise self.auth_error(403, "account_blocked")
        return Actor(
            "browser", user.username[:80], user_id=user.user_id, pending=user.pending,
            cookies=wiki_cookies(request.headers.get("cookie") or ""),
        )

    # --- rate limits ----------------------------------------------------------------------

    def client_ip(self, request: Request) -> str:
        if self._client_ip:
            return self._client_ip(request)
        return request.client.host if request.client else "unknown"

    def enforce_wiki_limit(self, request: Request) -> None:
        if self.wiki_limiter is not None:
            _check_limit(self.wiki_limiter, self.client_ip(request))

    def enforce_read_limit(self, request: Request) -> None:
        if self.read_limiter is not None:
            _check_limit(self.read_limiter, self.client_ip(request))

    def enforce_auth_miss_limit(self, request: Request, cookie_header: str) -> None:
        if self.auth_miss_limiter is None:
            return
        is_cached = getattr(self.wiki_auth, "is_cached", None)
        if callable(is_cached) and is_cached(cookie_header):
            return
        if not callable(is_cached) and not cookie_header:
            return
        _check_limit(self.auth_miss_limiter, self.client_ip(request), "too many auth checks")

    def enforce_render_limit(self, request: Request, actor: Actor) -> None:
        if self.render_limiter is None or actor.kind == "admin":
            return
        ip = self.client_ip(request)
        for key in (f"user:{actor.username.casefold()}", f"ip:{ip}"):
            _check_limit(self.render_limiter, key, dict(
                code="render_rate_limited", message="렌더/변환 요청이 너무 많습니다. 잠시 후 다시 시도하세요."))

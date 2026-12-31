"""Caller identity, origin/CSRF checks, and rate-limit guards for the Studio submission API."""

from __future__ import annotations

from typing import Callable

from fastapi import HTTPException, Request

from ..domain.auth_types import UPLOAD_SESSION_SCOPES, Actor
from ..domain.models import ApiTokenScope
from ..domain.ports import TokenRepository
from ..domain.wiki_titles import title_key
from .http_guards import (
    ANON_UPLOAD_RATE_LIMITED,
    VALIDATE_RATE_LIMITED,
    CallerKeys,
    check_all_limits,
    parse_on_behalf,
    token_matches,
)
from ..adapters.tokens import UPLOAD_SESSION_PREFIX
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

__all__ = ["Actor", "AUTH_MESSAGES", "SubmissionAuthContext", "extract_bearer_token"]

AUTH_MESSAGES = {
    "login_required": "3D 모델을 업로드하려면 SFFWiki에 로그인해야 합니다.",
    "approval_pending": (
        "SFFWiki 가입 승인 대기 중입니다. 검수 제출만 가능하며, "
        "DCinside upza 갤러리 가입 신청 승인 완료 후 즉시 게시할 수 있습니다."
    ),
    "account_blocked": "차단된 SFFWiki 계정은 3D 모델을 업로드할 수 없습니다.",
    "auth_unavailable": "SFFWiki 로그인 상태를 확인할 수 없습니다. 잠시 후 다시 시도하세요.",
    "csrf_failed": "허용되지 않은 출처의 업로드 요청입니다. Build Studio 화면에서 다시 시도하세요.",
    "invalid_token": "API 토큰이 올바르지 않거나 만료 또는 폐기되었습니다.",
    "insufficient_scope": "API 토큰에 이 작업에 필요한 권한이 없습니다.",
    "pat_cannot_manage_tokens": (
        "API 토큰으로는 API 토큰을 생성, 조회, 폐기할 수 없습니다. SFFWiki에 로그인한 브라우저에서 관리하세요."
    ),
    "token_cannot_create_upload_session": "API 토큰이나 업로드 세션 토큰으로는 업로드 세션을 만들 수 없습니다.",
    "upload_session_not_allowed": "업로드 세션 토큰으로는 이 작업을 할 수 없습니다.",
    "upload_session_mismatch": "업로드 세션에 지정된 문서 및 카테고리와 요청이 일치하지 않습니다.",
}


def extract_bearer_token(request: Request) -> str | None:
    """Return the bearer credential, or None when the request does not use the Bearer scheme.

    A malformed Bearer header yields an unusable string rather than None, so callers reject it
    instead of falling back to cookies or anonymous access.
    """
    headers = request.headers.getlist("authorization")
    for value in headers:
        scheme, *rest = value.split(None, 1) or [""]
        if scheme.casefold() == "bearer":
            return rest[0].strip() if rest and len(headers) == 1 else ""
    return None


def _check_limit(limiter, key: str, detail: str | dict ="too many requests") -> None:
    retry = limiter.check(key)
    if retry is not None:
        raise HTTPException(429, detail, headers={"Retry-After": str(retry)})


class SubmissionAuthContext:
    """Bundles the settings, wiki session auth, and limiters the routes need to authorize callers."""

    def __init__(self, settings, wiki_auth: WikiSessionAuth, *, client_ip: Callable[[Request], str] | None = None,
                 wiki_limiter=None, read_limiter=None, auth_miss_limiter=None, render_limiter=None,
                 validate_limiter=None, token_store: TokenRepository | None = None,
                 anon_hour_limiter=None, anon_day_limiter=None, admin_failure_limiter=None):
        self.settings = settings
        self.wiki_auth = wiki_auth
        self.callers = CallerKeys(settings, client_ip)
        self.admin_failure_limiter = admin_failure_limiter
        self.wiki_limiter = wiki_limiter
        self.read_limiter = read_limiter
        self.auth_miss_limiter = auth_miss_limiter
        self.render_limiter = render_limiter
        self.validate_limiter = validate_limiter
        self.token_store = token_store
        self.anon_limiters = [lim for lim in (anon_hour_limiter, anon_day_limiter) if lim is not None]

    # --- errors / origin ------------------------------------------------------------------

    def auth_error(self, status: int, code: str, **extra) -> HTTPException:
        return HTTPException(
            status,
            dict(
                code=code,
                message=AUTH_MESSAGES[code],
                loginUrl=login_url(self.settings),
                signupUrl=signup_url(self.settings),
                **extra,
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

    def _require_browser_user(self, request: Request) -> WikiUser:
        user = self.resolve_user(request)
        if not user.authenticated:
            raise self.auth_error(401, "login_required")
        if user.blocked:
            raise self.auth_error(403, "account_blocked")
        return user

    def require_uploader(self, request: Request) -> WikiUser:
        self.check_csrf(request)
        user = self._require_browser_user(request)
        if user.pending:
            raise self.auth_error(403, "approval_pending")
        return user

    def require_browser_token_manager(self, request: Request, *, check_csrf: bool = True) -> WikiUser:
        """Only a logged-in wiki browser session may manage tokens, even when STUDIO_REQUIRE_AUTH is off.

        Pending accounts are allowed: their status is re-checked whenever the token is used.
        """
        if extract_bearer_token(request) is not None:
            raise self.auth_error(403, "pat_cannot_manage_tokens")
        if check_csrf:
            self.check_csrf(request)
        return self._require_browser_user(request)

    def _service_user(self, username: str) -> WikiUser:
        try:
            return self.wiki_auth.service_user(username)
        except WikiAuthUnavailable as exc:
            raise self.auth_error(503, "auth_unavailable") from exc

    def identify_service_account(self, actor: Actor) -> None:
        """Record the wiki's own name and id of the account a service request acts for.

        During an outage only the name is known; every publish checks the account again and then fails.
        """
        if actor.kind != "service":
            return
        try:
            user = self.wiki_auth.service_user(actor.username)
        except WikiAuthUnavailable:
            return
        self._adopt_account(actor, user)

    @staticmethod
    def _adopt_account(actor: Actor, user: WikiUser) -> None:
        if user.authenticated and title_key(user.username) == title_key(actor.username):
            actor.username, actor.user_id = user.username[:80], user.user_id

    def service_can_publish(self, username: str) -> bool:
        """False sends the submission to the review queue; blocked accounts are refused outright."""
        user = self._service_user(username)
        if user.blocked:
            raise self.auth_error(403, "account_blocked")
        return user.can_upload

    def require_service_publisher(self, username: str) -> None:
        user = self._service_user(username)
        if not user.can_upload:
            raise self.auth_error(403, "account_blocked" if user.blocked else "approval_pending")

    def session_status(self, cookie_header: str) -> dict:
        """Payload for GET /me: who the browser session is and what it may do."""
        require_auth = self.settings.STUDIO_REQUIRE_AUTH
        anon_allowed = bool(self.settings.STUDIO_ALLOW_ANON_SUBMISSIONS)
        result = dict(
            authenticated=False,
            username=None,
            userId=None,
            groups=[],
            canUpload=not require_auth,
            canPublishImmediately=not require_auth,
            canConvert=not require_auth,
            isAdmin=False,
            pending=False,
            blocked=False,
            reason=None,
            authRequired=require_auth,
            authUnavailable=False,
            anonymousUploadAllowed=anon_allowed or not require_auth,
            anonHourlyLimit=self.settings.STUDIO_ANON_UPLOAD_RATE_LIMIT_PER_HOUR,
            anonDailyLimit=self.settings.STUDIO_ANON_UPLOAD_RATE_LIMIT_PER_DAY,
            loginUrl=login_url(self.settings),
            signupUrl=signup_url(self.settings),
        )
        try:
            user = self.wiki_auth.resolve(cookie_header)
        except WikiAuthUnavailable:
            result.update(authUnavailable=True, reason="auth_unavailable")
            if require_auth:
                # Same rule as submit: only a request without wiki cookies may fall back to anonymous.
                result["canUpload"] = anon_allowed and not wiki_cookies(cookie_header)
                result["canPublishImmediately"] = False
            return result
        if not user.authenticated:
            if require_auth:
                result.update(canUpload=anon_allowed, canPublishImmediately=False, canConvert=False,
                              reason=None if anon_allowed else "login_required")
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
            canUpload=not user.blocked or not require_auth,
            canPublishImmediately=user.can_upload or not require_auth,
            canConvert=not user.blocked or not require_auth,
            isAdmin=user.is_admin,
        )
        return result

    def pat_status(self, actor: Actor) -> dict:
        """Payload for GET /me when the caller authenticated with a Bearer token."""
        binding = {} if actor.kind != "upload_session" else dict(
            boundWikiTitle=actor.bound_wiki_title, boundCategory=actor.bound_category)
        return dict(
            authenticated=True,
            authType=actor.kind,
            username=actor.username,
            userId=actor.user_id,
            groups=[],
            tokenId=actor.token_id,
            scopes=list(actor.scopes),
            canUpload=True,
            canPublishImmediately=not actor.pending,
            canConvert=actor.has_scope("models:convert"),
            isAdmin=actor.can_admin_publish,
            pending=actor.pending,
            blocked=False,
            reason="approval_pending" if actor.pending else None,
            authRequired=self.settings.STUDIO_REQUIRE_AUTH,
            authUnavailable=False,
            anonymousUploadAllowed=bool(self.settings.STUDIO_ALLOW_ANON_SUBMISSIONS),
            anonHourlyLimit=self.settings.STUDIO_ANON_UPLOAD_RATE_LIMIT_PER_HOUR,
            anonDailyLimit=self.settings.STUDIO_ANON_UPLOAD_RATE_LIMIT_PER_DAY,
            loginUrl=login_url(self.settings),
            signupUrl=signup_url(self.settings),
            **binding,
        )

    # --- tokens ---------------------------------------------------------------------------

    def has_valid_service(self, token: str) -> bool:
        return token_matches(self.settings.STUDIO_SERVICE_TOKEN, token)

    def has_valid_admin(self, token: str) -> bool:
        return token_matches(self.settings.STUDIO_ADMIN_TOKEN, token)

    def check_admin(self, token: str, request: Request | None = None) -> None:
        """Require the admin token. With ``request``, wrong tokens count against the caller's address.

        A correct token always passes, so nobody can lock out administrators by guessing.
        """
        if not self.settings.STUDIO_ADMIN_TOKEN:
            raise HTTPException(503, "admin token not configured")
        if self.has_valid_admin(token):
            return
        if token and request is not None and self.admin_failure_limiter is not None:
            _check_limit(self.admin_failure_limiter, self.client_ip(request), dict(
                code="admin_auth_rate_limited", message="관리자 인증 실패가 너무 많습니다. 잠시 후 다시 시도하세요."))
        raise HTTPException(403, "invalid admin token")

    def _browser_admin(self, request: Request, *, mutating: bool) -> bool:
        """True for a logged-in, approved wiki sysop/bureaucrat. Bearer tokens never count.

        Raises when the account is blocked, the wiki cannot be asked, or a mutating request fails CSRF.
        """
        cookie_header = request.headers.get("cookie") or ""
        if extract_bearer_token(request) is not None or not wiki_cookies(cookie_header):
            return False
        if mutating:
            self.check_csrf(request)
        self.enforce_auth_miss_limit(request, cookie_header)
        actor = self.resolve_session_actor(request)
        return actor is not None and actor.can_admin_publish

    def require_admin_reviewer(self, request: Request, admin_token: str, *, mutating: bool) -> None:
        """Allow the admin token or, when none is sent, a wiki administrator's browser session."""
        if not admin_token and self._browser_admin(request, mutating=mutating):
            return
        self.check_admin(admin_token, request)

    def can_list_all_submissions(self, request: Request, admin_token: str) -> bool:
        """Like ``require_admin_reviewer`` for reads, but callers without access get the public list."""
        if admin_token:
            return self.has_valid_admin(admin_token)
        try:
            return self._browser_admin(request, mutating=False)
        except HTTPException:
            return False

    @staticmethod
    def on_behalf_name(raw: str) -> str:
        name = parse_on_behalf(raw)
        if name is None:
            raise HTTPException(422, "invalid X-Studio-On-Behalf-Of")
        return name

    def _live_token_owner(self, username: str, user_id: int | None) -> WikiUser:
        """Re-check a token owner's wiki account on every use."""
        user = self._service_user(username)
        # The account no longer exists, or its name now belongs to somebody else.
        if not user.authenticated or (
                user_id is not None and user.user_id is not None and user.user_id != user_id):
            raise self.auth_error(401, "invalid_token")
        if user.blocked:
            raise self.auth_error(403, "account_blocked")
        return user

    def resolve_pat_actor(self, request: Request, *, allow_upload_session: bool = False) -> Actor:
        """Authenticate a Bearer token and re-check its owner's live wiki account.

        Upload sessions are refused unless the route opts in; such a route must also enforce their
        binding with ``require_upload_binding``.
        """
        raw_token = extract_bearer_token(request)
        if raw_token and raw_token.startswith(UPLOAD_SESSION_PREFIX):
            return self._resolve_upload_session(raw_token, allowed=allow_upload_session)
        found = self.token_store.authenticate(raw_token) if self.token_store is not None and raw_token else None
        if found is None:
            raise self.auth_error(401, "invalid_token")
        username, token_user_id, summary = found
        user = self._live_token_owner(username, token_user_id)
        return Actor(
            "pat", username[:80], user_id=user.user_id if user.user_id is not None else token_user_id,
            pending=user.pending, admin=user.is_admin, token_id=summary.id, scopes=tuple(summary.scopes),
        )

    def _resolve_upload_session(self, raw_token: str, *, allowed: bool) -> Actor:
        session = self.token_store.authenticate_upload_session(raw_token) if self.token_store is not None else None
        if session is None:
            raise self.auth_error(401, "invalid_token")
        if not allowed:
            raise self.auth_error(403, "upload_session_not_allowed")
        user = self._live_token_owner(session["username"], session["userId"])
        return Actor(
            "upload_session", session["username"][:80],
            user_id=user.user_id if user.user_id is not None else session["userId"],
            pending=user.pending, admin=bool(session.get("isAdmin")) and not user.pending,
            token_id=session["sessionId"], scopes=UPLOAD_SESSION_SCOPES,
            bound_wiki_title=session["wikiTitle"], bound_category=session["category"],
        )

    def require_upload_binding(self, actor: Actor, category: str, wiki_title: str | None = None) -> None:
        """Keep an upload session on its own category and, when a title is given, its own wiki page."""
        if actor.kind != "upload_session":
            return
        if category != actor.bound_category or (
                wiki_title is not None and title_key(wiki_title) != title_key(actor.bound_wiki_title or "")):
            raise self.auth_error(403, "upload_session_mismatch", wikiTitle=actor.bound_wiki_title,
                                  category=actor.bound_category)

    def resolve_upload_session_creator(self, request: Request, admin_token: str, service_token: str,
                                       behalf_raw: str) -> Actor:
        """The wiki account a new upload session will act as. Tokens can never mint further tokens."""
        if extract_bearer_token(request) is not None:
            raise self.auth_error(403, "token_cannot_create_upload_session")
        if not admin_token and not service_token:
            user = self.require_browser_token_manager(request)
            return Actor("browser", user.username, user_id=user.user_id, pending=user.pending, admin=user.is_admin)
        actor = self.resolve_actor(request, admin_token, service_token, behalf_raw, browser=False)
        if not actor.username:
            raise HTTPException(422, "X-Studio-On-Behalf-Of required")
        user = self._service_user(actor.username)
        if not user.authenticated:
            raise HTTPException(422, dict(
                code="wiki_user_not_found", message="X-Studio-On-Behalf-Of 계정을 SFFWiki에서 찾을 수 없습니다."))
        if user.blocked:
            raise self.auth_error(403, "account_blocked")
        actor.user_id, actor.pending = user.user_id, user.pending
        return actor

    def require_scope(self, actor: Actor, *scopes: ApiTokenScope) -> None:
        """Require any one of ``scopes``; only Bearer tokens are ever limited by them."""
        if actor.kind == "anonymous" and not self.settings.STUDIO_REQUIRE_AUTH:
            return
        if not any(actor.has_scope(scope) for scope in scopes):
            raise self.auth_error(403, "insufficient_scope", requiredScope=scopes[0])

    def resolve_actor(self, request: Request, admin_token: str, service_token: str, behalf_raw: str,
                      *, browser: bool, allow_pat: bool = True, allow_upload_session: bool = False,
                      allow_anon: bool = False) -> Actor:
        """Admin token > service token (+On-Behalf-Of) > Bearer token > browser SFFWiki session.

        ``allow_anon`` lets a logged-out browser through as ``Actor("anonymous")`` when
        STUDIO_ALLOW_ANON_SUBMISSIONS is on; the route must then keep it to the review queue.
        """
        behalf = self.on_behalf_name(behalf_raw)
        if admin_token:
            self.check_admin(admin_token, request)
            return Actor("admin", behalf)
        if service_token:
            if not self.has_valid_service(service_token):
                raise HTTPException(403, "invalid service token")
            if not behalf:
                raise HTTPException(422, "X-Studio-On-Behalf-Of required")
            return Actor("service", behalf)
        if extract_bearer_token(request) is not None:
            # Browsers never attach this header on their own, so no CSRF check is needed.
            if not allow_pat:
                raise self.auth_error(403, "pat_cannot_manage_tokens")
            return self.resolve_pat_actor(request, allow_upload_session=allow_upload_session)
        if not browser:
            self.check_admin("")
            raise HTTPException(403, "invalid admin token")
        if not self.settings.STUDIO_REQUIRE_AUTH:
            return Actor("anonymous")
        self.check_csrf(request)
        actor = self.resolve_session_actor(
            request, allow_anon=allow_anon and bool(self.settings.STUDIO_ALLOW_ANON_SUBMISSIONS))
        if actor is None:
            raise self.auth_error(401, "login_required")
        return actor

    def resolve_service_reader(self, request: Request, service_token: str, behalf_raw: str) -> Actor:
        """Service caller plus the account's live user id; matches by name alone if the lookup fails."""
        actor = self.resolve_actor(request, "", service_token, behalf_raw, browser=False)
        try:
            user = self.wiki_auth.service_user(actor.username)
        except WikiAuthUnavailable:
            return actor
        if user.blocked:
            raise self.auth_error(403, "account_blocked")
        actor.user_id = user.user_id
        self._adopt_account(actor, user)
        return actor

    def resolve_session_actor(self, request: Request, *, allow_anon: bool = False) -> Actor | None:
        """The logged-in wiki user, else None (or ``Actor("anonymous")`` with ``allow_anon``).

        Does not check CSRF, so only safe methods may call it directly.
        """
        cookie_header = request.headers.get("cookie") or ""
        try:
            user = self.wiki_auth.resolve(cookie_header)
        except WikiAuthUnavailable as exc:
            # With wiki cookies the caller may be a blocked account, so an outage must not let it in.
            if allow_anon and not wiki_cookies(cookie_header):
                return Actor("anonymous")
            raise self.auth_error(503, "auth_unavailable") from exc
        if not user.authenticated:
            return Actor("anonymous") if allow_anon else None
        if user.blocked:
            raise self.auth_error(403, "account_blocked")
        return Actor(
            "browser", user.username[:80], user_id=user.user_id, pending=user.pending, admin=user.is_admin,
            cookies=wiki_cookies(cookie_header),
        )

    # --- rate limits ----------------------------------------------------------------------

    def client_ip(self, request: Request) -> str:
        return self.callers.ip(request)

    def enforce_wiki_limit(self, request: Request) -> None:
        if self.wiki_limiter is not None:
            _check_limit(self.wiki_limiter, self.callers.bucket(request))

    def enforce_read_limit(self, request: Request) -> None:
        if self.read_limiter is not None:
            _check_limit(self.read_limiter, self.callers.bucket(request))

    def enforce_auth_miss_limit(self, request: Request, cookie_header: str) -> None:
        if self.auth_miss_limiter is None:
            return
        is_cached = getattr(self.wiki_auth, "is_cached", None)
        if callable(is_cached) and is_cached(cookie_header):
            return
        if not callable(is_cached) and not cookie_header:
            return
        _check_limit(self.auth_miss_limiter, self.client_ip(request), "too many auth checks")

    def _enforce_actor_limit(self, limiter, request: Request, actor: Actor, detail: dict) -> None:
        if limiter is None or actor.kind == "admin":
            return
        keys = [f"user:{title_key(actor.username)}"]
        if actor.kind != "service":  # all service requests share the MCP server's address
            keys.append(f"ip:{self.client_ip(request)}")
        if actor.token_id:
            keys.append(f"token:{actor.token_id}")
        for key in keys:
            _check_limit(limiter, key, detail)

    def enforce_render_limit(self, request: Request, actor: Actor) -> None:
        self._enforce_actor_limit(self.render_limiter, request, actor, dict(
            code="render_rate_limited", message="렌더/변환 요청이 너무 많습니다. 잠시 후 다시 시도하세요."))

    def enforce_validate_limit(self, request: Request, actor: Actor) -> None:
        self._enforce_actor_limit(self.validate_limiter, request, actor, VALIDATE_RATE_LIMITED)

    def enforce_anon_upload_limit(self, request: Request) -> None:
        """Hourly and daily per-IP caps for logged-out submissions; a refused request uses no slot."""
        retry = check_all_limits(self.anon_limiters, f"anon_ip:{self.client_ip(request)}")
        if retry is not None:
            raise HTTPException(429, ANON_UPLOAD_RATE_LIMITED, headers={"Retry-After": str(retry)})

"""Verified wiki identity shared by OAuth and browser draft operations."""

from __future__ import annotations

from app.core.config import settings
from app.core.errors import ApiError
from app.core.hashing import sha256_text
from app.core.principal import DraftPrincipal
from app.integrations.mediawiki import WikiApi, WikiApiError, is_logged_in


def from_userinfo(username: str, info: dict) -> DraftPrincipal:
    """Build identity from a live response; never infer identity from a display alias."""
    if not is_logged_in(info) or info["name"] != username:
        raise ApiError(401, "WIKI_SESSION_EXPIRED", "위키 계정 정체가 연결 세션과 다릅니다.")
    wiki = (settings.MW_PUBLIC_URL or settings.MW_SITE_URL).rstrip("/")
    wiki_id = sha256_text(wiki)[:24]
    user_id = int(info["id"])
    return DraftPrincipal(username, wiki_id, user_id, sha256_text(f"{wiki_id}:{user_id}"))


def resolve(username: str, wiki_cookies: dict) -> DraftPrincipal:
    try:
        info = WikiApi(cookies=wiki_cookies, timeout=10).userinfo("groups")
    except WikiApiError as exc:
        raise ApiError(503, "WIKI_UNAVAILABLE", "위키 계정 정체를 조회하지 못했습니다.") from exc
    principal = from_userinfo(username, info)
    from app.core.access import is_approved

    if not is_approved(info.get("groups") or []):
        raise ApiError(403, "PERMISSION_DENIED", "현재 위키 계정은 게시 권한이 없습니다.")
    return principal


def _profile_identity(session):
    from app.integrations.mediawiki.identity import from_userinfo

    try:
        info = WikiApi(cookies=session.wiki_cookies, timeout=10).userinfo()
    except WikiApiError as exc:
        raise ApiError(503, "WIKI_UNAVAILABLE", "위키 계정 정체를 조회하지 못했습니다.") from exc
    try:
        return from_userinfo(session.username, info).profile()
    except ApiError as exc:
        raise PermissionError("위키 계정 정체가 OAuth 세션과 다릅니다.") from exc


def _draft_principal(session) -> DraftPrincipal:
    identity = _profile_identity(session)
    return DraftPrincipal(
        session.username, identity["wiki_id"], identity["user_id"], identity["account_id"]
    )

"""Verified wiki identity shared by OAuth and browser draft operations."""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

from app.core.config import settings
from app.core.errors import ApiError
from app.integrations.mediawiki import WikiApi, WikiApiError, is_logged_in


@dataclass(frozen=True)
class DraftPrincipal:
    username: str
    wiki_id: str
    user_id: int
    account_id: str

    def profile(self) -> dict:
        return {
            "wiki_id": self.wiki_id,
            "user_id": self.user_id,
            "account_id": self.account_id,
            "connection_alias": None,
            "connection_alias_source": "not_provided_by_host",
        }


def from_userinfo(username: str, info: dict) -> DraftPrincipal:
    """Build identity from a live response; never infer identity from a display alias."""
    if not is_logged_in(info) or info["name"] != username:
        raise ApiError(401, "WIKI_SESSION_EXPIRED", "위키 계정 정체가 연결 세션과 다릅니다.")
    wiki = (settings.MW_PUBLIC_URL or settings.MW_SITE_URL).rstrip("/")
    wiki_id = hashlib.sha256(wiki.encode()).hexdigest()[:24]
    user_id = int(info["id"])
    return DraftPrincipal(
        username, wiki_id, user_id, hashlib.sha256(f"{wiki_id}:{user_id}".encode()).hexdigest()
    )


def resolve(username: str, wiki_cookies: dict) -> DraftPrincipal:
    try:
        info = WikiApi(cookies=wiki_cookies, timeout=10).userinfo("groups")
    except WikiApiError as exc:
        raise ApiError(503, "WIKI_UNAVAILABLE", "위키 계정 정체를 조회하지 못했습니다.") from exc
    principal = from_userinfo(username, info)
    from app.services.auth import is_approved

    if not is_approved(info.get("groups") or []):
        raise ApiError(403, "PERMISSION_DENIED", "현재 위키 계정은 게시 권한이 없습니다.")
    return principal

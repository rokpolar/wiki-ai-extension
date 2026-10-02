"""플러그인 호출자의 위키 세션 확인 — OAuth 토큰 발급·검증과 도구 실행이 같은 규칙을 쓴다."""

from __future__ import annotations

import anyio.to_thread

from app.core.errors import ApiError
from app.services.auth import fetch_user_groups, is_approved


class WikiSessionRejected(Exception):
    """위키 세션이 만료됐거나 계정이 더 이상 승인 상태가 아니다."""


def live_wiki_groups(username: str, cookies: dict) -> list[str] | None:
    """현재 위키 세션의 그룹을 반환한다.

    위키에 닿지 못하면 None이다. 세션이 만료됐거나 승인되지 않았으면 WikiSessionRejected.
    """
    try:
        groups = fetch_user_groups(username, cookies)
    except ApiError as exc:
        if exc.code == "WIKI_UNAVAILABLE":
            return None
        raise WikiSessionRejected(str(exc)) from exc
    if not is_approved(groups):
        raise WikiSessionRejected("승인된 SFFWiki 계정만 플러그인을 사용할 수 있습니다.")
    return groups


async def live_wiki_groups_async(username: str, cookies: dict) -> list[str] | None:
    """위키 HTTP 호출이 이벤트 루프를 막지 않도록 스레드에서 실행한다."""
    return await anyio.to_thread.run_sync(live_wiki_groups, username, cookies)

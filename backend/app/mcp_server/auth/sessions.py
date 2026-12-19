"""Verify caller Wiki sessions with the same rules for OAuth token issuance, validation and
tool execution.
"""

from __future__ import annotations

import anyio.to_thread

from app.core.errors import ApiError
from app.services.auth import fetch_user_groups, is_approved


class WikiSessionRejected(Exception):
    """The Wiki session expired or the account is no longer approved."""


def live_wiki_groups(username: str, cookies: dict) -> list[str] | None:
    """Return current Wiki groups, None if unreachable, or raise WikiSessionRejected for
    expired, blocked or unapproved sessions.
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
    """Run Wiki HTTP calls in a thread without blocking the event loop."""
    return await anyio.to_thread.run_sync(live_wiki_groups, username, cookies)

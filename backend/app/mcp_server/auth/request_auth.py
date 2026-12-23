"""Hand the Wiki check made by bearer authentication to the tool call of the same request.

Authentication and the tool each asked the wiki about the same account within milliseconds.
The result lives in an object created per HTTP request and emptied when the request ends. The
MCP library runs a tool in the context of the POST that carried it, so the tool sees that
object, but nothing stays readable for a later request of the same long-lived MCP session.
"""

from __future__ import annotations

from contextvars import ContextVar
from dataclasses import dataclass

from starlette.types import ASGIApp, Receive, Scope, Send


@dataclass(frozen=True)
class _Verified:
    access_token: str
    session: dict
    groups: list[str]


class _RequestAuth:
    __slots__ = ("open", "verified")

    def __init__(self) -> None:
        self.open = True
        self.verified: _Verified | None = None


_current: ContextVar[_RequestAuth | None] = ContextVar("plugin_request_auth", default=None)


class RequestAuthMiddleware:
    """Scope verified Wiki groups to one HTTP request."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        holder = _RequestAuth()
        token = _current.set(holder)
        try:
            await self.app(scope, receive, send)
        finally:
            holder.open = False
            holder.verified = None
            _current.reset(token)


def remember(access_token: str, session: dict, groups: list[str] | None) -> None:
    """Keep a successful check. groups=None means the wiki did not answer, so nothing is kept."""
    holder = _current.get()
    if holder and holder.open and groups is not None:
        holder.verified = _Verified(access_token, session, list(groups))


def take(access_token: str, session: dict) -> list[str] | None:
    """Return the groups once if they belong to this token and this exact stored session.

    Later checks in the same request, such as after waiting for the user's answer, ask the wiki
    again. So does any call whose token, account, connection or cookies differ.
    """
    holder = _current.get()
    if not holder or not holder.open:
        return None
    verified, holder.verified = holder.verified, None
    if not verified or verified.access_token != access_token or verified.session != session:
        return None
    return verified.groups

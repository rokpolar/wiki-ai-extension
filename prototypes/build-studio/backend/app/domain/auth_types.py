"""Framework-free caller identity and the auth port the service layer depends on."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol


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


class SubmissionAuthPort(Protocol):
    """The authorization checks SubmissionServices needs; implemented by the API auth context."""

    def require_service_publisher(self, username: str) -> None: ...

    def check_admin(self, token: str) -> None: ...

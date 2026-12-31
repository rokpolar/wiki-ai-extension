"""Framework-free caller identity and the auth port the service layer depends on."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol


UPLOAD_SESSION_SCOPES = ("models:read", "models:validate", "models:convert", "models:submit")


@dataclass
class Actor:
    """Who is calling: admin token, MCP service token (on behalf of a wiki account),
    a personal access token, a short-lived upload session bound to one wiki page and category,
    a browser SFFWiki session, or anyone when STUDIO_REQUIRE_AUTH is off."""

    kind: str  # "admin" | "service" | "pat" | "upload_session" | "browser" | "anonymous"
    username: str = ""
    user_id: int | None = None
    pending: bool = False
    admin: bool = False
    cookies: dict = field(default_factory=dict)
    token_id: str | None = None
    scopes: tuple[str, ...] = ()
    # Set only for upload sessions.
    bound_wiki_title: str | None = None
    bound_category: str | None = None

    @property
    def verified(self) -> bool:
        return self.kind in ("admin", "service", "pat", "upload_session", "browser") and bool(self.username)

    @property
    def can_admin_publish(self) -> bool:
        """May replace official or other members' models without review.

        Unlike ``kind == "admin"``, this never bypasses GLB validation, upload-session bindings,
        rate limits, or access checks on other users' private drafts and admin-only routes. The one
        exception is the review queue, which ``require_admin_reviewer`` opens to browser sessions.
        """
        return not self.pending and (self.kind == "admin" or self.admin)

    def has_scope(self, scope: str) -> bool:
        """Tokens are limited to their scopes; trusted kinds have all of them.

        Anonymous and unknown kinds are denied: callers must opt out explicitly when auth is off.
        """
        if self.kind == "pat":
            return scope in self.scopes
        if self.kind == "upload_session":
            return scope in UPLOAD_SESSION_SCOPES
        return self.kind in ("admin", "service", "browser")


class SubmissionAuthPort(Protocol):
    """The authorization checks SubmissionServices needs; implemented by the API auth context."""

    def require_service_publisher(self, username: str) -> None: ...

    def service_can_publish(self, username: str) -> bool: ...

    def check_admin(self, token: str) -> None: ...

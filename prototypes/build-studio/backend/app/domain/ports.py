"""Domain ports: structural interfaces implemented by infrastructure adapters.

Services and the API layer depend on these Protocols rather than on concrete
SQLite/Redis/R2/MediaWiki classes (``api -> services -> domain <- adapters``).
"""
from __future__ import annotations

from typing import Any, Literal, Optional, Protocol, runtime_checkable

from .models import (ApiTokenScope, ApiTokenSummary, GallerySort, ModelRevision, ModelSubmission,
                     SavedBuildPayload, SavedBuildRecord, SavedBuildSummary, SubmissionListResponse, WikiPageVerification)


@runtime_checkable
class BuildRepository(Protocol):
    """Persistence for saved builds (implemented by SqliteBuildStore / RedisBuildStore)."""

    def create(self, payload: SavedBuildPayload) -> SavedBuildRecord: ...

    def get(self, build_id: str, increment_view: bool = False) -> Optional[SavedBuildRecord]: ...

    def list_builds(self, case_id: Optional[str] = None, q: Optional[str] = None, sort: GallerySort = "latest",
                    limit: int = 20, offset: int = 0) -> tuple[list[SavedBuildSummary], int]: ...

    def like(self, build_id: str, voter_key: Optional[str] = None) -> Optional[tuple[int, bool]]: ...

    def count(self) -> int: ...

    def close(self) -> None: ...


@runtime_checkable
class SubmissionRepository(Protocol):
    """Persistence for community model submissions (implemented by SubmissionStore)."""

    def create_submission(self, data: bytes, *, enforce_validation: bool = True,
                          initial_status: Literal["draft", "pending"] = "pending",
                          max_pending_anonymous: int | None = None, **fields: Any) -> ModelSubmission: ...

    def get_submission(self, submission_id: str) -> Optional[ModelSubmission]: ...

    def list_submissions(self, status: Optional[str] = None, category: Optional[str] = None, q: str = "",
                         limit: int = 20, offset: int = 0) -> SubmissionListResponse: ...

    def list_submissions_by_owner(self, username: str, user_id: int | None = None, status: str | None = None,
                                  limit: int = 20, offset: int = 0) -> SubmissionListResponse: ...

    def count_pending_anonymous(self) -> int: ...

    def promote_draft_to_pending(self, submission_id: str, *, note: str | None = None,
                                 updates: dict[str, Any] | None = None) -> Optional[ModelSubmission]: ...

    def delete_draft(self, submission_id: str) -> bool: ...

    def approve_submission(self, submission_id: str, review_note: str = "", *, part_id: str | None = None,
                           expected_active: int | None = None, wiki_page_id: int | None = None) -> Any: ...

    def reject_submission(self, submission_id: str, review_note: str = "") -> Any: ...

    def list_revisions(self, part_id: str) -> list[ModelRevision]: ...

    def get_active_revision(self, part_id: str) -> Optional[ModelRevision]: ...

    def list_active_revisions(self) -> dict[str, ModelRevision]: ...

    def rollback_revision(self, part_id: str, target_revision: int, *, actor_name: str,
                          actor_user_id: int | None = None, note: str = "",
                          expected_active: int | None = None) -> Optional[ModelRevision]: ...


@runtime_checkable
class TokenRepository(Protocol):
    """Persistence for personal access tokens and upload sessions (implemented by TokenStore)."""

    def create_token(self, username: str, user_id: int | None, name: str, scopes: list[ApiTokenScope],
                     expires_in_days: int | None = None, *, max_per_user: int = 10, default_ttl_days: int = 90,
                     max_ttl_days: int = 365) -> tuple[str, ApiTokenSummary]: ...

    def list_tokens(self, username: str, user_id: int | None = None) -> list[ApiTokenSummary]: ...

    def revoke_token(self, username: str, token_id: str, user_id: int | None = None) -> bool: ...

    def authenticate(self, raw_token: str) -> Optional[tuple[str, int | None, ApiTokenSummary]]: ...

    def create_upload_session(self, username: str, user_id: int | None, wiki_title: str, category: str,
                              ttl_minutes: int = 15) -> tuple[str, dict[str, Any]]: ...

    def authenticate_upload_session(self, raw_token: str) -> Optional[dict[str, Any]]: ...


@runtime_checkable
class ObjectStoragePort(Protocol):
    """Public object storage for promoted assets (implemented by the R2 adapter module)."""

    def r2_enabled(self, settings: Any) -> bool: ...

    def upload(self, settings: Any, filename: str, data: bytes) -> str: ...


@runtime_checkable
class WikiVerifierPort(Protocol):
    """Read-only checks against the wiki (implemented by WikiPageVerifier)."""

    def verify_page(self, title: str, category: Optional[str] = None) -> WikiPageVerification: ...


@runtime_checkable
class WikiAuthPort(Protocol):
    """Resolves a wiki session cookie to a user (implemented by WikiSessionAuth)."""

    def is_cached(self, cookie_header: str) -> bool: ...

    def resolve(self, cookie_header: str) -> Any: ...

    def service_user(self, username: str) -> Any: ...

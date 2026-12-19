"""Domain ports: structural interfaces implemented by infrastructure adapters.

Services and the API layer depend on these Protocols rather than on concrete
SQLite/Redis/R2/MediaWiki classes (``api -> services -> domain <- adapters``).
"""
from __future__ import annotations

from typing import Any, Optional, Protocol, runtime_checkable

from .models import (GallerySort, ModelSubmission, SavedBuildPayload, SavedBuildRecord, SavedBuildSummary,
                     SubmissionListResponse, WikiPageVerification)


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

    def create_submission(self, data: bytes, *, enforce_validation: bool = True, **fields: Any) -> ModelSubmission: ...

    def get_submission(self, submission_id: str) -> Optional[ModelSubmission]: ...

    def list_submissions(self, status: Optional[str] = None, category: Optional[str] = None, q: str = "",
                         limit: int = 20, offset: int = 0) -> SubmissionListResponse: ...

    def approve_submission(self, submission_id: str, review_note: str = "") -> Any: ...

    def reject_submission(self, submission_id: str, review_note: str = "") -> Any: ...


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

"""MCP tools exposed to ChatGPT for SFFWiki document work."""

from __future__ import annotations

from typing import Any, Literal

from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.mcpserver.context import Context as Context
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field

import app.storage.db as db
from app.core.errors import ApiError
from app.integrations.mediawiki.identity import _draft_principal as _draft_principal
from app.integrations.mediawiki.identity import _profile_identity as _profile_identity
from app.integrations.mediawiki.revisions import (
    PageSnapshot,
)
from app.mcp_server.auth import request_auth
from app.mcp_server.auth.provider import READ_SCOPE, WRITE_SCOPE, provider
from app.mcp_server.auth.sessions import WikiSessionRejected, live_wiki_groups
from app.mcp_server.diagnostics import (
    runtime_diagnostics,
)
from app.publication import approvals as publication_store
from app.services import rate_limit
from app.services.auth import is_admin

# Job ID stored in upload descriptions to identify plugin uploads.
UPLOAD_TASK_ID = "chatgpt-plugin"

READ_ONLY = ToolAnnotations(read_only_hint=True, open_world_hint=False)
READ_EXTERNAL = ToolAnnotations(read_only_hint=True, open_world_hint=True)
WRITE_NEW = ToolAnnotations(
    read_only_hint=False, destructive_hint=False, idempotent_hint=False, open_world_hint=False
)
WRITE_EXTERNAL_IMAGE = ToolAnnotations(
    read_only_hint=False, destructive_hint=False, idempotent_hint=False, open_world_hint=True
)
WRITE_REPLACE = ToolAnnotations(
    read_only_hint=False, destructive_hint=True, idempotent_hint=False, open_world_hint=False
)
WRITE_PUBLISH = ToolAnnotations(
    read_only_hint=False, destructive_hint=True, idempotent_hint=True, open_world_hint=True
)

PREPARE_DOCUMENT = ToolAnnotations(
    read_only_hint=False, destructive_hint=False, idempotent_hint=True, open_world_hint=True
)


class ChatGPTFile(BaseModel):
    download_url: str
    file_id: str
    mime_type: str | None = None
    file_name: str | None = None


class ImageRightsDetails(BaseModel):
    """Additional rights-evidence input; independent of normal write confirmation."""

    reuse_basis_type: Literal[
        "creative_commons",
        "public_domain",
        "manufacturer_media_kit",
        "explicit_permission",
        "product_source",
        "user_approved",
        "user_owned",
        "unknown",
    ]
    rights_holder: str = Field(min_length=1)
    reuse_basis: str = Field(min_length=1)
    license_name: str = ""
    license_url: str = ""
    attribution_text: str = ""
    ownership_statement: str = Field(
        default="",
        description="user_owned인 경우 본인이 이 이미지의 저작권자이며 SFFWiki 재사용을 허용한다는 선언을 직접 입력하세요.",
    )


class WikiSession(BaseModel):
    username: str
    wiki_cookies: dict[str, Any]
    is_admin: bool = False
    groups: list[str] = Field(default_factory=list)


class ConnectedProfile(BaseModel):
    """ChatGPT connection identity; richer diagnostics remain in get_profile."""

    model_config = {"extra": "forbid"}
    id: str = Field(min_length=1, pattern=r"\S")
    name: str


# Caller identity.


def _session(required_scope: str = READ_SCOPE) -> WikiSession:
    access = get_access_token()
    if not access:
        raise PermissionError("OAuth 로그인이 필요합니다.")
    if required_scope not in access.scopes:
        raise PermissionError(f"OAuth scope '{required_scope}'가 필요합니다.")
    session = provider.wiki_session_for_access_token(access.token)
    if not session:
        raise PermissionError("OAuth 세션이 만료되었습니다. SFFWiki를 다시 연결하세요.")
    try:
        groups = request_auth.take(access.token, session)
        if groups is None:
            groups = live_wiki_groups(session["username"], session["wiki_cookies"])
    except WikiSessionRejected as exc:
        raise PermissionError(str(exc)) from exc
    if groups is None:
        raise ApiError(
            503,
            "WIKI_UNAVAILABLE",
            "위키에서 계정 상태를 확인하지 못했습니다. 잠시 후 다시 시도하세요.",
        )
    return WikiSession(
        username=session["username"],
        wiki_cookies=session["wiki_cookies"],
        is_admin=is_admin(session["username"], groups),
        groups=list(groups),
    )


def _write_session() -> WikiSession:
    session = _session(WRITE_SCOPE)
    rate_limit.check_job({"username": session.username, "is_admin": session.is_admin})
    return session


# Input checks and shared processing.


def _snapshot_dict(snapshot: PageSnapshot) -> dict:
    return {
        "page_title": snapshot.page_title,
        "exists": snapshot.exists,
        "revision_id": snapshot.revision_id,
        "revision_timestamp": snapshot.revision_timestamp,
        "wikitext": snapshot.wikitext,
        "url": snapshot.url,
    }


def _runtime_diagnostics(mcp):
    return runtime_diagnostics(
        sorted(mcp._tool_manager._tools),
        [
            {
                "name": tool.name,
                "description": tool.description,
                "parameters": tool.parameters,
                "annotations": tool.annotations.model_dump() if tool.annotations else None,
            }
            for tool in mcp._tool_manager._tools.values()
        ],
    )


def _account_owner(session, *, write=False):
    principal = _draft_principal(session)
    with db.connect() as conn:
        if not publication_store.allowed_owner(conn, session.username, principal):
            raise PermissionError("연결 계정과 저장된 계정 정체가 다릅니다.")
    if write:
        publication_store.bind_owner(principal)
    return session.username


def _permission_error_code():
    access = get_access_token()
    return (
        "insufficient_scope"
        if access and WRITE_SCOPE not in access.scopes
        else "oauth_or_wiki_session_denied"
    )


# Tools.

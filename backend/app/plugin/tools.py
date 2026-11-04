"""MCP tools exposed to ChatGPT for SFFWiki document work."""
# ruff: noqa: F401
# These imports are the compatibility adapter surface used by the four registries.

from __future__ import annotations

import re
import sqlite3
import time
from typing import Any, Literal

import mwparserfromhell
from mcp.server import MCPServer
from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.mcpserver.context import Context
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field

from app.collection import queue as work_queue
from app.collection import work as work_service
from app.collection.collector import mention_rows
from app.collection.mentions import score as score_mentions
from app.content.patches import section_spans
from app.content.wikitext import (
    list_templates,
)
from app.core.async_io import run_sync
from app.core.config import settings
from app.core.errors import ApiError
from app.integrations.mediawiki import (
    find_representative_image_param,
    get_template_data,
    list_page_titles,
)
from app.integrations.mediawiki.api import WikiApi
from app.integrations.mediawiki.errors import WikiApiError
from app.integrations.mediawiki.fileinfo import (
    infobox_references_file,
    normalize_file_name,
    verify_wiki_file,
)
from app.integrations.mediawiki.revisions import (
    PageSnapshot,
    create_page,
    get_page_snapshot,
    update_page,
)
from app.integrations.mediawiki.uploads import (
    REPRESENTATIVE_IMAGE_PARAM_CANDIDATES,
    upload_gallery_reports,
)
from app.plugin import (
    automation,
    direct_creation,
    draft_listing,
    draft_management,
    photo_flow,
    product_pipeline,
    publication,
    publication_store,
    saving,
    store,
    workflow,
)
from app.plugin import drafts as draft_service
from app.plugin.auth_provider import READ_SCOPE, WRITE_SCOPE, provider
from app.plugin.diagnostics import (
    EDITORIAL_POLICY_VERSION,
    PRODUCT_SCHEMA_VERSION,
    runtime_diagnostics,
    tool_schema_version,
)
from app.plugin.image_rights import assess_rights
from app.plugin.images import candidate_payload, register_external_candidate
from app.plugin.principal import DraftPrincipal
from app.plugin.sessions import WikiSessionRejected, live_wiki_groups
from app.plugin.sources import extract_dcinside_post, fetch_page_text
from app.policy.editorial import policy_document
from app.policy.validate import validate_draft
from app.products.batch import BULK_EXTRACT_MAX_ITEMS
from app.products.batch import bulk_extract_products as run_bulk_extract
from app.products.linking import current_infobox, stale_status
from app.products.migration import dry_run, templatedata_proposal
from app.products.record import normalize_record
from app.products.schema import CATEGORIES, schema_document
from app.products.search import find_product_pages
from app.products.template_map import map_product_to_template
from app.services import rate_limit
from app.services.auth import is_admin
from app.services.templates import (
    list_templates_for_ui,
    normalize_template_name,
)
from app.services.wiki_inputs import allowed_template as _allowed_template
from app.services.wiki_inputs import required_title as _required_title
from app.sources.product import fetch_product_source as load_product_source

# 업로드 파일 설명에 남는 작업 ID (Celery 작업 대신 플러그인에서 올렸다는 표시)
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
PREPARE_PRODUCT = ToolAnnotations(
    read_only_hint=False, destructive_hint=False, idempotent_hint=True, open_world_hint=True
)


class ChatGPTFile(BaseModel):
    download_url: str
    file_id: str
    mime_type: str | None = None
    file_name: str | None = None


class WorkProduct(BaseModel):
    category: str
    manufacturer: str = Field(min_length=1, max_length=200)
    model: str = Field(min_length=1, max_length=300)
    official_source_url: str = Field(default="", max_length=2000)


WorkState = Literal[
    "discovered",
    "unresolved",
    "eligible",
    "sourced",
    "drafted",
    "validated",
    "awaiting_approval",
    "published",
    "done",
    "blocked",
]


class ImageRightsDetails(BaseModel):
    """추가 권리 정보 입력. 일반 write confirmation과 독립된 schema."""

    reuse_basis_type: Literal[
        "creative_commons",
        "public_domain",
        "manufacturer_media_kit",
        "explicit_permission",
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


class ConnectedProfile(BaseModel):
    """ChatGPT connection identity; richer diagnostics remain in get_profile."""

    model_config = {"extra": "forbid"}
    id: str = Field(min_length=1, pattern=r"\S")
    name: str


# ─── 호출자 확인 ─────────────────────────────────────────────────────────────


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
    )


def _write_session() -> WikiSession:
    session = _session(WRITE_SCOPE)
    rate_limit.check_job({"username": session.username, "is_admin": session.is_admin})
    return session


# ─── 입력 검사·공통 처리 ─────────────────────────────────────────────────────


def _clamp(value: int, low: int, high: int) -> int:
    return max(low, min(value, high))


def _prepare_attachments(files: list[ChatGPTFile] | None) -> tuple[list[dict], list[dict]]:
    """첨부파일을 받아 검사한다. 실패한 파일도 report로 남긴다."""
    # 웹 폼의 MAX_IMAGES(4)보다 넓게 받는다. 채팅에 붙인 사진을 4장에서 잘라 버리면
    # 모델이 사진을 뺀 것처럼 보인다.
    limit = max(settings.MAX_IMAGES, settings.DC_MAX_IMAGES)
    payloads: list[dict] = []
    reports: list[dict] = []
    for item in (files or [])[:limit]:
        payload, report = photo_flow.prepare_attachment(item.model_dump())
        reports.append(report)
        if payload:
            payloads.append(payload)
    return payloads, reports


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


def _profile_identity(session):
    from app.plugin.principal import from_userinfo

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


def _account_owner(session, *, write=False):
    principal = _draft_principal(session)
    with store.connect() as conn:
        if not publication_store.allowed_owner(conn, session.username, principal):
            raise PermissionError("연결 계정과 저장된 계정 정체가 다릅니다.")
    if write:
        publication_store.bind_owner(principal)
    return session.username


def _capability_probe(mcp, tool, principal, mode, draft_backend):
    if mode not in {"draft", "publish"} or draft_backend not in {"legacy", "mediawiki"}:
        raise ValueError("execution_contract_required")
    return {
        "capability_probe": True,
        "tool": tool,
        "outcome": "ready",
        "mutated": False,
        **principal.profile(),
        "mode": mode,
        "draft_backend": draft_backend,
        "visibility": "public" if draft_backend == "mediawiki" else "private",
        "tool_contract_hash": _runtime_diagnostics(mcp)["tool_contract_hash"],
    }


def _permission_error_code():
    access = get_access_token()
    return (
        "insufficient_scope"
        if access and WRITE_SCOPE not in access.scopes
        else "oauth_or_wiki_session_denied"
    )


# ─── 도구 ─────────────────────────────────────────────────────────────────


def register_tools(mcp: MCPServer) -> None:
    from app.plugin import interactive_tools

    interactive_tools.register_tools(mcp)
    from app.plugin import image_management_tools

    image_management_tools.register_tools(mcp)
    from app.plugin import automation_tools, document_tools, source_tools, wiki_read_tools

    wiki_read_tools.register_tools(mcp)
    source_tools.register_tools(mcp)
    document_tools.register_tools(mcp)
    automation_tools.register_tools(mcp)
    from app.plugin.seed_tools import register_seed_tools

    register_seed_tools(
        mcp, _session, _account_owner, lambda session: _draft_principal(session).profile()
    )

    @mcp.tool(
        title="SFFWiki connected account", annotations=READ_ONLY, meta={"openai/profile": True}
    )
    def get_connected_profile() -> ConnectedProfile:
        """Read the connected account's stable opaque profile ID. No credentials are returned.

        This ID is unchanged across token refresh, reconnection and account display changes.
        """
        session = _session()
        identity = _profile_identity(session)
        return ConnectedProfile(id=identity["account_id"], name=session.username)

    @mcp.tool(title="SFFWiki profile", annotations=READ_ONLY)
    def get_profile(
        client_tools: list[str] | None = None,
        expected_tool_contract_hash: str = "",
        mode: Literal["", "draft", "publish"] = "",
        draft_backend: Literal["", "legacy", "mediawiki"] = "",
        execution_path: Literal["automation", "web"] = "automation",
    ) -> dict:
        """Read identity and contract. For preflight supply the current HOST tool inventory,
        never the server's advertised tools. The inventory is client-reported; actual
        capability_probe calls verify prepare/submit callability without saving data.
        Web conversational article writing uses execution_path=web and its four document tools;
        frozen Work/Codex/Firefox automation retains the default automation path and fixed mode.
        """
        session = _session()
        identity = _profile_identity(session)
        principal = DraftPrincipal(
            session.username, identity["wiki_id"], identity["user_id"], identity["account_id"]
        )
        from app.plugin.diagnostics import capability_preflight

        diagnostics = _runtime_diagnostics(mcp)
        access = get_access_token()
        return {
            "username": session.username,
            "wiki": settings.MW_PUBLIC_URL or settings.MW_SITE_URL,
            "capabilities": [
                "read",
                "create",
                "revision-locked edit",
                "image upload",
                "dcinside title and body",
            ],
            **identity,
            "automation_policy": automation.policy(principal),
            "draft_backends": ["legacy", "mediawiki"],
            "automation_contract": "2026-10-25.1",
            "tool_groups": ["wiki_read", "source_read", "document_write", "automation"],
            **diagnostics,
            "preflight": capability_preflight(
                diagnostics,
                identity,
                client_tools=client_tools,
                expected_hash=expected_tool_contract_hash,
                scopes=access.scopes if access else [],
                mode=mode,
                draft_backend=draft_backend,
                execution_path=execution_path,
            ),
        }

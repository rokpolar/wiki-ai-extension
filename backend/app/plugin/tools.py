"""MCP tools exposed to ChatGPT for SFFWiki document work."""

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
from app.content.template_fields import filter_ai_fields
from app.content.wikitext import (
    generate_wikitext,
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


# ─── 도구 ─────────────────────────────────────────────────────────────────


def register_tools(mcp: MCPServer) -> None:
    @mcp.tool(title="SFFWiki profile", annotations=READ_ONLY, meta={"openai/profile": True})
    def get_profile() -> dict:
        """Return the connected SFFWiki username and plugin capabilities."""
        session = _session()
        identity = _profile_identity(session)
        principal = DraftPrincipal(
            session.username, identity["wiki_id"], identity["user_id"], identity["account_id"]
        )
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
            **_runtime_diagnostics(mcp),
        }

    @mcp.tool(title="List SFFWiki templates", annotations=READ_ONLY)
    def list_wiki_templates(prefix: str = "", limit: int = 50) -> dict:
        """List allowed SFFWiki templates and TemplateData summaries."""
        _session()
        prefix_fold = prefix.strip().casefold()
        templates = list_templates_for_ui()
        if prefix_fold:
            templates = [t for t in templates if t["name"].casefold().startswith(prefix_fold)]
        return {"templates": templates[: _clamp(limit, 1, 100)]}

    @mcp.tool(title="Get SFFWiki template schema", annotations=READ_ONLY)
    def get_wiki_template(template_name: str) -> dict:
        """Return MediaWiki TemplateData for one template so ChatGPT can fill its infobox fields."""
        _session()
        name = _allowed_template(template_name)
        data = get_template_data(name)
        return {"template_name": name, "templatedata": data or {}, "has_templatedata": bool(data)}

    @mcp.tool(title="Search SFFWiki pages", annotations=READ_ONLY)
    def search_wiki_pages(query: str = "", limit: int = 20) -> dict:
        """Search page titles on SFFWiki."""
        _session()
        return {"pages": list_page_titles(query.strip(), _clamp(limit, 1, 50))}

    @mcp.tool(title="Read SFFWiki page", annotations=READ_ONLY)
    def get_wiki_page(page_title: str) -> dict:
        """Read the current full wikitext, revision ID, and section outline.

        Always call this before editing. Use sections to choose where new facts belong
        instead of appending them at the end of the page.
        """
        session = _session()
        snapshot = get_page_snapshot(page_title.strip(), wiki_cookies=session.wiki_cookies)
        result = _snapshot_dict(snapshot)
        result["top_level_templates"] = (
            list_templates(snapshot.wikitext)[:10] if snapshot.exists else []
        )
        result["sections"] = (
            section_spans(snapshot.wikitext, snapshot.revision_id) if snapshot.exists else []
        )
        return result

    @mcp.tool(title="Fetch source URL", annotations=READ_EXTERNAL)
    def fetch_source_url(url: str, max_chars: int = 30000) -> dict:
        """Fetch a public HTTP(S) page with SSRF protection and return readable text for article sourcing.

        Remote failures return success=false with error_type instead of raising.
        error_type is one of timeout, dns_error, ssl_error, remote_block, not_found,
        rate_limited, invalid_content, unknown.
        """
        _session()
        return fetch_page_text(url, max_chars)

    @mcp.tool(title="Find matching product page", annotations=READ_ONLY)
    def find_matching_product_page(
        product_name: str = "",
        manufacturer: str = "",
        model_number: str = "",
        aliases: list[str] | None = None,
    ) -> dict:
        """Find an existing SFFWiki page for a product without editing anything.

        Compares a normalized product name, manufacturer, and model number or SKU
        against page titles and infobox fields. exact_match is set only for one
        unambiguous hit. Other candidates are probable_matches with confidence.
        """
        session = _session()
        if not any(value.strip() for value in (product_name, manufacturer, model_number)):
            raise ValueError("product_name, manufacturer, model_number 중 하나 이상이 필요합니다.")
        result = find_product_pages(
            product_name=product_name,
            manufacturer=manufacturer,
            model_number=model_number,
            aliases=aliases,
        )
        principal = _draft_principal(session)
        result["automation_policy"] = automation.policy(principal)
        exact = result.get("exact_match")
        if exact and exact.get("title_identity_match") and automation.enabled(principal):
            exact["auto_edit_allowed"] = True
            exact["edit_action"] = (
                "replace existing content with officially sourced facts, then publish after validation"
            )
        return result

    @mcp.tool(title="Fetch product source", annotations=READ_EXTERNAL)
    def fetch_product_source(url: str, include_raw: bool = False) -> dict:
        """Extract product name, manufacturer, model number, and labeled specs from a product URL.

        Danawa pages are parsed first. Other sites use a generic spec-table fallback.
        Missing values stay null. Raw page text is omitted unless include_raw is true.
        Image URLs are candidates only; this tool does not upload them.
        """
        _session()
        return load_product_source(url, include_raw=include_raw)

    @mcp.tool(title="Extract product for template", annotations=READ_EXTERNAL)
    def extract_product_for_template(url: str, template_name: str) -> dict:
        """Map a product page onto an existing wiki template without calling an LLM.

        Suggestions use the central product-schema parameter mapping. They are partial,
        unverified source extracts, not a Product Record or proof of source/identity review.
        save_product_record still requires the structured sourced Record contract.

        Only values present in the source are filled. Unmapped facts are returned
        separately so they are not written into infobox fields that do not exist.
        Review fields before create_wiki_page. This tool does not save the page.
        """
        _session()
        product = load_product_source(url)
        mapped = map_product_to_template(product, template_name.strip())
        if not product.get("success", False):
            mapped["warnings"] = [product.get("message") or "제품 정보를 가져오지 못했습니다."]
        return mapped

    @mcp.tool(title="Bulk extract products", annotations=READ_EXTERNAL)
    def bulk_extract_products(items: list[dict], template_name: str = "") -> dict:
        """Extract many product URLs independently. One failure does not stop the batch.

        Does not create or edit wiki pages. At most 20 URLs per call; larger input
        is rejected before any fetch. Split bigger jobs into several calls.
        """
        _session()
        if len(items) > BULK_EXTRACT_MAX_ITEMS:
            raise ValueError(f"한 번에 {BULK_EXTRACT_MAX_ITEMS}개까지 추출할 수 있습니다.")
        return run_bulk_extract(items, template_name=template_name.strip())

    @mcp.tool(title="Read DCInside post", annotations=READ_EXTERNAL)
    def read_dcinside_post(url: str, max_chars: int = 30000) -> dict:
        """Read the title and body of a supported post URL.

        Returns readable text and its source URL.
        """
        _session()
        return extract_dcinside_post(url, max_chars)

    @mcp.tool(
        title="Create SFFWiki page",
        annotations=WRITE_NEW,
        meta={"openai/fileParams": ["representative_image"]},
    )
    async def create_wiki_page(
        page_title: str,
        template_name: str,
        fields: dict[str, str],
        body_wikitext: str,
        edit_summary: str = "ChatGPT 문서 생성",
        representative_image: ChatGPTFile | None = None,
        existing_image_filename: str = "",
        image_policy: Literal["optional", "required"] = "optional",
        ctx: Context | None = None,
    ) -> dict:
        """Compatibility direct creation from infobox fields and MediaWiki wikitext.

        Prefer save_wiki_draft and publish_wiki_draft for document work. Use this only
        for an explicitly requested direct write, never to publish a saved Draft or
        bypass its consent. This path does not complete any Draft or Work checkpoint.

        This tool does not call any external LLM. ChatGPT should first inspect TemplateData,
        draft the content, and call this tool only when the user intends to save it.
        Existing pages are never overwritten by this tool.

        Image sources are separate:
        - representative_image: a ChatGPT attachment; host write-action protection applies.
        - existing_image_filename: a file already on the wiki (name only, no URL, no [[File:]]).
        - External URLs are not accepted here. Use register_external_image and
          upload_image_candidate, then pass the returned filename as existing_image_filename.

        image_policy=required saves the page only when a representative image is verified on
        the wiki. Image validation/upload failures remain separate from host confirmation.
        """
        session = _write_session()
        title = _required_title(page_title)
        template = _allowed_template(template_name)

        templatedata = get_template_data(template)
        clean_fields = filter_ai_fields(fields or {}, templatedata)
        image_param = find_representative_image_param(templatedata)
        if image_param in clean_fields:
            given = normalize_file_name(clean_fields[image_param])
            if not given:
                raise ValueError(
                    f"'{image_param}' 칸에는 위키 파일명만 넣을 수 있습니다. URL이나 [[파일:]] 문법은 안 됩니다."
                )
            clean_fields[image_param] = given

        pre_validation = validate_draft(
            generate_wikitext(template, clean_fields, body_wikitext.strip()),
            template_name=template,
            image_param=image_param,
            templatedata=templatedata,
            fields=fields or {},
        )
        if not pre_validation["ok"]:
            return {"saved": False, "page_title": title, "validation": pre_validation}

        # 업로드 전에 실패할 수 있는 검사를 먼저 끝낸다 — 문서가 이미 있으면 파일을 하나도 올리지 않는다.
        if get_page_snapshot(title, wiki_cookies=session.wiki_cookies).exists:
            raise ValueError(
                f"문서 '{title}'가 이미 있습니다. 기존 문서는 get_wiki_page와 "
                "update_wiki_page로 수정하세요."
            )

        image_reports: list[dict] = []
        existing = existing_image_filename.strip()
        representative_name: str | None = None
        if existing:
            checked = verify_wiki_file(existing)
            image_reports.append({"source": "wiki_file", **checked})
            if checked["status"] == "verified":
                representative_name = normalize_file_name(checked["filename"])

        attachments = [representative_image] if representative_image else []
        photo = photo_flow.decision("skip", correlation_id=None)
        if attachments:
            photo = await photo_flow.ask_photo_approval(
                ctx,
                owner=session.username,
                count=len(attachments),
                placement="대표 이미지로 사용합니다.",
            )

        def _not_saved(message: str) -> dict:
            return {
                "saved": False,
                "page_title": title,
                "photos_included": False,
                "photo_decision": photo["decision"],
                "error_code": photo["error_code"],
                "correlation_id": photo.get("correlation_id"),
                "images": image_reports,
                "message": message,
            }

        if (
            image_policy == "required"
            and not representative_name
            and photo["decision"] not in photo_flow.ALLOWED
        ):
            return _not_saved("대표 사진을 확인하지 못해 문서를 저장하지 않았습니다.")

        rep_payload = None
        if photo["decision"] in photo_flow.ALLOWED:
            if representative_image and not representative_name:
                rep_payload, rep_report = photo_flow.prepare_attachment(
                    representative_image.model_dump()
                )
                if rep_payload is None:
                    image_reports.append(rep_report)
            else:
                rep_report = None
            if image_policy == "required" and not representative_name and rep_payload is None:
                return _not_saved(
                    "대표 사진이 이미지 검사를 통과하지 못해 문서를 저장하지 않았습니다."
                )

        upload_kwargs = {
            "page_title": title,
            "task_id": UPLOAD_TASK_ID,
            "wiki_cookies": session.wiki_cookies,
            "wiki_username": session.username,
        }
        uploaded_files: list[str] = []
        if rep_payload is not None:
            result = photo_flow.upload_and_verify(rep_payload, rep_report, **upload_kwargs)
            image_reports.append(result)
            if result.get("filename"):
                uploaded_files.append(result["filename"])
            if result["status"] == "verified":
                representative_name = result["filename"]
            elif image_policy == "required":
                if uploaded_files:
                    store.record_orphan_upload(
                        session.username, title, uploaded_files, "대표 사진 확인 실패로 문서 미생성"
                    )
                return _not_saved("대표 사진이 위키에서 확인되지 않아 문서를 저장하지 않았습니다.")
        if representative_name:
            clean_fields[image_param] = representative_name
        body = body_wikitext.strip()
        wikitext = generate_wikitext(template, clean_fields, body)
        validation = validate_draft(
            wikitext,
            template_name=template,
            image_param=image_param,
            templatedata=templatedata,
            fields=fields or {},
            image_status={"representative": representative_name},
        )
        if not validation["ok"]:
            if uploaded_files:
                store.record_orphan_upload(
                    session.username, title, uploaded_files, "최종 검증 실패로 문서 미생성"
                )
            return {
                "saved": False,
                "page_title": title,
                "validation": validation,
                "images": image_reports,
            }
        try:
            snapshot = create_page(
                title,
                wikitext,
                summary=edit_summary.strip() or "ChatGPT 문서 생성",
                wiki_cookies=session.wiki_cookies,
                wiki_username=session.username,
            )
        except Exception as exc:
            # 파일 업로드와 문서 저장은 한 트랜잭션이 아니다. 파일은 지우지 않고 기록만 남긴다.
            if uploaded_files:
                store.record_orphan_upload(session.username, title, uploaded_files, str(exc))
            raise
        reference_ok = (
            infobox_references_file(
                snapshot.wikitext or wikitext, template, image_param, representative_name
            )
            if representative_name
            else None
        )
        return {
            **_snapshot_dict(snapshot),
            "saved": True,
            "representative_image": representative_name,
            "images": image_reports,
            "infobox_image_referenced": reference_ok,
            "validation": validation,
            "photos_included": bool(representative_name),
            "photo_decision": photo["decision"],
            "error_code": photo["error_code"],
            "correlation_id": photo.get("correlation_id"),
        }

    @mcp.tool(
        title="Upload SFFWiki images",
        annotations=WRITE_NEW,
        meta={"openai/fileParams": ["images"]},
    )
    async def upload_wiki_images(
        page_title: str, images: list[ChatGPTFile], ctx: Context | None = None
    ) -> dict:
        """Upload user-requested ChatGPT attachments and return each file's status.

        This tool uploads files only and does not edit article text. ChatGPT applies
        write-action confirmation according to app permissions. External URLs use
        register_external_image. The files list includes each image's status and error_code.
        """
        session = _write_session()
        title = _required_title(page_title)
        photo = photo_flow.decision("skip", correlation_id=None)
        if images:
            photo = await photo_flow.ask_photo_approval(
                ctx,
                owner=session.username,
                count=len(images),
                placement="요청한 이미지 파일을 위키에 업로드합니다.",
            )
        reports: list[dict] = []
        if photo["decision"] in photo_flow.ALLOWED:
            payloads, prepared = _prepare_attachments(images)
            reports.extend(item for item in prepared if item["status"] == "failed")
            reports.extend(
                photo_flow.verify_gallery_reports(
                    upload_gallery_reports(
                        payloads,
                        page_title=title,
                        task_id=UPLOAD_TASK_ID,
                        wiki_cookies=session.wiki_cookies,
                        wiki_username=session.username,
                    )
                )
            )
        filenames = [item["filename"] for item in reports if item.get("status") == "verified"]
        return {
            "page_title": title,
            "filenames": filenames,
            "files": reports,
            "uploaded": len(filenames),
            "photos_included": bool(filenames),
            "photo_decision": photo["decision"],
            "error_code": photo["error_code"],
            "correlation_id": photo.get("correlation_id"),
        }

    @mcp.tool(title="Check SFFWiki file", annotations=READ_ONLY)
    def check_wiki_file(filename: str) -> dict:
        """Check that a file already exists on SFFWiki with real image data.

        Pass the file name only. Returns status verified with size, MIME, and URLs,
        or failed with verification_failed or invalid_file_name.
        """
        _session()
        return {"source": "wiki_file", **verify_wiki_file(filename)}

    @mcp.tool(title="Register external image candidate", annotations=WRITE_EXTERNAL_IMAGE)
    def register_external_image(
        product_id: str,
        source_page_url: str,
        image_url: str,
        match_evidence: str,
        rights_holder: str,
        reuse_basis: str,
        reuse_basis_type: Literal[
            "creative_commons",
            "public_domain",
            "manufacturer_media_kit",
            "explicit_permission",
            "user_owned",
            "unknown",
        ] = "unknown",
        license_name: str = "",
        license_url: str = "",
        attribution_text: str = "",
    ) -> dict:
        """Record a public image URL as a candidate and validate its bytes. Does not upload.

        The first six fields are required. match_evidence says why this image shows this exact product
        and revision. reuse_basis is a stated license or permission, not just "official site".
        Source attribution is not permission. Supply image-specific license/permission evidence.
        The server verifies it against the source page; unknown/NC rights remain needs_review.
        A user_owned claim in model arguments alone cannot verify an external image.
        """
        session = _write_session()
        return register_external_candidate(
            session.username,
            product_id=product_id,
            source_page_url=source_page_url,
            image_url=image_url,
            match_evidence=match_evidence,
            rights_holder=rights_holder,
            reuse_basis=reuse_basis,
            reuse_basis_type=reuse_basis_type,
            license_name=license_name,
            license_url=license_url,
            attribution_text=attribution_text,
        )

    @mcp.tool(title="Supply missing image rights information", annotations=WRITE_EXTERNAL_IMAGE)
    async def review_image_candidate_rights(candidate_id: str, ctx: Context | None = None) -> dict:
        """Collect missing license/permission information from the user via optional elicitation.

        This is additional structured information, never upload confirmation. If the host
        lacks elicitation, re-register with published evidence or attach a user-owned image.
        A rights-verified candidate can upload without calling this tool.
        """
        session = _write_session()
        candidate = store.get_image_candidate(candidate_id.strip(), session.username)
        if not candidate:
            raise ValueError("이미지 후보를 찾을 수 없습니다.")
        if not candidate.get("sha256"):
            return {
                "candidate_id": candidate_id,
                "status": "failed",
                "error_code": candidate.get("error_code") or "invalid_image",
            }
        if candidate.get("rights_status") == "verified":
            return {
                "candidate_id": candidate_id,
                "status": candidate["status"],
                "rights_status": "verified",
            }
        if candidate.get("rights_status") == "rejected":
            return {
                "candidate_id": candidate_id,
                "status": "rights_review_required",
                "error_code": "rights_rejected",
            }
        if ctx is None:
            return {
                "candidate_id": candidate_id,
                "status": "rights_review_required",
                "error_code": "rights_information_unavailable",
            }
        try:
            details = await ctx.elicit(
                f"이미지의 라이선스/허가 근거를 입력하세요. 출처만으로는 허가되지 않습니다. {candidate['source_page_url']}",
                ImageRightsDetails,
            )
        except photo_flow._ELICIT_FAILURES:
            return {
                "candidate_id": candidate_id,
                "status": "rights_review_required",
                "error_code": "rights_information_unavailable",
            }
        if details.action != "accept":
            return {
                "candidate_id": candidate_id,
                "status": "rights_review_required",
                "error_code": "rights_review_required",
            }
        fields = details.data.model_dump()
        statement = fields.pop("ownership_statement")
        merged = {**candidate, **fields}
        if (
            fields["reuse_basis_type"] == "user_owned"
            and re.search(
                r"I (?:own|hold) (?:the )?copyright|본인.{0,20}저작권자|제가.{0,20}저작권",
                statement,
                re.I,
            )
            and re.search(
                r"(?:permit|allow).{0,30}SFFWiki|SFFWiki.{0,30}(?:허용|허가)", statement, re.I
            )
        ):
            # This declaration arrives from the host's elicitation response, not model arguments.
            rights = {
                "rights_status": "verified",
                "rights_evidence": f"User declaration by {session.username}: {statement}",
            }
        else:
            rights = assess_rights(merged)
        status = (
            "validated"
            if candidate.get("sha256") and rights["rights_status"] == "verified"
            else "rights_review_required"
        )
        store.update_image_candidate(
            candidate_id,
            **fields,
            **rights,
            status=status,
            error_code=None if status == "validated" else "rights_review_required",
        )
        return {"candidate_id": candidate_id, "status": status, **rights}

    @mcp.tool(title="Upload external image candidate", annotations=WRITE_EXTERNAL_IMAGE)
    async def upload_image_candidate(
        candidate_id: str, page_title: str, ctx: Context | None = None
    ) -> dict:
        """Create a MediaWiki file and write its source/license description (write action).

        ChatGPT applies its app permission/confirmation policy to this tool invocation.
        No MCP elicitation is required. Server OAuth, account permissions, rate limit,
        verified reuse rights, byte/hash inspection and imageinfo checks remain mandatory.
        Use the verified filename with update_wiki_page only for an empty infobox photo.
        """
        session = _write_session()
        title = _required_title(page_title)
        candidate = store.get_image_candidate(candidate_id.strip(), session.username)
        if not candidate:
            raise ValueError("이미지 후보를 찾을 수 없습니다.")
        if candidate["status"] == "failed" and not candidate.get("wiki_filename"):
            return {
                "candidate_id": candidate_id,
                "status": "failed",
                "error_code": candidate.get("error_code") or "invalid_image",
            }
        if candidate.get("rights_status") != "verified":
            return {
                "candidate_id": candidate_id,
                "status": "rights_review_required",
                "rights_status": candidate.get("rights_status", "needs_review"),
                "error_code": "rights_review_required",
            }
        if candidate["status"] not in {"validated", "verified"} and not candidate.get(
            "wiki_filename"
        ):
            return {
                "candidate_id": candidate_id,
                "status": "failed",
                "error_code": candidate["error_code"] or "invalid_image",
            }
        payload, check = candidate_payload(candidate)
        if payload is None:
            store.update_image_candidate(
                candidate_id, status="failed", error_code=check["error_code"]
            )
            return {"candidate_id": candidate_id, **check}
        result = photo_flow.upload_and_verify(
            payload,
            {
                "source": "external",
                "candidate_id": candidate_id,
                "source_page_url": candidate["source_page_url"],
                "license": candidate["license_name"] or candidate["reuse_basis_type"],
                "rights_status": candidate["rights_status"],
            },
            page_title=title,
            task_id=UPLOAD_TASK_ID,
            wiki_cookies=session.wiki_cookies,
            wiki_username=session.username,
            provenance=candidate,
        )
        store.update_image_candidate(
            candidate_id,
            status=result["status"],
            error_code=result.get("error_code"),
            wiki_filename=result.get("filename"),
            provenance_status=result.get("provenance_status"),
            uploaded_at=time.time() if result.get("filename") else None,
        )
        return result

    @mcp.tool(title="Create upload pre-approval", annotations=WRITE_NEW)
    async def create_upload_preapproval(
        max_files: int, ttl_hours: int, ctx: Context | None = None
    ) -> dict:
        """Retired compatibility tool. Upload approval belongs to the MCP host.

        Creates no grant and opens no dialog. Existing grant records are preserved
        and can be revoked by ID. Use upload_wiki_images with host write approval;
        an old upload grant cannot bypass it. Publish preapproval is separate.
        """
        _session(WRITE_SCOPE)
        return {
            "created": False,
            "deprecated": True,
            "error_code": "upload_preapproval_retired",
            "approval_channel": "host",
            "next_action": "upload_wiki_images",
            "message": "업로드 사전 승인은 종료되었습니다. 호스트의 업로드 도구 실행 승인을 사용하세요.",
        }

    @mcp.tool(title="Revoke upload pre-approval", annotations=WRITE_NEW)
    def revoke_upload_preapproval(approval_id: str) -> dict:
        """Revoke your upload or publication preapproval by ID. No files or pages are deleted."""
        session = _session(WRITE_SCOPE)
        return {"revoked": store.revoke_preapproval(approval_id.strip(), session.username)}

    @mcp.tool(title="List uploads without a page", annotations=READ_ONLY)
    def list_orphan_uploads() -> dict:
        """List files uploaded for a page that was not saved afterwards. Nothing is deleted."""
        session = _session()
        return {"orphans": store.list_orphan_uploads(session.username)}

    @mcp.tool(title="SFFWiki editorial policy", annotations=READ_ONLY)
    def get_editorial_policy() -> dict:
        """Return the single versioned writing policy that drafts are validated against.

        prepare_product already includes this once per run. Use this separate read only
        outside that workflow or to recover a missing contract.
        """
        _session()
        return policy_document()

    @mcp.tool(title="Save and validate a draft", annotations=WRITE_NEW)
    def save_wiki_draft(
        page_title: str,
        mode: Literal["new", "edit"],
        template_name: str = "",
        fields: dict[str, str] | None = None,
        body_wikitext: str = "",
        full_wikitext: str = "",
        base_revision_id: int | None = None,
        related: list[dict] | None = None,
        sources: list[dict] | None = None,
        image_filenames: list[str] | None = None,
        product_id: str = "",
        record_hash: str = "",
        idempotency_key: str = "",
        patches: list[dict] | None = None,
        source_draft_id: str = "",
        expected_content_hash: str = "",
    ) -> dict:
        """Store a draft on the server and validate it. Nothing is written to the wiki.

        mode=new builds the page from template_name, fields, and body_wikitext.
        mode=edit takes full_wikitext and base_revision_id from the latest get_wiki_page.
        related lists {title, relation_type, evidence}; links without both are rejected.
        Deterministic checks do not verify claims. Style findings are advisory warnings;
        source_review/reviews are optional audit notes, never publication prerequisites.
        """
        session = _session(WRITE_SCOPE)
        return saving.save_draft(
            _draft_principal(session),
            session.wiki_cookies,
            page_title=page_title,
            mode=mode,
            template_name=template_name,
            fields=fields,
            body_wikitext=body_wikitext,
            full_wikitext=full_wikitext,
            base_revision_id=base_revision_id,
            related=related,
            sources=sources,
            image_filenames=image_filenames,
            product_id=product_id,
            record_hash=record_hash,
            idempotency_key=idempotency_key,
            patches=patches,
            source_draft_id=source_draft_id,
            expected_content_hash=expected_content_hash,
        )

    @mcp.tool(title="List private wiki drafts", annotations=READ_ONLY)
    def list_wiki_drafts(
        status: str = "",
        category: str = "",
        title: str = "",
        mode: str = "",
        created_after: str = "",
        created_before: str = "",
        updated_after: str = "",
        updated_before: str = "",
        completed: bool | None = None,
        sort: str = "updated_desc",
        limit: int = 20,
        cursor: str = "",
    ) -> dict:
        """List this verified OAuth account's private drafts without full text.

        Default: all statuses, updated_desc, 20 rows; maximum 100. Dates are ISO 8601 (UTC
        when no offset). Sorts: updated_desc/asc, created_desc/asc, title_desc/asc. Continue
        next_cursor with unchanged filters. completed means actual confirmed publication;
        review_completed only means private draft review. Unknown wiki state yields stale=null.
        """
        session = _session()
        return draft_listing.list_drafts(
            _draft_principal(session),
            session.wiki_cookies,
            status=status,
            category=category,
            title=title,
            mode=mode,
            created_after=created_after,
            created_before=created_before,
            updated_after=updated_after,
            updated_before=updated_before,
            completed=completed,
            sort=sort,
            limit=limit,
            cursor=cursor,
        )

    @mcp.tool(title="Read a private wiki draft", annotations=READ_ONLY)
    def get_wiki_draft(draft_id: str) -> dict:
        """Read full private wikitext, Record/hash, reviews, approval and publish readiness.

        Use this to review or reuse a saved draft. draft_reported means private review completed,
        not publication. No approval is created and nothing is saved or published.
        """
        session = _session()
        return draft_management.detail(
            _draft_principal(session), draft_id.strip(), session.wiki_cookies
        )

    @mcp.tool(title="Revalidate a private draft version", annotations=WRITE_NEW)
    def revalidate_wiki_draft(
        draft_id: str,
        expected_content_hash: str,
        idempotency_key: str = "",
        product_id: str = "",
        record_hash: str = "",
    ) -> dict:
        """Revalidate unchanged full text under the current policy into a preserved child version.

        Current unchanged versions are reused. Never rewrites text or publishes. An unverified
        legacy product link requires an explicitly compared product_id and current record_hash.
        """
        session = _session(WRITE_SCOPE)
        try:
            return draft_management.revalidate(
                _draft_principal(session),
                draft_id.strip(),
                expected_content_hash.strip(),
                session.wiki_cookies,
                idempotency_key,
                template_data_loader=get_template_data,
                product_id=product_id,
                record_hash=record_hash,
            )
        except ValueError as exc:
            return {
                "saved": False,
                "outcome": "review",
                "error_code": str(exc),
                "next_action": "get_wiki_draft",
            }

    @mcp.tool(title="Preview a draft", annotations=READ_ONLY)
    def preview_wiki_draft(draft_id: str) -> dict:
        """Show the draft diff against the current wiki revision and whether it is stale."""
        session = _session()
        draft = draft_management.require_draft(_draft_principal(session), draft_id)
        return draft_service.preview(draft, wiki_cookies=session.wiki_cookies)

    @mcp.tool(title="Publish a validated draft", annotations=WRITE_PUBLISH)
    async def publish_wiki_draft(
        draft_id: str,
        content_hash: str,
        edit_summary: str = "ChatGPT 문서 게시",
        ctx: Context | None = None,
    ) -> dict:
        """Publish a validated draft with server-authorized automatic edits or document consent.

        content_hash must match the draft. A stale draft (page changed, or policy or schema
        version changed) is not published. Publishing the same draft again returns the
        recorded publication instead of saving twice. An account explicitly configured by the
        operator may automatically replace and publish a linked existing product page; the
        same validation and revision checks still apply. This permission never covers new pages.
        Otherwise, if MCP elicitation is unavailable, open
        approval_url and approve as the same wiki account, then retry this exact draft/hash.
        Never bypass approval using create_wiki_page/update_wiki_page or an approved Boolean.
        """
        try:
            session = await run_sync(_write_session)
            return await publication.publish(
                await run_sync(_draft_principal, session),
                draft_id.strip(),
                content_hash.strip(),
                session.wiki_cookies,
                edit_summary,
                ctx,
            )
        except PermissionError:
            return {
                "published": False,
                "draft_id": draft_id,
                "outcome": "permission_denied",
                "decision": "permission_denied",
                "error_code": "oauth_or_wiki_session_denied",
                "recoverable": True,
                "next_action": "reconnect the same wiki account",
            }
        except ApiError as exc:
            return {
                "published": False,
                "draft_id": draft_id,
                "outcome": "permission_denied" if exc.status_code in {401, 403} else "failed",
                "decision": "permission_denied" if exc.status_code in {401, 403} else "failed",
                "approval_channel": None,
                "error_code": exc.code.lower(),
                "recoverable": True,
                "next_action": "get_profile",
            }
        except ValueError as exc:
            return {
                "published": False,
                "draft_id": draft_id,
                "outcome": "failed",
                "error_code": str(exc),
                "decision": "failed",
                "approval_channel": None,
                "recoverable": True,
                "next_action": "get_wiki_draft",
            }
        except sqlite3.Error:
            return {
                "published": False,
                "draft_id": draft_id,
                "outcome": "failed",
                "error_code": "storage_error",
                "decision": "failed",
                "approval_channel": None,
                "recoverable": True,
                "next_action": "get_wiki_draft",
            }

    @mcp.tool(title="Create publish pre-approval", annotations=WRITE_NEW)
    async def create_publish_preapproval(
        max_pages: int, ttl_hours: int, ctx: Context | None = None
    ) -> dict:
        """Let scheduled runs publish validated NEW pages without a live dialog, within limits.

        Edits to existing pages are never pre-approved. The user must accept the dialog.
        """
        session = _write_session()
        pages = _clamp(max_pages, 1, settings.PLUGIN_PREAPPROVAL_MAX_FILES)
        ttl = _clamp(ttl_hours * 3600, 3600, settings.PLUGIN_PREAPPROVAL_MAX_TTL_SEC)
        summary = (
            f"예약 작업이 검증을 통과한 새 문서를 최대 {pages}개, {ttl // 3600}시간 동안 "
            "확인 창 없이 본문 이름공간에 게시하도록 허가할까요? 기존 문서 수정은 포함하지 않습니다."
        )
        if not await photo_flow.ask_preapproval(ctx, summary):
            return {"created": False, "error_code": "approval_unavailable_or_declined"}
        row = store.create_preapproval(
            session.username,
            scope={"sources": ["publish:new"], "namespaces": [0]},
            max_files=pages,
            ttl_sec=ttl,
        )
        return {
            "created": True,
            "approval_id": row["approval_id"],
            "max_pages": pages,
            "expires_at": row["expires_at"],
        }

    @mcp.tool(title="SFFWiki product schema", annotations=READ_ONLY)
    def get_product_schema(category: str = "") -> dict:
        """Return the structured product schema (fields, units, value states, infobox params).

        The product identity fields are top-level fields in a Product Record; there is no
        nested ``identity`` object and no ``sku`` field. Record variant and hardware_revision
        explicitly at the top level for a single version. For a model with multiple versions,
        leave root revision/variant null, store scoped facts in revisions, and write version sections
        within one model page. Option-specific SKUs belong in the sourced skus list and draft option table.
        hardware_revision is optional: use null when official sources do not specify a revision.
        Missing revision labels alone are not a reason to reject or hold a product.

        Categories: case, motherboard, cpu_cooler, fan, psu, gpu, cpu, ram, ssd, accessory.
        Official specification conflicts go in source_conflicts and block publication. unknown, not_applicable,
        false, and 0 are different values. Dates keep their precision (YYYY or YYYY-MM).
        """
        _session()
        return schema_document(category.strip() or None)

    @mcp.tool(title="Normalize a product record", annotations=READ_ONLY)
    def normalize_product_record(record: dict) -> dict:
        """Validate a structured product record and render its infobox fields deterministically.

        Use top-level keys product_id, category, manufacturer, model, variant,
        hardware_revision, model_number, aliases, fields, configurations, and sources.
        Do not wrap identity fields in an ``identity`` object; ``sku`` is not a supported field.

        Reports errors (missing sources, revision conflicts, bad values), unsupported_fields,
        unmapped_facts (no infobox param), missing_fields, and normalization_changes.
        Nothing is saved.
        """
        _session()
        return normalize_record(record)

    @mcp.tool(title="Save a product record", annotations=WRITE_NEW)
    def save_product_record(
        record: dict,
        wiki_title: str = "",
        expected_record_hash: str = "",
        idempotency_key: str = "",
        expected_wiki_revision_id: int | None = None,
    ) -> dict:
        """Validate/save one product. Changed existing records require check_product_record's hash.

        Unsupported optional facts are retained. Retries return the same stored checkpoint;
        a reused idempotency_key with different content is an explicit conflict.
        """
        session = _session(WRITE_SCOPE)
        return saving.save_record(
            _account_owner(session, write=True),
            session.wiki_cookies,
            record=record,
            wiki_title=wiki_title,
            expected_record_hash=expected_record_hash,
            idempotency_key=idempotency_key,
            expected_wiki_revision_id=expected_wiki_revision_id,
        )

    @mcp.tool(title="Check a product record", annotations=READ_ONLY)
    def check_product_record(product_id: str, proposed_record: dict | None = None) -> dict:
        """Read original record/hash and optionally compare a proposed update. Nothing is saved."""
        session = _session()
        _account_owner(session)
        stored = store.get_product_record(product_id.strip(), session.username)
        if not stored:
            raise ValueError("제품 기록을 찾을 수 없습니다.")
        stale = {"stale": False, "reason": None}
        current = None
        if stored.get("wiki_title"):
            current = get_page_snapshot(stored["wiki_title"], wiki_cookies=session.wiki_cookies)
            stale = stale_status(stored, current)
        normalized = normalize_record(stored["record"])
        if stale["stale"]:
            normalized["infobox_fields"] = None
        result = {
            **normalized,
            **stale,
            "record": stored["record"],
            "record_hash": stored["record_hash"],
            "wiki_title": stored["wiki_title"],
            "history": store.record_history(product_id, session.username),
            "legacy_needs_review": not normalized["ok"],
            "current_wiki_revision_id": current.revision_id if current else None,
        }
        if proposed_record is not None:
            proposal = normalize_record(proposed_record)
            if proposed_record.get("product_id") != product_id:
                raise ValueError("product_id cannot change during comparison")
            result.update(
                proposed_validation=proposal,
                diff=workflow.record_diff(stored["record"], proposal["normalized_record"]),
            )
        return result

    @mcp.tool(title="Single-product draft status", annotations=READ_ONLY)
    def get_product_draft_status(product_id: str = "", wiki_title: str = "") -> dict:
        """Read one owner's saved Record/Draft/Preview checkpoints; never consume a Work item."""
        session = _session()
        _account_owner(session)
        try:
            return workflow.status(
                session.username, product_id.strip(), wiki_title.strip(), session.wiki_cookies
            )
        except WikiApiError:
            return {"outcome": "blocked", "error_code": "wiki_unavailable", "retryable": True}
        except sqlite3.Error:
            return {"outcome": "blocked", "error_code": "storage_error", "retryable": True}

    @mcp.tool(title="Prepare one product", annotations=PREPARE_PRODUCT)
    def prepare_product(
        category: str,
        manufacturer: str,
        model: str,
        run_key: str,
        wiki_title: str = "",
        item_id: str = "",
        run_id: str = "",
        include_contract: bool = False,
        publication_intent: Literal["", "draft", "publish"] = "",
    ) -> dict:
        """Prepare one explicit product: account, contract, duplicate search, current page and checkpoints.

        Prefer this over separate profile/policy/schema/matching/queue calls. Reuse run_key
        across this invocation; the policy and category schema are returned once per run.
        include_contract=true recovers a lost contract response. Existing queue workers may
        pass item_id/run_id together. The server claims only this product and renews its lease.
        Research every applicable schema infobox_research target, including optional specs;
        follow up gaps with model-specific sources before submit_product. Unknowns stay empty.
        publication_intent persists the authorized collection mode per run_key.
        Reusing that run with a conflicting mode is rejected. No wiki write here.
        """
        try:
            session = _session(WRITE_SCOPE)
            principal = _draft_principal(session)
            return product_pipeline.prepare(
                principal,
                session.wiki_cookies,
                category,
                manufacturer,
                model,
                run_key,
                wiki_title=wiki_title,
                item_id=item_id,
                run_id=run_id,
                include_contract=include_contract,
                publication_intent=publication_intent,
            )
        except (ValueError, work_queue.QueueError) as exc:
            return {"prepared": False, "outcome": "review", "error_code": str(exc)}
        except PermissionError:
            return {
                "prepared": False,
                "outcome": "permission_denied",
                "error_code": "oauth_or_wiki_session_denied",
            }
        except (WikiApiError, ApiError, sqlite3.Error) as exc:
            return {
                "prepared": False,
                "outcome": "blocked",
                "error_code": exc.code.lower()
                if isinstance(exc, ApiError)
                else "wiki_unavailable"
                if isinstance(exc, WikiApiError)
                else "storage_error",
            }

    @mcp.tool(title="Submit a product draft or publication", annotations=WRITE_PUBLISH)
    async def submit_product(
        preparation_id: str,
        mode: Literal["draft", "publish"],
        idempotency_key: str,
        record: dict | None = None,
        body_wikitext: str = "",
        full_wikitext: str = "",
        draft_id: str = "",
        source_review: list[dict] | None = None,
        reviews: list[dict] | None = None,
        related: list[dict] | None = None,
        representative_image_filename: str = "",
    ) -> dict:
        """Save Record/Draft, Preview, validate, optionally publish, and complete Work in one call.

        Use mode=publish only for an explicit user request to write AND publish; mode=draft
        for draft-only requests. Host write confirmation applies; no extra server consent or
        preapproval. Each retry must retain preparation_id/idempotency_key and identical inputs.
        For new pages provide record and body_wikitext; edits may supply full_wikitext preserving
        untouched content. representative_image_filename accepts a verified wiki filename;
        failed image verification never blocks the document. To publish a saved checkpoint provide only draft_id and review evidence.
        source_review/reviews are optional audit notes; omission never blocks completion.
        SFF eligibility is not evaluated. Legacy sff_fit metadata is ignored.
        A model-specific source read by a supported browser/MCP tool is client-reviewed evidence even
        if server fetch failed; do not mark that successful alternate read as read_status=failed.
        Nonblocking warnings pass. Auth, identity, missing core sources, official conflicts and
        revision conflicts block publication. Only published=true with a positive revision proves
        publication; in_progress/uncertain must recover the same submission, never a new draft.
        """
        try:
            session = await run_sync(_write_session)
            principal = await run_sync(_draft_principal, session)
            return await product_pipeline.submit(
                principal,
                session.wiki_cookies,
                preparation_id,
                mode,
                idempotency_key=idempotency_key,
                record=record,
                body_wikitext=body_wikitext,
                full_wikitext=full_wikitext,
                draft_id=draft_id,
                source_review=source_review,
                reviews=reviews,
                related=related,
                representative_image_filename=representative_image_filename,
            )
        except (ValueError, work_queue.QueueError) as exc:
            return {
                "outcome": "review",
                "error_code": str(exc),
                "preparation_id": preparation_id,
                "next_action": "prepare_product with the same run_key to inspect checkpoints",
            }
        except PermissionError:
            return {
                "published": False,
                "outcome": "permission_denied",
                "error_code": "oauth_or_wiki_session_denied",
                "preparation_id": preparation_id,
            }
        except (WikiApiError, ApiError, sqlite3.Error) as exc:
            return {
                "published": False,
                "outcome": "blocked",
                "error_code": exc.code.lower()
                if isinstance(exc, ApiError)
                else "wiki_unavailable"
                if isinstance(exc, WikiApiError)
                else "storage_error",
                "preparation_id": preparation_id,
            }

    @mcp.tool(title="Read collected product data", annotations=READ_ONLY)
    def get_collection_dataset(product_ids: list[str], latest_only: bool = True) -> dict:
        """Read retained research, source-linked facts, prose, images and real outcomes.

        Owner scoped. At most 20 explicit product IDs. Research remains available when
        publication failed; captured research is not a claim of factual verification.
        """
        from app.collection import dataset

        session = _session()
        if not 1 <= len(product_ids) <= 20:
            raise ValueError("one_to_twenty_product_ids_required")
        return dataset.export_rows(
            session.username, product_ids=product_ids, latest_only=latest_only
        )

    @mcp.tool(title="Install the collection HDD template", annotations=WRITE_PUBLISH)
    def install_hdd_template() -> dict:
        """Install the bundled HDD infobox after an explicit collection deployment request.

        Creates only Template:HDD through this wiki account's normal permissions.
        Existing templates are preserved; this is not a product publication route.
        """
        from pathlib import Path

        session = _write_session()
        title = "틀:HDD"
        existing = get_page_snapshot(title, wiki_cookies=session.wiki_cookies)
        if existing.exists:
            return {
                "installed": False,
                "already": True,
                "page_title": title,
                "revision_id": existing.revision_id,
            }
        source = Path(__file__).resolve().parents[1] / "resources" / "Template_HDD.wikitext"
        saved = create_page(
            title,
            source.read_text(encoding="utf-8"),
            summary="제품 수집용 HDD 인포박스 설치",
            wiki_cookies=session.wiki_cookies,
            wiki_username=session.username,
        )
        return {
            "installed": saved.exists and bool(saved.revision_id),
            "page_title": title,
            "revision_id": saved.revision_id,
        }

    @mcp.tool(title="Read representative-photo backfill queue", annotations=READ_ONLY)
    def get_photo_backfill(limit: int = 20, offset: int = 0) -> dict:
        """Read this account's missing-photo tasks; publication is independent.

        Use normal prepare/submit with persisted publication intent to fill a verified
        image. Do not directly edit pages or reset publication checkpoints.
        """
        from app.collection import dataset

        session = _session()
        if not 1 <= limit <= 100 or offset < 0:
            raise ValueError("invalid_backfill_pagination")
        return {"items": dataset.photo_backfill(session.username, limit=limit, offset=offset)}

    @mcp.tool(title="Single-product document workflow", annotations=READ_ONLY)
    def get_single_product_workflow(
        category: str, product_id: str = "", wiki_title: str = ""
    ) -> dict:
        """Read account, current policy/schema and recovery contract for exactly one product.

        Seed IDs are client references, never Work IDs. Follow automation_policy: authorized
        accounts can replace existing product pages. Explicitly authorized collection runs
        publish both new and existing pages using submit_product(mode=publish).
        Keep hardware versions in one model page with version sections. Official spec conflicts
        remain review. Representative-photo discovery is a default part of collection;
        follow image model/rights validation. Do not expand to unrelated products.
        """
        session = _session()
        _account_owner(session)
        if category not in CATEGORIES:
            return {
                "outcome": "review",
                "error_code": "unsupported_category",
                "supported": list(CATEGORIES),
            }
        checkpoint = (
            workflow.status(session.username, product_id, wiki_title, session.wiki_cookies)
            if product_id or wiki_title
            else {"state": "not_started"}
        )
        principal = _draft_principal(session)
        automatic = automation.enabled(principal)
        return {
            "mode": "explicit_intent",
            "legacy_mode": "draft_new_publish_edits" if automatic else "draft_only",
            "automation_policy": automation.policy(principal),
            "profile": {
                "username": session.username,
                **principal.profile(),
                **_runtime_diagnostics(mcp),
            },
            "policy": policy_document(),
            "schema": schema_document(category),
            "checkpoint": checkpoint,
            "allowed_write_tools": [
                "prepare_product",
                "submit_product",
                "save_product_record",
                "save_wiki_draft",
                "complete_product_draft",
            ]
            + (["publish_wiki_draft"] if automatic else []),
            "steps": [
                "match the overall manufacturer/model title; correct wrong existing body facts from model-specific sources",
                "read model-specific sources",
                "record hardware differences in sourced revisions within one model page; headings are advisory",
                "repeat matching after identity verification",
                "save_product_record (validation included)",
                "save_wiki_draft linked to returned record_hash",
                "complete_product_draft (Preview; audit notes optional)",
            ]
            + (
                [
                    "for an existing page edit, call publish_wiki_draft; require a confirmed positive revision_id"
                ]
                if automatic
                else []
            ),
            "completion_evidence": {
                "required": False,
                "source_review": [
                    {
                        "source_ids": ["source_id from Record"],
                        "evidence": "specific comparison performed",
                        "scope": "claims",
                    }
                ],
                "reviews": "optional audit notes; no per-issue explanations required",
            },
            "outcomes": {
                "draft_reported": "Record/Draft saved, Preview current; claims remain unverified without optional client notes",
                "done": "current wiki structured facts match the Record; no Draft or wiki write",
                "review": "identity/source/revision/validation gap",
                "blocked": "authentication, transport, permission or storage failure",
                "published": "existing page edit confirmed by an actual MediaWiki revision; only under authorized account policy",
            },
        }

    @mcp.tool(title="Complete a single-product draft", annotations=WRITE_NEW)
    def complete_product_draft(
        product_id: str,
        draft_id: str = "",
        record_hash: str = "",
        content_hash: str = "",
        source_review: list[dict] | None = None,
        reviews: list[dict] | None = None,
        no_changes: bool = False,
        wiki_revision_id: int | None = None,
    ) -> dict:
        """Run Preview and persist one bound draft checkpoint, never publish it.

        no_changes=true records a current wiki comparison without creating a Draft;
        supply wiki_revision_id and record_hash. source_review/reviews are optional audit notes;
        SFF eligibility and stylistic review explanations are not required.

        Valid optional notes are client_reviewed, not server-verified facts; without them
        claims remain unverified. Current Record/Draft hashes are required. Style warnings
        never require per-issue explanations. Only actual validation/revision errors block.
        """
        session = _session(WRITE_SCOPE)
        _account_owner(session, write=True)
        try:
            if no_changes:
                if draft_id or content_hash:
                    raise ValueError("no_changes cannot be combined with a draft")
                return workflow.complete_unchanged(
                    session.username,
                    product_id,
                    record_hash,
                    wiki_revision_id,
                    source_review,
                    wiki_cookies=session.wiki_cookies,
                )
            result = workflow.complete(
                session.username,
                product_id,
                draft_id,
                record_hash,
                content_hash,
                source_review=source_review,
                reviews=reviews,
                wiki_cookies=session.wiki_cookies,
            )
            draft = store.get_draft(draft_id, session.username)
            if (
                result["outcome"] == "draft_reported"
                and draft
                and automation.authorized_draft(draft, _draft_principal(session))
            ):
                result["next_actions"] = ["publish_wiki_draft"]
                result["automatic_edit_publication"] = True
            return result
        except ValueError as exc:
            return {
                "outcome": "review",
                "error_code": str(exc),
                "retryable": False,
                "next_actions": ["get_product_draft_status"],
            }
        except WikiApiError:
            return {"outcome": "blocked", "error_code": "wiki_unavailable", "retryable": True}
        except sqlite3.Error:
            return {"outcome": "blocked", "error_code": "storage_error", "retryable": True}

    @mcp.tool(title="Dry-run infobox migration", annotations=READ_ONLY)
    def dry_run_infobox_migration(page_title: str) -> dict:
        """Classify each infobox field of an existing page against the schema. Writes nothing.

        Statuses: parsed, composite, not_filename, unknown_param, text, empty.
        """
        session = _session()
        snapshot = get_page_snapshot(page_title.strip(), wiki_cookies=session.wiki_cookies)
        if not snapshot.exists:
            raise ValueError(f"문서 '{page_title}'가 없습니다.")
        return dry_run(snapshot.page_title, snapshot.wikitext, snapshot.revision_id)

    @mcp.tool(title="TemplateData proposal", annotations=READ_ONLY)
    def get_templatedata_proposal(category: str) -> dict:
        """Proposed TemplateData descriptions, types, and examples. Not applied to the wiki."""
        _session()
        return templatedata_proposal(category.strip())

    @mcp.tool(title="List collected product candidates", annotations=READ_ONLY)
    def list_product_candidates(limit: int = 20) -> dict:
        """Return product identifiers awaiting research; ambiguous identifiers need review."""
        _session()
        return {
            "candidates": [
                {"candidate_key": row["candidate_key"], "needs_review": row["needs_review"]}
                for row in score_mentions(mention_rows())[: _clamp(limit, 1, 100)]
            ],
        }

    @mcp.tool(title="Start a Work run", annotations=WRITE_NEW)
    def work_start_run(
        max_items: int = 3, run_key: str = "", product_keys: list[str] | None = None
    ) -> dict:
        """Lease a few queue items for this run (default and maximum: WORK_MAX_ITEMS_PER_RUN).

        Work clients must supply a unique run_key and normally max_items=1. Retrying that
        key returns the same run and never claims more products. Keep returned run_id for
        context, lease renewal, updates and completion. Read get_work_run_workflow first.
        For a specified product list, pass its returned product_keys to restrict the claim.
        Omitting run_key preserves the legacy queue client. WORK_MODE=draft forbids publishing.
        """
        session = _session(WRITE_SCOPE)
        _account_owner(session, write=True)
        names = sorted(mcp._tool_manager._tools)
        try:
            if product_keys is not None and not run_key:
                raise work_queue.QueueError("제품 범위 지정에는 run_key가 필요합니다.")
            result = (
                work_service.start(session.username, run_key, max_items, product_keys)
                if run_key
                else {"items": work_queue.lease(session.username, max_items)}
            )
        except work_queue.QueueError as exc:
            return {"started": False, "error": str(exc)}
        return {
            "mode": settings.WORK_MODE,
            "editorial_policy_version": EDITORIAL_POLICY_VERSION,
            "product_schema_version": PRODUCT_SCHEMA_VERSION,
            "tool_schema_version": tool_schema_version(names),
            "work_contract_version": work_service.CONTRACT_VERSION,
            **result,
        }

    @mcp.tool(title="ChatGPT Work document workflow", annotations=READ_ONLY)
    def get_work_run_workflow() -> dict:
        """Read the optional Work batch contract. prepare_product already includes its contract.

        Use remote MCP tools directly in ChatGPT Work; no Firefox runner or local computer
        is required. Explicit publication uses submit_product with host write permission.
        """
        session = _session()
        principal = _draft_principal(session)
        return {
            **_runtime_diagnostics(mcp),
            "work_contract_version": work_service.CONTRACT_VERSION,
            "mode": settings.WORK_MODE,
            "automation_policy": automation.policy(principal),
            "profile": {"username": session.username, **principal.profile()},
            "max_items_per_run": settings.WORK_MAX_ITEMS_PER_RUN,
            "lease_seconds": settings.WORK_LEASE_SEC,
            "required_tools": ["prepare_product", "submit_product"],
            "steps": [
                "prepare_product for the explicit product; reuse run_key after a lost response",
                "research every applicable schema infobox_research target, follow up gaps, and write; reuse checkpoints",
                "submit_product(mode=publish) for an explicit publish request, otherwise mode=draft",
                "server saves, renews leases, advances states, verifies Preview, publishes and completes Work",
            ],
            "settled_states": sorted(work_service.SETTLED),
            "state_transitions": {
                state: sorted(targets) for state, targets in work_queue.TRANSITIONS.items()
            },
            "blocked_reasons": list(work_queue.BLOCK_REASONS),
        }

    @mcp.tool(title="Enqueue specified products for Work", annotations=WRITE_NEW)
    def work_enqueue_products(products: list[WorkProduct]) -> dict:
        """Enqueue only the user's explicit product list for this account; repeat imports keep progress.

        Use for a supplied seed list, never to expand the task to products discovered on the web.
        Returned product_key is the Product Record product_id to retain across checkpoints.
        """
        session = _session(WRITE_SCOPE)
        _account_owner(session)
        try:
            return work_service.import_products(
                session.username, [p.model_dump() for p in products]
            )
        except work_queue.QueueError as exc:
            return {"enqueued": False, "error": str(exc)}

    @mcp.tool(title="Read Work item checkpoints", annotations=READ_ONLY)
    def work_get_item(item_id: str, run_id: str) -> dict:
        """Read this account/run's item, linked draft, completion and publication attempt.

        Inspect this after interrupted/lost responses. An expired lease permits reading only;
        claim a new run before continuing. Never replay an uncertain publication as a new draft.
        """
        session = _session()
        _account_owner(session)
        try:
            return work_service.context(session.username, item_id, run_id)
        except work_queue.QueueError as exc:
            return {"error": str(exc)}

    @mcp.tool(title="Renew a Work item lease", annotations=WRITE_NEW)
    def work_renew_lease(item_id: str, run_id: str) -> dict:
        """Extend an unexpired lease held by this exact account and Work run. Never revives expired work."""
        session = _session(WRITE_SCOPE)
        _account_owner(session)
        try:
            return work_service.renew(session.username, item_id, run_id)
        except work_queue.QueueError as exc:
            return {"renewed": False, "error": str(exc)}

    @mcp.tool(title="Complete a Work item from stored evidence", annotations=WRITE_NEW)
    def work_complete_item(
        item_id: str,
        run_id: str,
        outcome: Literal["draft_reported", "published", "done"],
        draft_id: str = "",
        product_id: str = "",
    ) -> dict:
        """Settle draft_reported, published, or done using actual saved server records.

        draft_reported requires a current Record/Draft Preview completion and becomes
        awaiting_approval. published requires a matching confirmed wiki revision. done requires
        complete_product_draft(no_changes=true). Retrying the same completion is idempotent.
        """
        session = _session(WRITE_SCOPE)
        _account_owner(session)
        try:
            return work_service.finish(
                session.username, item_id, run_id, outcome, draft_id, product_id
            )
        except work_queue.QueueError as exc:
            return {"completed": False, "error": str(exc)}

    @mcp.tool(title="Update a Work item", annotations=WRITE_NEW)
    def work_update_item(
        item_id: str,
        state: WorkState,
        draft_id: str = "",
        blocked_reason: str = "",
        error: str = "",
        run_id: str = "",
    ) -> dict:
        """Move a leased item to its next state. published needs a real publication record.

        Drafts must belong to this account and match the Work product key. Published
        requires the same title/content hash and a confirmed positive revision ID.
        wiki: keys match the exact title, SKU keys require a bound Record snapshot,
        and ambiguous aliases must first be resolved to a concrete product key.

        Pass run_id for Work runs. Attach draft_id immediately after saving. Successful Work
        completion uses work_complete_item, not this state tool.
        blocked_reason: oauth_expired, photo_approval_pending, tool_definition_mismatch,
        source_blocked, edit_conflict, manual_edit_detected, ambiguous_product, max_attempts.
        """
        session = _session(WRITE_SCOPE)
        _account_owner(session)
        try:
            return work_queue.transition(
                item_id.strip(),
                session.username,
                state.strip(),
                draft_id=draft_id.strip() or None,
                blocked_reason=blocked_reason.strip() or None,
                error=error,
                run_id=run_id,
            )
        except work_queue.QueueError as exc:
            allowed = work_service.allowed_next_states(session.username, item_id, run_id)
            return {"updated": False, "error": str(exc), "allowed_next_states": allowed}

    @mcp.tool(title="List Work items", annotations=READ_ONLY)
    def work_list_items(state: str = "", limit: int = 50) -> dict:
        """List queue items, optionally by state."""
        session = _session()
        return {
            "items": work_queue.list_items(
                state.strip() or None, _clamp(limit, 1, 200), owner=session.username
            )
        }

    @mcp.tool(title="Update SFFWiki page", annotations=WRITE_REPLACE)
    def update_wiki_page(
        page_title: str,
        base_revision_id: int,
        new_wikitext: str,
        edit_summary: str = "ChatGPT 문서 수정",
        representative_image_filename: str = "",
        template_name: str = "",
    ) -> dict:
        """Compatibility direct edit using optimistic revision locking.

        Prefer save_wiki_draft and publish_wiki_draft for article changes. Use this
        only for an explicitly requested direct edit or the authorized image-only
        workflow. It does not publish a saved Draft or complete Work checkpoints;
        any pending Draft based on the old revision becomes stale.

        base_revision_id must come from the latest get_wiki_page call. If another editor
        saved first, this tool rejects the write instead of silently overwriting their work.
        new_wikitext is the full page. Insert new facts into the matching section and keep
        the rest of the article. This tool saves the text exactly as given, so write MediaWiki syntax.
        To add a representative photo, pass representative_image_filename and template_name:
        the server inserts only into an empty photo field, preserves existing photos, checks
        the file before saving, and rereads and verifies the resulting infobox after saving.
        Include an uploaded filename in the infobox photo field only when that field is empty.
        Preserve all other article text as supplied.
        """
        session = _write_session()
        current = get_page_snapshot(page_title.strip(), wiki_cookies=session.wiki_cookies)
        template_name = normalize_template_name(template_name).replace("_", " ")
        image_name = None
        image_param = None
        if representative_image_filename:
            image_name = normalize_file_name(representative_image_filename)
            if not image_name or not template_name:
                raise ValueError("검증된 위키 파일명과 template_name이 필요합니다.")
            if current.revision_id != base_revision_id:
                raise ValueError("편집 충돌: 최신 revision을 다시 읽으세요.")
            checked = verify_wiki_file(image_name)
            if checked["status"] != "verified":
                return {"saved": False, "error_code": "verification_failed"}
            image_param = find_representative_image_param(get_template_data(template_name))
            old_fields = current_infobox(current.wikitext, template_name)
            if any(
                old_fields.get(key) for key in (*REPRESENTATIVE_IMAGE_PARAM_CANDIDATES, image_param)
            ):
                return {"saved": False, "error_code": "existing_image_preserved"}
            code = mwparserfromhell.parse(new_wikitext)
            matched = False
            for template in code.filter_templates(recursive=False):
                if (
                    normalize_template_name(str(template.name)).replace("_", " ").casefold()
                    == template_name.casefold()
                ):
                    template.add(image_param, image_name)
                    matched = True
                    break
            if not matched:
                raise ValueError("대표 이미지를 넣을 인포박스가 없습니다.")
            new_wikitext = str(code)
        validation = validate_draft(
            new_wikitext,
            template_name=template_name or None,
            image_param=image_param,
            mode="edit",
            base_wikitext=current.wikitext,
        )
        if not validation["ok"]:
            return {"saved": False, "page_title": page_title.strip(), "validation": validation}
        snapshot = update_page(
            page_title.strip(),
            new_wikitext,
            base_revision_id=base_revision_id,
            summary=edit_summary.strip() or "ChatGPT 문서 수정",
            wiki_cookies=session.wiki_cookies,
            wiki_username=session.username,
        )
        if image_name:
            checked = verify_wiki_file(image_name)
            final = get_page_snapshot(page_title.strip(), wiki_cookies=session.wiki_cookies)
            referenced = infobox_references_file(
                final.wikitext, template_name, image_param, image_name
            )
            return {
                **_snapshot_dict(final),
                "saved": True,
                "validation": validation,
                "status": "verified"
                if checked["status"] == "verified" and referenced
                else "failed",
                "image_verified": checked["status"] == "verified" and referenced,
                "infobox_image_referenced": referenced,
                "error_code": None
                if checked["status"] == "verified" and referenced
                else "verification_failed",
            }
        return {**_snapshot_dict(snapshot), "saved": True, "validation": validation}

"""MCP tools exposed to ChatGPT for SFFWiki document work."""

from __future__ import annotations

from typing import Any, Literal

from mcp.server import MCPServer
from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.server.mcpserver.context import Context
from mcp.shared.exceptions import MCPError
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field

from app.content.template_fields import filter_ai_fields
from app.content.wikitext import (
    build_gallery_section,
    generate_wikitext,
    list_templates,
    outline_sections,
)
from app.core.config import settings
from app.core.errors import ApiError
from app.integrations.mediawiki import (
    find_representative_image_param,
    get_template_data,
    list_page_titles,
    upload_gallery_images,
    upload_representative_image,
)
from app.integrations.mediawiki.revisions import (
    PageSnapshot,
    create_page,
    get_page_snapshot,
    update_page,
)
from app.plugin.auth_provider import READ_SCOPE, WRITE_SCOPE, provider
from app.plugin.files import download_chatgpt_image
from app.plugin.sessions import WikiSessionRejected, live_wiki_groups
from app.plugin.sources import extract_dcinside_post, fetch_page_text
from app.products.batch import BULK_EXTRACT_MAX_ITEMS
from app.products.batch import bulk_extract_products as run_bulk_extract
from app.products.search import find_product_pages
from app.products.template_map import map_product_to_template
from app.services import rate_limit
from app.services.auth import is_admin
from app.services.templates import (
    is_template_allowed,
    list_templates_for_ui,
    normalize_template_name,
)
from app.sources.product import fetch_product_source as load_product_source

# 업로드 파일 설명에 남는 작업 ID (Celery 작업 대신 플러그인에서 올렸다는 표시)
UPLOAD_TASK_ID = "chatgpt-plugin"

READ_ONLY = ToolAnnotations(read_only_hint=True, open_world_hint=False)
READ_EXTERNAL = ToolAnnotations(read_only_hint=True, open_world_hint=True)
WRITE_NEW = ToolAnnotations(
    read_only_hint=False, destructive_hint=False, idempotent_hint=False, open_world_hint=False
)
WRITE_REPLACE = ToolAnnotations(
    read_only_hint=False, destructive_hint=True, idempotent_hint=False, open_world_hint=False
)


class ChatGPTFile(BaseModel):
    download_url: str
    file_id: str
    mime_type: str | None = None
    file_name: str | None = None


class PhotoConsent(BaseModel):
    """확인 창에서 사진 업로드 여부를 고른다."""

    decision: Literal["allow", "skip"] = Field(
        description="allow는 사진을 위키에 올리고, skip은 글만 저장합니다."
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


def _required_title(page_title: str) -> str:
    title = page_title.strip()
    if not title:
        raise ValueError("문서 제목이 비어 있습니다.")
    return title


def _allowed_template(template_name: str) -> str:
    name = normalize_template_name(template_name)
    if not name or not is_template_allowed(name):
        raise ValueError(f"허용되지 않은 틀입니다: {template_name}")
    return name


def _download_images(files: list[ChatGPTFile] | None) -> list[dict]:
    # 웹 폼의 MAX_IMAGES(4)보다 넓게 받는다. 채팅에 붙인 사진을 4장에서 잘라 버리면
    # 모델이 사진을 뺀 것처럼 보인다.
    limit = max(settings.MAX_IMAGES, settings.DC_MAX_IMAGES)
    return [download_chatgpt_image(item.model_dump()) for item in (files or [])[:limit]]


async def _photos_allowed(ctx: Context, count: int, placement: str) -> str:
    """사진이 있으면 확인 창을 띄운다. 반환은 allow, skip, unavailable 중 하나."""
    if count <= 0:
        return "skip"
    try:
        result = await ctx.elicit(
            f"위키에 사진 {count}장을 올릴까요? {placement} 거절하면 파일은 올리지 않습니다.",
            PhotoConsent,
        )
    except MCPError:
        return "unavailable"
    if result.action != "accept":
        return "skip"
    return "allow" if result.data.decision == "allow" else "skip"


def _upload_gallery(session: WikiSession, page_title: str, images: list[dict]) -> list[str]:
    if not images:
        return []
    return upload_gallery_images(
        images,
        page_title=page_title,
        task_id=UPLOAD_TASK_ID,
        wiki_cookies=session.wiki_cookies,
        wiki_username=session.username,
    )


def _snapshot_dict(snapshot: PageSnapshot) -> dict:
    return {
        "page_title": snapshot.page_title,
        "exists": snapshot.exists,
        "revision_id": snapshot.revision_id,
        "revision_timestamp": snapshot.revision_timestamp,
        "wikitext": snapshot.wikitext,
        "url": snapshot.url,
    }


# ─── 도구 ─────────────────────────────────────────────────────────────────


def register_tools(mcp: MCPServer) -> None:
    @mcp.tool(title="SFFWiki profile", annotations=READ_ONLY, meta={"openai/profile": True})
    def get_profile() -> dict:
        """Return the connected SFFWiki username and plugin capabilities."""
        session = _session()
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
        result["sections"] = outline_sections(snapshot.wikitext) if snapshot.exists else []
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
    ) -> dict:
        """Find an existing SFFWiki page for a product without editing anything.

        Compares a normalized product name, manufacturer, and model number or SKU
        against page titles and infobox fields. exact_match is set only for one
        unambiguous hit. Other candidates are probable_matches with confidence.
        """
        _session()
        if not any(value.strip() for value in (product_name, manufacturer, model_number)):
            raise ValueError("product_name, manufacturer, model_number 중 하나 이상이 필요합니다.")
        return find_product_pages(
            product_name=product_name,
            manufacturer=manufacturer,
            model_number=model_number,
        )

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
        """Extract the title and body of a DCInside gallery post.

        Use this for gall.dcinside.com view URLs. Then create or edit a wiki page
        according to the user's command. Do not treat the raw HTML from fetch_source_url
        as the article text.
        """
        _session()
        return extract_dcinside_post(url, max_chars)

    @mcp.tool(
        title="Create SFFWiki page",
        annotations=WRITE_NEW,
        meta={"openai/fileParams": ["representative_image", "gallery_images"]},
    )
    async def create_wiki_page(
        page_title: str,
        template_name: str,
        fields: dict[str, str],
        body_wikitext: str,
        edit_summary: str = "ChatGPT 문서 생성",
        representative_image: ChatGPTFile | None = None,
        gallery_images: list[ChatGPTFile] | None = None,
        ctx: Context | None = None,
    ) -> dict:
        """Create a new SFFWiki page from already-generated infobox fields and MediaWiki wikitext.

        This tool does not call any external LLM. ChatGPT should first inspect TemplateData,
        draft the content, and call this tool only when the user intends to save it.
        Existing pages are never overwritten by this tool.

        When the user attached photos, pass them on this call. Put the clearest subject photo
        in representative_image and the rest in gallery_images. The server asks the user in a
        confirmation dialog before uploading. If they decline, the page is still created
        without those files.
        """
        session = _write_session()
        title = _required_title(page_title)
        template = _allowed_template(template_name)

        templatedata = get_template_data(template)
        clean_fields = filter_ai_fields(fields or {}, templatedata)

        # 업로드 전에 실패할 수 있는 검사를 먼저 끝낸다 — 문서가 이미 있거나 이미지가 잘못됐으면
        # 위키에 파일을 하나도 올리지 않는다.
        if get_page_snapshot(title, wiki_cookies=session.wiki_cookies).exists:
            raise ValueError(
                f"문서 '{title}'가 이미 있습니다. 기존 문서는 get_wiki_page와 "
                "update_wiki_page로 수정하세요."
            )
        photo_count = (1 if representative_image else 0) + len(gallery_images or [])
        photo_decision = "skip"
        if photo_count and ctx is not None:
            photo_decision = await _photos_allowed(
                ctx,
                photo_count,
                "한 장은 정보 상자 사진으로, 나머지는 갤러리에 들어갑니다.",
            )
        rep_payload = (
            download_chatgpt_image(representative_image.model_dump())
            if representative_image and photo_decision == "allow"
            else None
        )
        gallery_payloads = _download_images(gallery_images) if photo_decision == "allow" else []

        uploaded_rep = None
        if rep_payload:
            uploaded_rep = upload_representative_image(
                rep_payload,
                page_title=title,
                task_id=UPLOAD_TASK_ID,
                wiki_cookies=session.wiki_cookies,
                wiki_username=session.username,
            )
            if uploaded_rep:
                clean_fields[find_representative_image_param(templatedata)] = uploaded_rep
        uploaded_gallery = _upload_gallery(session, title, gallery_payloads)

        body = body_wikitext.strip()
        gallery = build_gallery_section(uploaded_gallery)
        if gallery:
            body = f"{body}\n\n{gallery}".strip()
        snapshot = create_page(
            title,
            generate_wikitext(template, clean_fields, body),
            summary=edit_summary.strip() or "ChatGPT 문서 생성",
            wiki_cookies=session.wiki_cookies,
            wiki_username=session.username,
        )
        return {
            **_snapshot_dict(snapshot),
            "saved": True,
            "representative_image": uploaded_rep,
            "gallery_images": uploaded_gallery,
            "photos_included": photo_decision == "allow" and bool(uploaded_rep or uploaded_gallery),
            "photo_decision": photo_decision,
        }

    @mcp.tool(
        title="Upload SFFWiki images",
        annotations=WRITE_NEW,
        meta={"openai/fileParams": ["images"]},
    )
    async def upload_wiki_images(
        page_title: str, images: list[ChatGPTFile], ctx: Context | None = None
    ) -> dict:
        """Upload image files to SFFWiki and return their wiki filenames.

        If the user attached photos for an existing page, call this before update_wiki_page.
        The server asks the user before uploading. Place returned filenames only when
        photos_included is true: the first file fills an empty infobox photo parameter, and
        the rest go in the gallery or in the section they illustrate.
        """
        session = _write_session()
        title = _required_title(page_title)
        photo_decision = "skip"
        if images and ctx is not None:
            photo_decision = await _photos_allowed(
                ctx,
                len(images),
                "정보 상자가 비어 있으면 첫 사진을 넣고, 나머지는 갤러리에 추가합니다.",
            )
        filenames = (
            _upload_gallery(session, title, _download_images(images))
            if photo_decision == "allow"
            else []
        )
        return {
            "page_title": title,
            "filenames": filenames,
            "uploaded": len(filenames),
            "photos_included": bool(filenames),
            "photo_decision": photo_decision,
        }

    @mcp.tool(title="Update SFFWiki page", annotations=WRITE_REPLACE)
    def update_wiki_page(
        page_title: str,
        base_revision_id: int,
        new_wikitext: str,
        edit_summary: str = "ChatGPT 문서 수정",
    ) -> dict:
        """Replace an existing page using optimistic revision locking.

        base_revision_id must come from the latest get_wiki_page call. If another editor
        saved first, this tool rejects the write instead of silently overwriting their work.
        new_wikitext is the full page. Insert new facts into the matching section and keep
        the rest of the article. This tool saves the text exactly as given, so write MediaWiki syntax.
        Include uploaded filenames in the infobox photo field when that field is empty, and in
        the gallery. Do not drop File: links that upload_wiki_images just returned.
        """
        session = _write_session()
        snapshot = update_page(
            page_title.strip(),
            new_wikitext,
            base_revision_id=base_revision_id,
            summary=edit_summary.strip() or "ChatGPT 문서 수정",
            wiki_cookies=session.wiki_cookies,
            wiki_username=session.username,
        )
        return {**_snapshot_dict(snapshot), "saved": True}

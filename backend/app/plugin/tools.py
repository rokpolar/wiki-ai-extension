"""MCP tools exposed to ChatGPT for SFFWiki document work."""

from __future__ import annotations

from typing import Any

from bs4 import BeautifulSoup
from mcp.server import MCPServer
from mcp.server.auth.middleware.auth_context import get_access_token
from mcp.types import ToolAnnotations
from pydantic import BaseModel

from app.content.template_fields import filter_ai_fields
from app.content.wikitext import (
    build_gallery_section,
    generate_wikitext,
    list_templates,
    outline_sections,
)
from app.core.config import settings
from app.core.errors import ApiError
from app.integrations.dcinside import DcClient, parse_dc_post, parse_dc_url
from app.integrations.http import FetchError, fetch
from app.integrations.mediawiki import (
    find_representative_image_param,
    get_template_data,
    list_page_titles,
    upload_gallery_images,
    upload_representative_image,
)
from app.plugin.auth_provider import (
    READ_SCOPE,
    WRITE_SCOPE,
    WikiSessionRejected,
    live_wiki_groups,
    provider,
)
from app.plugin.wiki import create_page, download_chatgpt_image, get_page_snapshot, update_page
from app.services import rate_limit
from app.services.auth import is_admin
from app.services.templates import (
    is_template_allowed,
    list_templates_for_ui,
    normalize_template_name,
)


class ChatGPTFile(BaseModel):
    download_url: str
    file_id: str
    mime_type: str | None = None
    file_name: str | None = None


class WikiSession(BaseModel):
    username: str
    wiki_cookies: dict[str, Any]
    is_admin: bool = False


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


def extract_dcinside_post(url: str, max_chars: int = 30000) -> dict:
    """디시인사이드 글 URL에서 제목과 본문을 추출한다."""
    parts = parse_dc_url(url.strip())
    html = DcClient().get_html(parts.canonical_url)
    post = parse_dc_post(html, parts)
    cap = max(1000, min(max_chars, 60000))
    body = post.body_text
    return {
        "source_url": post.source_url,
        "title": post.title,
        "body_text": body[:cap],
        "truncated": len(body) > cap,
        "gallery_name": post.gallery_name,
        "posted_at": post.posted_at,
        "image_count": len(post.images),
    }


def _snapshot_dict(snapshot) -> dict:
    return {
        "page_title": snapshot.page_title,
        "exists": snapshot.exists,
        "revision_id": snapshot.revision_id,
        "revision_timestamp": snapshot.revision_timestamp,
        "wikitext": snapshot.wikitext,
        "url": snapshot.url,
    }


def register_tools(mcp: MCPServer) -> None:
    @mcp.tool(
        title="SFFWiki profile",
        annotations=ToolAnnotations(read_only_hint=True, open_world_hint=False),
        meta={"openai/profile": True},
    )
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

    @mcp.tool(
        title="List SFFWiki templates",
        annotations=ToolAnnotations(read_only_hint=True, open_world_hint=False),
    )
    def list_wiki_templates(prefix: str = "", limit: int = 50) -> dict:
        """List allowed SFFWiki templates and TemplateData summaries."""
        _session()
        prefix_fold = prefix.strip().casefold()
        templates = list_templates_for_ui()
        if prefix_fold:
            templates = [t for t in templates if t["name"].casefold().startswith(prefix_fold)]
        return {"templates": templates[: max(1, min(limit, 100))]}

    @mcp.tool(
        title="Get SFFWiki template schema",
        annotations=ToolAnnotations(read_only_hint=True, open_world_hint=False),
    )
    def get_wiki_template(template_name: str) -> dict:
        """Return MediaWiki TemplateData for one template so ChatGPT can fill its infobox fields."""
        _session()
        name = normalize_template_name(template_name)
        if not name or not is_template_allowed(name):
            raise ValueError(f"허용되지 않은 틀입니다: {template_name}")
        data = get_template_data(name)
        return {"template_name": name, "templatedata": data or {}, "has_templatedata": bool(data)}

    @mcp.tool(
        title="Search SFFWiki pages",
        annotations=ToolAnnotations(read_only_hint=True, open_world_hint=False),
    )
    def search_wiki_pages(query: str = "", limit: int = 20) -> dict:
        """Search page titles on SFFWiki."""
        _session()
        return {"pages": list_page_titles(query.strip(), max(1, min(limit, 50)))}

    @mcp.tool(
        title="Read SFFWiki page",
        annotations=ToolAnnotations(read_only_hint=True, open_world_hint=False),
    )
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

    @mcp.tool(
        title="Fetch source URL",
        annotations=ToolAnnotations(read_only_hint=True, open_world_hint=True),
    )
    def fetch_source_url(url: str, max_chars: int = 30000) -> dict:
        """Fetch a public HTTP(S) page with SSRF protection and return readable text for article sourcing."""
        _session()
        result = fetch(url.strip())
        if result.status < 200 or result.status >= 300:
            raise FetchError("FETCH_HTTP_ERROR", f"원문 요청 실패: HTTP {result.status}")
        soup = BeautifulSoup(result.text, "html.parser")
        for node in soup(["script", "style", "noscript", "svg"]):
            node.decompose()
        title = soup.title.get_text(" ", strip=True) if soup.title else ""
        text = "\n".join(line.strip() for line in soup.get_text("\n").splitlines() if line.strip())
        cap = max(1000, min(max_chars, 60000))
        return {
            "requested_url": url,
            "final_url": result.url,
            "title": title,
            "text": text[:cap],
            "truncated": len(text) > cap,
        }

    @mcp.tool(
        title="Read DCInside post",
        annotations=ToolAnnotations(read_only_hint=True, open_world_hint=True),
    )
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
        annotations=ToolAnnotations(
            read_only_hint=False,
            destructive_hint=False,
            idempotent_hint=False,
            open_world_hint=False,
        ),
        meta={"openai/fileParams": ["representative_image", "gallery_images"]},
    )
    def create_wiki_page(
        page_title: str,
        template_name: str,
        fields: dict[str, str],
        body_wikitext: str,
        edit_summary: str = "ChatGPT 문서 생성",
        representative_image: ChatGPTFile | None = None,
        gallery_images: list[ChatGPTFile] | None = None,
    ) -> dict:
        """Create a new SFFWiki page from already-generated infobox fields and MediaWiki wikitext.

        This tool does not call any external LLM. ChatGPT should first inspect TemplateData,
        draft the content, and call this tool only when the user intends to save it.
        Existing pages are never overwritten by this tool.
        """
        session = _write_session()
        title = page_title.strip()
        template = normalize_template_name(template_name)
        if not title:
            raise ValueError("문서 제목이 비어 있습니다.")
        if not template or not is_template_allowed(template):
            raise ValueError(f"허용되지 않은 틀입니다: {template_name}")

        templatedata = get_template_data(template)
        clean_fields = filter_ai_fields(fields or {}, templatedata)

        # 업로드 전에 실패할 수 있는 검사를 먼저 끝낸다 — 문서가 이미 있거나 이미지가 잘못됐으면
        # 위키에 파일을 하나도 올리지 않는다.
        if get_page_snapshot(title, wiki_cookies=session.wiki_cookies).exists:
            raise ValueError(
                f"문서 '{title}'가 이미 있습니다. 기존 문서는 get_wiki_page와 "
                "update_wiki_page로 수정하세요."
            )
        rep_payload = (
            download_chatgpt_image(representative_image.model_dump())
            if representative_image
            else None
        )
        gallery_payloads = [
            download_chatgpt_image(item.model_dump())
            for item in (gallery_images or [])[: settings.MAX_IMAGES]
        ]

        uploaded_rep = None
        if rep_payload:
            uploaded_rep = upload_representative_image(
                rep_payload,
                page_title=title,
                task_id="chatgpt-plugin",
                wiki_cookies=session.wiki_cookies,
                wiki_username=session.username,
            )
            if uploaded_rep:
                clean_fields[find_representative_image_param(templatedata)] = uploaded_rep

        uploaded_gallery: list[str] = []
        if gallery_payloads:
            uploaded_gallery = upload_gallery_images(
                gallery_payloads,
                page_title=title,
                task_id="chatgpt-plugin",
                wiki_cookies=session.wiki_cookies,
                wiki_username=session.username,
            )

        body = body_wikitext.strip()
        gallery = build_gallery_section(uploaded_gallery)
        if gallery:
            body = f"{body}\n\n{gallery}".strip()
        wikitext = generate_wikitext(template, clean_fields, body)
        snapshot = create_page(
            title,
            wikitext,
            summary=edit_summary.strip() or "ChatGPT 문서 생성",
            wiki_cookies=session.wiki_cookies,
            wiki_username=session.username,
        )
        result = _snapshot_dict(snapshot)
        result.update(
            {
                "saved": True,
                "representative_image": uploaded_rep,
                "gallery_images": uploaded_gallery,
            }
        )
        return result

    @mcp.tool(
        title="Upload SFFWiki images",
        annotations=ToolAnnotations(
            read_only_hint=False,
            destructive_hint=False,
            idempotent_hint=False,
            open_world_hint=False,
        ),
        meta={"openai/fileParams": ["images"]},
    )
    def upload_wiki_images(page_title: str, images: list[ChatGPTFile]) -> dict:
        """Upload image files to SFFWiki and return their wiki filenames.

        Use this for edits that need new files. After upload, call get_wiki_page again and
        place the returned filenames into the infobox, gallery, or body with update_wiki_page.
        """
        session = _write_session()
        title = page_title.strip()
        if not title:
            raise ValueError("문서 제목이 비어 있습니다.")
        limited = images[: settings.MAX_IMAGES]
        image_payloads = [download_chatgpt_image(item.model_dump()) for item in limited]
        filenames = upload_gallery_images(
            image_payloads,
            page_title=title,
            task_id="chatgpt-plugin",
            wiki_cookies=session.wiki_cookies,
            wiki_username=session.username,
        )
        return {"page_title": title, "filenames": filenames, "uploaded": len(filenames)}

    @mcp.tool(
        title="Update SFFWiki page",
        annotations=ToolAnnotations(
            read_only_hint=False,
            destructive_hint=True,
            idempotent_hint=False,
            open_world_hint=False,
        ),
    )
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

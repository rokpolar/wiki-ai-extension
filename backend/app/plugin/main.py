"""ASGI entrypoint for the SFFWiki ChatGPT MCP plugin."""

from __future__ import annotations

from mcp.server import MCPServer
from mcp.server.auth.middleware.bearer_auth import RequireAuthMiddleware
from mcp.server.auth.settings import AuthSettings, ClientRegistrationOptions

from app.core.config import settings
from app.core.versions import SERVER_VERSION
from app.plugin.auth_provider import READ_SCOPE, SCOPES, provider
from app.plugin.client_registration import RegistrationLimitMiddleware
from app.plugin.login import register_login_routes
from app.plugin.request_log import RequestLogMiddleware
from app.plugin.tools import register_tools
from app.policy.editorial import instructions_text

BASE_INSTRUCTIONS = """SFFWiki document tools. The server never calls an LLM; use the ChatGPT model to reason and write.
Never invent infobox facts or body sentences that are not supported by the user or a retrieved source.

Before creating a product page, call find_matching_product_page. Read the current page and official sources. A matching overall product title is the edit target even when its old infobox/body describes the wrong model: correct it under automation_policy rather than stopping for that mismatch. Probable fuzzy matches still need a concrete target. Never interpret an incomplete search as no_match. For a product URL, prefer fetch_product_source or
extract_product_for_template over fetch_source_url. Do not fill infobox fields from guesses.
bulk_extract_products only extracts; it never saves pages. Image URLs in those results are
candidates: validate image bytes and reuse rights before invoking an upload write tool.

Default document path:
- Use save_wiki_draft for both new articles and edits. Read get_wiki_draft to reuse saved hashes and publish_readiness.
- Complete a product's review with complete_product_draft (Preview is included). When automation_policy.automatic_edit_publication is true, automatically publish an existing page edit using publish_wiki_draft; the server records authorization from the configured account policy. New pages remain private drafts in this automation. Other publication requests use document consent.
- If approval_required is returned, let the user open approval_url as the same wiki account, then retry the exact Draft/hash. Never bypass consent with direct writes or a Boolean.
- A draft_reported result means private review completion, not publication. Only a confirmed wiki revision proves publication.
- Sharing a source alone does not authorize publication: find the target and prepare a private draft.
- get_single_product_workflow already returns account, automation_policy, editorial policy, schema and an optional checkpoint; do not repeat those reads without a reason. save_product_record includes normalization and validation. Keep hardware versions in one overall-model page, with separate version sections and sourced revisions records. Conflicting official specifications for the same version/conditions always require review.

Compatibility direct writes:
- create_wiki_page/update_wiki_page remain for explicitly requested direct writes and the authorized image-only workflow below. They are not alternative Draft publication tools.
- They do not update Draft/Work publication checkpoints. A direct edit changes the wiki revision and makes any pending Draft based on the old revision stale; do not report that Draft as published.

When editing, place new information where it belongs in the current article:
- Under the authorized replace_and_publish policy, rewrite the existing product article from official sources, correcting erroneous models and removing unsupported old material. This overrides the ordinary preservation instructions below. Always read the latest revision first.
- Read get_wiki_page sections. Put each new fact in the section whose heading matches the topic.
- Insert it beside related sentences. Keep the rest of that section and every section you were not asked to change.
- Do not paste the source as a new block at the bottom, and do not replace the page with only the new text.
- If no heading fits, add one new section before trailing sections such as 각주, 같이 보기, 외부 링크.
- Change an infobox field only when the source states that fact. Leave other fields, categories, and references as they are.
- The infobox photo parameter is not one of those facts. Photos the user attached, or photos they asked to use, belong in the article.
If a revision conflict occurs, read the page again and re-apply the same placement.

Images:
- ChatGPT attachments can be used as one representative_image. Files already on the wiki go in existing_image_filename after check_wiki_file. Public image URLs go through register_external_image, then upload_image_candidate. Never put a URL or [[파일:...]] markup into an infobox photo field.
- Upload tools are write actions. ChatGPT applies host confirmation according to app permissions. The server does not require a second generic elicitation confirmation. Never invent a confirmed/consent flag.
- create_upload_preapproval is retired and creates no grant. Existing upload grants never bypass host confirmation. Publication preapproval is a separate bounded feature for new pages.
- Only external candidates with rights_status=verified may upload. Supply reuse_basis_type, license_name, license_url, attribution_text, rights_holder and image-specific published evidence. Attribution/source links do not grant permission. Unknown/NC rights remain needs_review; review_image_candidate_rights optionally collects missing structured rights information. Verified uploads never depend on elicitation support.
- A verified external upload must have provenance_status=written. Its canonical attribution lives on File:<filename>, not only in the product article. provenance_write_failed is partial failure; do not insert that file automatically.
- For an existing page: check_wiki_file, get_wiki_page for latest revision, then update_wiki_page with representative_image_filename and template_name. This inserts only into an empty photo field and verifies the final file/reference. Reread with get_wiki_page to confirm.
- source_blocked is distinct from rights_review_required. Never bypass 403/468, CAPTCHA or bot protection. Try a manufacturer press URL, publicly accessible identical original, licensed third-party photo, user attachment or verified existing wiki file.
- register_external_image needs product_id, the source page, why the image shows this exact product and revision, the rights holder, and the reuse basis. "It is on the official site" is not a reuse basis.
- For existing pages, use a filename only when photos_included is true and status is verified. Fill the infobox photo field only when it is empty.
- Do not replace an infobox photo that already has a file unless the user asked to change it.
- Omit a photo when the user said to leave it out, or when it is clearly unrelated (a chat screenshot, a UI capture, or another product).
"""

INSTRUCTIONS = BASE_INSTRUCTIONS + "\n" + instructions_text()

auth = AuthSettings(
    # 문자열로 넘긴다. AnyHttpUrl(...)을 먼저 만들면 pydantic이 경로 없는 URL 끝에 "/"를 붙여
    # issuer가 "https://sffwiki.org/"가 된다. AuthSettings·OAuthMetadata는 빈 경로를 보존하므로
    # 문자열이면 issuer·authorization_servers가 설정값("https://sffwiki.org")과 정확히 같아진다.
    issuer_url=settings.plugin_public_url,
    resource_server_url=settings.plugin_resource_url,
    required_scopes=SCOPES,
    client_registration_options=ClientRegistrationOptions(
        enabled=True,
        valid_scopes=SCOPES,
        default_scopes=SCOPES,
    ),
)

mcp = MCPServer(
    "SFFWiki",
    title="SFFWiki",
    description="Create and edit SFFWiki pages with the model already running in ChatGPT.",
    version=SERVER_VERSION,
    instructions=INSTRUCTIONS,
    auth=auth,
    auth_server_provider=provider,
)
register_tools(mcp)
register_login_routes(mcp)


def _require_read_scope_only(starlette_app) -> None:
    """/mcp 전송 계층에서는 wiki:read만 요구한다.

    mcp 2.0.1은 required_scopes 하나로 (1) /mcp의 모든 요청에 요구할 scope와 (2) 보호 리소스
    메타데이터의 scopes_supported를 함께 정한다. read·write를 모두 광고하되 읽기 전용 토큰도
    읽기 도구를 쓸 수 있도록, /mcp 인증 미들웨어만 wiki:read로 낮춘다. 쓰기 도구는
    tools._write_session()이 wiki:write를 직접 확인한다.
    """
    for route in starlette_app.routes:
        if getattr(route, "path", None) == "/mcp" and isinstance(
            getattr(route, "endpoint", None), RequireAuthMiddleware
        ):
            route.endpoint.required_scopes = [READ_SCOPE]
            return
    raise RuntimeError("/mcp 인증 미들웨어를 찾지 못했습니다 (mcp 버전 변경 확인 필요).")


def create_app():
    """ASGI 앱을 만든다. 호출할 때마다 새 MCP 세션 매니저(수명 주기)를 가진 앱이 생긴다."""
    # 세션 스트림이어야 도구 실행 중에 elicitation 확인 창을 띄우고 답을 받을 수 있다.
    # JSON 한 번으로 끝나는 stateless 모드에는 그 왕복 채널이 없다. 워커는 1개여야 세션이 유지된다.
    starlette_app = mcp.streamable_http_app(
        streamable_http_path="/mcp",
        json_response=False,
        stateless_http=False,
        host="0.0.0.0",
    )
    _require_read_scope_only(starlette_app)
    starlette_app.add_middleware(RegistrationLimitMiddleware)
    # 마지막에 추가한 미들웨어가 가장 바깥이다 — 등록 제한 응답까지 요청 로그에 남는다
    starlette_app.add_middleware(RequestLogMiddleware)
    return starlette_app


app = create_app()

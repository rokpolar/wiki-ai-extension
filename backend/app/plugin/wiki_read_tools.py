"""Wiki read operations only."""

from __future__ import annotations

from app.integrations.mediawiki.errors import WikiApiError, WikiUnavailableError
from app.integrations.mediawiki.fileinfo import read_file_pages
from app.plugin import tools as adapter

FIND_MAX_ITEMS = 20
AUDIT_MAX_PAGES = 50
_FIND_FIELDS = ("product_name", "manufacturer", "model_number")


def _find_one(item):
    """Keep one row small: the caller opens a page only after seeing a likely match."""
    query = {key: str(item.get(key) or "").strip() for key in _FIND_FIELDS}
    if not any(query.values()):
        return dict(query, success=False, error_code="product_identity_required")
    try:
        found = adapter.find_product_pages(**query, aliases=item.get("aliases"))
    except (adapter.ApiError, adapter.WikiApiError, ValueError) as exc:
        return dict(query, success=False, error_code=type(exc).__name__)
    return dict(
        query,
        success=True,
        match_status=found["match_status"],
        search_complete=found["search_complete"],
        exact_match=found["exact_match"],
        probable_titles=[row["page_title"] for row in found["probable_matches"][:3]],
    )


def _file_rights(filename):
    """Rights evidence is extra detail, so a failed read never changes file verification."""
    try:
        return read_file_pages([filename])[filename]["rights_evidence"]
    except (WikiApiError, WikiUnavailableError):
        return {"status": "not_checked"}


def register_tools(mcp):
    @mcp.tool(title="Read current wiki product facts", annotations=adapter.READ_ONLY)
    def get_wiki_product(page_title: str, category: str) -> dict:
        """Read current infobox/specification facts. Audit Records never override wiki edits."""
        from app.products.schema import CATEGORIES
        from app.products.wiki_record import read

        if category not in CATEGORIES:
            raise ValueError("invalid_category")
        session = adapter._session()
        snapshot = adapter.get_page_snapshot(page_title, wiki_cookies=session.wiki_cookies)
        return read(snapshot, {"category": category})

    @mcp.tool(title="List SFFWiki templates", annotations=adapter.READ_ONLY)
    def list_wiki_templates(prefix: str = "", limit: int = 50) -> dict:
        """List allowed SFFWiki templates and TemplateData summaries."""
        adapter._session()
        prefix_fold = prefix.strip().casefold()
        templates = adapter.list_templates_for_ui()
        if prefix_fold:
            templates = [t for t in templates if t["name"].casefold().startswith(prefix_fold)]
        return {"templates": templates[: adapter._clamp(limit, 1, 100)]}

    @mcp.tool(title="Get SFFWiki template schema", annotations=adapter.READ_ONLY)
    def get_wiki_template(template_name: str) -> dict:
        """Return MediaWiki TemplateData for one template so ChatGPT can fill its infobox fields."""
        adapter._session()
        name = adapter._allowed_template(template_name)
        data = adapter.get_template_data(name)
        return {"template_name": name, "templatedata": data or {}, "has_templatedata": bool(data)}

    @mcp.tool(title="Search SFFWiki pages", annotations=adapter.READ_ONLY)
    def search_wiki_pages(query: str = "", limit: int = 20) -> dict:
        """Search page titles on SFFWiki."""
        adapter._session()
        return {"pages": adapter.list_page_titles(query.strip(), adapter._clamp(limit, 1, 50))}

    @mcp.tool(title="Read SFFWiki page", annotations=adapter.READ_ONLY)
    def get_wiki_page(page_title: str) -> dict:
        """Read the current full wikitext, revision ID, and section outline.

        Always call this before editing. Use sections to choose where new facts belong
        instead of appending them at the end of the page.
        """
        session = adapter._session()
        snapshot = adapter.get_page_snapshot(page_title.strip(), wiki_cookies=session.wiki_cookies)
        result = adapter._snapshot_dict(snapshot)
        result["page_id"] = snapshot.page_id
        result["namespace"] = snapshot.namespace
        result["top_level_templates"] = (
            adapter.list_templates(snapshot.wikitext)[:10] if snapshot.exists else []
        )
        result["sections"] = (
            adapter.section_spans(snapshot.wikitext, snapshot.revision_id)
            if snapshot.exists
            else []
        )
        return result

    @mcp.tool(title="Find matching product page", annotations=adapter.READ_ONLY)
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
        session = adapter._session()
        if not any(value.strip() for value in (product_name, manufacturer, model_number)):
            raise ValueError("product_name, manufacturer, model_number 중 하나 이상이 필요합니다.")
        result = adapter.find_product_pages(
            product_name=product_name,
            manufacturer=manufacturer,
            model_number=model_number,
            aliases=aliases,
        )
        principal = adapter._draft_principal(session)
        result["automation_policy"] = adapter.automation.policy(principal)
        exact = result.get("exact_match")
        if exact and exact.get("title_identity_match") and adapter.automation.enabled(principal):
            exact["auto_edit_allowed"] = True
            exact["edit_action"] = (
                "replace existing content with officially sourced facts, then publish after validation"
            )
        return result

    @mcp.tool(title="Find matching product pages", annotations=adapter.READ_ONLY)
    def find_matching_product_pages(products: list[dict]) -> dict:
        """Check up to 20 products for existing SFFWiki pages in one call. Nothing is edited.

        Each item takes product_name, manufacturer, model_number and aliases. Use this
        for a list of products instead of repeated title searches. One failed lookup
        does not stop the rest, and an incomplete search is not proof of no match.
        """
        adapter._session()
        if len(products) > FIND_MAX_ITEMS:
            raise ValueError(f"한 번에 {FIND_MAX_ITEMS}개까지 확인할 수 있습니다.")
        return {"items": [_find_one(item) for item in products]}

    @mcp.tool(title="Check SFFWiki file", annotations=adapter.READ_ONLY)
    def check_wiki_file(filename: str) -> dict:
        """Check that a file already exists on SFFWiki with real image data.

        Pass the file name only. Returns status verified with size, MIME, and URLs,
        or failed with verification_failed or invalid_file_name.
        """
        adapter._session()
        result = {"source": "wiki_file", **adapter.verify_wiki_file(filename)}
        if result.get("status") == "verified":
            result["rights_evidence"] = _file_rights(result.get("filename") or filename)
        return result

    @mcp.tool(title="Audit SFFWiki pages", annotations=adapter.READ_ONLY)
    def audit_wiki_pages(
        category: str = "", titles: list[str] | None = None, limit: int = 20, offset: int = 0
    ) -> dict:
        """Audit existing main-namespace pages for quality problems. Nothing is written.

        Give titles, a schema category such as psu, or neither to page through all
        pages; limit is at most 50. Each page reports ok, issue, not_applicable or
        not_checked per check. not_checked means the check could not run, not that
        the page is fine. Findings are evidence for review, never approval to edit.
        """
        from app.audit import report
        from app.audit.run import audit

        adapter._session()
        count = adapter._clamp(limit, 1, AUDIT_MAX_PAGES)
        if titles and len(titles) > AUDIT_MAX_PAGES:
            raise ValueError(f"한 번에 {AUDIT_MAX_PAGES}개까지 검사할 수 있습니다.")
        pages, issues = audit(titles, category=category, offset=max(offset, 0), limit=count)
        return report.build(
            pages,
            issues,
            scope={"category": category, "titles": titles or [], "offset": offset, "limit": count},
        )

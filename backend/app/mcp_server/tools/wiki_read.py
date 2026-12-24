"""Wiki read operations only."""

from __future__ import annotations

from typing import Literal

from app.audit import report
from app.audit.run import audit
from app.core.jsonutil import clamp as _clamp
from app.core.titles import is_review_title
from app.drafts import automation
from app.integrations.mediawiki import get_template_data, list_page_titles
from app.integrations.mediawiki.errors import WikiApiError, WikiUnavailableError
from app.integrations.mediawiki.fileinfo import read_file_pages, verify_wiki_file
from app.integrations.mediawiki.revisions import get_page_snapshot
from app.mcp_server import context
from app.products.catalog import catalog as product_catalog
from app.products.catalog import category_statistics
from app.products.catalog import search as catalog_search
from app.products.infobox import category_for_template
from app.products.schema import CATEGORIES
from app.products.search import find_product_pages
from app.products.templates import list_templates_for_ui
from app.products.wiki_inputs import allowed_template as _allowed_template
from app.products.wiki_record import read
from app.wikitext.patches import section_spans
from app.wikitext.wikitext import list_templates

FIND_MAX_ITEMS = 20
AUDIT_MAX_PAGES = 50
_FIND_FIELDS = ("product_name", "manufacturer", "model_number")


def _row_input(item):
    """Validate one batch row on its own; a bad row never stops the others."""
    if not isinstance(item, dict):
        return None, None
    if any(item.get(key) is not None and not isinstance(item[key], str) for key in _FIND_FIELDS):
        return None, None
    aliases = item.get("aliases")
    if aliases is not None and (
        not isinstance(aliases, list) or any(not isinstance(alias, str) for alias in aliases)
    ):
        return None, None
    return {key: (item.get(key) or "").strip() for key in _FIND_FIELDS}, aliases or []


def _auto_edit_allowed(found, exact, principal):
    """Only a complete search with one confirmed, conflict-free page may be edited directly."""
    return bool(
        exact
        and automation.enabled(principal)
        and found["search_complete"]
        and found["match_status"] == "candidate_found"
        and exact.get("title_identity_match")
        and not exact.get("body_identity_conflict")
    )


def _find_one(item, principal):
    """Keep one row small: the caller opens a page only after seeing a likely match."""
    query, aliases = _row_input(item)
    if query is None:
        return dict(success=False, error_code="invalid_product_input")
    if not any(query.values()):
        return dict(query, success=False, error_code="product_identity_required")
    try:
        found = find_product_pages(**query, aliases=aliases)
    except Exception as exc:  # one row's lookup failure must not end the batch
        return dict(query, success=False, error_code=type(exc).__name__)
    exact = dict(found["exact_match"]) if found["exact_match"] else None
    if exact and _auto_edit_allowed(found, exact, principal):
        exact["auto_edit_allowed"] = True
        exact["edit_action"] = (
            "update the existing article with officially sourced facts, then publish after validation"
        )
    return dict(
        query,
        success=True,
        match_status=found["match_status"],
        search_complete=found["search_complete"],
        exact_match=exact,
        probable_titles=[row["page_title"] for row in found["probable_matches"][:3]],
    )


def _file_rights(filename):
    """Rights evidence is extra detail, so a failed read never changes file verification."""
    try:
        return read_file_pages([filename])[filename]["rights_evidence"]
    except (WikiApiError, WikiUnavailableError):
        return {"status": "not_checked"}


def register_tools(mcp):
    @mcp.tool(title="List SFFWiki templates", annotations=context.READ_ONLY)
    def list_wiki_templates(prefix: str = "", limit: int = 50) -> dict:
        """List allowed SFFWiki templates and TemplateData summaries."""
        context._session()
        prefix_fold = prefix.strip().casefold()
        templates = list_templates_for_ui()
        if prefix_fold:
            templates = [t for t in templates if t["name"].casefold().startswith(prefix_fold)]
        return {"templates": templates[: _clamp(limit, 1, 100)]}

    @mcp.tool(title="Get SFFWiki template schema", annotations=context.READ_ONLY)
    def get_wiki_template(template_name: str) -> dict:
        """Return MediaWiki TemplateData for one template so an MCP client can fill its infobox fields."""
        context._session()
        name = _allowed_template(template_name)
        data = get_template_data(name)
        return {"template_name": name, "templatedata": data or {}, "has_templatedata": bool(data)}

    @mcp.tool(title="Search SFFWiki pages", annotations=context.READ_ONLY)
    def search_wiki_pages(
        query: str = "",
        limit: int = 20,
        category: str = "",
        manufacturer: str = "",
        created_from: str = "",
        created_to: str = "",
        updated_from: str = "",
        updated_to: str = "",
        sort: Literal["", "title", "created_at", "updated_at"] = "",
        descending: bool = False,
        cursor: str = "",
    ) -> dict:
        """Search page titles on SFFWiki.

        With only query and limit, this searches every page title as before and returns
        pages. Any other argument searches product pages only (pages carrying a product
        infobox; no redirects or review subpages) and also returns results with category,
        created_at (first creation) and updated_at (last edit), total, next_cursor and
        complete. manufacturer matches the start of the title. Dates are YYYY-MM-DD (a
        to-date includes that day) or ISO 8601 UTC. Pass next_cursor back unchanged, with
        the same filters, for the next page. created_at is null when the creation log does
        not have the page; such pages never match a creation-date bound.
        """
        context._session()
        count = _clamp(limit, 1, 50)
        filtered = any(
            (category, manufacturer, created_from, created_to, updated_from, updated_to, sort)
        ) or bool(cursor or descending)
        if not filtered:
            return {"pages": list_page_titles(query.strip(), count)}
        pages, _read_at = product_catalog()
        found = catalog_search(
            pages,
            query=query,
            category=category.strip(),
            manufacturer=manufacturer,
            created_from=created_from,
            created_to=created_to,
            updated_from=updated_from,
            updated_to=updated_to,
            sort=sort or "title",
            descending=descending,
            cursor=cursor,
            limit=count,
        )
        return {"pages": [row["title"] for row in found["results"]], **found}

    @mcp.tool(title="Get SFFWiki category statistics", annotations=context.READ_ONLY)
    def get_category_statistics(recent_days: int = 7) -> dict:
        """Count product pages per category without reading any page text.

        For each schema category: total_pages, how many were created and edited in the
        last recent_days (1 to 90), and the latest creation and edit times. Counts cover
        main-namespace pages carrying the category's infobox; redirects and review
        subpages are left out. created_at_unknown counts pages the creation log does not
        have (imported or moved pages). Results are at most five minutes old (as_of).
        """
        context._session()
        days = _clamp(recent_days, 1, 90)
        pages, read_at = product_catalog()
        return category_statistics(pages, recent_days=days, read_at=read_at)

    @mcp.tool(title="Read SFFWiki page", annotations=context.READ_ONLY)
    def get_wiki_page(page_title: str, include_product: bool = False, category: str = "") -> dict:
        """Read the current full wikitext, revision ID, and section outline.

        Always call this before editing. Use sections to choose where new facts belong
        instead of appending them at the end of the page. include_product adds current
        infobox/specification facts under product, using category or an inferred infobox
        category. Product extraction errors never discard the page text; product_error
        explains unavailable or invalid product data. Historical Records do not override it.
        """
        session = context._session()
        snapshot = get_page_snapshot(page_title.strip(), wiki_cookies=session.wiki_cookies)
        result = context._snapshot_dict(snapshot)
        result["page_id"] = snapshot.page_id
        result["namespace"] = snapshot.namespace
        result["top_level_templates"] = (
            list_templates(snapshot.wikitext)[:10] if snapshot.exists else []
        )
        result["sections"] = (
            section_spans(snapshot.wikitext, snapshot.revision_id) if snapshot.exists else []
        )
        if include_product and is_review_title(snapshot.page_title, namespace=snapshot.namespace):
            # People write reviews; reading one never yields product data.
            result["product_error"] = "review_page_human_only"
        elif include_product:
            try:
                selected_category = category.strip() or next(
                    (
                        found
                        for template in result["top_level_templates"]
                        if (found := category_for_template(template["name"]))
                    ),
                    "",
                )
                if selected_category not in CATEGORIES:
                    result["product_error"] = (
                        "invalid_category" if category.strip() else "product_infobox_not_found"
                    )
                else:
                    result["product"] = read(snapshot, {"category": selected_category})
            except (ValueError, KeyError, TypeError, AttributeError):
                result["product_error"] = "product_extraction_failed"
        return result

    @mcp.tool(title="Find matching product pages", annotations=context.READ_ONLY)
    def find_matching_product_pages(products: list[dict]) -> dict:
        """Check up to 20 products for existing SFFWiki pages in one call. Nothing is edited.

        Each item takes product_name, manufacturer, model_number and aliases. Use this
        for a list of products instead of repeated title searches. One failed lookup
        does not stop the rest, and an incomplete search is not proof of no match.
        """
        session = context._session()
        if len(products) > FIND_MAX_ITEMS:
            raise ValueError(f"한 번에 {FIND_MAX_ITEMS}개까지 확인할 수 있습니다.")
        principal = context._draft_principal(session)
        return {
            "items": [_find_one(item, principal) for item in products],
            "automation_policy": automation.policy(principal),
        }

    @mcp.tool(title="Check SFFWiki file", annotations=context.READ_ONLY)
    def check_wiki_file(filename: str) -> dict:
        """Check that a file already exists on SFFWiki with real image data.

        Pass the file name only. Returns status verified with size, MIME, and URLs,
        or failed with verification_failed or invalid_file_name.
        """
        context._session()
        result = {"source": "wiki_file", **verify_wiki_file(filename)}
        if result.get("status") == "verified":
            result["rights_evidence"] = _file_rights(result.get("filename") or filename)
        return result

    @mcp.tool(title="Audit SFFWiki pages", annotations=context.READ_ONLY)
    def audit_wiki_pages(
        category: str = "", titles: list[str] | None = None, limit: int = 20, offset: int = 0
    ) -> dict:
        """Audit existing main-namespace pages for quality problems. Nothing is written.

        Give titles, a schema category such as psu, or neither to page through all
        pages; limit is at most 50. Each page reports ok, issue, not_applicable or
        not_checked per check. not_checked means the check could not run, not that
        the page is fine. Findings are evidence for review, never approval to edit.
        """

        context._session()
        count = _clamp(limit, 1, AUDIT_MAX_PAGES)
        if titles and len(titles) > AUDIT_MAX_PAGES:
            raise ValueError(f"한 번에 {AUDIT_MAX_PAGES}개까지 검사할 수 있습니다.")
        pages, issues = audit(titles, category=category, offset=max(offset, 0), limit=count)
        return report.build(
            pages,
            issues,
            scope={"category": category, "titles": titles or [], "offset": offset, "limit": count},
        )

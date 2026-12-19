"""V2 read tools: search_wiki, get_wiki_page and get_wiki_template."""

from __future__ import annotations

from typing import Literal

from app.core.async_io import run_sync
from app.core.jsonutil import clamp
from app.integrations.mediawiki import get_template_data, get_templates_data, list_page_titles
from app.integrations.mediawiki.errors import WikiApiError
from app.integrations.mediawiki.uploads import template_image_param
from app.mcp_server import context
from app.products.catalog import catalog as product_catalog
from app.products.catalog import category_statistics
from app.products.catalog import search as catalog_search
from app.products.infobox import category_for_template
from app.products.schema import CATEGORIES
from app.products.wiki_inputs import allowed_template
from app.wiki.infobox_normalize import template_param_hints
from app.wiki.pages import HIDDEN_PARAMS, get_page_for_edit

_NO_PHOTO_PARAM_NOTE = (
    "이 틀에는 사진 칸이 없습니다. save_wiki_page(photo_filename=...)가 인포박스 아래에 "
    "섬네일로 넣습니다."
)


def _wiki_error(exc: WikiApiError) -> dict:
    return {
        "error_code": exc.code or "wiki_unavailable",
        "message": str(exc),
        "transient": exc.transient,
    }


def product_templates() -> list[dict]:
    names = [spec["template"] for spec in CATEGORIES.values()]
    data = get_templates_data(names)
    return [
        {
            "category": category,
            "template_name": spec["template"],
            "has_photo_param": template_image_param(data.get(spec["template"])) is not None,
        }
        for category, spec in CATEGORIES.items()
    ]


def template_detail(template_name: str) -> dict:
    name = allowed_template(template_name)
    data = get_template_data(name) or {}
    category = category_for_template(name)
    hints = template_param_hints(category) if category else {}
    params = {
        key: {
            **{k: v for k, v in spec.items() if v not in ("", [], None, False)},
            **hints.get(key, {}),
        }
        for key, spec in (data.get("params") or {}).items()
        if key not in HIDDEN_PARAMS
    }
    for key, hint in hints.items():
        if key not in params and key not in HIDDEN_PARAMS:
            params[key] = dict(hint)
    photo_param = template_image_param(data) if data else "사진"
    return {
        "template_name": name,
        "has_templatedata": bool(data),
        "description": data.get("description") or "",
        "param_order": [p for p in data.get("param_order") or list(params) if p in params],
        "params": params,
        "photo_param": photo_param,
        **({"photo_note": _NO_PHOTO_PARAM_NOTE} if photo_param is None else {}),
    }


def register_tools(mcp):
    @mcp.tool(title="Search SFFWiki", annotations=context.READ_ONLY)
    async def search_wiki(
        query: str = "",
        category: str = "",
        manufacturer: str = "",
        created_from: str = "",
        created_to: str = "",
        updated_from: str = "",
        updated_to: str = "",
        sort: Literal["", "title", "created_at", "updated_at"] = "",
        descending: bool = False,
        limit: int = 20,
        cursor: str = "",
        stats_only: bool = False,
        recent_days: int = 7,
    ) -> dict:
        """Search SFFWiki page titles. Pass only query for normal title and duplicate checks.

        Use the filters (category, manufacturer, created/updated dates, sort, cursor) only
        when the user explicitly asks for a list; they search product pages only and return
        category, created_at and updated_at with next_cursor. Dates are YYYY-MM-DD.
        stats_only=true returns per-category page counts and pages created/edited in the
        last recent_days instead of titles.
        """
        await run_sync(context._session)
        if stats_only:
            pages, read_at = await run_sync(product_catalog)
            return category_statistics(
                pages, recent_days=clamp(recent_days, 1, 90), read_at=read_at
            )
        count = clamp(limit, 1, 50)
        filtered = any(
            (category, manufacturer, created_from, created_to, updated_from, updated_to, sort)
        ) or bool(cursor or descending)
        if not filtered:
            return {"pages": await run_sync(list_page_titles, query.strip(), count)}
        pages, _read_at = await run_sync(product_catalog)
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

    @mcp.tool(title="Read SFFWiki page", annotations=context.READ_ONLY)
    async def get_wiki_page(page_title: str) -> dict:
        """Read the latest revision of a page as clean wikitext, before any edit.

        Returns revision_id (pass it as base_revision_id to save_wiki_page), sections,
        templates, has_photo and photo_filename. Generated hidden infobox fields
        (정규화 사양, SKU 사양) are left out and listed in hidden_params_omitted; the server
        restores them on save, so never write them yourself.
        """
        session = await run_sync(context._session)
        try:
            return await run_sync(
                lambda: get_page_for_edit(page_title, wiki_cookies=session.wiki_cookies)
            )
        except WikiApiError as exc:
            return {"page_title": page_title, **_wiki_error(exc)}

    @mcp.tool(title="Get SFFWiki infobox template", annotations=context.READ_ONLY)
    async def get_wiki_template(template_name: str = "") -> dict:
        """Without template_name: list the product infobox templates (category, template_name,
        has_photo_param). With template_name: its TemplateData parameters, format hints
        (unit, allowed_values, format_hint) and photo_param.

        Fill every sourced parameter following the format hints when possible so the server
        can structure specs for search/RAG. photo_param=null means the template has no photo
        field; save_wiki_page then places the photo as a thumbnail under the infobox.
        """
        await run_sync(context._session)
        if not template_name.strip():
            return {"templates": await run_sync(product_templates)}
        return await run_sync(template_detail, template_name)

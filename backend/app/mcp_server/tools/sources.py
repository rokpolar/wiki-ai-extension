"""External evidence acquisition; never writes wiki pages."""

from __future__ import annotations

from app.mcp_server import context
from app.products.template_map import map_product_to_template
from app.sources.pages import fetch_page_text
from app.sources.product import fetch_product_source as load_product_source


def register_tools(mcp):
    @mcp.tool(title="Fetch source URL", annotations=context.READ_EXTERNAL)
    def fetch_source_url(url: str, max_chars: int = 30000) -> dict:
        """Fetch a public HTTP(S) page with SSRF protection and return readable text for article sourcing.

        Remote failures return success=false with error_type instead of raising.
        error_type is one of timeout, dns_error, ssl_error, remote_block, not_found,
        rate_limited, invalid_content, unknown.
        """
        context._session()
        return fetch_page_text(url, max_chars)

    @mcp.tool(title="Fetch product source", annotations=context.READ_EXTERNAL)
    def fetch_product_source(url: str, include_raw: bool = False) -> dict:
        """Extract product name, manufacturer, model number, and labeled specs from a product URL.

        Danawa pages are parsed first. Other sites use a generic spec-table fallback.
        Missing values stay null. Raw page text is omitted unless include_raw is true.
        Image URLs are candidates only; this tool does not upload them.
        """
        context._session()
        return load_product_source(url, include_raw=include_raw)

    @mcp.tool(title="Extract product for template", annotations=context.READ_EXTERNAL)
    def extract_product_for_template(url: str, template_name: str) -> dict:
        """Map a product page onto an existing wiki template without calling an LLM.

        Suggestions use the central product-schema parameter mapping. They are partial,
        unverified source extracts, not a Product Record or proof of source/identity review.
        Use validate_document to review sourced article content before submit_document.

        Only values present in the source are filled. Unmapped facts are returned
        separately so they are not written into infobox fields that do not exist.
        Review fields before create_wiki_page. This tool does not save the page.
        """
        context._session()
        product = load_product_source(url)
        mapped = map_product_to_template(product, template_name.strip())
        if not product.get("success", False):
            mapped["warnings"] = [product.get("message") or "제품 정보를 가져오지 못했습니다."]
        return mapped

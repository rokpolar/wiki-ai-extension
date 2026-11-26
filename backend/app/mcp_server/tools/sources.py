"""External evidence acquisition; never writes wiki pages."""

from __future__ import annotations

from app.mcp_server import context
from app.products.template_map import map_product_to_template
from app.sources import snapshots
from app.sources.pages import fetch_page_text
from app.sources.product import fetch_product_source as load_product_source


def register_tools(mcp):
    @mcp.tool(title="Fetch source URL", annotations=context.READ_EXTERNAL)
    def fetch_source_url(url: str, max_chars: int = 30000) -> dict:
        """Fetch a public HTTP(S) page with SSRF protection and return readable text for article sourcing.

        Remote failures return success=false with error_type instead of raising.
        error_type is one of timeout, dns_error, ssl_error, remote_block, not_found,
        rate_limited, invalid_content, unknown.
        snapshot_id names what the server read (kept 30 days, never published). Pass it as
        sources[].snapshot_id to validate_document so your evidence is checked against it;
        without it validation uses the newest snapshot of the same URL. A failed fetch also
        gets a snapshot_id, so an unreachable source is never taken as read by the server.
        """
        context._session()
        result = fetch_page_text(url, max_chars)
        result["snapshot_id"] = snapshots.save(result, "fetch_source_url")
        return result

    @mcp.tool(title="Fetch product source", annotations=context.READ_EXTERNAL)
    def fetch_product_source(url: str, include_raw: bool = False, template_name: str = "") -> dict:
        """Extract product identity and labeled specifications from a public product URL.

        Danawa uses a dedicated parser; other sites use a generic spec-table fallback.
        Missing values stay null. include_raw adds raw page text. Optional template_name
        adds template_mapping with suggested fields, unmapped facts and missing fields.
        Raw source facts remain separate from these unverified mapping suggestions.
        Image URLs are candidates only. Nothing is uploaded; review the sourced article
        with validate_document before submit_document. snapshot_id names what the server
        read, as for fetch_source_url.
        """
        context._session()
        product = load_product_source(url, include_raw=include_raw)
        product["snapshot_id"] = snapshots.save(product, "fetch_product_source")
        if template_name.strip():
            product = {
                **product,
                "template_mapping": map_product_to_template(product, template_name.strip()),
            }
        return product

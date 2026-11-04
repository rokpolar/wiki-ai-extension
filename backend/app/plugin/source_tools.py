"""External evidence acquisition; never writes wiki pages."""

from __future__ import annotations

from app.plugin import tools as adapter


def register_tools(mcp):
    from app.sources import extraction

    @mcp.tool(
        title="Start public source extraction",
        annotations=adapter.ToolAnnotations(
            read_only_hint=False, destructive_hint=False, open_world_hint=True
        ),
    )
    def start_source_extraction(
        url: str, page_start: int = 1, render: bool = False, idempotency_key: str = ""
    ) -> dict:
        """Queue HTML/browser/PDF/image OCR evidence. No wiki writes or LLM calls.

        Poll get_source_extraction. Follow next_page using the same URL and that page_start.
        render=true loads a JavaScript page through the protected server browser.
        Results are unverified candidates; model columns and OCR require source review.
        """
        session = adapter._session()
        return extraction.start(
            adapter._account_owner(session),
            url,
            page_start=page_start,
            render=render,
            idempotency_key=idempotency_key,
        )

    @mcp.tool(title="Read public source extraction", annotations=adapter.READ_ONLY)
    def get_source_extraction(job_id: str) -> dict:
        """Read your extraction status and bounded evidence; never retries or writes a wiki page."""
        session = adapter._session()
        return extraction.get(adapter._account_owner(session), job_id)

    @mcp.tool(title="Fetch source URL", annotations=adapter.READ_EXTERNAL)
    def fetch_source_url(url: str, max_chars: int = 30000) -> dict:
        """Fetch a public HTTP(S) page with SSRF protection and return readable text for article sourcing.

        HTTP success is separate from a usable body: an empty or bot-check page returns
        success=false with error_code empty_body or blocked_page. Remote failures return
        success=false with error_type, error_code, stage, retryable, checkpoint and next_action
        instead of raising. error_type is one of timeout, dns_error, ssl_error, remote_block,
        not_found, rate_limited, invalid_content, unknown.
        """
        adapter._session()
        return adapter.fetch_page_text(url, max_chars)

    @mcp.tool(title="Fetch product source", annotations=adapter.READ_EXTERNAL)
    def fetch_product_source(url: str, include_raw: bool = False) -> dict:
        """Extract product name, manufacturer, model number, and labeled specs from a product URL.

        Danawa pages are parsed first. Other sites use a generic spec-table fallback.
        Missing values stay null. Raw page text is omitted unless include_raw is true.
        A bot-check page, or an empty body without specifications, returns success=false
        with extraction_status=unusable instead of a partial extraction.
        Image URLs are candidates only; this tool does not upload them.
        """
        adapter._session()
        return adapter.load_product_source(url, include_raw=include_raw)

    @mcp.tool(title="Extract product for template", annotations=adapter.READ_EXTERNAL)
    def extract_product_for_template(url: str, template_name: str) -> dict:
        """Map a product page onto an existing wiki template without calling an LLM.

        Suggestions use the central product-schema parameter mapping. They are partial,
        unverified source extracts, not a Product Record or proof of source/identity review.
        save_product_record still requires the structured sourced Record contract.

        Only values present in the source are filled. Unmapped facts are returned
        separately so they are not written into infobox fields that do not exist.
        Review fields before create_wiki_page. This tool does not save the page.
        """
        adapter._session()
        product = adapter.load_product_source(url)
        mapped = adapter.map_product_to_template(product, template_name.strip())
        if not product.get("success", False):
            mapped["warnings"] = [product.get("message") or "제품 정보를 가져오지 못했습니다."]
        return mapped

    @mcp.tool(title="Bulk extract products", annotations=adapter.READ_EXTERNAL)
    def bulk_extract_products(items: list[dict], template_name: str = "") -> dict:
        """Extract many product URLs independently. One failure does not stop the batch.

        Does not create or edit wiki pages. At most 20 URLs per call; larger input
        is rejected before any fetch. Split bigger jobs into several calls.
        """
        adapter._session()
        if len(items) > adapter.BULK_EXTRACT_MAX_ITEMS:
            raise ValueError(f"한 번에 {adapter.BULK_EXTRACT_MAX_ITEMS}개까지 추출할 수 있습니다.")
        return adapter.run_bulk_extract(items, template_name=template_name.strip())

    @mcp.tool(title="Read DCInside post", annotations=adapter.READ_EXTERNAL)
    def read_dcinside_post(url: str, max_chars: int = 30000) -> dict:
        """Read the title and body of a supported post URL.

        Returns readable text and its source URL.
        """
        adapter._session()
        return adapter.extract_dcinside_post(url, max_chars)

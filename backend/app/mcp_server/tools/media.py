"""V2 photo tools: find_page_images (read only) and upload_wiki_image (upload only)."""

from __future__ import annotations

from app.core.async_io import run_sync
from app.mcp_server import context
from app.mcp_server.tools.direct import REFUSED, refusal
from app.wiki import media


def register_tools(mcp):
    @mcp.tool(title="Find page images", annotations=context.READ_EXTERNAL)
    async def find_page_images(urls: list[str], product_name: str = "", limit: int = 5) -> dict:
        """Find photo candidates on up to 5 product, press, review or community post pages.

        Pages are read in parallel within about 20 seconds; partial=true and failures list
        pages that were slow or blocked. DCInside post URLs return clean post-body images in
        post order with Referer checks handled automatically. Resized copies are merged and
        every candidate's bytes are checked (up to 20 via limit). Manufacturer, press and
        Wikimedia Commons images rank first (source_type=official_or_commons);
        review_or_third_party images carry a note. When a site refuses access (403 or a bot
        check), fallback lists the permitted next steps; do not retry or bypass it. Pass chosen URLs to upload_wiki_image.
        Nothing is uploaded.
        """
        await run_sync(context._session)
        return await run_sync(
            lambda: media.find_page_images(urls, product_name=product_name, limit=limit)
        )

    @mcp.tool(
        title="Upload SFFWiki image",
        annotations=context.WRITE_EXTERNAL_IMAGE,
        meta={"openai/fileParams": ["photo"]},
    )
    async def upload_wiki_image(
        page_title: str,
        image_url: str = "",
        image_urls: list[str] | None = None,
        source_page_url: str = "",
        extract_from_source_page: bool = False,
        photo: context.ChatGPTFile | None = None,
        description: str = "",
    ) -> dict:
        """Upload one or more images to SFFWiki; pass exactly one of image_url, image_urls,
        photo, or extract_from_source_page=true (with source_page_url).

        image_url / image_urls: web image URL(s) with source_page_url (sent as Referer when
        needed, e.g. DCInside). extract_from_source_page=true extracts and uploads all post
        body images (up to 20) from source_page_url in one call, returning filename (first)
        and gallery_filenames (rest). photo: a user-attached image in ChatGPT; never pass a
        ChatGPT file URL as image_url. Every file's bytes are checked, identical files are
        reused, and each File: page records source provenance and SHA-256. Does not edit
        any article: pass filename / gallery_filenames to save_wiki_page.
        """
        try:
            session = await run_sync(context._write_session)
        except REFUSED as exc:
            return {"status": "failed", **refusal(exc)}
        return await run_sync(
            lambda: media.upload_wiki_image(
                session=session,
                page_title=page_title,
                image_url=image_url,
                image_urls=image_urls,
                source_page_url=source_page_url,
                extract_from_source_page=extract_from_source_page,
                photo=photo.model_dump() if photo else None,
                description=description,
            )
        )

"""V2 photo tools: find_page_images (read only) and upload_wiki_image (upload only)."""

from __future__ import annotations

from app.core.async_io import run_sync
from app.mcp_server import context
from app.mcp_server.tools.direct import REFUSED, refusal
from app.wiki import media


def register_tools(mcp):
    @mcp.tool(title="Find page images", annotations=context.READ_EXTERNAL)
    async def find_page_images(urls: list[str], product_name: str = "", limit: int = 5) -> dict:
        """Find representative photo candidates on up to 5 product, press or review pages.

        Pages are read in parallel within about 20 seconds; partial=true and failures list
        pages that were slow or blocked. Resized copies are merged and every candidate's
        bytes are checked. Manufacturer, press and Wikimedia Commons images rank first
        (source_type=official_or_commons); review_or_third_party images carry a note. Pass
        the chosen image_url and source_page_url to upload_wiki_image. Nothing is uploaded.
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
        source_page_url: str = "",
        photo: context.ChatGPTFile | None = None,
        description: str = "",
    ) -> dict:
        """Upload one image to SFFWiki; pass exactly one of image_url or photo.

        image_url: a web image (with source_page_url, the page it came from). photo: an
        image the user attached in ChatGPT; never pass a ChatGPT file URL as image_url.
        The server checks the real image bytes, picks a collision-free filename, reuses an
        identical existing file and records the source on File:<filename>. This tool does
        not edit any article: pass the returned filename to
        save_wiki_page(photo_filename=...). status=verified confirms the upload.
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
                source_page_url=source_page_url,
                photo=photo.model_dump() if photo else None,
                description=description,
            )
        )

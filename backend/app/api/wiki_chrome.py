"""Wiki interface elements using the main page's Vector header."""

from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app.integrations.mediawiki.chrome import (
    fetch_wiki_header_html,
    wiki_public_origin,
    wiki_style_href,
)

router = APIRouter(prefix="/api/wiki-chrome", tags=["wiki-chrome"])


@router.get("/header")
def get_wiki_header(request: Request):
    """Return Vector header HTML for the browser's Wiki login state, including login pages. Do
    not cache because Wiki cookies affect the result.
    """
    origin = wiki_public_origin()
    return JSONResponse(
        {
            "html": fetch_wiki_header_html(request.cookies),
            "style_href": wiki_style_href(origin) if origin else "",
            "wiki_origin": origin,
        },
        headers={"Cache-Control": "private, no-store"},
    )

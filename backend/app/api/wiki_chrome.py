"""위키 화면 요소 — 위키 대문과 같은 Vector 상단 바."""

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
    """브라우저의 위키 로그인 상태를 반영한 Vector 헤더 HTML (로그인 전 화면에서도 쓴다).

    위키 로그인 쿠키에 따라 내용이 달라지므로 캐시하지 않는다.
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

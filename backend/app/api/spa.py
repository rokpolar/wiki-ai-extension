"""Serve the same index.html for SPA pages; the browser handles routing."""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

from app.core.config import settings

STATIC_DIR = Path(__file__).resolve().parents[2] / "static"
UI_INDEX = STATIC_DIR / "ui" / "index.html"
BASE_PLACEHOLDER = "{{AI_EXTENSION_BASE}}"

# Keep these paths aligned with frontend/src/lib/routes.js.
SPA_ROUTES = (
    "/",
    "/login",
    "/mcp-drafts",
    "/admin/dashboard",
)

router = APIRouter(include_in_schema=False)


@lru_cache(maxsize=1)
def _render_index(mtime: float, wiki_origin: str) -> str:
    # Keep the committed frontend build usable while serving only root paths.
    wiki_json = json.dumps(wiki_origin, ensure_ascii=False).replace("<", "\\u003c")
    return (
        UI_INDEX.read_text(encoding="utf-8")
        .replace(BASE_PLACEHOLDER, "")
        .replace('"{{WIKI_PUBLIC_URL}}"', wiki_json)
    )


def index_response() -> HTMLResponse:
    """Serve the root-mounted workspace and revalidate its index after deployment."""
    html = _render_index(UI_INDEX.stat().st_mtime, settings.MW_PUBLIC_URL)
    return HTMLResponse(html, headers={"Cache-Control": "no-cache"})


for _path in SPA_ROUTES:
    router.add_api_route(_path, index_response, methods=["GET"], response_class=HTMLResponse)


def archived_screen():
    return HTMLResponse(
        '<h1>이 기능은 보관되었습니다.</h1><p>웹 AI 작성 기능은 더 이상 실행되지 않습니다.</p><a href="/mcp-drafts">MCP 초안 관리</a>',
        status_code=410,
    )


for _path in ("/append", "/dcimport", "/admin/queue"):
    router.add_api_route(_path, archived_screen, methods=["GET"], response_class=HTMLResponse)

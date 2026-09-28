"""SPA 페이지 — 화면 경로는 모두 같은 index.html을 돌려주고, 라우팅은 브라우저가 한다."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import HTMLResponse

from app.core.config import settings

STATIC_DIR = Path(__file__).resolve().parents[2] / "static"
UI_INDEX = STATIC_DIR / "ui" / "index.html"
BASE_PLACEHOLDER = "{{AI_EXTENSION_BASE}}"

# 프런트엔드(frontend/src/lib/routes.js)의 화면 경로와 같아야 한다
SPA_ROUTES = (
    "/",
    "/login",
    "/append",
    "/dcimport",
    "/admin/queue",
    "/admin/dashboard",
    "/admin/bot-drafts",
)

router = APIRouter(include_in_schema=False)


@lru_cache(maxsize=1)
def _render_index(mtime: float, base: str) -> str:
    return UI_INDEX.read_text(encoding="utf-8").replace(BASE_PLACEHOLDER, base)


def index_response() -> HTMLResponse:
    """베이스 경로를 채운 index.html. 배포 때 바뀌므로 브라우저가 매번 재검증하게 한다."""
    html = _render_index(UI_INDEX.stat().st_mtime, settings.ai_extension_base_path)
    return HTMLResponse(html, headers={"Cache-Control": "no-cache"})


for _path in SPA_ROUTES:
    router.add_api_route(_path, index_response, methods=["GET"], response_class=HTMLResponse)

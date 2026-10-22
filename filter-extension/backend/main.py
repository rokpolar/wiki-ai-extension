"""filter-extension FastAPI 앱 (읽기 전용 부품 비교/필터)."""

from __future__ import annotations

import time
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from config import settings
from index_builder import get_group_index, list_part_groups, refresh_group

_STATIC_DIR = Path(__file__).resolve().parent / "static"

app = FastAPI(
    title="Wiki Filter Extension API",
    description="위키 부품을 부품군(틀)별로 비교/필터하는 읽기 전용 API",
)
app.mount("/static", StaticFiles(directory="static"), name="static")


def _serve_html(filename: str) -> HTMLResponse:
    """정적 HTML을 읽어 베이스 경로 placeholder를 치환해 반환한다."""
    content = (_STATIC_DIR / filename).read_text(encoding="utf-8")
    base = settings.filter_base_path
    return HTMLResponse(content.replace("{{FILTER_BASE}}", base))


def _error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": message, "code": code})


@app.get("/")
async def serve_ui():
    """필터 UI HTML."""
    return _serve_html("index.html")


@app.get("/api/health")
async def health():
    return {"status": "ok", "mock": settings.is_mediawiki_mock}


@app.get("/api/templates")
async def api_templates():
    """부품군 목록."""
    try:
        return {"groups": list_part_groups()}
    except Exception as exc:  # 위키 호출 실패 등
        return _error(502, "WIKI_ERROR", f"부품군 목록 조회 실패: {exc}")


def _is_allowed_group(template: str) -> bool:
    return any(g["name"] == template for g in list_part_groups())


@app.get("/api/group/{template}")
async def api_group(template: str):
    """선택한 부품군의 패싯 + 제품 목록."""
    if template in settings.denylist:
        return _error(404, "NOT_FOUND", f"'{template}' 부품군을 찾을 수 없습니다.")
    try:
        return get_group_index(template)
    except Exception as exc:
        return _error(502, "WIKI_ERROR", f"부품군 인덱스 빌드 실패: {exc}")


@app.post("/api/group/{template}/refresh")
async def api_group_refresh(template: str):
    """부품군 캐시를 재빌드한다."""
    if template in settings.denylist:
        return _error(404, "NOT_FOUND", f"'{template}' 부품군을 찾을 수 없습니다.")
    try:
        list_part_groups(force=True)
        return refresh_group(template)
    except Exception as exc:
        return _error(502, "WIKI_ERROR", f"부품군 재빌드 실패: {exc}")


@app.post("/api/refresh")
async def api_refresh_all():
    """부품군 목록과 모든 부품군 인덱스 캐시를 재빌드한다."""
    try:
        groups = list_part_groups(force=True)
        refreshed: list[str] = []
        failed: list[dict] = []
        for group in groups:
            name = group["name"]
            if name in settings.denylist:
                continue
            try:
                refresh_group(name)
                refreshed.append(name)
            except Exception as exc:
                failed.append({"template": name, "error": str(exc)})
        return {
            "refreshed": len(refreshed),
            "total": len(groups),
            "failed": failed,
            "built_at": int(time.time()),
        }
    except Exception as exc:
        return _error(502, "WIKI_ERROR", f"전체 재빌드 실패: {exc}")

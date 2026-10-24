"""filter-extension FastAPI 앱 (읽기 전용 부품 비교/필터)."""

from __future__ import annotations

import time
import secrets
import threading
from pathlib import Path

from fastapi import FastAPI, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from config import settings
from cache import required_client
from index_builder import get_group_index, list_part_groups, refresh_group, BuildBusy

_STATIC_DIR = Path(__file__).resolve().parent / "static"

app = FastAPI(
    title="Wiki Filter Extension API",
    description="위키 부품을 부품군(틀)별로 비교/필터하는 읽기 전용 API",
)
app.mount("/static", StaticFiles(directory=_STATIC_DIR), name="static")


def _serve_html(filename: str) -> HTMLResponse:
    """정적 HTML을 읽어 베이스 경로 placeholder를 치환해 반환한다."""
    content = (_STATIC_DIR / filename).read_text(encoding="utf-8")
    base = settings.filter_base_path
    return HTMLResponse(content.replace("{{FILTER_BASE}}", base))


def _error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"error": message, "code": code})


@app.get("/")
def serve_ui():
    """필터 UI HTML."""
    return _serve_html("index.html")


@app.get("/livez")
def livez():
    return {"status": "ok"}


@app.get("/api/health")
@app.get("/readyz")
def health():
    mock = settings.is_mediawiki_mock
    try:
        if not mock:
            if not settings.has_valid_mediawiki_config:
                raise RuntimeError("MediaWiki configuration missing")
            required_client().ping()
        return {"status": "ok", "ready": True, "mock": mock}
    except Exception:
        return JSONResponse(
            status_code=503,
            content={"status": "unavailable", "ready": False, "mock": mock},
        )


@app.get("/api/templates")
def api_templates():
    """부품군 목록."""
    try:
        return {"groups": list_part_groups()}
    except Exception as exc:  # 위키 호출 실패 등
        return _error(502, "WIKI_ERROR", f"부품군 목록 조회 실패: {exc}")


def _is_allowed_group(template: str) -> bool:
    return any(g["name"] == template for g in list_part_groups())


@app.get("/api/group/{template}")
def api_group(template: str):
    """선택한 부품군의 패싯 + 제품 목록."""
    try:
        if template in settings.denylist or not _is_allowed_group(template):
            return _error(404, "NOT_FOUND", f"'{template}' 부품군을 찾을 수 없습니다.")
        return get_group_index(template)
    except BuildBusy as exc:
        return _error(503, "BUILD_BUSY", str(exc))
    except Exception as exc:
        return _error(502, "WIKI_ERROR", f"부품군 인덱스 빌드 실패: {exc}")


_REFRESH_LOCK = threading.Lock()
_last_refresh: float | None = None


def _require_refresh_auth(request: Request):
    token = settings.FILTER_REFRESH_TOKEN
    supplied = request.headers.get("authorization", "")
    if (
        not token
        or not supplied.startswith("Bearer ")
        or not secrets.compare_digest(supplied[7:], token)
    ):
        raise HTTPException(
            401,
            "Refresh authentication required",
            headers={"WWW-Authenticate": "Bearer"},
        )


def _reserve_refresh():
    global _last_refresh
    if not settings.is_mediawiki_mock:
        interval = max(60, settings.FILTER_REFRESH_MIN_INTERVAL_SEC)
        client = required_client()
        if not client.set("filter:refresh:interval", "1", nx=True, ex=interval):
            raise HTTPException(
                429,
                "Refresh rate limit",
                headers={
                    "Retry-After": str(max(1, client.ttl("filter:refresh:interval")))
                },
            )
        return
    now = time.monotonic()
    with _REFRESH_LOCK:
        interval = max(60, settings.FILTER_REFRESH_MIN_INTERVAL_SEC)
        if _last_refresh is not None and now - _last_refresh < interval:
            raise HTTPException(
                429,
                "Refresh rate limit",
                headers={
                    "Retry-After": str(max(1, int(interval - (now - _last_refresh))))
                },
            )
        _last_refresh = now


@app.post(
    "/api/group/{template}/refresh", dependencies=[Depends(_require_refresh_auth)]
)
def api_group_refresh(template: str):
    """Authenticated, allowed-group-only refresh; failed builds retain last good."""
    try:
        if template in settings.denylist or not _is_allowed_group(template):
            return _error(404, "NOT_FOUND", f"'{template}' 부품군을 찾을 수 없습니다.")
        _reserve_refresh()
        return refresh_group(template)
    except HTTPException:
        raise
    except BuildBusy as exc:
        return _error(503, "BUILD_BUSY", str(exc))
    except Exception as exc:
        return _error(502, "WIKI_ERROR", f"부품군 재빌드 실패: {exc}")


@app.post("/api/refresh", dependencies=[Depends(_require_refresh_auth)])
def api_refresh_all():
    """Refresh only discovered/allowed groups with a global 60s minimum interval."""
    try:
        _reserve_refresh()
        groups = list_part_groups(force=True)
        refreshed, failed = [], []
        for group in groups:
            name = group["name"]
            if name in settings.denylist:
                continue
            try:
                refresh_group(name)
                refreshed.append(name)
            except Exception as exc:
                failed.append({"template": name, "error": str(exc)})
        payload = {
            "refreshed": len(refreshed),
            "total": len(groups),
            "failed": failed,
            "built_at": int(time.time()),
        }
        return JSONResponse(status_code=502 if failed else 200, content=payload)
    except HTTPException:
        raise
    except Exception as exc:
        return _error(502, "WIKI_ERROR", f"전체 재빌드 실패: {exc}")

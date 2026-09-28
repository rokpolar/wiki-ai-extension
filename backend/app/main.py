"""FastAPI 앱 조립 — 로깅, 예외 처리, 정적 파일, 라우터."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.gzip import GZipMiddleware
from starlette.staticfiles import StaticFiles
from starlette.types import Scope

from app.api import ROUTERS
from app.api.errors import register_exception_handlers
from app.api.spa import STATIC_DIR
from app.core.config import settings

logger = logging.getLogger("app")

# 파일명에 해시가 들어간 빌드 산출물 — 내용이 바뀌면 이름이 바뀌므로 오래 캐시해도 된다
IMMUTABLE_PREFIX = "ui/assets/"
IMMUTABLE_CACHE = "public, max-age=31536000, immutable"
STATIC_CACHE = "public, max-age=86400"


class CachedStaticFiles(StaticFiles):
    """정적 파일에 Cache-Control을 붙인다 (해시 산출물은 1년, 나머지는 하루)."""

    async def get_response(self, path: str, scope: Scope):
        response = await super().get_response(path, scope)
        if response.status_code == 200:
            immutable = path.replace("\\", "/").startswith(IMMUTABLE_PREFIX)
            response.headers["Cache-Control"] = IMMUTABLE_CACHE if immutable else STATIC_CACHE
        return response


def _sync_bot_sources() -> None:
    if not settings.BOT_INGEST_ENABLED:
        return
    from app.bot.sources import sync_manifest_to_redis

    try:
        if added := sync_manifest_to_redis():
            logger.info("봇 source %d개를 Redis에 등록했습니다.", added)
    except Exception:
        logger.exception("봇 manifest 동기화 실패")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    if not settings.has_valid_openrouter_key:
        logger.warning("OPENROUTER_API_KEY가 설정되지 않았습니다. 문서 작업 요청이 거부됩니다.")
    if not settings.MW_SITE_URL.strip():
        logger.warning("MW_SITE_URL이 설정되지 않았습니다. 위키 연동 API가 503을 반환합니다.")
    _sync_bot_sources()
    yield


def create_app() -> FastAPI:
    app = FastAPI(
        title="Wiki AI Extension API",
        description="AI 기반 미디어위키 문서 생성 API",
        lifespan=lifespan,
    )
    register_exception_handlers(app)
    app.add_middleware(GZipMiddleware, minimum_size=1024)
    app.mount("/static", CachedStaticFiles(directory=STATIC_DIR), name="static")
    for router in ROUTERS:
        app.include_router(router)
    return app


app = create_app()

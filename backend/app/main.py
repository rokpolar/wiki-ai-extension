"""Assemble FastAPI logging, error handlers, static files and routers."""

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
from app.core.http import SecurityHeadersMiddleware

logger = logging.getLogger("app")

# Build assets with content hashes get new names when their content changes.
IMMUTABLE_PREFIX = "ui/assets/"
IMMUTABLE_CACHE = "public, max-age=31536000, immutable"
STATIC_CACHE = "public, max-age=86400"


class CachedStaticFiles(StaticFiles):
    """Cache static files for one day, or one year for assets with content hashes."""

    async def get_response(self, path: str, scope: Scope):
        response = await super().get_response(path, scope)
        if response.status_code == 200:
            immutable = path.replace("\\", "/").startswith(IMMUTABLE_PREFIX)
            response.headers["Cache-Control"] = IMMUTABLE_CACHE if immutable else STATIC_CACHE
        return response


@asynccontextmanager
async def lifespan(_app: FastAPI):
    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    if not settings.MW_SITE_URL.strip():
        logger.warning("MW_SITE_URL이 설정되지 않았습니다. 위키 연동 API가 503을 반환합니다.")
    yield


def create_app() -> FastAPI:
    app = FastAPI(
        title="Wiki AI Extension API",
        description="AI 기반 미디어위키 문서 생성 API",
        lifespan=lifespan,
        # Do not expose the API structure on the public server.
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    register_exception_handlers(app)
    app.add_middleware(GZipMiddleware, minimum_size=1024)
    app.add_middleware(SecurityHeadersMiddleware)
    app.mount("/static", CachedStaticFiles(directory=STATIC_DIR), name="static")
    for router in ROUTERS:
        app.include_router(router)
    return app


app = create_app()

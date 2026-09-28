"""FastAPI 앱 조립 — 설정 점검, 정적 파일 마운트, 라우터 등록.

엔드포인트 구현은 api 패키지의 라우터 모듈에 있다.
"""

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app.api import ROUTERS
from app.api.responses import STATIC_DIR
from app.core.config import settings


def _warn_if_openrouter_key_missing() -> None:
    """API 키가 없으면 시작 시 경고를 남긴다 (기동 자체는 막지 않는다)."""
    if not settings.has_valid_openrouter_key:
        print(
            "WARNING: OPENROUTER_API_KEY가 설정되지 않았습니다. "
            "/generate 호출 시 오류가 발생합니다."
        )


def _sync_bot_seeds() -> None:
    """수집 봇이 켜져 있으면 manifest 시드를 Redis에 등록한다."""
    if not settings.BOT_INGEST_ENABLED:
        return

    from app.bot.sources import sync_manifest_to_redis

    if added := sync_manifest_to_redis():
        print(f"Bot ingest: {added}개 시드를 Redis에 등록했습니다.")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """앱 시작 시 설정을 점검하고 봇 시드를 동기화한다."""
    _warn_if_openrouter_key_missing()
    _sync_bot_seeds()
    yield


app = FastAPI(
    title="Wiki AI Extension API",
    description="AI 기반 미디어위키 자동 문서 생성 API",
    lifespan=lifespan,
)
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

for router in ROUTERS:
    app.include_router(router)

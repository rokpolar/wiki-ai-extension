"""Health check. The web-AI endpoints are retired in api.archived."""

import redis
from fastapi import APIRouter

from app.core.redis import get_redis
from app.schemas import HealthResponse

router = APIRouter(tags=["system"])


@router.get("/health", response_model=HealthResponse)
def health_check():
    try:
        get_redis().ping()
        status = "ok"
    except redis.RedisError:
        status = "error"
    return HealthResponse(status="ok" if status == "ok" else "degraded", redis=status)

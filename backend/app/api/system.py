"""Process liveness, dependency readiness and legacy health responses."""

import redis
from fastapi import APIRouter
from fastapi.responses import JSONResponse

from app.core.http import liveness, readiness_response
from app.core.redis import get_redis
from app.schemas import HealthResponse
from app.services.health import readiness

router = APIRouter(tags=["system"])


@router.get("/livez")
def livez():
    return liveness()


@router.get("/readyz")
def readyz():
    result = readiness()
    return readiness_response(result)


@router.get("/health", response_model=HealthResponse)
def health_check():
    try:
        get_redis().ping()
        status = "ok"
    except redis.RedisError:
        status = "error"
    result = HealthResponse(status="ok" if status == "ok" else "degraded", redis=status)
    return JSONResponse(result.model_dump(), status_code=200 if status == "ok" else 503)

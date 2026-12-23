"""Liveness and readiness probes. Neither contacts another service nor changes any data."""

from __future__ import annotations

from contextlib import closing
import os
from pathlib import Path
import sqlite3

from fastapi import APIRouter, Response

from ..adapters.model_jobs import worker_alive
from ..config import SEED_PATH, StudioSettings

__all__ = ["health_router", "readiness"]


def _configured(settings: StudioSettings) -> bool:
    """Whether requests can be served at all: catalog, frontend, and a wiki to check logins against."""
    static = settings.STUDIO_STATIC_DIR
    return (
        SEED_PATH.is_file()
        and (not static or (Path(static) / "index.html").is_file())
        and (not settings.STUDIO_REQUIRE_AUTH
             or bool(settings.SFFWIKI_AUTH_API_URL or settings.SFFWIKI_MEDIAWIKI_API_URL))
    )


def _database_readable(path: Path) -> bool:
    if not path.exists():
        # Created by the first write, so a new installation is ready if its directory is writable.
        return path.parent.is_dir() and os.access(path.parent, os.W_OK)
    try:
        with closing(sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=2)) as db:
            db.execute("SELECT count(*) FROM sqlite_master").fetchone()
        return True
    except sqlite3.Error:
        return False


def readiness(settings: StudioSettings) -> tuple[bool, dict[str, str]]:
    config, database = _configured(settings), _database_readable(settings.db_path)
    renderer = worker_alive(settings.STUDIO_JOBS_DIR)
    ready = config and database and (renderer or not settings.STUDIO_READYZ_REQUIRE_RENDERER)
    return ready, {name: "ok" if ok else "unavailable" for name, ok in (
        ("config", config), ("database", database), ("renderer", renderer))}


def health_router(settings: StudioSettings) -> APIRouter:
    router = APIRouter(prefix="/api/studio")

    @router.get("/livez")
    async def livez(response: Response) -> dict:
        """The process answers; use this one to decide whether to restart it."""
        response.headers["Cache-Control"] = "no-store"
        return {"status": "ok"}

    @router.get("/readyz")
    def readyz(response: Response) -> dict:
        ready, checks = readiness(settings)
        response.headers["Cache-Control"] = "no-store"
        response.status_code = 200 if ready else 503
        return {"status": "ready" if ready else "not_ready", "checks": checks}

    return router

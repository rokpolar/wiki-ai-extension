"""Local readiness probes; no wiki writes, model calls or private configuration output."""

import os
from urllib.parse import urlsplit

from app.core.config import settings
from app.core.redis import get_redis
from app.core.versions import SERVER_VERSION


def readiness(*, database_probe) -> dict:
    checks = {}
    try:
        checks["redis"] = "ok" if get_redis().ping() else "unavailable"
    except Exception:
        checks["redis"] = "unavailable"
    checks["database"] = database_probe()
    try:
        wiki = urlsplit(settings.MW_SITE_URL)
        public = urlsplit(settings.plugin_public_url)
        configured = all(url.scheme in {"http", "https"} and url.hostname for url in (wiki, public))
    except ValueError:
        configured = False
    checks["wiki_configuration"] = "ok" if configured else "missing"
    return {
        "ready": all(value == "ok" for value in checks.values()),
        "checks": checks,
        "version": SERVER_VERSION,
        "build_commit": os.environ.get("PLUGIN_BUILD_COMMIT", "unknown"),
    }

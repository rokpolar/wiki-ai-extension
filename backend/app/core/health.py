"""Local readiness probes; no wiki writes, model calls or private configuration output."""

import os
import sqlite3
from contextlib import closing
from pathlib import Path
from urllib.parse import urlsplit

from app.core.config import settings
from app.core.redis import get_redis
from app.core.versions import SERVER_VERSION


def readiness() -> dict:
    checks = {}
    try:
        checks["redis"] = "ok" if get_redis().ping() else "unavailable"
    except Exception:
        checks["redis"] = "unavailable"
    path = Path(settings.PLUGIN_DB_PATH)
    try:
        if not path.is_file():
            raise OSError("database missing")
        with closing(
            sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=2)
        ) as conn:
            required = {
                "drafts",
                "document_preparations",
                "document_submissions",
                "document_publications",
                "publication_targets",
                "draft_owner_accounts",
                "draft_approvals",
                "draft_publish_attempts",
            }
            tables = {
                r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
            }
            migrated = conn.execute(
                "SELECT 1 FROM pipeline_migrations WHERE name='single-product-v1'"
            ).fetchone()
            checks["database"] = "ok" if required <= tables and migrated else "migration_required"
    except (OSError, sqlite3.Error):
        checks["database"] = "unavailable"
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

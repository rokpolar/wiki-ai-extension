"""Read-only database readiness; never initializes or creates a database."""

import sqlite3
from contextlib import closing
from pathlib import Path

from app.core.config import settings
from app.storage.db import open_sqlite


def database_status():
    path = Path(settings.PLUGIN_DB_PATH)
    try:
        if not path.is_file():
            raise OSError("database missing")
        with closing(open_sqlite(path, mode="ro", timeout=2, row_factory=None)) as conn:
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
            return "ok" if required <= tables and migrated else "migration_required"
    except (OSError, sqlite3.Error):
        return "unavailable"

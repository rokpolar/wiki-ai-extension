"""Read-only SQLite access without schema initialization or migrations."""

import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path

from app.core.config import settings


@contextmanager
def read_connection(path=None):
    target = Path(path or settings.PLUGIN_DB_PATH).resolve()
    if not target.is_file():
        yield None
        return
    with closing(sqlite3.connect(target.as_uri() + "?mode=ro", uri=True, timeout=5)) as conn:
        conn.row_factory = sqlite3.Row
        yield conn

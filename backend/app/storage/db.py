"""SQLite lifecycle, read-only access and explicit transaction boundaries."""

import os
import sqlite3
import threading
from contextlib import closing, contextmanager
from pathlib import Path

from app.core.config import settings
from app.core.errors import AppError

_LOCK = threading.RLock()
_INITIALIZED = set()


@contextmanager
def read_connection(path=None, *, timeout=5, query_only=False):
    target = Path(path or settings.PLUGIN_DB_PATH).resolve()
    if not target.is_file():
        yield None
        return
    with closing(
        open_sqlite(target, readonly=True, timeout=timeout, query_only=query_only)
    ) as conn:
        yield conn


def query_only_connection():
    """Read-only connection that waits up to 10 seconds and refuses writes."""
    return read_connection(timeout=10, query_only=True)


def open_sqlite(
    path,
    *,
    readonly=False,
    timeout=10,
    query_only=False,
    mode=None,
    uri=False,
    row_factory=sqlite3.Row,
):
    """Open a Row connection without initializing schemas or creating directories."""
    if readonly and mode not in (None, "ro"):
        raise AppError("conflicting_sqlite_access_mode")
    mode = "ro" if readonly else mode
    target = Path(path).resolve().as_uri() + "?mode=" + mode if mode else path
    conn = sqlite3.connect(target, uri=bool(mode) or uri, timeout=timeout)
    try:
        conn.row_factory = row_factory
        if query_only:
            conn.execute("PRAGMA query_only=ON")
    except BaseException:
        conn.close()
        raise
    return conn


@contextmanager
def connect():
    path = settings.PLUGIN_DB_PATH
    if path != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    # Serialize first initialization across processes using a separate transaction lock.
    # The file lock is never held while calling MediaWiki or awaiting approval.
    conn = open_sqlite(path, timeout=10)
    try:
        with _LOCK:
            stat = Path(path).stat() if path != ":memory:" else None
            key = (
                (os.getpid(), str(Path(path).resolve()), stat.st_dev, stat.st_ino) if stat else None
            )
            if key is None or key not in _INITIALIZED:
                import fcntl

                lock_path = Path(path + ".initialize.lock") if stat else None
                lock_file = lock_path.open("a") if lock_path else None
                try:
                    if lock_file:
                        fcntl.flock(lock_file, fcntl.LOCK_EX)
                    from app.storage.schema import initialize

                    initialize(conn)
                    if key:
                        _INITIALIZED.add(key)
                finally:
                    if lock_file:
                        lock_file.close()
        yield conn
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()


def begin_immediate(conn, *, commit_pending=False):
    if commit_pending and conn.in_transaction:
        conn.commit()
    conn.execute("BEGIN IMMEDIATE")


@contextmanager
def transaction(conn, *, commit_pending=False, enabled=True):
    """Commit a successful immediate transaction and roll back any failed one."""
    if enabled:
        begin_immediate(conn, commit_pending=commit_pending)
    try:
        yield conn
    except BaseException:
        conn.rollback()
        raise
    else:
        conn.commit()

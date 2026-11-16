"""Explicit retirement of unused tables; application startup never drops data."""

from __future__ import annotations

import os
import re
import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

from app.core.errors import AppError
from app.storage.db import open_sqlite, transaction

MIGRATION = "drop-unread-tables-v1"
DROP_TABLES = (
    "automation_run_contracts",
    "collection_intents",
    "product_contract_receipts",
    "published_submission_receipts",
    "product_completions",
    "gallery_posts",
    "collection_cursors",
    "product_mentions",
    "work_items",
    "work_runs",
    "work_item_recoveries",
    "source_extractions",
    "wiki_draft_writes",
    "upload_preapprovals",
)
PRESERVED = {
    "product_preparations": "Historical product workflow rows; retirement requires a separate migration",
    "product_submissions": "Historical product submissions, including uncertain outcomes",
    "product_write_locks": "Historical product workflow rows; retirement requires a separate migration",
    "orphan_uploads": "Historical failed-upload rows from retired direct creation",
}
_REQUIRED = {
    "pipeline_migrations",
    "drafts",
    "product_records",
    "document_preparations",
    "document_submissions",
    "document_publications",
    "publication_targets",
    *PRESERVED,
}


def _plan(conn: sqlite3.Connection) -> dict:
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if (
        not _REQUIRED.issubset(tables)
        or not conn.execute(
            "SELECT 1 FROM pipeline_migrations WHERE name='single-product-v1'"
        ).fetchone()
    ):
        raise AppError("unrecognized_pipeline_database")
    existing = set(DROP_TABLES) & tables
    applied = bool(
        conn.execute("SELECT 1 FROM pipeline_migrations WHERE name=?", (MIGRATION,)).fetchone()
    )
    if applied and existing:
        raise AppError("retired_tables_reappeared")
    for table in tables - existing:
        # A cascade from dropping a retired parent must never delete retained rows.
        quoted = table.replace('"', '""')
        if any(r[2] in existing for r in conn.execute(f'PRAGMA foreign_key_list("{quoted}")')):
            raise AppError("retired_table_has_retained_dependents")
    for table, sql in conn.execute(
        "SELECT tbl_name,sql FROM sqlite_master WHERE type IN ('view','trigger')"
    ):
        if table not in existing and any(
            re.search(r"\b" + re.escape(name) + r"\b", sql or "", re.IGNORECASE)
            for name in existing
        ):
            raise AppError("retired_table_has_retained_dependents")
    return {
        "migration": MIGRATION,
        "already_applied": applied,
        "drop_tables": [
            {"name": name, "rows": conn.execute(f'SELECT COUNT(*) FROM "{name}"').fetchone()[0]}
            for name in DROP_TABLES
            if name in existing
        ],
        "preserved": [
            {
                "name": name,
                "reason": reason,
                "rows": conn.execute(f'SELECT COUNT(*) FROM "{name}"').fetchone()[0],
            }
            for name, reason in PRESERVED.items()
        ],
    }


def _backup(path: Path, directory: Path) -> Path:
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    target = directory / f"{path.stem}-before-{MIGRATION}-{stamp}-{uuid4().hex[:8]}.sqlite3"
    os.close(os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))
    try:
        # A separate reader can snapshot committed data while the writer lock is held.
        with (
            closing(open_sqlite(path, mode="ro", timeout=5, row_factory=None)) as source,
            closing(open_sqlite(target, timeout=5, row_factory=None)) as destination,
        ):
            source.backup(destination)
            if destination.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise AppError("migration_backup_integrity_failed")
    except BaseException:
        target.unlink(missing_ok=True)
        raise
    return target


def _drop_table(conn: sqlite3.Connection, name: str) -> None:
    if name not in DROP_TABLES:
        raise AppError("table_not_approved_for_retirement")
    conn.execute(f'DROP TABLE "{name}"')


def retire_unread_tables(
    database: str | Path, *, apply: bool = False, backup_dir: str | Path | None = None
) -> dict:
    """Plan without writes, or lock, snapshot and drop only the reviewed whitelist."""
    path = Path(database).resolve(strict=True)
    mode = "rw" if apply else "ro"
    with closing(open_sqlite(path, mode=mode, timeout=30, row_factory=None)) as conn:
        conn.execute("PRAGMA foreign_keys=ON")
        if not apply:
            conn.execute("PRAGMA query_only=ON")
            conn.execute("BEGIN")
            return {"action": "dry_run", "database": str(path), **_plan(conn), "changed": False}
        try:
            with transaction(conn):
                plan = _plan(conn)
                if not plan["drop_tables"]:
                    conn.rollback()
                    return {"action": "apply", "database": str(path), **plan, "changed": False}
                if conn.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                    raise AppError("migration_source_integrity_failed")
                if conn.execute("PRAGMA foreign_key_check").fetchone():
                    raise AppError("migration_source_foreign_keys_failed")
                backup = _backup(
                    path, Path(backup_dir).resolve() if backup_dir else path.parent / "backups"
                )
                for table in plan["drop_tables"]:
                    _drop_table(conn, table["name"])
                conn.execute("INSERT INTO pipeline_migrations VALUES (?)", (MIGRATION,))
                if conn.execute("PRAGMA foreign_key_check").fetchone():
                    raise AppError("migration_result_foreign_keys_failed")
                conn.commit()
                return {
                    "action": "apply",
                    "database": str(path),
                    **plan,
                    "changed": True,
                    "backup_path": str(backup),
                }
        except BaseException:
            conn.rollback()
            raise

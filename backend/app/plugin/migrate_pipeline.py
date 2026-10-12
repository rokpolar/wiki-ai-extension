"""Migrate an SQLite backup copy only. Source and existing wiki/Draft rows remain intact."""

import argparse
import os
import sqlite3
from pathlib import Path

from app.core.config import settings
from app.plugin import store


def migrate_copy(source: Path, output: Path) -> dict:
    source, output = source.resolve(), output.resolve()
    if source == output or not source.is_file():
        raise ValueError("source must be an existing DB; output must be a different new path")
    output.parent.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(output, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    os.close(descriptor)
    with (
        sqlite3.connect(source.as_uri() + "?mode=ro", uri=True) as original,
        sqlite3.connect(output) as copied,
    ):
        original.backup(copied)
        tables = {r[0] for r in copied.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        before = {
            name: copied.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0]
            if name in tables
            else 0
            for name in ("product_records", "drafts")
        }
    previous = settings.PLUGIN_DB_PATH
    try:
        settings.PLUGIN_DB_PATH = str(output)
        with store.connect() as conn:
            after = {
                name: conn.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0] for name in before
            }
            integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
            history = conn.execute("SELECT COUNT(*) FROM product_record_history").fetchone()[0]
            links = conn.execute("SELECT COUNT(*) FROM draft_products").fetchone()[0]
        if before != after or integrity != "ok":
            raise ValueError("migration validation failed; inspect the output copy")
        return {
            "source_unchanged": True,
            "output": str(output),
            "counts": after,
            "history_entries": history,
            "draft_links": links,
            "integrity": integrity,
            "apply": "operator_review_required",
        }
    finally:
        settings.PLUGIN_DB_PATH = previous


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    import json

    print(json.dumps(migrate_copy(args.source, args.output), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

"""Plan table retirement; --apply takes a private SQLite backup before any drop."""

import argparse
import json
import sqlite3

from app.core.config import settings
from app.core.errors import error_result
from app.storage.migrations import retire_unread_tables


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--database", default=settings.PLUGIN_DB_PATH)
    parser.add_argument("--backup-dir", default=None)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    try:
        result = retire_unread_tables(args.database, apply=args.apply, backup_dir=args.backup_dir)
    except (OSError, sqlite3.Error, ValueError) as exc:
        print(
            json.dumps(
                error_result(exc, outcome=None, published=None, changed=False), ensure_ascii=False
            )
        )
        raise SystemExit(1) from None
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

"""Preview legacy image links. --apply requires a new SQLite backup destination."""

import argparse
import hashlib
import json
import os
from pathlib import Path

from app.core.errors import AppError
from app.images.backfill_view import review_legacy_image_candidates
from app.storage.db import open_sqlite
from app.storage.pipeline import read_connection


def backup_database(path):
    target = Path(path)
    with read_connection() as source:
        if source is None:
            raise AppError("image_database_missing")
        # Never overwrite an earlier backup.
        descriptor = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        os.close(descriptor)
        with open_sqlite(target, timeout=5, row_factory=None) as destination:
            source.backup(destination)
            if destination.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise AppError("image_backup_invalid")
    return {
        "path": str(target.resolve()),
        "sha256": hashlib.sha256(target.read_bytes()).hexdigest(),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--owner", required=True)
    parser.add_argument("--account-id", required=True)
    parser.add_argument("--wiki-id", required=True)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--backup")
    args = parser.parse_args()
    if args.apply and not args.backup:
        parser.error("--apply requires --backup (new destination)")
    backup = backup_database(args.backup) if args.apply else None
    result = review_legacy_image_candidates(
        args.owner, args.account_id, args.wiki_id, dry_run=not args.apply
    )
    print(json.dumps({"applied": args.apply, "backup": backup, **result}, ensure_ascii=False))


if __name__ == "__main__":
    main()

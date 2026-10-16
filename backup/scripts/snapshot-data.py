"""Stream a volume tar with consistent SQLite snapshots; never modify the source.

Usage: python snapshot-data.py /source > volume.tar
Restore only into a separate, verified empty target while consumers are stopped.
"""

from __future__ import annotations

import sqlite3
import sys
import tarfile
import tempfile
from pathlib import Path


def snapshot(source: Path, output):
    source = source.resolve(strict=True)
    with tempfile.TemporaryDirectory(prefix="sffwiki-snapshot-") as temporary:
        databases = {}
        paths = sorted(source.rglob("*"))
        for index, path in enumerate(paths):
            if path.is_symlink() or not path.is_file():
                continue
            with path.open("rb") as handle:
                sqlite = handle.read(16) == b"SQLite format 3\x00"
            if not sqlite:
                continue
            target = Path(temporary) / str(index)
            with (
                sqlite3.connect(path.as_uri() + "?mode=ro", uri=True) as original,
                sqlite3.connect(target) as copied,
            ):
                original.backup(copied)
                if copied.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                    raise RuntimeError("SQLite snapshot integrity check failed")
            databases[path] = target
        companions = {
            Path(str(path) + suffix)
            for path in databases
            for suffix in ("-wal", "-shm", "-journal")
        }
        with tarfile.open(fileobj=output, mode="w|") as archive:
            for path in paths:
                if path in companions:
                    continue
                original = databases.get(path, path)
                archive.add(original, arcname=str(path.relative_to(source)), recursive=False)


if __name__ == "__main__":
    snapshot(Path(sys.argv[1]), sys.stdout.buffer)

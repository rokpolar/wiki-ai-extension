"""Validate regular backup files, archives and isolated SQLite copies; checksum every file."""

import argparse
import gzip
import hashlib
import json
import shutil
import sqlite3
import tarfile
import tempfile
from pathlib import Path, PurePosixPath


def checksum(path):
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def inspect_archive(path):
    with tarfile.open(
        path, "r:gz"
    ) as archive, tempfile.TemporaryDirectory() as temporary:
        for number, member in enumerate(archive):
            name = PurePosixPath(member.name)
            if name.is_absolute() or ".." in name.parts:
                raise ValueError("unsafe_backup_archive_path")
            if member.islnk() or member.issym():
                link = PurePosixPath(member.linkname)
                if link.is_absolute() or ".." in link.parts:
                    raise ValueError("unsafe_backup_archive_link")
            elif not (member.isfile() or member.isdir()):
                raise ValueError("unsafe_backup_archive_type")
            if not member.isfile():
                continue
            with archive.extractfile(member) as stream:
                prefix = stream.read(16)
                if prefix != b"SQLite format 3\x00":
                    continue
                # Never open the operating database or extract paths from the archive.
                database = Path(temporary) / str(number)
                with database.open("wb") as copied:
                    copied.write(prefix)
                    shutil.copyfileobj(stream, copied)
                with sqlite3.connect(
                    database.as_uri() + "?mode=ro&immutable=1", uri=True
                ) as conn:
                    if conn.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                        raise ValueError("backup_sqlite_integrity_failed")


def inspect(root):
    files = []
    for path in sorted(root.iterdir()):
        if path.name == "checksums.json":
            continue
        if path.is_symlink() or not path.is_file() or path.stat().st_size == 0:
            raise ValueError("backup_manifest_requires_nonempty_regular_files")
        if path.name.endswith(".gz"):
            size = 0
            with gzip.open(path, "rb") as stream:
                for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                    size += len(chunk)
            if not size:
                raise ValueError("empty_backup_payload")
        if path.name.endswith(".tar.gz"):
            inspect_archive(path)
        files.append(
            {"name": path.name, "bytes": path.stat().st_size, "sha256": checksum(path)}
        )
    if not files:
        raise ValueError("empty_backup")
    return {"version": 1, "backup_id": root.name, "files": files}


def verify(root, backup_id=None):
    manifest = root / "checksums.json"
    if manifest.is_symlink() or not manifest.is_file():
        raise ValueError("missing_regular_backup_manifest")
    expected = json.loads(manifest.read_text())
    current = inspect(root)
    current["backup_id"] = expected["backup_id"]
    if current != expected or (
        backup_id is not None and expected["backup_id"] != backup_id
    ):
        raise ValueError("backup_manifest_mismatch")
    return expected


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=["create", "verify"])
    parser.add_argument("root", type=Path)
    parser.add_argument("--backup-id")
    args = parser.parse_args()
    if args.root.is_symlink():
        raise ValueError("backup_root_must_be_an_immutable_directory")
    root = args.root.resolve(strict=True)
    if args.action == "create":
        current = inspect(root)
        current["backup_id"] = args.backup_id or root.name
        with (root / "checksums.json").open("x", encoding="utf-8") as handle:
            json.dump(current, handle, sort_keys=True)
    else:
        verify(root, args.backup_id)


if __name__ == "__main__":
    main()

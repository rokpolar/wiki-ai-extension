"""Copy the active managed index and visibility registry into a verifiable backup."""

import argparse
import json
import os
import re
import shutil
import sqlite3
import tempfile
from contextlib import closing, contextmanager
from pathlib import Path

from sffwiki_rag.generations import GenerationStore, digest, lock_generation, validate_generation


@contextmanager
def staging_destination(destination):
    destination = Path(destination).absolute()
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(f"destination already exists: {destination}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".rag-staging-", dir=destination.parent) as temporary:
        stage = Path(temporary) / "data"
        stage.mkdir(mode=0o700)
        yield stage
        for root, _, files in os.walk(stage, topdown=False):
            directory = Path(root)
            for name in files:
                path = directory / name
                path.chmod(0o600)
                with path.open("rb") as file:
                    os.fsync(file.fileno())
            GenerationStore._fsync(directory)
        if destination.exists() or destination.is_symlink():
            raise FileExistsError(f"destination already exists: {destination}")
        os.rename(stage, destination)
        GenerationStore._fsync(destination.parent)


def active_generation(control):
    with closing(sqlite3.connect(control.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        if db.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            raise ValueError("corrupt visibility registry")
        active = db.execute("SELECT value FROM meta WHERE key='active'").fetchone()
    if not active or not re.fullmatch(r"[a-f0-9]{64}", active[0]):
        raise ValueError("no valid active index")
    return active[0]


def create_backup(source, destination):
    store = GenerationStore(source)
    with staging_destination(destination) as stage:
        control = stage / "control.sqlite"
        with closing(store.reader()) as db, closing(sqlite3.connect(control)) as copy:
            db.backup(copy)
        generation = active_generation(control)
        original = store.root / "generations" / generation
        with lock_generation(original):
            manifest = validate_generation(original, generation)
            saved = stage / "generations" / generation
            shutil.copytree(original, saved)
            validate_generation(saved, generation)
        metadata = {
            "format": 1,
            "generation": generation,
            "index_version": manifest["index_version"],
            "control_sha256": digest(control),
            "generation_manifest_sha256": digest(saved / "manifest.json"),
        }
        (stage / "backup.json").write_text(json.dumps(metadata, sort_keys=True) + "\n")
    return metadata


def restore_backup(backup, destination):
    backup = Path(backup)
    metadata = json.loads((backup / "backup.json").read_text())
    control = backup / "control.sqlite"
    if metadata["format"] != 1 or digest(control) != metadata["control_sha256"]:
        raise ValueError("backup registry digest mismatch")
    generation = active_generation(control)
    original = backup / "generations" / generation
    if (
        generation != metadata["generation"]
        or digest(original / "manifest.json") != metadata["generation_manifest_sha256"]
    ):
        raise ValueError("backup generation mismatch")
    manifest = validate_generation(original, generation)
    if manifest["index_version"] != metadata["index_version"]:
        raise ValueError("backup index version mismatch")
    with staging_destination(destination) as stage:
        shutil.copyfile(control, stage / "control.sqlite")
        saved = stage / "generations" / generation
        shutil.copytree(original, saved)
        validate_generation(saved, generation)
        if digest(stage / "control.sqlite") != metadata["control_sha256"]:
            raise ValueError("backup changed while copying")
        store = GenerationStore(stage)
        with store.writer() as db:
            db.execute("UPDATE meta SET value='0' WHERE key='verified_at'")
            db.execute("UPDATE meta SET value=CAST(value AS INTEGER)+1 WHERE key='epoch'")
    return {"generation": generation, "requires_refresh": True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("create", "restore"))
    parser.add_argument("source", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    operation = create_backup if args.operation == "create" else restore_backup
    print(json.dumps(operation(args.source, args.destination), sort_keys=True))


if __name__ == "__main__":
    main()

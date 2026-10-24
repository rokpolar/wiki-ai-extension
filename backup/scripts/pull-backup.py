#!/usr/bin/env python3
"""Pull an immutable export into a private independent receiver; verify before changing current.

Usage: pull-backup.py user@host /var/backups/export /local/backup-root
       pull-backup.py --local /source/export /independent/receiver
"""

import argparse
import fcntl
import importlib.util
import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "backup_manifest", Path(__file__).with_name("backup-manifest.py")
)
manifest = importlib.util.module_from_spec(spec)
spec.loader.exec_module(manifest)
SAFE_PATH = re.compile(r"/[A-Za-z0-9_./-]+\Z")
SAFE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}\Z")


def pull(remote, export, destination):
    if remote and (not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.@:-]*", remote)):
        raise ValueError("invalid_remote_host")
    if not SAFE_PATH.fullmatch(export):
        raise ValueError("invalid_export_path")
    os.umask(0o077)
    destination.mkdir(parents=True, exist_ok=True)
    if destination.is_symlink():
        raise ValueError("receiver_root_must_not_be_a_symlink")
    destination = destination.resolve()
    destination.chmod(0o700)
    with (destination / ".pull.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        incoming = Path(tempfile.mkdtemp(prefix=".incoming-", dir=destination))
        temporary_link = destination / ".current-next"
        published = False
        try:

            def copy(source, target):
                if remote:
                    source = f"{remote}:{source}"
                # No -l: never preserve a source symlink as the offsite backup.
                subprocess.run(
                    ["rsync", "-rt", "--safe-links", "--", source, str(target)],
                    check=True,
                )

            copy(export.rstrip("/") + "/manifest.json", incoming / "manifest.json")
            if (incoming / "manifest.json").is_symlink():
                raise ValueError("export_manifest_must_be_a_regular_file")
            payload = json.loads((incoming / "manifest.json").read_text())
            components = payload.get("components", {})
            if (
                payload.get("version") != 1
                or not components
                or set(components) - {"mediawiki", "ai_extension"}
            ):
                raise ValueError("invalid_export_manifest")
            for name, component in components.items():
                identifier, source = component["backup_id"], component["path"]
                if (
                    not SAFE_ID.fullmatch(identifier)
                    or not SAFE_PATH.fullmatch(source)
                    or Path(source).name != identifier
                ):
                    raise ValueError("invalid_immutable_backup_path")
                target = incoming / name
                target.mkdir(mode=0o700)
                copy(source.rstrip("/") + "/", target / "")
                if (
                    manifest.checksum(target / "checksums.json")
                    != component["checksums_sha256"]
                ):
                    raise ValueError("export_manifest_checksum_mismatch")
                manifest.verify(target, identifier)
            # A verified, self-contained copy remains after the source is unavailable.
            final = destination / incoming.name.replace(".incoming-", "backup-", 1)
            incoming.rename(final)
            incoming = final
            temporary_link.symlink_to(final.name)
            os.replace(temporary_link, destination / "current")
            published = True
            return final
        finally:
            temporary_link.unlink(missing_ok=True)
            if not published:
                # A signal can arrive after os.replace succeeds but before the
                # published flag is assigned. Never delete the actual current.
                try:
                    is_current = (destination / "current").samefile(incoming)
                except FileNotFoundError:
                    is_current = False
                except OSError:
                    is_current = True  # Cannot prove it is safe to remove.
                if not is_current:
                    shutil.rmtree(incoming)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--local", action="store_true")
    parser.add_argument("paths", nargs="+")
    args = parser.parse_args()
    if args.local and len(args.paths) == 2:
        print(pull(None, args.paths[0], Path(args.paths[1])))
    elif not args.local and len(args.paths) == 3:
        print(pull(args.paths[0], args.paths[1], Path(args.paths[2])))
    else:
        parser.error("expected [host] export-root receiver-root")

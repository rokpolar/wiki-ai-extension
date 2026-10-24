"""Publish a manifest pinned to verified immutable component directories, never latest links."""

import argparse
import grp
import importlib.util
import json
import os
import re
import tempfile
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "backup_manifest", Path(__file__).with_name("backup-manifest.py")
)
manifest = importlib.util.module_from_spec(spec)
spec.loader.exec_module(manifest)


def _unique_object(pairs):
    result = {}
    for name, value in pairs:
        if name in result:
            raise ValueError("duplicate_export_manifest_key")
        result[name] = value
    return result


def load_export(path):
    """Validate the shared immutable pin format before a caller trusts its paths."""
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 1024 * 1024:
        raise ValueError("invalid_export_manifest_file")
    payload = json.loads(path.read_text(), object_pairs_hook=_unique_object)
    components = payload.get("components")
    if (
        payload.get("version") != 1
        or not isinstance(components, dict)
        or not components
        or set(components) - {"mediawiki", "ai_extension"}
    ):
        raise ValueError("invalid_export_manifest")
    for component in components.values():
        if not isinstance(component, dict):
            raise ValueError("invalid_export_pin")
        identifier = component.get("backup_id", "")
        source = component.get("path", "")
        checksum = component.get("checksums_sha256", "")
        if (
            not isinstance(identifier, str)
            or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}", identifier)
            or not isinstance(source, str)
            or not Path(source).is_absolute()
            or ".." in Path(source).parts
            or Path(source).name != identifier
            or not isinstance(checksum, str)
            or not re.fullmatch(r"[a-f0-9]{64}", checksum)
        ):
            raise ValueError("invalid_export_pin")
    return payload


def retention_pins(path, root):
    """Protect every currently exported backup; uncertain evidence stops pruning."""
    if not path.exists() and not path.is_symlink():
        return []  # No export has been published yet.
    payload = load_export(path)
    protected = []
    for component in payload["components"].values():
        source = Path(component["path"])
        if source.resolve(strict=True) != source or not source.is_dir():
            raise ValueError("export_pin_is_not_an_immutable_directory")
        checksums = source / "checksums.json"
        if checksums.is_symlink() or not checksums.is_file():
            raise ValueError("missing_export_pin_checksums")
        if manifest.checksum(checksums) != component["checksums_sha256"]:
            raise ValueError("export_pin_checksums_mismatch")
        record = json.loads(checksums.read_text(), object_pairs_hook=_unique_object)
        if record.get("backup_id") != component["backup_id"]:
            raise ValueError("export_pin_backup_id_mismatch")
        if source.parent == root.resolve(strict=True):
            protected.append(str(source))
    return protected


def publish(output, components, group=""):
    payload = {"version": 1, "components": {}}
    for name, root in components.items():
        source = (root / "latest").resolve(strict=True)
        if source.parent != root.resolve() or source.name.startswith("."):
            raise ValueError("latest_must_point_to_an_immutable_backup")
        manifest.verify(source, source.name)
        payload["components"][name] = {
            "backup_id": source.name,
            "path": str(source),
            "checksums_sha256": manifest.checksum(source / "checksums.json"),
        }
    fd, temporary = tempfile.mkstemp(prefix=".manifest-", dir=output.parent)
    try:
        with os.fdopen(fd, "w") as stream:
            # Set access on the private temporary inode. Permission failures must
            # leave the previous advertised manifest and its mode untouched.
            if group:
                os.fchown(stream.fileno(), -1, grp.getgrnam(group).gr_gid)
            os.fchmod(stream.fileno(), 0o640 if group else 0o600)
            json.dump(payload, stream, sort_keys=True)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, output)
    finally:
        Path(temporary).unlink(missing_ok=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--group", default="")
    parser.add_argument("--protect-backup-root", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("mediawiki", nargs="?", type=Path)
    parser.add_argument("ai_extension", nargs="?", type=Path)
    args = parser.parse_args()
    if args.protect_backup_root:
        for protected in retention_pins(args.output, args.protect_backup_root):
            print(protected)
    else:
        if args.mediawiki is None:
            parser.error("mediawiki backup root is required")
        components = {"mediawiki": args.mediawiki}
        if args.ai_extension:
            components["ai_extension"] = args.ai_extension
        publish(args.output, components, args.group)

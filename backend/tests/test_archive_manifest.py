"""Archived source is preserved independently of its inactive runtime."""

import hashlib
import json
from pathlib import Path


def test_archived_files_match_the_preservation_manifest():
    root = Path(__file__).parents[2]
    manifest = json.loads((root / "archive/manifest.json").read_text())
    assert manifest["baseline_commit"] == "5c79b4cf16bf5efeebc533881479658267aeacb1"
    assert len(manifest["files"]) > 50
    for entry in manifest["files"]:
        path = (root / entry["archive_path"]).resolve()
        assert path.is_relative_to(root / "archive")
        assert hashlib.sha256(path.read_bytes()).hexdigest() == entry["archive_sha256"]
        assert entry["same_source"] == (entry["archive_sha256"] == entry["baseline_sha256"])
        if not entry["same_source"]:
            baseline = (root / entry["baseline_copy_path"]).resolve()
            assert baseline.is_relative_to(root / "archive/baseline")
            assert hashlib.sha256(baseline.read_bytes()).hexdigest() == entry["baseline_sha256"]
            assert entry["change_note"].strip()

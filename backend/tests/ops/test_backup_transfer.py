"""Immutable backup publication and independent receiver verification with synthetic data."""

import grp
import gzip
import importlib.util
import io
import json
import os
import shutil
import sqlite3
import stat
import subprocess
import tarfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[3]
SCRIPTS = ROOT / "backup/scripts"


def module(name):
    spec = importlib.util.spec_from_file_location(name.replace("-", "_"), SCRIPTS / (name + ".py"))
    value = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(value)
    return value


def archive(path, content=b"synthetic data", name="file.txt"):
    with tarfile.open(path, "w:gz") as tar:
        info = tarfile.TarInfo(name)
        info.size = len(content)
        tar.addfile(info, io.BytesIO(content))


def source_backup(tmp_path):
    root = tmp_path / "server"
    source = root / "wiki" / "2026-10-24_unique"
    source.mkdir(parents=True)
    (source / "database.sql.gz").write_bytes(gzip.compress(b"CREATE TABLE test (id INT);"))
    database = tmp_path / "sqlite.db"
    with sqlite3.connect(database) as conn:
        conn.execute("CREATE TABLE drafts (body TEXT)")
        conn.execute("INSERT INTO drafts VALUES ('preserved original')")
    archive(source / "filesystem.tar.gz", database.read_bytes(), "data/drafts.sqlite3")
    manifest = module("backup-manifest")
    (source / "checksums.json").write_text(json.dumps(manifest.inspect(source)))
    (source.parent / "latest").symlink_to(source.name)
    export = root / "export"
    export.mkdir()
    module("export-backup").publish(export / "manifest.json", {"mediawiki": source.parent})
    return source, export


def test_independent_receiver_has_regular_archives_and_restorable_sqlite(tmp_path):
    source, export = source_backup(tmp_path)
    receiver = tmp_path / "independent-receiver"
    result = module("pull-backup").pull(None, str(export), receiver)
    assert (receiver / "current").resolve() == result
    component = result / "mediawiki"
    assert all(p.is_file() and not p.is_symlink() for p in component.iterdir())
    shutil.rmtree(source.parent.parent)
    assert gzip.decompress((component / "database.sql.gz").read_bytes()).startswith(b"CREATE")
    with tarfile.open(component / "filesystem.tar.gz") as tar:
        restored = tmp_path / "restored.sqlite3"
        restored.write_bytes(tar.extractfile("data/drafts.sqlite3").read())
    with sqlite3.connect(restored) as conn:
        assert conn.execute("SELECT * FROM drafts").fetchall() == [("preserved original",)]


@pytest.mark.parametrize("failure", ["checksum", "gzip", "sqlite", "missing", "symlink"])
def test_failed_transfer_keeps_previous_current(tmp_path, failure):
    source, export = source_backup(tmp_path)
    receiver = tmp_path / "receiver"
    puller = module("pull-backup")
    previous = puller.pull(None, str(export), receiver)
    target = source / "filesystem.tar.gz"
    if failure == "checksum":
        target.write_bytes(target.read_bytes() + b"changed")
    elif failure == "gzip":
        target.write_bytes(b"not gzip")
    elif failure == "sqlite":
        archive(target, b"SQLite format 3\x00" + b"broken" * 100)
        # Even matching checksums cannot bless an invalid SQLite copy.
        metadata = json.loads((source / "checksums.json").read_text())
        for item in metadata["files"]:
            if item["name"] == target.name:
                item.update(bytes=target.stat().st_size, sha256=puller.manifest.checksum(target))
        (source / "checksums.json").write_text(json.dumps(metadata))
        meta = json.loads((export / "manifest.json").read_text())
        meta["components"]["mediawiki"]["checksums_sha256"] = puller.manifest.checksum(
            source / "checksums.json"
        )
        (export / "manifest.json").write_text(json.dumps(meta))
    elif failure == "missing":
        target.unlink()
    else:
        target.unlink()
        target.symlink_to(tmp_path / "outside")
    with pytest.raises(
        (ValueError, OSError, subprocess.CalledProcessError, sqlite3.Error, tarfile.TarError)
    ):
        puller.pull(None, str(export), receiver)
    assert (receiver / "current").resolve() == previous
    assert not list(receiver.glob(".incoming-*"))
    assert (previous / "mediawiki/database.sql.gz").is_file()


def test_export_pins_real_backup_not_moving_latest(tmp_path):
    source, export = source_backup(tmp_path)
    meta = json.loads((export / "manifest.json").read_text())
    assert meta["components"]["mediawiki"]["path"] == str(source)
    (source.parent / "latest").unlink()
    (source.parent / "latest").symlink_to("other-missing-backup")
    result = module("pull-backup").pull(None, str(export), tmp_path / "receiver")
    assert (result / "mediawiki/database.sql.gz").is_file()


def test_configured_missing_backup_group_fails_closed_before_archiving(tmp_path):
    script = SCRIPTS / "backup-common.sh"
    result = subprocess.run(
        [
            "bash",
            "-c",
            'source "$1"; getent() { return 1; }; die() { exit 1; }; backup_begin',
            "test",
            str(script),
        ],
        env={**os.environ, "BACKUP_GROUP": "missing", "BACKUP_ROOT": str(tmp_path / "backups")},
        capture_output=True,
    )
    assert result.returncode != 0
    assert not (tmp_path / "backups").exists()


def test_backup_lock_refuses_concurrent_attempt_before_staging(tmp_path):
    import fcntl

    root = tmp_path / "backups"
    root.mkdir()
    with (root / ".backup.lock").open("w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        result = subprocess.run(
            [
                "bash",
                "-c",
                'source "$1"; die() { exit 1; }; backup_begin',
                "test",
                str(SCRIPTS / "backup-common.sh"),
            ],
            env={**os.environ, "BACKUP_GROUP": "", "BACKUP_ROOT": str(root)},
            capture_output=True,
        )
        assert result.returncode != 0
        assert not list(root.glob(".incoming.*"))


def test_retention_preserves_current_and_previous_success(tmp_path):
    root = tmp_path / "backups"
    old, stale = root / "old-success", root / "stale-success"
    for path in [old, stale]:
        path.mkdir(parents=True)
        (path / "preserved").write_text("previous")
        os.utime(path, (1, 1))
    (root / "latest").symlink_to(old.name)
    result = subprocess.run(
        [
            "bash",
            "-c",
            """set -euo pipefail
umask 077
source "$1"
die() { exit 1; }
backup_begin
printf 'CREATE TABLE test (id INT);' | gzip > "$_backup_attempt_dir/database.sql.gz"
backup_publish "$_backup_attempt_dir"
""",
            "test",
            str(SCRIPTS / "backup-common.sh"),
        ],
        env={
            **os.environ,
            "BACKUP_ROOT": str(root),
            "BACKUP_GROUP": "",
            "RETENTION_DAYS": "1",
            "SCRIPT_DIR": str(SCRIPTS),
        },
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
    assert old.is_dir()
    assert not stale.exists()
    assert (root / "latest").resolve() != old
    assert (root / "latest/database.sql.gz").is_file()


@pytest.mark.parametrize("failure", ["dump", "empty", "tar", ""])
def test_wiki_backup_validates_before_atomic_publication(tmp_path, failure):
    project = tmp_path / "project"
    scripts = project / "backup/scripts"
    scripts.mkdir(parents=True)
    (project / "ops").mkdir()
    shutil.copyfile(ROOT / "ops/common.sh", project / "ops/common.sh")
    for name in ["backup-common.sh", "backup-manifest.py", "wiki-backup.sh"]:
        shutil.copyfile(SCRIPTS / name, scripts / name)
    original = (scripts / "wiki-backup.sh").read_text()
    (scripts / "wiki-backup.sh").write_text(original.removesuffix('\nmain "$@"\n'))
    wiki = tmp_path / "wiki"
    wiki.mkdir()
    (wiki / "LocalSettings.php").write_text("<?php /* synthetic */")
    for name in ["images", "extensions"]:
        (wiki / name).mkdir()
    backups = tmp_path / "backups"
    previous = backups / "same-stamp"
    previous.mkdir(parents=True)
    (previous / "preserved").write_text("verified old success")
    (backups / "latest").symlink_to(previous.name)
    result = subprocess.run(
        [
            "bash",
            "-c",
            """source "$1"
date() { printf 'same-stamp\\n'; }
docker() {
  case "$*" in
    inspect*) echo true;;
    *'mysql --version'*) echo 'mariadb 11';;
    *'mariadb-dump'*)
      [[ "$TEST_FAILURE" != dump ]] || return 1
      [[ "$TEST_FAILURE" != empty ]] || return 0
      printf 'CREATE TABLE test (id INT);\\n';;
    *) return 1;;
  esac
}
tar() { [[ "$TEST_FAILURE" != tar ]] || return 1; command tar "$@"; }
main
""",
            "test",
            str(scripts / "wiki-backup.sh"),
        ],
        env={
            **os.environ,
            "WIKI_DIR": str(wiki),
            "MYSQL_PASSWORD": "synthetic-private",
            "BACKUP_ROOT": str(backups),
            "BACKUP_GROUP": "",
            "RETENTION_DAYS": "0",
            "TEST_FAILURE": failure,
        },
        text=True,
        capture_output=True,
    )
    assert (result.returncode != 0) == bool(failure), result.stdout + result.stderr
    assert (previous / "preserved").read_text() == "verified old success"
    assert "synthetic-private" not in result.stdout + result.stderr
    assert not list(backups.glob(".incoming.*"))
    if failure:
        assert (backups / "latest").resolve() == previous
    else:
        current = (backups / "latest").resolve()
        assert current != previous
        module("backup-manifest").verify(current, current.name)
        assert gzip.decompress((current / "database.sql.gz").read_bytes())


@pytest.mark.parametrize("operation", ["fchown", "fchmod"])
def test_export_permission_failure_preserves_previous_manifest(tmp_path, monkeypatch, operation):
    source, export = source_backup(tmp_path)
    output = export / "manifest.json"
    output.chmod(0o640)
    before = output.read_bytes(), output.stat().st_gid, stat.S_IMODE(output.stat().st_mode)
    publisher = module("export-backup")

    def deny(*_):
        raise PermissionError("synthetic permission failure")

    monkeypatch.setattr(publisher.os, operation, deny)
    with pytest.raises(PermissionError):
        publisher.publish(output, {"mediawiki": source.parent}, grp.getgrgid(os.getgid()).gr_name)
    assert (
        output.read_bytes(),
        output.stat().st_gid,
        stat.S_IMODE(output.stat().st_mode),
    ) == before
    assert not list(export.glob(".manifest-*"))


def test_export_publishes_group_permissions_on_atomic_replacement(tmp_path, monkeypatch):
    source, export = source_backup(tmp_path)
    publisher = module("export-backup")
    replace = publisher.os.replace
    observed = []

    def inspect_before_publish(temporary, output):
        info = Path(temporary).stat()
        observed.append((info.st_gid, stat.S_IMODE(info.st_mode)))
        replace(temporary, output)

    monkeypatch.setattr(publisher.os, "replace", inspect_before_publish)
    publisher.publish(
        export / "manifest.json", {"mediawiki": source.parent}, grp.getgrgid(os.getgid()).gr_name
    )
    assert observed == [(os.getgid(), 0o640)]


@pytest.mark.parametrize("failure", ["backup", "lock"])
def test_daily_failure_keeps_previous_export_group_readable(tmp_path, failure):
    import fcntl

    export = tmp_path / "export"
    export.mkdir(mode=0o750)
    output = export / "manifest.json"
    output.write_text("previous verified manifest")
    output.chmod(0o640)
    failing_backup = tmp_path / "backup.sh"
    failing_backup.write_text("#!/bin/bash\nexit 1\n")
    failing_backup.chmod(0o700)
    with (export / ".backup.lock").open("w") as lock:
        if failure == "lock":
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        result = subprocess.run(
            [
                "bash",
                "-c",
                'getent() { return 0; }; source "$1"',
                "test",
                str(SCRIPTS / "daily-backup.sh"),
            ],
            env={
                **os.environ,
                "SFFWIKI_OPS_CONFIG": str(tmp_path / "absent-ops.conf"),
                "SFFWIKI_BACKUP_CONFIG": str(tmp_path / "absent-backup.conf"),
                "EXPORT_ROOT": str(export),
                "BACKUP_GROUP": grp.getgrgid(os.getgid()).gr_name,
                "SFFWIKI_BACKUP_SCRIPT": str(failing_backup),
            },
            capture_output=True,
            text=True,
        )
    assert result.returncode != 0
    assert stat.S_IMODE(export.stat().st_mode) == 0o750
    assert export.stat().st_gid == os.getgid()
    assert output.read_text() == "previous verified manifest"
    assert stat.S_IMODE(output.stat().st_mode) == 0o640


def test_receiver_interrupt_after_current_replace_never_deletes_current(tmp_path, monkeypatch):
    _source, export = source_backup(tmp_path)
    receiver = tmp_path / "receiver"
    puller = module("pull-backup")
    previous = puller.pull(None, str(export), receiver)
    replace = puller.os.replace

    def interrupt_after_replace(source, target):
        replace(source, target)
        if Path(target) == receiver / "current":
            raise KeyboardInterrupt("synthetic signal at commit boundary")

    monkeypatch.setattr(puller.os, "replace", interrupt_after_replace)
    with pytest.raises(KeyboardInterrupt):
        puller.pull(None, str(export), receiver)
    current = (receiver / "current").resolve(strict=True)
    assert current != previous
    assert (current / "mediawiki/database.sql.gz").is_file()
    assert previous.is_dir()
    puller.manifest.verify(current / "mediawiki")


@pytest.mark.parametrize("invalid", ["", "json", "checksum", "missing", "duplicate"])
def test_retention_protects_configured_export_pins_or_stops_conservatively(tmp_path, invalid):
    pinned, export = source_backup(tmp_path)
    root = pinned.parent
    previous, stale, fresh = (root / name for name in ["previous", "stale", "fresh"])
    for path in [previous, stale, fresh]:
        path.mkdir()
        (path / "preserved").write_text("old backup")
    for path in [pinned, previous, stale]:
        os.utime(path, (1, 1))
    (root / "latest").unlink()
    (root / "latest").symlink_to(previous.name)
    manifest_path = export / "manifest.json"
    if invalid == "json":
        manifest_path.write_text("{incomplete")
    elif invalid == "checksum":
        payload = json.loads(manifest_path.read_text())
        payload["components"]["mediawiki"]["checksums_sha256"] = "0" * 64
        manifest_path.write_text(json.dumps(payload))
    elif invalid == "missing":
        payload = json.loads(manifest_path.read_text())
        payload["components"]["mediawiki"]["path"] = str(root / "missing-backup")
        payload["components"]["mediawiki"]["backup_id"] = "missing-backup"
        manifest_path.write_text(json.dumps(payload))
    elif invalid == "duplicate":
        manifest_path.write_text('{"version":1,"components":{},"components":{}}')
    config = tmp_path / "backup.conf"
    config.write_text(f'EXPORT_ROOT="{export}"\n')
    environment = {
        **os.environ,
        "BACKUP_ROOT": str(root),
        "BACKUP_GROUP": "",
        "RETENTION_DAYS": "1",
        "SCRIPT_DIR": str(SCRIPTS),
        "SFFWIKI_BACKUP_CONFIG": str(config),
    }
    environment.pop("EXPORT_ROOT", None)
    result = subprocess.run(
        [
            "bash",
            "-c",
            """set -euo pipefail
umask 077
source "$1"
die() { echo "$*" >&2; exit 1; }
backup_begin
printf 'CREATE TABLE test (id INT);' | gzip > "$_backup_attempt_dir/database.sql.gz"
backup_publish "$_backup_attempt_dir"
""",
            "test",
            str(SCRIPTS / "backup-common.sh"),
        ],
        env=environment,
        capture_output=True,
        text=True,
    )
    assert (result.returncode != 0) == bool(invalid), result.stdout + result.stderr
    assert pinned.is_dir()
    assert previous.is_dir()
    assert fresh.is_dir()
    assert stale.exists() == bool(invalid)
    if invalid:
        assert "retention stopped" in result.stderr
    assert (root / "latest/database.sql.gz").is_file()

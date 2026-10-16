"""Backup/restore proof on isolated data; never uses Docker or the operating DB."""

import grp
import importlib.util
import io
import os
import sqlite3
import stat
import subprocess
import tarfile
from pathlib import Path

import pytest


def _run_backup(tmp_path, *, group_exists=True, fail_chgrp=False):
    project = tmp_path / "project"
    scripts = project / "backup/scripts"
    scripts.mkdir(parents=True)
    script = Path(__file__).parents[2] / "backup/scripts/ai-extension-backup.sh"
    source = script.read_text()
    assert source.endswith('\nmain "$@"\n')
    test_script = scripts / script.name
    test_script.write_text(source.removesuffix('\nmain "$@"\n'))
    (project / "docker-compose.yml").write_text("services: {}\n")
    (project / ".env").write_text("SYNTHETIC_TEST_CONFIG=1\n")
    (project / ".env").chmod(0o600)
    static = project / "backend/static"
    static.mkdir(parents=True)
    (static / "test.txt").write_text("synthetic UI\n")
    backups = tmp_path / "backups"
    result = subprocess.run(
        [
            "bash",
            "-c",
            r"""
source "$1"
getent() { [[ "$TEST_GROUP_EXISTS" == "1" ]]; }
backup_redis() { printf 'test redis' | gzip > "$1/redis.rdb.gz"; chmod 600 "$1/redis.rdb.gz"; }
backup_volumes() {
  local name
  for name in plugin_data approval_data draft_data; do
    printf 'test volume' | gzip > "$1/$name.tar.gz"
  done
}
write_manifest() { printf 'test manifest\n' > "$1/manifest.txt"; }
if [[ "$TEST_FAIL_CHGRP" == "1" ]]; then
  chgrp() { return 1; }
fi
main
""",
            "backup-test",
            str(test_script),
        ],
        env={
            **os.environ,
            "BACKUP_ROOT": str(backups),
            "BACKUP_GROUP": grp.getgrgid(os.getgid()).gr_name,
            "RETENTION_DAYS": "0",
            "TEST_GROUP_EXISTS": "1" if group_exists else "0",
            "TEST_FAIL_CHGRP": "1" if fail_chgrp else "0",
        },
        text=True,
        capture_output=True,
    )
    return result, project, backups


@pytest.mark.parametrize("group_exists", [True, False])
def test_backup_files_allow_only_owner_and_configured_sync_group(tmp_path, group_exists):
    result, project, backups = _run_backup(tmp_path, group_exists=group_exists)
    assert result.returncode == 0, result.stdout + result.stderr
    destination = (backups / "latest").resolve(strict=True)
    expected_files = {
        "config.tar.gz",
        "static.tar.gz",
        "redis.rdb.gz",
        "plugin_data.tar.gz",
        "approval_data.tar.gz",
        "draft_data.tar.gz",
        "manifest.txt",
    }
    assert {path.name for path in destination.iterdir()} == expected_files
    for path in [*destination.iterdir(), backups / "latest.txt"]:
        assert stat.S_IMODE(path.stat().st_mode) == (0o640 if group_exists else 0o600)
        if group_exists:
            assert path.stat().st_gid == os.getgid()
    for directory in (destination, backups):
        assert stat.S_IMODE(directory.stat().st_mode) == (0o750 if group_exists else 0o700)
    assert stat.S_IMODE((project / ".env").stat().st_mode) == 0o600


def test_backup_group_permission_failure_does_not_publish_latest(tmp_path):
    result, _, backups = _run_backup(tmp_path, fail_chgrp=True)
    assert result.returncode != 0
    assert not (backups / "latest").exists()


def test_consistent_wal_snapshot_restores_sqlite_and_draft_files(tmp_path):
    script = Path(__file__).parents[2] / "backup/scripts/snapshot-data.py"
    spec = importlib.util.spec_from_file_location("snapshot_data", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    source = tmp_path / "volume"
    source.mkdir()
    database = source / "plugin.sqlite3"
    with sqlite3.connect(database) as original:
        original.execute("PRAGMA journal_mode=WAL")
        original.execute("CREATE TABLE drafts (id TEXT PRIMARY KEY, body TEXT, hash TEXT)")
        original.execute(
            "INSERT INTO drafts VALUES ('drf_preserved','원문<ref>출처</ref>[[분류:케이스]]','unchanged')"
        )
        original.commit()
        (source / "image.bin").write_bytes(b"preserved-image")
        # SQLite read marks in shared memory may change; DB/WAL and user files must not.
        before = {p.name: p.read_bytes() for p in source.iterdir() if not p.name.endswith("-shm")}
        payload = io.BytesIO()
        module.snapshot(source, payload)
        assert {
            p.name: p.read_bytes() for p in source.iterdir() if not p.name.endswith("-shm")
        } == before
        restored = tmp_path / "restored"
        restored.mkdir()
        payload.seek(0)
        with tarfile.open(fileobj=payload) as archive:
            assert not any(name.endswith(("-wal", "-shm")) for name in archive.getnames())
            archive.extractall(restored, filter="data")
        with sqlite3.connect(restored / "plugin.sqlite3") as copied:
            assert copied.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
            assert (
                copied.execute("SELECT * FROM drafts").fetchall()
                == original.execute("SELECT * FROM drafts").fetchall()
            )
        assert (restored / "image.bin").read_bytes() == b"preserved-image"


def test_clean_wal_snapshot_never_opens_readonly_source(tmp_path, monkeypatch):
    script = Path(__file__).parents[2] / "backup/scripts/snapshot-data.py"
    spec = importlib.util.spec_from_file_location("snapshot_data", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    source = tmp_path / "volume"
    source.mkdir()
    database = source / "approvals.sqlite3"
    original = sqlite3.connect(database)
    original.execute("PRAGMA journal_mode=WAL")
    original.execute("CREATE TABLE approvals (id TEXT, status TEXT)")
    original.execute("INSERT INTO approvals VALUES ('preserved', 'approved')")
    original.commit()
    original.close()
    assert not Path(str(database) + "-wal").exists()
    before = {path.name: path.read_bytes() for path in source.iterdir()}
    connect = sqlite3.connect

    def readonly_mount(value, *args, **kwargs):
        if str(value).startswith(database.as_uri()):
            raise sqlite3.OperationalError("unable to open database file")
        return connect(value, *args, **kwargs)

    monkeypatch.setattr(module.sqlite3, "connect", readonly_mount)
    payload = io.BytesIO()
    module.snapshot(source, payload)
    assert {path.name: path.read_bytes() for path in source.iterdir()} == before
    payload.seek(0)
    restored = tmp_path / "restored"
    restored.mkdir()
    with tarfile.open(fileobj=payload) as archive:
        archive.extractall(restored, filter="data")
    with connect(restored / "approvals.sqlite3") as copied:
        assert copied.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert copied.execute("SELECT * FROM approvals").fetchall() == [("preserved", "approved")]


def test_snapshot_rejects_clean_database_changed_during_copy(tmp_path, monkeypatch):
    script = Path(__file__).parents[2] / "backup/scripts/snapshot-data.py"
    spec = importlib.util.spec_from_file_location("snapshot_data", script)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    source = tmp_path / "volume"
    source.mkdir()
    database = source / "approvals.sqlite3"
    original = sqlite3.connect(database)
    original.execute("CREATE TABLE approvals (id TEXT)")
    original.commit()
    original.close()
    copy = module.shutil.copyfile

    def changing_source(src, dest):
        result = copy(src, dest)
        writer = sqlite3.connect(src)
        writer.execute("INSERT INTO approvals VALUES ('concurrent')")
        writer.commit()
        writer.close()
        return result

    monkeypatch.setattr(module.shutil, "copyfile", changing_source)
    payload = io.BytesIO()
    with pytest.raises(RuntimeError, match="source changed"):
        module.snapshot(source, payload)
    assert payload.getvalue() == b""

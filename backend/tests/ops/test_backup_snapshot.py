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


def _run_backup(
    tmp_path,
    *,
    group_exists=True,
    fail_chgrp=False,
    redis_mode="",
    with_previous=False,
    fixed_stamp=False,
    failure_stage="",
):
    project = tmp_path / "project"
    scripts = project / "backup/scripts"
    scripts.mkdir(parents=True)
    script = Path(__file__).parents[3] / "backup/scripts/ai-extension-backup.sh"
    source = script.read_text()
    assert source.endswith('\nmain "$@"\n')
    test_script = scripts / script.name
    test_script.write_text(source.removesuffix('\nmain "$@"\n'))
    import shutil

    for name in ["backup-common.sh", "backup-manifest.py", "export-backup.py"]:
        shutil.copyfile(script.parent / name, scripts / name)
    (project / "ops").mkdir()
    shutil.copyfile(script.parents[2] / "ops/common.sh", project / "ops/common.sh")
    (project / "docker-compose.yml").write_text("services: {}\n")
    (project / ".env").write_text("SYNTHETIC_TEST_CONFIG=1\n")
    (project / ".env").chmod(0o600)
    static = project / "backend/static"
    static.mkdir(parents=True)
    (static / "test.txt").write_text("synthetic UI\n")
    backups = tmp_path / "backups"
    if with_previous:
        previous = backups / ("fixed-stamp" if fixed_stamp else "previous")
        previous.mkdir(parents=True)
        (previous / "preserved.txt").write_text("previous verified backup")
        (backups / "latest").symlink_to(previous)
        (backups / "latest.txt").write_text(previous.name + "\n")
    result = subprocess.run(
        [
            "bash",
            "-c",
            r"""
source "$1"
if [[ "$TEST_FIXED_STAMP" == "1" ]]; then
  date() { printf 'fixed-stamp\n'; }
fi
getent() { [[ "$TEST_GROUP_EXISTS" == "1" ]]; }
if [[ -z "$TEST_REDIS_MODE" ]]; then
  backup_redis() { printf 'test redis' | gzip > "$1/redis.rdb.gz"; chmod 600 "$1/redis.rdb.gz"; }
else
  container_running() { [[ "$TEST_REDIS_MODE" != "stopped" ]]; }
  sleep() { :; }
  docker() {
    case "$*" in
      *'redis-cli --raw INFO persistence')
        local calls=0 saves=5 progress=0 status=ok
        [[ ! -f "$REDIS_TEST_COUNTER" ]] || read -r calls < "$REDIS_TEST_COUNTER"
        echo "$((calls + 1))" > "$REDIS_TEST_COUNTER"
        if (( calls > 0 )); then
          saves=6
          [[ "$TEST_REDIS_MODE" != "timeout" ]] || progress=1
          [[ "$TEST_REDIS_MODE" != "failure" ]] || status=err
          [[ "$TEST_REDIS_MODE" != "stale" ]] || saves=5
        fi
        printf 'rdb_saves:%s\r\nrdb_bgsave_in_progress:%s\r\nrdb_last_bgsave_status:%s\r\n' "$saves" "$progress" "$status"
        ;;
      *'redis-cli --raw BGSAVE')
        if [[ "$TEST_REDIS_MODE" == "rejected" ]]; then
          echo 'ERR Background save already in progress'
        else
          echo 'Background saving started'
        fi
        ;;
      *'test -f /data/dump.rdb') [[ "$TEST_REDIS_MODE" != "missing" ]];;
      'cp '*) printf 'verified snapshot' > "$3";;
      *) return 1;;
    esac
  }
fi
backup_volumes() {
  if [[ "$TEST_FAILURE_STAGE" == "volumes" ]]; then
    printf 'partial volume' > "$1/plugin_data.tar.gz"
    return 1
  fi
  if [[ "$TEST_FAILURE_STAGE" == "interrupt" ]]; then kill -TERM "$$"; fi
  local name
  for name in plugin_data approval_data draft_data; do
    tar -czf "$1/$name.tar.gz" -C "$AI_EXTENSION_DIR/backend/static" test.txt
  done
}
write_manifest() {
  if [[ "$TEST_FAILURE_STAGE" == "manifest" ]]; then return 1; fi
  printf 'test manifest\n' > "$1/manifest.txt"
}
if [[ "$TEST_FAIL_CHGRP" == "1" ]]; then
  chgrp() { return 1; }
elif [[ "$TEST_FAILURE_STAGE" == "metadata" ]]; then
  chgrp() {
    if [[ "$2" == "$BACKUP_ROOT"/.latest.* ]]; then return 1; fi
    command chgrp "$@"
  }
fi
if [[ "$TEST_FAILURE_STAGE" == "after_publish" ]]; then
  find() {
    if [[ " $* " == *' -mtime '* ]]; then return 1; fi
    command find "$@"
  }
fi
main
""",
            "backup-test",
            str(test_script),
        ],
        env={
            **os.environ,
            "BACKUP_ROOT": str(backups),
            "BACKUP_GROUP": grp.getgrgid(os.getgid()).gr_name if group_exists else "",
            "RETENTION_DAYS": "1" if failure_stage == "after_publish" else "0",
            "TEST_GROUP_EXISTS": "1" if group_exists else "0",
            "TEST_FAIL_CHGRP": "1" if fail_chgrp else "0",
            "TEST_REDIS_MODE": redis_mode,
            "TEST_FIXED_STAMP": "1" if fixed_stamp else "0",
            "TEST_FAILURE_STAGE": failure_stage,
            "REDIS_BACKUP_TIMEOUT_SEC": "2",
            "REDIS_TEST_COUNTER": str(tmp_path / "redis-counter"),
        },
        text=True,
        capture_output=True,
        timeout=15,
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
        "checksums.json",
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
    assert {p.name for p in backups.iterdir()} <= {".backup.lock"}


@pytest.mark.parametrize("mode", ["timeout", "failure", "stale", "rejected", "missing", "stopped"])
def test_redis_backup_failure_preserves_previous_latest(tmp_path, mode):
    result, _, backups = _run_backup(tmp_path, redis_mode=mode, with_previous=True)
    assert result.returncode != 0
    assert "Redis dump OK" not in result.stdout
    assert (backups / "latest").resolve() == backups / "previous"
    assert (backups / "latest.txt").read_text() == "previous\n"
    assert (backups / "latest/preserved.txt").read_text() == "previous verified backup"
    assert stat.S_IMODE(backups.stat().st_mode) == 0o750
    assert backups.stat().st_gid == os.getgid()
    assert {p.name for p in backups.iterdir() if p.name != ".backup.lock"} == {
        "previous",
        "latest",
        "latest.txt",
    }


def test_redis_backup_accepts_a_new_successful_snapshot(tmp_path):
    import gzip

    result, _, backups = _run_backup(tmp_path, redis_mode="success", with_previous=True)
    assert result.returncode == 0, result.stdout + result.stderr
    assert (backups / "latest").resolve() != backups / "previous"
    assert gzip.decompress((backups / "latest/redis.rdb.gz").read_bytes()) == b"verified snapshot"


def test_consistent_wal_snapshot_restores_sqlite_and_draft_files(tmp_path):
    script = Path(__file__).parents[3] / "backup/scripts/snapshot-data.py"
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
    script = Path(__file__).parents[3] / "backup/scripts/snapshot-data.py"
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
    script = Path(__file__).parents[3] / "backup/scripts/snapshot-data.py"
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


def test_failed_backup_retry_cannot_overwrite_same_timestamp_destination(tmp_path):
    result, _, backups = _run_backup(
        tmp_path, redis_mode="timeout", with_previous=True, fixed_stamp=True
    )
    assert result.returncode != 0
    assert (backups / "latest").resolve() == backups / "fixed-stamp"
    assert (backups / "latest.txt").read_text() == "fixed-stamp\n"
    assert {p.name for p in (backups / "fixed-stamp").iterdir()} == {"preserved.txt"}
    assert {p.name for p in backups.iterdir() if p.name != ".backup.lock"} == {
        "fixed-stamp",
        "latest",
        "latest.txt",
    }


@pytest.mark.parametrize("stage", ["volumes", "manifest", "metadata", "interrupt"])
def test_failed_or_interrupted_attempt_removes_its_archives_and_temporary_metadata(tmp_path, stage):
    result, _, backups = _run_backup(tmp_path, failure_stage=stage, with_previous=True)
    assert result.returncode != 0
    if stage == "interrupt":
        assert result.returncode == 143
    assert {p.name for p in backups.iterdir() if p.name != ".backup.lock"} == {
        "previous",
        "latest",
        "latest.txt",
    }
    assert (backups / "latest").resolve() == backups / "previous"
    assert (backups / "latest.txt").read_text() == "previous\n"
    assert (backups / "latest/preserved.txt").read_text() == "previous verified backup"


def test_cleanup_never_removes_a_published_backup_when_later_retention_fails(tmp_path):
    result, _, backups = _run_backup(tmp_path, failure_stage="after_publish", with_previous=True)
    assert result.returncode != 0
    destination = (backups / "latest").resolve(strict=True)
    assert destination != backups / "previous"
    assert (destination / "config.tar.gz").is_file()
    assert (backups / "latest.txt").read_text() == destination.name + "\n"
    assert not list(backups.glob(".latest.*"))

"""Retirement keeps active/audit data, snapshots WAL data and rolls back failed drops."""

import json
import sqlite3
import stat
import subprocess
import sys
from contextlib import closing
from pathlib import Path

import pytest

import app.storage.db as db
from app.core.config import settings
from app.storage import migrations
from app.storage import schema as pipeline

FIXTURE = Path(__file__).parents[1] / "fixtures" / "pre_retirement.sql.fixture"


def old_database():
    with db.connect() as conn:
        conn.executescript(FIXTURE.read_text())
        for table in (*migrations.DROP_TABLES, *migrations.PRESERVED):
            columns, values = [], []
            info = list(conn.execute(f'PRAGMA table_info("{table}")'))
            primary_count = sum(bool(column[5]) for column in info)
            for column in info:
                _, name, kind, required, default, primary = column
                if kind == "INTEGER" and primary and primary_count == 1:
                    continue
                if not required and not primary or default is not None:
                    continue
                columns.append(name)
                values.append(
                    "{}"
                    if name.endswith("_json")
                    else 1
                    if kind in {"REAL", "INTEGER"}
                    else "fixture"
                )
            quoted = ",".join('"' + c + '"' for c in columns)
            marks = ",".join("?" for _ in values)
            conn.execute(f'INSERT INTO "{table}" ({quoted}) VALUES ({marks})', values)
        conn.execute(
            "INSERT INTO product_records VALUES (?,?,?,?,?,?,?)",
            ("kept", "owner", '{"product_id":"kept","marker":"original"}', None, None, None, 1),
        )
    return Path(settings.PLUGIN_DB_PATH)


def dump(path):
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as conn:
        return list(conn.iterdump())


def retained_rows(path):
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as conn:
        names = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")]
        result = {}
        for name in names:
            if name in {*migrations.DROP_TABLES, "pipeline_migrations"}:
                continue
            rows = conn.execute(f'SELECT * FROM "{name}"').fetchall()
            if name == "sqlite_sequence":
                rows = [row for row in rows if row[0] not in migrations.DROP_TABLES]
            result[name] = rows
        return result


def test_cli_defaults_to_dry_run_without_initializing_or_creating_backups(tmp_path):
    path = old_database()
    before = dump(path)
    backup_dir = tmp_path / "backups"
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "app.cli.db_migrate",
            "--database",
            str(path),
            "--backup-dir",
            str(backup_dir),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    plan = json.loads(result.stdout)
    assert plan["action"] == "dry_run" and not plan["changed"]
    assert {r["name"] for r in plan["drop_tables"]} == set(migrations.DROP_TABLES)
    assert all(r["rows"] == 1 for r in plan["drop_tables"])
    assert dump(path) == before
    assert not backup_dir.exists()


def test_apply_backs_up_all_data_preserves_active_rows_and_does_not_recreate_tables(tmp_path):
    path = old_database()
    # Leave a committed record in WAL while another connection remains open.
    with closing(sqlite3.connect(path)) as keeper:
        keeper.execute("PRAGMA journal_mode=WAL")
        keeper.execute("INSERT INTO pipeline_requests VALUES ('wal','fixture','key','hash','{}')")
        keeper.commit()
        before, retained = dump(path), retained_rows(path)
        result = migrations.retire_unread_tables(path, apply=True, backup_dir=tmp_path / "backups")
    assert result["changed"]
    backup = Path(result["backup_path"])
    assert stat.S_IMODE(backup.stat().st_mode) == 0o600
    assert dump(backup) == before
    assert retained_rows(path) == retained
    with closing(sqlite3.connect(path)) as conn:
        conn.row_factory = sqlite3.Row
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        assert not conn.execute("PRAGMA foreign_key_check").fetchall()
        assert conn.execute(
            "SELECT 1 FROM pipeline_migrations WHERE name=?", (migrations.MIGRATION,)
        ).fetchone()
        pipeline.initialize(conn)
        names = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert not names & set(migrations.DROP_TABLES)
    assert set(migrations.PRESERVED) <= names
    assert retained_rows(path) == retained


def test_repeated_apply_does_not_take_another_backup_or_change_data(tmp_path):
    path = old_database()
    backup_dir = tmp_path / "backups"
    migrations.retire_unread_tables(path, apply=True, backup_dir=backup_dir)
    before = dump(path)
    result = migrations.retire_unread_tables(path, apply=True, backup_dir=backup_dir)
    assert result["already_applied"] and not result["changed"]
    assert "backup_path" not in result and len(list(backup_dir.iterdir())) == 1
    assert dump(path) == before


def test_failed_drop_rolls_back_all_tables_and_keeps_a_complete_backup(tmp_path, monkeypatch):
    path = old_database()
    before = dump(path)
    original = migrations._drop_table

    def fail_after_drop(conn, name):
        original(conn, name)
        raise sqlite3.OperationalError("simulated retirement failure")

    monkeypatch.setattr(migrations, "_drop_table", fail_after_drop)
    with pytest.raises(sqlite3.OperationalError, match="simulated"):
        migrations.retire_unread_tables(path, apply=True, backup_dir=tmp_path / "backups")
    assert dump(path) == before
    backup = next((tmp_path / "backups").iterdir())
    assert dump(backup) == before


def test_missing_or_unrecognized_database_is_not_initialized(tmp_path):
    path = tmp_path / "missing.sqlite3"
    with pytest.raises(FileNotFoundError):
        migrations.retire_unread_tables(path)
    assert not path.exists()
    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TABLE unrelated (id TEXT)")
    before = dump(path)
    with pytest.raises(ValueError, match="unrecognized_pipeline_database"):
        migrations.retire_unread_tables(path, apply=True)
    assert dump(path) == before and not (tmp_path / "backups").exists()


@pytest.mark.parametrize("dependency", ["foreign_key", "view"])
def test_retained_schema_dependencies_block_retirement_before_backup(tmp_path, dependency):
    path = old_database()
    with sqlite3.connect(path) as conn:
        if dependency == "foreign_key":
            conn.execute("CREATE TABLE retained_links (id TEXT REFERENCES work_items(item_id))")
        else:
            conn.execute("CREATE VIEW retained_work AS SELECT item_id FROM work_items")
    before = dump(path)
    with pytest.raises(ValueError, match="retired_table_has_retained_dependents"):
        migrations.retire_unread_tables(path, apply=True, backup_dir=tmp_path / "backups")
    assert dump(path) == before and not (tmp_path / "backups").exists()

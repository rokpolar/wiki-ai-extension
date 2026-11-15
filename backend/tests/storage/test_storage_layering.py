"""Storage contracts captured from f620065, before the schema/layer refactor."""

import ast
import json
import re
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from threading import Barrier

import pytest

import app.images.candidates_store as candidate_store
import app.storage.db as db
from app.core.config import settings
from app.dataset import dataset
from app.registration.state import ApprovalState
from app.sources import cache
from app.storage import db as pipeline


def schema_snapshot(path):
    with closing(sqlite3.connect(path)) as conn:
        return [
            list(row)
            for row in conn.execute(
                "SELECT type,name,tbl_name,sql FROM sqlite_master ORDER BY type,name"
            )
        ]


def test_all_schema_objects_match_pre_refactor_plugin_and_registration_databases(tmp_path):
    with pipeline.connect() as conn:
        initial = {
            row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
        assert not initial & {"dataset_snapshots", "source_cache", "approval_posts"}
        dataset._initialize(conn)
    cache._ready()
    registration = tmp_path / "registration.sqlite3"
    ApprovalState(str(registration))
    expected = json.loads((Path(__file__).parents[1] / "fixtures/storage_schema.json").read_text())
    assert expected == {
        "plugin": schema_snapshot(settings.PLUGIN_DB_PATH),
        "registration": schema_snapshot(registration),
    }


def test_table_ddl_and_raw_connection_and_begin_have_single_owners():
    root = Path(__file__).parents[2] / "app"
    failures = []
    for path in root.rglob("*.py"):
        relative = path.relative_to(root).as_posix()
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.Constant) and isinstance(node.value, str):
                if (
                    re.search(r"\bCREATE\s+TABLE\b", node.value, re.I)
                    and relative != "storage/schema.py"
                ):
                    failures.append(f"{relative}:{node.lineno}: table DDL")
                if node.value.strip().upper() == "BEGIN IMMEDIATE" and relative != "storage/db.py":
                    failures.append(f"{relative}:{node.lineno}: raw immediate transaction")
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Attribute)
                and isinstance(node.func.value, ast.Name)
                and node.func.value.id == "sqlite3"
                and node.func.attr == "connect"
                and relative != "storage/db.py"
            ):
                failures.append(f"{relative}:{node.lineno}: raw SQLite connection")
    assert not failures, "\n".join(failures)


def test_missing_rw_database_is_never_created_and_backup_rows_can_remain_tuples(tmp_path):
    target = tmp_path / "missing.sqlite3"
    with pytest.raises(sqlite3.OperationalError):
        db.open_sqlite(target, mode="rw", timeout=5, row_factory=None)
    assert not target.exists()
    with closing(db.open_sqlite(target, timeout=5, row_factory=None)) as conn:
        assert type(conn.execute("SELECT 1").fetchone()) is tuple
    with pytest.raises(ValueError, match="conflicting_sqlite_access_mode"):
        db.open_sqlite(target, readonly=True, mode="rw")


def test_concurrent_image_deduplication_holds_the_lock_through_insertion():
    with db.connect():
        pass
    record = {
        "owner": "alice",
        "product_id": "case:example:model",
        "account_id": "account",
        "wiki_id": "wiki",
        "source_page_url": "https://maker.example/model",
        "image_url": "https://maker.example/image.png",
        "match_evidence": "fixture",
        "rights_holder": "Example",
        "reuse_basis": "unconfirmed",
        "reuse_basis_type": "unknown",
        "review_status": "pending_review",
        "status": "rights_review_required",
        "sha256": "a" * 64,
    }
    barrier = Barrier(4)

    def save(_):
        barrier.wait(timeout=5)
        return candidate_store.save_image_candidate(record, deduplicate=True)["candidate_id"]

    with ThreadPoolExecutor(max_workers=4) as pool:
        candidates = list(pool.map(save, range(4)))
    assert len(set(candidates)) == 1
    with db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM image_candidates").fetchone()[0] == 1
    other = candidate_store.save_image_candidate(
        {**record, "account_id": "other"}, deduplicate=True
    )
    assert other["candidate_id"] not in candidates

from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy

import pytest

from app.plugin import store
from app.products.record import normalize_record
from tests.test_record_contract import case_record


def save(record, **kwargs):
    return store.save_product_record(
        "alice", record, wiki_title=None, wiki_revision_id=None, infobox_hash=None, **kwargs
    )


def test_record_requires_comparison_preserves_history_and_retries_without_overwrite():
    record = normalize_record(case_record())["normalized_record"]
    first = save(record, idempotency_key="first")
    newer = deepcopy(record)
    newer["fields"]["volume"]["value"] = 12
    assert not save(newer)["saved"]
    updated = save(newer, expected_record_hash=first["record_hash"], idempotency_key="second")
    assert updated["saved"]
    assert len(store.record_history(record["product_id"], "alice")) == 2
    retry = save(record, idempotency_key="first")
    assert retry["already"] and retry["superseded"]
    assert (
        store.get_product_record(record["product_id"], "alice")["record"]["fields"]["volume"][
            "value"
        ]
        == 12
    )
    with pytest.raises(ValueError, match="idempotency_conflict"):
        save(newer, idempotency_key="first")
    assert store.get_product_record(record["product_id"], "bob") is None


def test_two_writers_cannot_overwrite_each_other():
    record = case_record()
    first = save(record)

    def writer(number):
        changed = deepcopy(record)
        changed["fields"]["volume"]["value"] = number
        return save(changed, expected_record_hash=first["record_hash"])

    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(writer, [12, 13]))
    assert sum(r["saved"] for r in results) == 1


def test_open_reader_does_not_serialize_other_reads_or_writer_commits():
    from threading import Event

    entered, release = Event(), Event()
    with store.connect() as conn:
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"

    def reader():
        with store.connect() as conn:
            conn.execute("BEGIN")
            conn.execute("SELECT COUNT(*) FROM work_items").fetchone()
            entered.set()
            assert release.wait(5)

    def other_reader():
        with store.connect() as conn:
            return conn.execute("SELECT COUNT(*) FROM work_items").fetchone()[0]

    def writer():
        from app.collection.queue import enqueue

        return enqueue("wiki:Independent writer")

    with ThreadPoolExecutor(max_workers=3) as pool:
        held = pool.submit(reader)
        try:
            assert entered.wait(2)
            assert pool.submit(other_reader).result(timeout=2) == 0
            assert pool.submit(writer).result(timeout=2)["state"] == "discovered"
        finally:
            release.set()
        held.result(timeout=2)


def test_legacy_raw_record_survives_additive_migration():
    malformed = {"product_id": "legacy", "category": "case", "fields": {"volume": 15}}
    saved = save(malformed)
    with store.connect() as conn:
        conn.execute("DELETE FROM pipeline_migrations")
        conn.execute("DELETE FROM product_record_history")
        from app.storage.pipeline import initialize

        initialize(conn)
    stored = store.get_product_record("legacy", "alice")
    assert stored["record"] == malformed
    assert stored["record_hash"] == saved["record_hash"]
    assert not normalize_record(stored["record"])["ok"]
    assert len(store.record_history("legacy", "alice")) == 1


def test_migration_operates_on_backup_copy_without_changing_source(tmp_path):
    import sqlite3

    from app.plugin.migrate_pipeline import migrate_copy

    source = tmp_path / "old.sqlite"
    output = tmp_path / "upgraded.sqlite"
    with sqlite3.connect(source) as conn:
        conn.execute(
            "CREATE TABLE product_records (product_id TEXT, owner TEXT, record_json TEXT, wiki_title TEXT, wiki_revision_id INTEGER, infobox_hash TEXT, updated_at REAL, PRIMARY KEY(product_id,owner))"
        )
        conn.execute(
            'INSERT INTO product_records VALUES (\'legacy\',\'alice\',\'{"category":"case","fields":{"volume":15}}\',NULL,NULL,NULL,1)'
        )
    before = source.read_bytes()
    report = migrate_copy(source, output)
    assert report["counts"] == {"product_records": 1, "drafts": 0}
    assert report["history_entries"] == 1 and report["integrity"] == "ok"
    assert source.read_bytes() == before
    with sqlite3.connect(output) as conn:
        assert (
            conn.execute("SELECT record_json FROM product_records").fetchone()[0]
            == '{"category":"case","fields":{"volume":15}}'
        )


def test_migration_preserves_duplicate_drafts_and_links_only_unique_owner_title(tmp_path):
    import sqlite3

    from app.plugin.migrate_pipeline import migrate_copy

    source, output = tmp_path / "legacy.sqlite", tmp_path / "upgraded.sqlite"
    with sqlite3.connect(source) as conn:
        from app.storage.pipeline import _SCHEMA

        conn.executescript(_SCHEMA)
        for product_id, title in [("sg13", "SG13"), ("t1-2.1", "T1"), ("t1-2.5", "T1")]:
            conn.execute(
                "INSERT INTO product_records VALUES (?,?,?, ?,NULL,NULL,1)",
                (product_id, "alice", '{"category":"case"}', title),
            )
        for draft_id, owner, title in [
            ("original-a", "alice", "SG13"),
            ("original-b", "alice", "SG13"),
            ("ambiguous", "alice", "T1"),
            ("other-owner", "bob", "SG13"),
        ]:
            conn.execute(
                "INSERT INTO drafts VALUES (?,?,?,'new',NULL,'원문','hash',NULL,'old','old','{}','{}','draft',NULL,1,1)",
                (draft_id, owner, title),
            )
        before_drafts = conn.execute("SELECT * FROM drafts ORDER BY draft_id").fetchall()
    original_bytes = source.read_bytes()
    report = migrate_copy(source, output)
    assert report["draft_links"] == 2 and report["counts"]["drafts"] == 4
    assert source.read_bytes() == original_bytes
    with sqlite3.connect(output) as conn:
        assert conn.execute("SELECT * FROM drafts ORDER BY draft_id").fetchall() == before_drafts
        assert conn.execute("SELECT * FROM draft_products ORDER BY draft_id").fetchall() == [
            ("original-a", "alice", "sg13", None),
            ("original-b", "alice", "sg13", None),
        ]

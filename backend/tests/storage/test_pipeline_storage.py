from concurrent.futures import ThreadPoolExecutor

import app.products.records as record_store
import app.storage.db as db
from app.products.record import normalize_record
from tests.storage_fixtures import record_history, seed_record


def save(record):
    return seed_record("alice", record, wiki_title=None, wiki_revision_id=None, infobox_hash=None)


def test_open_reader_does_not_serialize_other_reads_or_writer_commits():
    from threading import Event

    entered, release = Event(), Event()
    with db.connect() as conn:
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"

    def reader():
        with db.connect() as conn:
            conn.execute("BEGIN")
            conn.execute("SELECT COUNT(*) FROM pipeline_migrations").fetchone()
            entered.set()
            assert release.wait(5)

    def other_reader():
        with db.connect() as conn:
            return conn.execute("SELECT COUNT(*) FROM pipeline_migrations").fetchone()[0]

    def writer():
        with db.connect() as conn:
            return conn.execute(
                "INSERT INTO pipeline_migrations VALUES (?)", ("concurrent-test",)
            ).rowcount

    with ThreadPoolExecutor(max_workers=3) as pool:
        held = pool.submit(reader)
        try:
            assert entered.wait(2)
            assert pool.submit(other_reader).result(timeout=2) == 1
            assert pool.submit(writer).result(timeout=2) == 1
        finally:
            release.set()
        held.result(timeout=2)


def test_legacy_raw_record_survives_additive_migration():
    malformed = {"product_id": "legacy", "category": "case", "fields": {"volume": 15}}
    saved = save(malformed)
    with db.connect() as conn:
        conn.execute("DELETE FROM pipeline_migrations")
        conn.execute("DELETE FROM product_record_history")
        from app.storage.pipeline import initialize

        initialize(conn)
    stored = record_store.get_product_record("legacy", "alice")
    assert stored["record"] == malformed
    assert stored["record_hash"] == saved["record_hash"]
    assert not normalize_record(stored["record"])["ok"]
    assert len(record_history("legacy", "alice")) == 1

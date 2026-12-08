import sqlite3
from contextlib import closing

import pytest
from test_generations import Source, allowed, page

from sffwiki_rag.backup import create_backup, restore_backup
from sffwiki_rag.generations import GenerationStore, SourceUnavailable


def test_restoring_an_old_generation_preserves_blocks_and_requires_a_refresh(tmp_path):
    source = Source(page(1, 100), page(2, 101, "Visible Tower"))
    store = GenerationStore(tmp_path / "original")
    old = store.sync(source)
    del source.current[1]
    store.sync(source)
    store.rollback(old["generation"])

    bundle = tmp_path / "backup"
    copy = create_backup(store.root, bundle)
    assert copy["generation"] == old["generation"]
    destination = tmp_path / "restored"
    restore_backup(bundle, destination)
    restored = GenerationStore(destination)
    with pytest.raises(SourceUnavailable, match="source_stale"):
        restored.pin()
    with closing(restored.reader()) as db:
        assert db.execute("SELECT state FROM visibility WHERE pageid=1").fetchone()[0] == "blocked"
    restored.sync(source)
    assert allowed(restored.pin()) == {("Visible Tower", 101)}


def test_restore_rejects_corrupt_registry_and_existing_destination(tmp_path):
    store = GenerationStore(tmp_path / "original")
    store.sync(Source(page(1, 100)))
    bundle = tmp_path / "backup"
    create_backup(store.root, bundle)
    destination = tmp_path / "existing"
    destination.mkdir()
    (destination / "keep").write_text("unchanged")
    with pytest.raises(FileExistsError):
        restore_backup(bundle, destination)
    assert (destination / "keep").read_text() == "unchanged"

    with closing(sqlite3.connect(bundle / "control.sqlite")) as db, db:
        db.execute("UPDATE meta SET value='999' WHERE key='epoch'")
    output = tmp_path / "unpublished"
    with pytest.raises(ValueError, match="digest mismatch"):
        restore_backup(bundle, output)
    assert not output.exists()

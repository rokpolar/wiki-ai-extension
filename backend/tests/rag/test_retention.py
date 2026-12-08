import json
import shutil
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from test_generations import Source, allowed, checkpoint, page

from sffwiki_rag.backup import create_backup
from sffwiki_rag.generations import GenerationStore
from sffwiki_rag.main import create_app
from sffwiki_rag.retention import prune
from sffwiki_rag.serving import ServingSettings


@pytest.fixture
def several_versions(tmp_path):
    store = GenerationStore(tmp_path / "store")
    source = Source(page(1, 100), page(2, 101, "Other Box"))
    first = store.sync(source)["generation"]
    source.current[1] = page(1, 200, height=65)
    second = store.sync(source)["generation"]
    del source.current[1]
    active = store.sync(source)["generation"]
    return store, source, first, second, active


def test_preview_retention_and_rollback_preserve_active_and_visibility(
    several_versions,
):
    store, _, first, second, active = several_versions
    directory = store.root / "generations"
    outside = store.root / "unrelated"
    outside.mkdir()
    unknown = directory / "unknown"
    unknown.mkdir()
    symlink = directory / ("0" * 64)
    symlink.symlink_to(outside, target_is_directory=True)
    before = store.control.read_bytes()
    preview = prune(store, keep_recent=1)
    assert preview["active"] == active
    assert preview["kept"] == [second] and preview["candidates"] == [first]
    assert preview["ignored"] == [symlink.name, unknown.name]
    assert before == store.control.read_bytes()
    assert (directory / first).is_dir()

    result = prune(store, keep_recent=1, apply=True)
    assert result["removed"] == [first] and result["pinned"] == []
    assert before == store.control.read_bytes()
    assert outside.is_dir() and symlink.is_symlink() and unknown.is_dir()

    with store.pin() as pin:
        assert pin.generation == active and allowed(pin) == {("Other Box", 101)}
    store.rollback(second)
    with store.pin() as pin:
        assert pin.generation == second and allowed(pin) == {("Other Box", 101)}
    with closing(store.reader()) as db:
        assert (
            db.execute("SELECT state FROM visibility WHERE pageid=1").fetchone()[0]
            == "blocked"
        )


def test_expired_generation_counts_towards_deletion_despite_recent_slot(
    several_versions,
):
    store, _, first, second, active = several_versions
    manifest = store.root / "generations" / second / "manifest.json"
    data = json.loads(manifest.read_text())
    data["built_at"] = time.time() - 8 * 86_400
    manifest.write_text(json.dumps(data))
    result = prune(store, keep_recent=2, max_age_days=7)
    assert result["active"] == active
    assert result["kept"] == [first]
    assert result["candidates"] == [second]


def test_failed_retirement_resumes_without_touching_active(
    several_versions, monkeypatch
):
    store, _, first, _, active = several_versions
    original = shutil.rmtree

    def fail(path, *args, **kwargs):
        if Path(path).name.startswith(".retired-"):
            raise RuntimeError("interrupted after rename")
        return original(path, *args, **kwargs)

    monkeypatch.setattr("sffwiki_rag.retention.shutil.rmtree", fail)
    with pytest.raises(RuntimeError, match="interrupted after rename"):
        prune(store, keep_recent=0, apply=True)
    assert checkpoint(store)["active"] == active
    assert prune(store, keep_recent=0)["retired_leftovers"] == 1
    monkeypatch.setattr("sffwiki_rag.retention.shutil.rmtree", original)
    assert prune(store, keep_recent=0, apply=True)["retired_leftovers"] == 1
    assert not list((store.root / "generations").glob(".retired-*"))
    assert checkpoint(store)["active"] == active
    assert not (store.root / "generations" / first).exists()


def test_backup_holds_generation_while_active_moves(
    several_versions, tmp_path, monkeypatch
):
    store, source, _, _, active = several_versions
    started = threading.Event()
    proceed = threading.Event()
    original = shutil.copytree

    def copytree(path, target, *args, **kwargs):
        if isinstance(path, Path) and path.name == active:
            started.set()
            assert proceed.wait(5)
        return original(path, target, *args, **kwargs)

    monkeypatch.setattr("sffwiki_rag.backup.shutil.copytree", copytree)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(create_backup, store.root, tmp_path / "backup")
        try:
            assert started.wait(5)
            source.current[2] = page(2, 300, "Other Box", 67)
            store.sync(source)
            result = prune(store, keep_recent=0, apply=True)
            assert result["pinned"] == [active]
        finally:
            proceed.set()
        assert future.result(timeout=5)["generation"] == active
    assert prune(store, keep_recent=0, apply=True)["removed"] == [active]


def test_timed_out_http_worker_holds_generation_until_exit(tmp_path, monkeypatch):
    store = GenerationStore(tmp_path / "store")
    source = Source(page(1, 100))
    old = store.sync(source)["generation"]
    monkeypatch.setenv("RAG_STORE", str(store.root))
    entered = threading.Event()
    proceed = threading.Event()

    def hold(*args, **kwargs):
        entered.set()
        assert proceed.wait(5)
        return {"status": "fixture"}

    monkeypatch.setattr("sffwiki_rag.main.answer", hold)

    with TestClient(create_app(ServingSettings(timeout_seconds=0.1))) as client:
        try:
            response = client.post(
                "/v1/queries", json={"question": "Maker Box A 높이?"}
            )
            assert entered.is_set()
            assert response.status_code == 504
            source.current[1] = page(1, 102, height=67)
            assert store.sync(source)["generation"] != old
            assert prune(store, keep_recent=0, apply=True)["pinned"] == [old]
        finally:
            proceed.set()
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            report = prune(store, keep_recent=0, apply=True)
            if report["removed"]:
                break
            time.sleep(0.02)
        assert report["removed"] == [old]


def test_source_delete_zeros_deleted_payload_in_live_sqlite(tmp_path):
    store = GenerationStore(tmp_path / "store")
    raw = page(1, 100, "Unique Retention Payload ABCDEFG")
    source = Source(raw)
    old = store.sync(source)["generation"]
    marker = b"Unique Retention Payload ABCDEFG"
    assert marker in store.control.read_bytes()
    source.current.clear()
    store.sync(source)
    assert marker not in store.control.read_bytes()
    assert marker in (store.root / "generations" / old / "corpus.json").read_bytes()
    assert prune(store, keep_recent=0, apply=True)["removed"] == [old]


def test_corrupt_active_generation_preserves_rollback_fallbacks(several_versions):
    store, _, first, second, active = several_versions
    directory = store.root / "generations"
    (directory / active / "corpus.json").write_text("{}")
    with pytest.raises(ValueError, match="generation integrity failure"):
        prune(store, keep_recent=0, apply=True)
    assert (directory / first).is_dir() and (directory / second).is_dir()
    assert checkpoint(store)["active"] == active

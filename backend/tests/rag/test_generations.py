import asyncio
import copy
import hashlib
import sqlite3
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing

import pytest
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from app.products.projection import PARAMETER, infobox_projection
from sffwiki_rag.generations import GenerationStore, SourceUnavailable
from sffwiki_rag.main import create_app
from sffwiki_rag.provider import request_model
from sffwiki_rag.visibility import GuardedJSONResponse, visibility_scope


def page(pageid, revision, title="Maker Box A", height=60):
    configs = [{"name": "Default", "cpu_cooler_max_height": {"value": height, "unit": "mm"}}]
    display = {"CPU 높이": f"최대 {height} mm"}
    projection = infobox_projection("case", {}, configs, display)
    text = (
        "{{Case\n|이름="
        + title
        + "\n|CPU 높이="
        + display["CPU 높이"]
        + "\n|"
        + PARAMETER
        + "="
        + projection
        + "\n}}"
    )
    return {
        "pageid": pageid,
        "ns": 0,
        "title": title,
        "revisions": [
            {
                "revid": revision,
                "sha1": hashlib.sha1(text.encode()).hexdigest(),
                "slots": {"main": {"content": text}},
            }
        ],
    }


class Source:
    def __init__(self, *pages):
        self.current = {p["pageid"]: p for p in pages}
        self.fetched = []
        self.fail = False

    def inventory(self):
        return {
            id: {
                "title": p["title"],
                "revision": p["revisions"][0]["revid"],
                "sha1": p["revisions"][0]["sha1"],
                "public": True,
            }
            for id, p in self.current.items()
        }, time.time()

    def pages(self, ids):
        self.fetched.append(ids)
        if self.fail:
            raise RuntimeError("source interrupted")
        return {id: copy.deepcopy(self.current.get(id)) for id in ids}


def allowed(pin):
    with closing(sqlite3.connect(pin.index.as_uri() + "?mode=ro", uri=True)) as db:
        pin.attach(db)
        return set(db.execute("SELECT DISTINCT title,revision FROM evidence"))


@pytest.fixture
def store(tmp_path):
    value = GenerationStore(tmp_path / "store")
    source = Source(page(1, 100), page(2, 101, "Maker Box B"))
    first = value.sync(source)
    return value, source, first


def checkpoint(store):
    with closing(store.reader()) as db:
        return dict(db.execute("SELECT key,value FROM meta"))


def test_idempotent_sync_and_incremental_edit_move(store):
    value, source, first = store
    repeat = value.sync(source)
    assert not repeat["built"] and repeat["fetched_pages"] == 0
    assert repeat["generation"] == first["generation"]
    source.current[1] = page(1, 200, "Maker Box Renamed", 65)
    update = value.sync(source)
    assert update["generation"] != first["generation"] and source.fetched[-1] == [1]
    assert allowed(value.pin()) == {("Maker Box Renamed", 200), ("Maker Box B", 101)}
    before = checkpoint(value)
    value.rollback(first["generation"])
    assert allowed(value.pin()) == {("Maker Box B", 101)}
    assert checkpoint(value)["verified_at"] == before["verified_at"]
    assert checkpoint(value)["sequence"] == before["sequence"]


def test_confirmed_delete_revokes_old_pins_and_survives_rollback(store):
    value, source, first = store
    pinned = value.pin()
    del source.current[1]
    value.sync(source)
    assert source.fetched[-1] == [1]
    with pytest.raises(SourceUnavailable, match="source_visibility_changed"):
        pinned.check()
    value.rollback(first["generation"])
    assert allowed(value.pin()) == {("Maker Box B", 101)}
    with closing(value.reader()) as db:
        assert db.execute("SELECT state FROM visibility WHERE pageid=1").fetchone()[0] == "blocked"
        assert not db.execute("SELECT 1 FROM sources WHERE pageid=1").fetchone()


def test_fetch_failure_quarantines_changes_without_advancing_checkpoint(store):
    value, source, first = store
    before = checkpoint(value)
    source.current[1] = page(1, 200, height=70)
    source.fail = True
    with pytest.raises(RuntimeError):
        value.sync(source)
    after = checkpoint(value)
    assert after["active"] == before["active"] and after["sequence"] == before["sequence"]
    assert after["verified_at"] == before["verified_at"]
    assert allowed(value.pin()) == {("Maker Box B", 101)}
    source.fail = False
    value.sync(source)
    assert ("Maker Box A", 200) in allowed(value.pin())


def test_build_failure_preserves_active_generation_and_resumes_cached_pages(store, monkeypatch):
    import sffwiki_rag.generations as module

    value, source, first = store
    before = checkpoint(value)
    source.current[1] = page(1, 200, height=75)
    original = module.build
    monkeypatch.setattr(
        module,
        "build",
        lambda *args, **kwargs: (_ for _ in ()).throw(RuntimeError("builder failed")),
    )
    with pytest.raises(RuntimeError):
        value.sync(source)
    assert checkpoint(value)["active"] == before["active"]
    assert checkpoint(value)["sequence"] == before["sequence"]
    assert not list((value.root / "generations").glob(".building-*"))
    monkeypatch.setattr(module, "build", original)
    resumed = value.sync(source)
    assert resumed["fetched_pages"] == 0
    assert ("Maker Box A", 200) in allowed(value.pin())


def test_all_pages_deleted_can_activate_an_empty_index(store):
    value, source, _ = store
    source.current.clear()
    value.sync(source)
    assert allowed(value.pin()) == set()


def test_seed_is_not_a_recent_visibility_verification(tmp_path):
    value = GenerationStore(tmp_path / "store")
    value.seed([page(1, 100)])
    with pytest.raises(SourceUnavailable, match="source_stale"):
        value.pin()


def test_stale_and_corrupt_sources_fail_closed(store):
    value, source, first = store
    with value.writer() as db:
        db.execute("UPDATE meta SET value='nan' WHERE key='verified_at'")
    with pytest.raises(SourceUnavailable, match="source_stale"):
        value.pin()
    value.sync(source)
    pin = value.pin()
    with pin.index.open("ab") as file:
        file.write(b"corrupt")
    with pytest.raises(SourceUnavailable):
        value.pin()


def test_dispatch_is_blocked_after_revocation_before_another_model_call(store, monkeypatch):
    value, source, _ = store
    pin = value.pin()
    monkeypatch.setattr(
        "sffwiki_rag.provider.requests.post",
        lambda *args, **kw: pytest.fail("provider must not receive stale evidence"),
    )
    with visibility_scope(pin):
        del source.current[1]
        value.sync(source)
        with pytest.raises(SourceUnavailable):
            request_model("https://provider.invalid", {}, {}, [], stage="review")


def test_visibility_guard_blocks_model_result_if_deleted_during_generation(store, monkeypatch):
    value, source, _ = store
    monkeypatch.setenv("RAG_STORE", str(value.root))
    monkeypatch.setattr("sffwiki_rag.query.openai_key", lambda: "test-only")
    monkeypatch.delenv("RAG_LLM_URL", raising=False)

    def generate(*args, **kwargs):
        del source.current[1]
        value.sync(source)
        return [(1, "private")], ("answered", "private stale answer"), "grounded_answer"

    monkeypatch.setattr("sffwiki_rag.query.extract_with_model", generate)
    monkeypatch.setattr(
        "sffwiki_rag.query.verify_answer",
        lambda *args: {"supported": True, "complete": True, "issues": []},
    )
    with TestClient(create_app()) as client:
        response = client.post("/v1/queries", json={"question": "Maker Box A의 높이?"})
    assert response.status_code == 503
    assert response.json()["code"] == "source_visibility_changed"
    assert "private stale answer" not in response.text


def test_response_read_lease_orders_emission_before_revocation_commit(store):
    value, source, _ = store
    pin = value.pin()
    del source.current[1]
    began = threading.Event()

    def revoke():
        began.set()
        return value.sync(source)

    lease = pin.lease()
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(revoke)
        assert began.wait(1)
        time.sleep(0.03)
        assert not future.done()
        lease.close()
        future.result(timeout=2)
    response = GuardedJSONResponse(
        {"answer": "private stale answer"},
        pin,
        lambda code: JSONResponse({"code": code}, status_code=503),
    )
    messages = []

    async def send(message):
        messages.append(message)

    asyncio.run(response({"type": "http"}, None, send))
    assert messages[0]["status"] == 503
    assert b"private stale answer" not in messages[-1]["body"]


def test_single_writer_lock_is_not_a_second_sync(store):
    value, source, _ = store
    with value.locked(), pytest.raises(BlockingIOError):
        value.sync(source)


def test_resume_after_generation_rename_does_not_advance_old_checkpoint(store, monkeypatch):
    value, source, first = store
    source.current[1] = page(1, 200, height=75)
    original = value._fsync

    def fail_after_rename(directory):
        if directory.name == "generations":
            raise RuntimeError("crash before activation")
        original(directory)

    monkeypatch.setattr(value, "_fsync", fail_after_rename)
    before = checkpoint(value)
    with pytest.raises(RuntimeError):
        value.sync(source)
    assert checkpoint(value)["active"] == before["active"]
    assert checkpoint(value)["sequence"] == before["sequence"]
    monkeypatch.setattr(value, "_fsync", original)
    resumed = value.sync(source)
    assert not resumed["built"] and resumed["fetched_pages"] == 0
    assert ("Maker Box A", 200) in allowed(value.pin())


def test_abandoned_stage_and_vector_failure_are_not_published(store):
    value, source, first = store
    orphan = value.root / "generations/.building-interrupted"
    orphan.mkdir()
    (orphan / "partial").write_text("private incomplete build")
    source.current[1] = page(1, 200)

    def fail(*args):
        raise RuntimeError("embedding failure")

    with pytest.raises(RuntimeError):
        value.sync(source, vector_builder=fail)
    assert not orphan.exists()
    assert checkpoint(value)["active"] == first["generation"]
    assert not list((value.root / "generations").glob(".building-*"))


def test_missing_managed_store_does_not_fall_back_to_legacy_index(tmp_path, monkeypatch):
    monkeypatch.setenv("RAG_STORE", str(tmp_path / "not-ready"))
    with TestClient(create_app()) as client:
        assert client.get("/health").status_code == 503
        response = client.post("/v1/queries", json={"question": "Maker Box A?"})
        assert response.status_code == 503 and response.json()["code"] == "source_unavailable"


def test_dense_retrieval_masks_revoked_chunks_even_after_vector_rollback(store, monkeypatch):
    from sffwiki_rag.dense import encode_vector
    from sffwiki_rag.query import semantic_candidates

    value, source, _ = store

    def vectors(index, target):
        with closing(sqlite3.connect(index)) as db:
            version = db.execute("SELECT version FROM manifest").fetchone()[0]
            ids = [r[0] for r in db.execute("SELECT id FROM evidence")]
        with sqlite3.connect(target) as db:
            db.execute("CREATE TABLE metadata(version,model,dimensions)")
            db.execute("INSERT INTO metadata VALUES(?,'test',2)", (version,))
            db.execute("CREATE TABLE vectors(evidence_id,vector)")
            db.executemany(
                "INSERT INTO vectors VALUES(?,?)", [(id, encode_vector([1, 0], 2)) for id in ids]
            )

    first = value.sync(source, vector_builder=vectors)
    del source.current[1]
    value.sync(source)
    value.rollback(first["generation"])
    pin = value.pin()
    monkeypatch.setenv("RAG_RETRIEVAL_MODE", "dense")
    monkeypatch.setattr("sffwiki_rag.query.openai_key", lambda: "test-only")
    monkeypatch.setattr("sffwiki_rag.dense.embed", lambda *args: [encode_vector([1, 0], 2)])
    with (
        visibility_scope(pin),
        closing(sqlite3.connect(pin.index.as_uri() + "?mode=ro", uri=True)) as db,
    ):
        db.row_factory = sqlite3.Row
        pin.attach(db)
        rows = semantic_candidates(db, "anonymous query", [])
    assert rows and {row["revision"] for row in rows} == {101}


def test_same_revision_with_changed_body_is_not_visible_after_rollback(store):
    value, source, first = store
    source.current[1] = page(1, 100, height=72)
    change = value.sync(source)
    assert change["generation"] != first["generation"]
    value.rollback(first["generation"])
    assert allowed(value.pin()) == {("Maker Box B", 101)}


def test_generation_hash_matches_sqlite_real_affinity(tmp_path):
    from test_query import case

    formatted = case(
        "Sandwich Chassis", 130, [(3, "배플 미포함", 70, 330), (4, "배플 미포함", 50, 335)]
    )
    value = GenerationStore(tmp_path / "managed")
    revision = formatted["revisions"][0]
    revision["sha1"] = hashlib.sha1(revision["slots"]["main"]["content"].encode()).hexdigest()
    published = value.sync(Source(formatted))
    pin = value.pin()
    assert pin.manifest["index_version"] == published["index_version"]
    with closing(sqlite3.connect(pin.index)) as db:
        row = db.execute(
            "SELECT typeof(height),typeof(gpu_length) FROM evidence WHERE slots=3"
        ).fetchone()
    assert row == ("real", "real")

import sqlite3

import pytest

from sffwiki_rag.dense import build, dense_search, encode_vector, fuse


def source(path):
    with sqlite3.connect(path) as db:
        db.execute("CREATE TABLE manifest(version)")
        db.execute("INSERT INTO manifest VALUES('version-one')")
        db.execute("CREATE TABLE evidence(id,title,body)")
        db.executemany(
            "INSERT INTO evidence VALUES(?,?,?)",
            [(i, "Product", f"paragraph {i}") for i in range(40)],
        )


def test_build_failure_preserves_live_index_and_resumes_cache(tmp_path, monkeypatch):
    index = tmp_path / "source.sqlite"
    source(index)
    target = tmp_path / "vectors.sqlite"
    target.write_bytes(b"existing-index")
    calls = []

    def fetch(texts, *args):
        calls.append(len(texts))
        if len(calls) == 2:
            raise ValueError("interrupted")
        return [encode_vector([1, 0], 2) for _ in texts]

    monkeypatch.setattr("sffwiki_rag.dense.embed", fetch)
    with pytest.raises(ValueError, match="interrupted"):
        build(index, target, "test-only", dimensions=2, workers=1)
    assert target.read_bytes() == b"existing-index"
    calls.clear()
    result = build(index, target, "test-only", dimensions=2, workers=1)
    assert result["embedded_texts"] == 8 and calls == [8]
    monkeypatch.setattr(
        "sffwiki_rag.dense.embed", lambda texts, *args: [encode_vector([1, 0], 2) for _ in texts]
    )
    assert dense_search(target, "version-one", "question", "test-only", limit=2) == [0, 1]
    with pytest.raises(ValueError, match="version_mismatch"):
        dense_search(target, "different-version", "question", "test-only")


def test_fusion_ignores_duplicate_ids_and_prefers_agreement():
    assert fuse([1, 1, 2], [2, 3], limit=3) == [2, 1, 3]
    with pytest.raises(ValueError, match="zero"):
        encode_vector([0, 0], 2)


def test_rerank_normalizes_duplicates_but_rejects_foreign_ids(monkeypatch):
    import json

    from sffwiki_rag.dense import rerank

    ids = [1, 1, 2, 3, 4, 5, 6]

    class Response:
        def raise_for_status(self):
            pass

        def json(self):
            return {"choices": [{"message": {"content": json.dumps({"ids": ids})}}]}

    monkeypatch.setattr("sffwiki_rag.provider.request_model", lambda *a, **kw: Response())
    rows = [
        {"id": i, "title": "Product", "locator": "section", "body": "source"} for i in range(1, 7)
    ]
    assert rerank("query", rows, "test-only") == [1, 2, 3, 4, 5]
    ids[:] = [999]
    with pytest.raises(ValueError, match="invalid_rerank"):
        rerank("query", rows, "test-only")


def test_hybrid_falls_back_without_embedding_when_version_changes(tmp_path, monkeypatch):
    from sffwiki_rag.dense import build
    from sffwiki_rag.query import semantic_candidates

    index = tmp_path / "source.sqlite"
    source(index)
    target = tmp_path / "vectors.sqlite"
    monkeypatch.setattr(
        "sffwiki_rag.dense.embed", lambda texts, *args: [encode_vector([1, 0], 2) for _ in texts]
    )
    build(index, target, "test-only", dimensions=2)
    with sqlite3.connect(index) as db:
        db.execute("UPDATE manifest SET version='new-version'")
        db.commit()
        db.row_factory = sqlite3.Row
        lexical = list(db.execute("SELECT * FROM evidence ORDER BY id LIMIT 5"))
        monkeypatch.setattr("sffwiki_rag.query.find", lambda *a, **kw: lexical)
        monkeypatch.setattr("sffwiki_rag.query.openai_key", lambda: "test-only")
        monkeypatch.setenv("RAG_RETRIEVAL_MODE", "hybrid")
        monkeypatch.setenv("RAG_VECTOR_INDEX", str(target))

        def forbidden(*args, **kwargs):
            raise AssertionError("must reject old vectors before provider call")

        monkeypatch.setattr("sffwiki_rag.dense.embed", forbidden)
        trace = []
        assert semantic_candidates(db, "query", trace) == lexical
        assert trace[-1]["action"] == "retrieval_fallback"


def test_model_names_do_not_match_dimensions_or_partial_ascii_tokens():
    from sffwiki_rag.query import name_match

    assert not name_match("140mm", "140mm 팬 자리")
    assert not name_match("5600X", "DDR5 5600 XMP 32GB")
    assert not name_match("5600X", "DDR5 RGB5600XMP 32GB")
    assert name_match("7800X3D", "7800X3D에 쿨러를")
    assert name_match("Phanteks T30-120", "Phanteks T30 120의 두께")
    assert name_match("Fractal Terra", "Fractal Terra에 넣을 GPU")


def test_embedding_usage_is_separate_from_chat_usage():
    from sffwiki_rag.provider import usage_metrics

    trace = [
        {"action": "embedding_call", "usage_reported": True, "total_tokens": 7},
        {
            "action": "model_call",
            "usage_reported": True,
            "latency_ms": 1,
            "tokens": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
        },
    ]
    metrics = usage_metrics(trace)
    assert metrics["model_calls"] == 1 and metrics["embedding_calls"] == 1
    assert metrics["tokens"]["total_tokens"] == 2
    assert metrics["embedding_tokens"] == 7 and metrics["embedding_usage_complete"]


def test_cache_keys_include_model_and_dimensions(tmp_path, monkeypatch):
    index = tmp_path / "source.sqlite"
    source(index)
    target = tmp_path / "vectors.sqlite"

    def fetch(texts, model, dimensions, *args):
        return [encode_vector([1] + [0] * (dimensions - 1), dimensions) for _ in texts]

    monkeypatch.setattr("sffwiki_rag.dense.embed", fetch)
    assert build(index, target, "test-only", model="one", dimensions=2)["embedded_texts"] == 40
    assert build(index, target, "test-only", model="two", dimensions=2)["embedded_texts"] == 40
    assert build(index, target, "test-only", model="two", dimensions=4)["embedded_texts"] == 40
    assert build(index, target, "test-only", model="two", dimensions=4)["embedded_texts"] == 0


def test_failed_build_cancels_queued_provider_calls(tmp_path, monkeypatch):
    import threading

    index = tmp_path / "source.sqlite"
    source(index)
    with sqlite3.connect(index) as db:
        db.executemany(
            "INSERT INTO evidence VALUES(?,?,?)",
            [(i, "Product", f"paragraph {i}") for i in range(40, 320)],
        )
    from concurrent.futures import ThreadPoolExecutor

    released = threading.Event()

    class ControlledExecutor(ThreadPoolExecutor):
        def __exit__(self, *args):
            released.set()
            return super().__exit__(*args)

    monkeypatch.setattr("sffwiki_rag.dense.ThreadPoolExecutor", ControlledExecutor)
    calls = []

    def fetch(texts, *args):
        calls.append(len(texts))
        if len(calls) == 1:
            raise ValueError("provider failed")
        assert released.wait(2)
        return [encode_vector([1, 0], 2) for _ in texts]

    monkeypatch.setattr("sffwiki_rag.dense.embed", fetch)
    with pytest.raises(ValueError, match="provider failed"):
        build(index, tmp_path / "vectors.sqlite", "test-only", dimensions=2, workers=1)
    assert len(calls) <= 2

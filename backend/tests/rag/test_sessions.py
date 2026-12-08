import json
import threading
from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient
from test_generations import Source, page
from test_query import case, snapshot

from sffwiki_rag.budget import current_budget
from sffwiki_rag.generations import GenerationStore
from sffwiki_rag.index import build
from sffwiki_rag.main import create_app
from sffwiki_rag.serving import ServingSettings
from sffwiki_rag.sessions import SessionStore


def turn(client, identity, key, question="케이스 높이는?", base=None, **extra):
    return client.post(
        "/v1/queries",
        json={
            "question": question,
            "session_id": identity["session_id"],
            "base_turn_id": base,
            **extra,
        },
        headers={"Authorization": f"Bearer {identity['access_token']}", "Idempotency-Key": key},
    )


def session(client):
    response = client.post("/v1/sessions")
    assert response.status_code == 201
    assert response.headers["Cache-Control"] == "no-store"
    return response.json()


def configure(tmp_path, monkeypatch):
    session_path = tmp_path / "sessions.sqlite"
    index = tmp_path / "index.sqlite"
    build(
        snapshot(case("Maker Box", 21, [(3, "배플 미포함", 70, 330), (4, "배플 미포함", 50, 335)])),
        index,
    )
    monkeypatch.setenv("RAG_SESSION_DB", str(session_path))
    monkeypatch.setenv("RAG_INDEX", str(index))
    monkeypatch.delenv("RAG_STORE", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("RAG_OPENAI_CREDENTIALS_FILE", raising=False)
    monkeypatch.delenv("RAG_LLM_URL", raising=False)
    monkeypatch.delenv("RAG_LLM_MODEL", raising=False)
    return session_path, index


def test_followup_uses_owned_previous_question_and_replay_survives_restart(tmp_path, monkeypatch):
    path, _ = configure(tmp_path, monkeypatch)
    original = "Maker Box에 길이 334 mm GPU와 높이 50 mm 쿨러를 같이 넣을 수 있어? 배플 미포함"
    with TestClient(create_app()) as client:
        identity = session(client)
        first = turn(client, identity, "initial", original)
        assert first.status_code == 200 and first.json()["base_turn_id"] is None
        assert first.headers["Cache-Control"] == "no-store"
        base = first.json()["turn_id"]
        state = client.get(
            f"/v1/sessions/{identity['session_id']}",
            headers={"Authorization": f"Bearer {identity['access_token']}"},
        )
        assert state.status_code == 200 and state.json()["head_turn_id"] == base
        assert "access_token" not in state.json() and state.headers["Cache-Control"] == "no-store"
        follow = turn(client, identity, "follow", "그럼 쿨러만 바꾸면?", base)
        assert follow.status_code == 200 and follow.json()["base_turn_id"] == base
        assert "50 mm" in follow.json()["answer"]
    with TestClient(create_app()) as client:
        replay = turn(client, identity, "follow", "그럼 쿨러만 바꾸면?", base)
        assert replay.status_code == 200 and replay.json() == follow.json()
        assert replay.headers["Idempotency-Replayed"] == "true"
        assert replay.headers["X-Request-ID"] == follow.json()["request_id"]
        conflict = turn(client, identity, "follow", "다른 질문", base)
        assert conflict.status_code == 409 and conflict.json()["code"] == "idempotency_conflict"
        stale_base = turn(client, identity, "new-key", base=base)
        assert stale_base.json()["code"] == "session_head_conflict"
    assert identity["access_token"].encode() not in path.read_bytes()
    assert path.stat().st_mode & 0o077 == 0


def test_session_token_and_base_turn_are_scoped(tmp_path, monkeypatch):
    configure(tmp_path, monkeypatch)
    with TestClient(create_app()) as client:
        a, b = session(client), session(client)
        first = turn(client, a, "shared-key", "A 전용 질문")
        assert first.status_code == 200
        impersonation = turn(
            client, {**a, "access_token": b["access_token"]}, "shared-key", "A 전용 질문"
        )
        assert (
            impersonation.status_code == 404 and impersonation.json()["code"] == "session_not_found"
        )
        assert "A 전용 질문" not in impersonation.text
        cross_head = turn(client, b, "shared-key", base=first.json()["turn_id"])
        assert (
            cross_head.status_code == 409 and cross_head.json()["code"] == "session_head_conflict"
        )
        own = turn(client, b, "shared-key")
        assert own.status_code == 200 and own.json()["turn_id"] != first.json()["turn_id"]
        assert turn(client, a, "injected", previous_question="외부 문맥").status_code == 422
        assert (
            client.post(
                "/v1/queries", json={"session_id": a["session_id"], "question": "q"}
            ).status_code
            == 401
        )


def test_concurrent_followups_set_head_once_and_do_not_repeat_generation(tmp_path, monkeypatch):
    configure(tmp_path, monkeypatch)
    entered, release = threading.Event(), threading.Event()
    calls = []

    def fake(index, question, **kwargs):
        calls.append(question)
        if question == "first follow-up":
            entered.set()
            assert release.wait(3)
        return {"index_version": "fixture", "request_id": current_budget().request_id}

    monkeypatch.setattr("sffwiki_rag.main.answer", fake)
    with TestClient(create_app()) as client, ThreadPoolExecutor() as pool:
        identity = session(client)
        root = turn(client, identity, "root", "initial")
        base = root.json()["turn_id"]
        active = pool.submit(turn, client, identity, "a", "first follow-up", base)
        try:
            assert entered.wait(2)
            for key, question in [("a", "first follow-up"), ("b", "second follow-up")]:
                blocked = turn(client, identity, key, question, base)
                assert (
                    blocked.status_code == 409 and blocked.json()["code"] == "session_in_progress"
                )
            conflict = turn(client, identity, "a", "another payload", base)
            assert conflict.json()["code"] == "idempotency_conflict"
        finally:
            release.set()
        assert active.result(timeout=3).status_code == 200
        assert (
            turn(client, identity, "b", "second follow-up", base).json()["code"]
            == "session_head_conflict"
        )
    assert calls == ["initial", "first follow-up"]


def test_deadline_releases_reservation_without_advancing_turn(tmp_path, monkeypatch):
    configure(tmp_path, monkeypatch)
    release = threading.Event()
    stopped = threading.Event()
    calls = 0

    def fake(index, **kwargs):
        nonlocal calls
        calls += 1
        if calls == 1:
            assert release.wait(3)
            stopped.set()
        return {"index_version": "fixture", "request_id": current_budget().request_id}

    monkeypatch.setattr("sffwiki_rag.main.answer", fake)
    with TestClient(create_app(ServingSettings(timeout_seconds=0.1))) as client:
        identity = session(client)
        try:
            timed_out = turn(client, identity, "first")
            assert timed_out.status_code == 504
        finally:
            release.set()
        assert stopped.wait(2)
        import time

        deadline = time.monotonic() + 1
        while True:
            retry = turn(client, identity, "first")
            if retry.status_code != 409 or time.monotonic() >= deadline:
                break
            time.sleep(0.01)
        assert retry.status_code == 200 and retry.json()["base_turn_id"] is None
    assert calls == 2


def test_expiry_and_prune_remove_turn_payloads(tmp_path, monkeypatch):
    configure(tmp_path, monkeypatch)
    import time

    now = time.time()
    monkeypatch.setattr("sffwiki_rag.sessions.time.time", lambda: now)
    monkeypatch.setenv("RAG_SESSION_TTL_SECONDS", "10")
    with TestClient(create_app()) as client:
        identity = session(client)
        assert turn(client, identity, "first", "세션 전용 문구").status_code == 200
        assert identity["expires_at"] == now + 10
        now += 11
        expired = turn(client, identity, "first", "세션 전용 문구")
        assert expired.status_code == 410 and expired.json()["code"] == "session_expired"
        store = client.app.state.session_store
        assert store.prune() == 1
        with store.write() as db:
            assert db.execute("SELECT count(*) FROM requests").fetchone()[0] == 0


def test_reservation_recovery_after_lease_expiry(tmp_path, monkeypatch):
    now = 100.0
    monkeypatch.setattr("sffwiki_rag.sessions.time.time", lambda: now)
    path = tmp_path / "session.sqlite"
    store = SessionStore(path)
    session = store.create()
    args = (session["session_id"], session["access_token"], "old", None, {"question": "Q"}, 10)
    lost = store.reserve(*args)
    now += 11
    resumed = SessionStore(path)
    active = resumed.reserve(*args)
    assert active.lease != lost.lease
    store.release(lost)
    result = resumed.finish(active, "Q", {"answer": "A"}, "source", lambda: None)
    assert resumed.reserve(*args).result == result


def test_managed_replay_cannot_reexpose_deleted_evidence_after_rollback(tmp_path, monkeypatch):
    configure(tmp_path, monkeypatch)
    source = Source(page(1, 100, "Hidden Chassis"), page(2, 101, "Visible Tower"))
    store = GenerationStore(tmp_path / "managed")
    initial = store.sync(source)
    monkeypatch.setenv("RAG_STORE", str(store.root))
    with TestClient(create_app()) as client:
        identity = session(client)
        first = turn(
            client, identity, "read", "Hidden Chassis", mode="documents", product="Hidden Chassis"
        )
        assert first.status_code == 200 and first.json()["evidence"][0]["pageid"] == 1
        same = turn(
            client, identity, "read", "Hidden Chassis", mode="documents", product="Hidden Chassis"
        )
        assert same.json() == first.json()
        del source.current[1]
        store.sync(source)
        store.rollback(initial["generation"])
        stale = turn(
            client, identity, "read", "Hidden Chassis", mode="documents", product="Hidden Chassis"
        )
        assert stale.status_code == 409 and stale.json()["code"] == "session_source_changed"
        assert "Hidden Chassis" not in stale.text and "evidence" not in stale.json()
        after = turn(
            client,
            identity,
            "new",
            "Visible Tower",
            first.json()["turn_id"],
            mode="documents",
            product="Visible Tower",
        )
        assert after.status_code == 200
        assert {item["pageid"] for item in after.json()["evidence"]} == {2}
        assert "Hidden Chassis" not in json.dumps(after.json())


def test_snapshot_replay_rejects_same_path_after_new_revision(tmp_path, monkeypatch):
    _, index = configure(tmp_path, monkeypatch)
    with TestClient(create_app()) as client:
        identity = session(client)
        first = turn(client, identity, "first")
        assert first.status_code == 200
        build(snapshot(case("Maker Box", 22, [(3, "배플 미포함", 70, 330)])), index)
        stale = turn(client, identity, "first")
        assert stale.status_code == 409 and stale.json()["code"] == "session_source_changed"


def test_storage_cap_releases_reservation_without_creating_a_turn(tmp_path, monkeypatch):
    configure(tmp_path, monkeypatch)
    monkeypatch.setattr("sffwiki_rag.sessions.MAX_STORED_BYTES", 32)
    with TestClient(create_app()) as client:
        identity = session(client)
        response = turn(client, identity, "first", "Q")
        assert response.status_code == 503 and response.json()["code"] == "session_storage_capacity"
        state = client.get(
            f"/v1/sessions/{identity['session_id']}",
            headers={"Authorization": f"Bearer {identity['access_token']}"},
        )
        assert state.json()["head_turn_id"] is None
        monkeypatch.setattr("sffwiki_rag.sessions.MAX_STORED_BYTES", 2 * 1024 * 1024)
        assert turn(client, identity, "first", "Q").status_code == 200


def test_demo_serves_modules_with_same_origin_policy(tmp_path, monkeypatch):
    configure(tmp_path, monkeypatch)
    with TestClient(create_app()) as client:
        page = client.get("/")
        assert page.status_code == 200
        assert "/assets/rag/demo.mjs" in page.text
        assert "default-src 'self'" in page.headers["Content-Security-Policy"]
        assert page.headers["Cache-Control"] == "no-store"
        for item in ("demo.mjs", "conversation.mjs"):
            asset = client.get(f"/assets/rag/{item}")
            assert asset.status_code == 200
            assert "javascript" in asset.headers["Content-Type"]
        assert client.get("/assets/rag/demo.css").headers["Content-Type"].startswith("text/css")

"""Durable, capability-scoped dialogue state with idempotent turn reservations."""

import hashlib
import hmac
import json
import math
import os
import secrets
import sqlite3
import time
import uuid
from contextlib import closing, contextmanager
from dataclasses import dataclass
from pathlib import Path

APP_ID = 0x53464652
MAX_TURNS = 32
MAX_SESSIONS = 1000
MAX_RESULT_BYTES = 2 * 1024 * 1024
MAX_STORED_BYTES = 128 * 1024 * 1024


class SessionError(Exception):
    def __init__(self, code):
        self.code = code
        super().__init__(code)


def token_hash(text):
    return hashlib.sha256(text.encode()).digest()


@dataclass(frozen=True)
class Reservation:
    session_id: str
    key: bytes
    lease: str
    base_turn_id: str | None
    previous_question: str | None


@dataclass(frozen=True)
class Replay:
    result: dict
    source_key: str


class SessionStore:
    def __init__(self, path: Path, ttl_seconds=1800):
        if not math.isfinite(ttl_seconds) or not 1 <= ttl_seconds <= 86400:
            raise ValueError("RAG_SESSION_TTL_SECONDS must be between 1 and 86400")
        self.path = path
        self.ttl_seconds = ttl_seconds
        path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        try:
            fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            pass
        else:
            os.close(fd)
        with self.write() as db:
            app = db.execute("PRAGMA application_id").fetchone()[0]
            if app == APP_ID:
                if db.execute("PRAGMA user_version").fetchone()[0] != 1:
                    raise ValueError("unsupported session database version")
                return
            if app or db.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone():
                raise ValueError("session path is not an empty database")
            for sql in (
                "CREATE TABLE sessions(id TEXT PRIMARY KEY, secret_hash BLOB NOT NULL, expires REAL NOT NULL, head TEXT, turns INTEGER NOT NULL DEFAULT 0)",
                "CREATE INDEX session_expiry ON sessions(expires)",
                """CREATE TABLE requests (
                    session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
                    key BLOB NOT NULL, payload_hash BLOB NOT NULL,
                    lease TEXT NOT NULL, lease_until REAL NOT NULL,
                    turn_id TEXT, question TEXT, result TEXT, source_key TEXT,
                    result_bytes INTEGER NOT NULL DEFAULT 0,
                    PRIMARY KEY(session_id, key), UNIQUE(session_id, turn_id)
                )""",
                "CREATE UNIQUE INDEX one_session_run ON requests(session_id) WHERE turn_id IS NULL",
                f"PRAGMA application_id={APP_ID}",
                "PRAGMA user_version=1",
            ):
                db.execute(sql)

    @contextmanager
    def write(self):
        try:
            with closing(sqlite3.connect(self.path, timeout=0.5)) as db, db:
                db.row_factory = sqlite3.Row
                db.execute("PRAGMA foreign_keys=ON")
                db.execute("PRAGMA secure_delete=ON")
                db.execute("BEGIN IMMEDIATE")
                yield db
        except (sqlite3.Error, OSError) as exc:
            raise SessionError("session_store_unavailable") from exc

    def prune(self):
        with self.write() as db:
            return db.execute("DELETE FROM sessions WHERE expires <= ?", (time.time(),)).rowcount

    def create(self):
        session_id, secret = str(uuid.uuid4()), secrets.token_urlsafe(32)
        expires = time.time() + self.ttl_seconds
        with self.write() as db:
            db.execute("DELETE FROM sessions WHERE expires <= ?", (time.time(),))
            if db.execute("SELECT count(*) FROM sessions").fetchone()[0] >= MAX_SESSIONS:
                raise SessionError("session_capacity_exceeded")
            db.execute(
                "INSERT INTO sessions(id,secret_hash,expires) VALUES(?,?,?)",
                (session_id, token_hash(secret), expires),
            )
        return {"session_id": session_id, "access_token": secret, "expires_at": expires}

    @staticmethod
    def authorized(db, session_id, secret, now):
        session = db.execute("SELECT * FROM sessions WHERE id=?", (session_id,)).fetchone()
        if not session or not hmac.compare_digest(session["secret_hash"], token_hash(secret)):
            raise SessionError("session_not_found")
        if session["expires"] <= now:
            raise SessionError("session_expired")
        return session

    def state(self, session_id, secret):
        try:
            with closing(
                sqlite3.connect(self.path.resolve().as_uri() + "?mode=ro", uri=True, timeout=0.5)
            ) as db:
                db.row_factory = sqlite3.Row
                session = self.authorized(db, session_id, secret, time.time())
                return {
                    "session_id": session["id"],
                    "head_turn_id": session["head"],
                    "expires_at": session["expires"],
                }
        except (sqlite3.Error, OSError) as exc:
            raise SessionError("session_store_unavailable") from exc

    def reserve(self, session_id, secret, key, base_turn_id, payload, lease_seconds):
        digest = token_hash(json.dumps(payload, sort_keys=True, ensure_ascii=False))
        key = token_hash(key)
        with self.write() as db:
            now = time.time()
            session = self.authorized(db, session_id, secret, now)
            db.execute(
                "DELETE FROM requests WHERE session_id=? AND turn_id IS NULL AND lease_until<=?",
                (session_id, now),
            )
            saved = db.execute(
                "SELECT * FROM requests WHERE session_id=? AND key=?", (session_id, key)
            ).fetchone()
            if saved:
                if saved["payload_hash"] != digest:
                    raise SessionError("idempotency_conflict")
                if saved["turn_id"] is None:
                    raise SessionError("session_in_progress")
                return Replay(json.loads(saved["result"]), saved["source_key"])
            if session["head"] != base_turn_id:
                raise SessionError("session_head_conflict")
            if session["turns"] >= MAX_TURNS:
                raise SessionError("session_turn_limit")
            if db.execute(
                "SELECT 1 FROM requests WHERE session_id=? AND turn_id IS NULL", (session_id,)
            ).fetchone():
                raise SessionError("session_in_progress")
            previous = None
            if base_turn_id is not None:
                previous = db.execute(
                    "SELECT question FROM requests WHERE session_id=? AND turn_id=?",
                    (session_id, base_turn_id),
                ).fetchone()[0]
            lease = str(uuid.uuid4())
            db.execute(
                "INSERT INTO requests(session_id,key,payload_hash,lease,lease_until) VALUES(?,?,?,?,?)",
                (session_id, key, digest, lease, now + lease_seconds),
            )
            return Reservation(session_id, key, lease, base_turn_id, previous)

    def finish(self, claim, question, result, source_key, check_budget):
        turn_id = str(uuid.uuid4())
        stored = {
            **result,
            "session_id": claim.session_id,
            "turn_id": turn_id,
            "base_turn_id": claim.base_turn_id,
        }
        serialized = json.dumps(stored, ensure_ascii=False, separators=(",", ":"))
        size = len(serialized.encode()) + len(question.encode())
        if size > MAX_RESULT_BYTES:
            raise SessionError("session_result_too_large")
        with self.write() as db:
            check_budget()
            session = db.execute(
                "SELECT head,expires FROM sessions WHERE id=?", (claim.session_id,)
            ).fetchone()
            if not session or session["expires"] <= time.time():
                raise SessionError("session_expired")
            if session["head"] != claim.base_turn_id:
                raise SessionError("session_head_conflict")
            size_in_store = db.execute(
                """SELECT COALESCE(SUM(result_bytes), 0) FROM requests
                   JOIN sessions ON sessions.id=requests.session_id WHERE sessions.expires>?""",
                (time.time(),),
            ).fetchone()[0]
            if size_in_store + size > MAX_STORED_BYTES:
                raise SessionError("session_storage_capacity")
            updated = db.execute(
                """UPDATE requests SET turn_id=?, question=?, result=?, source_key=?, result_bytes=?
                   WHERE session_id=? AND key=? AND lease=? AND turn_id IS NULL AND lease_until>?""",
                (
                    turn_id,
                    question,
                    serialized,
                    source_key,
                    size,
                    claim.session_id,
                    claim.key,
                    claim.lease,
                    time.time(),
                ),
            )
            if updated.rowcount != 1:
                raise SessionError("session_in_progress")
            db.execute(
                "UPDATE sessions SET head=?,turns=turns+1 WHERE id=?", (turn_id, claim.session_id)
            )
        return stored

    def release(self, claim):
        with self.write() as db:
            db.execute(
                "DELETE FROM requests WHERE session_id=? AND key=? AND lease=? AND turn_id IS NULL",
                (claim.session_id, claim.key, claim.lease),
            )

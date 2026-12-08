"""Bound request intake before FastAPI parses the query body."""

import asyncio
import os
import sqlite3
import time
import uuid
from contextlib import closing, contextmanager
from hmac import digest
from ipaddress import IPv6Address, ip_address
from math import ceil
from pathlib import Path

APP_ID = 0x5346524C
WINDOW_SECONDS = 60
BODY_BYTES = 16 * 1024
BODY_SECONDS = 8
BUCKETS = {"/v1/queries": "query", "/v1/sessions": "session"}


class IntakeRejected(Exception):
    def __init__(self, code, retry_after=None):
        super().__init__(code)
        self.code = code
        self.retry_after = retry_after


def client_network(host):
    try:
        address = ip_address(host)
    except ValueError:
        return b""
    if isinstance(address, IPv6Address):
        return address.ipv4_mapped.packed if address.ipv4_mapped else address.packed[:8]
    return address.packed


class RequestLimiter:
    """Share per-client, per-route minute counters through a local SQLite file."""

    def __init__(self, path, query_limit, session_limit, *, clock=time.time):
        self.limits = {"query": query_limit, "session": session_limit}
        if any(
            type(limit) is not int or not 1 <= limit <= 10_000
            for limit in self.limits.values()
        ):
            raise ValueError("RAG request rate limits must be between 1 and 10000")
        self.path = Path(path).resolve()
        self.clock = clock
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        try:
            fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            pass
        else:
            os.close(fd)
        with self.write() as db:
            app_id = db.execute("PRAGMA application_id").fetchone()[0]
            if (
                app_id == APP_ID
                and db.execute("PRAGMA user_version").fetchone()[0] == 1
            ):
                self.secret(db)
                return
            if app_id or db.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone():
                raise ValueError(
                    "RAG rate limit path does not contain its expected schema"
                )
            db.execute("CREATE TABLE key_material(secret BLOB NOT NULL)")
            db.execute("INSERT INTO key_material VALUES (?)", (os.urandom(32),))
            db.execute("""
                CREATE TABLE counters (
                    reset INTEGER NOT NULL, bucket TEXT NOT NULL, client BLOB NOT NULL,
                    count INTEGER NOT NULL, PRIMARY KEY(reset, bucket, client)
                ) WITHOUT ROWID
            """)
            db.execute(f"PRAGMA application_id={APP_ID}")
            db.execute("PRAGMA user_version=1")

    @classmethod
    def from_env(cls):
        path = os.getenv("RAG_RATE_LIMIT_DB")
        query_limit = os.getenv("RAG_QUERY_REQUESTS_PER_MINUTE")
        session_limit = os.getenv("RAG_SESSION_CREATES_PER_MINUTE")
        if not path:
            if query_limit or session_limit:
                raise ValueError("request rate limits require RAG_RATE_LIMIT_DB")
            return None
        return cls(path, int(query_limit or "20"), int(session_limit or "5"))

    @contextmanager
    def connect(self, mode):
        try:
            with closing(
                sqlite3.connect(
                    self.path.as_uri() + f"?mode={mode}", uri=True, timeout=0.25
                )
            ) as db:
                yield db
        except (sqlite3.Error, OSError) as exc:
            raise IntakeRejected("request_rate_limit_unavailable") from exc

    @contextmanager
    def write(self):
        with self.connect("rw") as db, db:
            db.execute("PRAGMA secure_delete=ON")
            db.execute("BEGIN IMMEDIATE")
            yield db

    @staticmethod
    def secret(db):
        row = db.execute("SELECT secret FROM key_material").fetchone()
        if row is None or not isinstance(row[0], bytes) or len(row[0]) != 32:
            raise IntakeRejected("request_rate_limit_unavailable")
        return row[0]

    def check(self):
        with self.connect("ro") as db:
            self.secret(db)
            db.execute("SELECT count FROM counters LIMIT 1").fetchone()

    def prune(self):
        with self.write() as db:
            db.execute("DELETE FROM counters WHERE reset <= ?", (self.clock(),))

    def consume(self, bucket, host):
        with self.write() as db:
            now = self.clock()
            reset = (int(now) // WINDOW_SECONDS + 1) * WINDOW_SECONDS
            # Use a different digest per minute so buckets cannot be correlated in storage.
            subject = digest(
                self.secret(db),
                str(reset).encode() + b"/" + client_network(host),
                "sha256",
            )
            db.execute("DELETE FROM counters WHERE reset <= ?", (now,))
            admitted = db.execute(
                """
                INSERT INTO counters(reset,bucket,client,count) VALUES (?,?,?,1)
                ON CONFLICT(reset,bucket,client) DO UPDATE SET count = count + 1 WHERE count < ?
                RETURNING count
            """,
                (reset, bucket, subject, self.limits[bucket]),
            ).fetchone()
        if admitted is None:
            raise IntakeRejected("request_rate_limited", max(1, ceil(reset - now)))


async def receive_body(scope, receive):
    lengths = [value for key, value in scope["headers"] if key == b"content-length"]
    if lengths:
        try:
            if len(lengths) != 1 or not lengths[0].isdigit():
                raise ValueError
            length = int(lengths[0])
        except ValueError as exc:
            raise IntakeRejected("invalid_request_body") from exc
        if length > BODY_BYTES:
            raise IntakeRejected("request_body_too_large")
    body = bytearray()
    try:
        async with asyncio.timeout(BODY_SECONDS):
            while True:
                message = await receive()
                if message["type"] == "http.disconnect":
                    return None
                chunk = message.get("body", b"")
                if len(body) + len(chunk) > BODY_BYTES:
                    raise IntakeRejected("request_body_too_large")
                body.extend(chunk)
                if not message.get("more_body", False):
                    return bytes(body)
    except TimeoutError as exc:
        raise IntakeRejected("request_body_timeout") from exc


def intake_bucket(scope):
    if scope["type"] != "http" or scope["method"] != "POST":
        return None
    path = scope["path"]
    root = scope.get("root_path", "")
    if root and path.startswith(root + "/"):
        path = path[len(root):]
    return BUCKETS.get(path)


class RequestIntake:
    def __init__(self, app, *, admit, error_response):
        self.app = app
        self.admit = admit
        self.error_response = error_response

    async def __call__(self, scope, receive, send):
        if not (bucket := intake_bucket(scope)):
            return await self.app(scope, receive, send)
        peer = scope.get("client")
        try:
            await asyncio.to_thread(self.admit, bucket, peer[0] if peer else "")
            body = await receive_body(scope, receive)
        except IntakeRejected as exc:
            response = self.error_response(
                exc.code, str(uuid.uuid4()), retry_after=exc.retry_after
            )
            return await response(scope, receive, send)
        if body is None:
            return

        async def receive_checked():
            nonlocal body
            if body is not None:
                message = {"type": "http.request", "body": body, "more_body": False}
                body = None
                return message
            return await receive()

        return await self.app(scope, receive_checked, send)

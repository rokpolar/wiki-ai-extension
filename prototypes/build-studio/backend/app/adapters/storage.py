"""Build persistence (SQLite / Redis), gallery listing, atomic likes/views, ID validation, and rate limiting."""
from __future__ import annotations

from abc import ABC, abstractmethod
from collections import defaultdict, deque
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import secrets
import sqlite3
import threading
import time
from typing import Any, Callable, Optional

from ..domain.models import (GallerySort, SavedBuildPayload, SavedBuildRecord,
                     SavedBuildSummary, normalize_stored_part_finishes)

ID_RE = re.compile(r"^[A-Za-z0-9_-]{6,24}$")


class InvalidBuildId(ValueError):
    pass


def validate_build_id(build_id: str) -> str:
    if not isinstance(build_id, str) or not ID_RE.fullmatch(build_id):
        raise InvalidBuildId(build_id)
    return build_id


def _new_id() -> str:
    return secrets.token_urlsafe(8)  # 11 chars of [A-Za-z0-9_-]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _voter_hash(voter_key: Optional[str]) -> Optional[str]:
    if not voter_key:
        return None
    return hashlib.sha256(f"sffwiki-studio-like:{voter_key}".encode("utf-8")).hexdigest()[:32]


def _tolerate_legacy(payload: Any) -> Any:
    """Stored builds may predate rules that new ones must meet, and must stay readable."""
    if isinstance(payload, dict) and "partFinishes" in payload:
        return {**payload, "partFinishes": normalize_stored_part_finishes(payload["partFinishes"])}
    return payload


def _load_payload(raw: str | bytes) -> SavedBuildPayload:
    return SavedBuildPayload.model_validate(_tolerate_legacy(json.loads(raw)))


def _build_search_blob(build_id: str, payload: SavedBuildPayload) -> str:
    parts_blob = " ".join(v for v in payload.selection.values() if v)
    return f"{build_id} {payload.title} {payload.author} {payload.note} {payload.caseId} {parts_blob}".lower()


def _escape_like(needle: str) -> str:
    return needle.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


def to_summary(rec: SavedBuildRecord) -> SavedBuildSummary:
    p = rec.payload
    sc = p.studioConfig if isinstance(p.studioConfig, dict) else {}
    return SavedBuildSummary(
        id=rec.id,
        createdAt=rec.createdAt,
        title=p.title or f"{p.caseId} 빌드",
        author=p.author,
        note=p.note,
        caseId=p.caseId,
        spineSlotMode=p.spineSlotMode,
        caseFinish=sc.get("caseFinish") if isinstance(sc.get("caseFinish"), str) else None,
        preset=sc.get("preset") if isinstance(sc.get("preset"), str) else None,
        selection=p.selection,
        thumbnail=p.thumbnail,
        views=rec.views,
        likes=rec.likes,
    )


class BuildStore(ABC):
    @abstractmethod
    def create(self, payload: SavedBuildPayload) -> SavedBuildRecord: ...

    @abstractmethod
    def get(self, build_id: str, increment_view: bool = False) -> Optional[SavedBuildRecord]:
        """Return the record, None if missing. Raises InvalidBuildId on a malformed id."""

    @abstractmethod
    def list_builds(
        self,
        case_id: Optional[str] = None,
        q: Optional[str] = None,
        sort: GallerySort = "latest",
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[SavedBuildSummary], int]:
        """Return paginated build summaries and total matching count."""

    @abstractmethod
    def like(self, build_id: str, voter_key: Optional[str] = None) -> Optional[tuple[int, bool]]:
        """Increment likes (deduped by voter_key when supplied).

        Returns (likes_count, already_liked), or None if build_id is missing.
        """

    @abstractmethod
    def count(self) -> int:
        """Return total number of saved builds."""

    def close(self) -> None:  # pragma: no cover
        pass


class SqliteBuildStore(BuildStore):
    def __init__(self, db_path: Path | str):
        self._path = str(db_path)
        self._lock = threading.Lock()
        self._ready = False
        self._memory_conn: Optional[sqlite3.Connection] = None

    def _connect(self) -> sqlite3.Connection:
        if self._path == ":memory:":
            if self._memory_conn is None:
                self._memory_conn = sqlite3.connect(":memory:", check_same_thread=False)
            return self._memory_conn
        conn = sqlite3.connect(self._path, timeout=10)
        return conn

    def _init(self) -> None:
        if self._ready:
            return
        if self._path != ":memory:":
            Path(self._path).parent.mkdir(parents=True, exist_ok=True)
        conn = self._connect()
        try:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.execute(
                "CREATE TABLE IF NOT EXISTS studio_builds ("
                "id TEXT PRIMARY KEY, "
                "created_at TEXT NOT NULL, "
                "payload TEXT NOT NULL, "
                "case_id TEXT NOT NULL DEFAULT '', "
                "title TEXT NOT NULL DEFAULT '', "
                "search_blob TEXT NOT NULL DEFAULT '', "
                "views INTEGER NOT NULL DEFAULT 0, "
                "likes INTEGER NOT NULL DEFAULT 0)"
            )
            conn.execute(
                "CREATE TABLE IF NOT EXISTS studio_build_likes ("
                "build_id TEXT NOT NULL, "
                "voter_hash TEXT NOT NULL, "
                "created_at TEXT NOT NULL, "
                "PRIMARY KEY (build_id, voter_hash))"
            )
            cols = {row[1] for row in conn.execute("PRAGMA table_info(studio_builds)").fetchall()}
            migrated = False
            for col_name, col_ddl in (
                ("case_id", "TEXT NOT NULL DEFAULT ''"),
                ("title", "TEXT NOT NULL DEFAULT ''"),
                ("search_blob", "TEXT NOT NULL DEFAULT ''"),
                ("views", "INTEGER NOT NULL DEFAULT 0"),
                ("likes", "INTEGER NOT NULL DEFAULT 0"),
            ):
                if col_name not in cols:
                    try:
                        conn.execute(f"ALTER TABLE studio_builds ADD COLUMN {col_name} {col_ddl}")
                    except sqlite3.OperationalError:
                        # Another worker may have added the column concurrently
                        pass
                    migrated = True
            if migrated or conn.execute(
                "SELECT 1 FROM studio_builds WHERE case_id = '' OR search_blob = '' LIMIT 1"
            ).fetchone():
                rows = conn.execute(
                    "SELECT id, payload FROM studio_builds WHERE case_id = '' OR title = '' OR search_blob = ''"
                ).fetchall()
                for rid, raw in rows:
                    try:
                        p = _load_payload(raw)
                        conn.execute(
                            "UPDATE studio_builds SET case_id = ?, title = ?, search_blob = ? WHERE id = ?",
                            (p.caseId, p.title, _build_search_blob(rid, p), rid),
                        )
                    except Exception:
                        continue
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_studio_builds_created_at "
                "ON studio_builds (created_at DESC)"
            )
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_studio_builds_case_likes "
                "ON studio_builds (case_id, likes DESC, created_at DESC)"
            )
            conn.commit()
        finally:
            if self._path != ":memory:":
                conn.close()
        self._ready = True

    def create(self, payload: SavedBuildPayload) -> SavedBuildRecord:
        body = payload.model_dump_json()
        with self._lock:
            self._init()
            conn = self._connect()
            try:
                for _ in range(8):
                    rec_id, created = _new_id(), _now()
                    blob = _build_search_blob(rec_id, payload)
                    try:
                        conn.execute(
                            "INSERT INTO studio_builds "
                            "(id, created_at, payload, case_id, title, search_blob, views, likes) "
                            "VALUES (?, ?, ?, ?, ?, ?, 0, 0)",
                            (rec_id, created, body, payload.caseId, payload.title, blob),
                        )
                        conn.commit()
                        return SavedBuildRecord(id=rec_id, createdAt=created, views=0, likes=0, payload=payload)
                    except sqlite3.IntegrityError:
                        conn.rollback()
                raise RuntimeError("could not allocate a unique build id")
            finally:
                if self._path != ":memory:":
                    conn.close()

    def get(self, build_id: str, increment_view: bool = False) -> Optional[SavedBuildRecord]:
        validate_build_id(build_id)
        with self._lock:
            self._init()
            conn = self._connect()
            try:
                row = conn.execute(
                    "SELECT id, created_at, payload, views, likes FROM studio_builds WHERE id = ?",
                    (build_id,),
                ).fetchone()
                if row is None:
                    return None
                views = int(row[3] or 0)
                likes = int(row[4] or 0)
                if increment_view:
                    views += 1
                    conn.execute("UPDATE studio_builds SET views = views + 1 WHERE id = ?", (build_id,))
                    conn.commit()
            finally:
                if self._path != ":memory:":
                    conn.close()
        return SavedBuildRecord(
            id=row[0],
            createdAt=row[1],
            views=views,
            likes=likes,
            payload=_load_payload(row[2]),
        )

    def list_builds(
        self,
        case_id: Optional[str] = None,
        q: Optional[str] = None,
        sort: GallerySort = "latest",
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[SavedBuildSummary], int]:
        needle = (q or "").strip().lower()
        order_sql = (
            "likes DESC, views DESC, created_at DESC, rowid DESC"
            if sort == "popular"
            else "created_at DESC, rowid DESC"
        )
        where_clauses: list[str] = []
        params: list[Any] = []
        if case_id:
            where_clauses.append("case_id = ?")
            params.append(case_id)
        if needle:
            where_clauses.append("search_blob LIKE ? ESCAPE '\\'")
            params.append(f"%{_escape_like(needle)}%")
        where_sql = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ""

        with self._lock:
            self._init()
            conn = self._connect()
            try:
                total = int(
                    conn.execute(f"SELECT COUNT(*) FROM studio_builds {where_sql}", params).fetchone()[0]
                )
                rows = conn.execute(
                    f"SELECT id, created_at, payload, views, likes FROM studio_builds "
                    f"{where_sql} ORDER BY {order_sql} LIMIT ? OFFSET ?",
                    [*params, limit, offset],
                ).fetchall()
            finally:
                if self._path != ":memory:":
                    conn.close()

        summaries: list[SavedBuildSummary] = []
        for row in rows:
            try:
                rec = SavedBuildRecord(
                    id=row[0],
                    createdAt=row[1],
                    views=int(row[3] or 0),
                    likes=int(row[4] or 0),
                    payload=_load_payload(row[2]),
                )
                summaries.append(to_summary(rec))
            except Exception:
                continue
        return summaries, total

    def like(self, build_id: str, voter_key: Optional[str] = None) -> Optional[tuple[int, bool]]:
        validate_build_id(build_id)
        vhash = _voter_hash(voter_key)
        with self._lock:
            self._init()
            conn = self._connect()
            try:
                row = conn.execute("SELECT likes FROM studio_builds WHERE id = ?", (build_id,)).fetchone()
                if row is None:
                    return None
                if vhash is not None:
                    cur = conn.execute(
                        "INSERT OR IGNORE INTO studio_build_likes (build_id, voter_hash, created_at) "
                        "VALUES (?, ?, ?)",
                        (build_id, vhash, _now()),
                    )
                    if cur.rowcount == 0:
                        return int(row[0] or 0), True
                conn.execute("UPDATE studio_builds SET likes = likes + 1 WHERE id = ?", (build_id,))
                conn.commit()
                updated = conn.execute("SELECT likes FROM studio_builds WHERE id = ?", (build_id,)).fetchone()
                return (int(updated[0]), False) if updated else None
            finally:
                if self._path != ":memory:":
                    conn.close()

    def count(self) -> int:
        with self._lock:
            self._init()
            conn = self._connect()
            try:
                return int(conn.execute("SELECT COUNT(*) FROM studio_builds").fetchone()[0])
            finally:
                if self._path != ":memory:":
                    conn.close()


class RedisBuildStore(BuildStore):
    KEY = "studio:v1:build:{id}"
    STATS_KEY = "studio:v1:build:{id}:stats"
    VOTERS_KEY = "studio:v1:build:{id}:voters"
    INDEX_KEY = "studio:v1:builds:index"

    def __init__(self, client: Any):
        self._r = client

    @classmethod
    def from_url(cls, url: str) -> "RedisBuildStore":
        import redis

        return cls(redis.Redis.from_url(url, decode_responses=True))

    def _decode(self, raw: Any) -> Optional[SavedBuildRecord]:
        if raw is None:
            return None
        if isinstance(raw, bytes):
            raw = raw.decode("utf-8")
        data = json.loads(raw)
        data["payload"] = _tolerate_legacy(data["payload"])
        return SavedBuildRecord.model_validate(data)

    def _read_stats(self, build_id: str) -> tuple[int, int]:
        raw = self._r.hgetall(self.STATS_KEY.format(id=build_id)) or {}
        norm: dict[str, int] = {}
        for k, v in raw.items():
            ks = k.decode("utf-8") if isinstance(k, bytes) else str(k)
            vs = v.decode("utf-8") if isinstance(v, bytes) else str(v)
            try:
                norm[ks] = int(vs)
            except ValueError:
                pass
        return norm.get("views", 0), norm.get("likes", 0)

    def create(self, payload: SavedBuildPayload) -> SavedBuildRecord:
        for _ in range(8):
            rec_id, created = _new_id(), _now()
            record = SavedBuildRecord(id=rec_id, createdAt=created, views=0, likes=0, payload=payload)
            key = self.KEY.format(id=rec_id)
            if self._r.set(key, record.model_dump_json(), nx=True):
                pipe = self._r.pipeline()
                pipe.zadd(self.INDEX_KEY, {rec_id: time.time()})
                pipe.hset(self.STATS_KEY.format(id=rec_id), mapping={"views": 0, "likes": 0})
                pipe.execute()
                return record
        raise RuntimeError("could not allocate a unique build id")

    def get(self, build_id: str, increment_view: bool = False) -> Optional[SavedBuildRecord]:
        validate_build_id(build_id)
        rec = self._decode(self._r.get(self.KEY.format(id=build_id)))
        if rec is None:
            return None
        if increment_view:
            views = int(self._r.hincrby(self.STATS_KEY.format(id=build_id), "views", 1))
            _, likes = self._read_stats(build_id)
        else:
            views, likes = self._read_stats(build_id)
        return rec.model_copy(update={"views": views, "likes": likes})

    def list_builds(
        self,
        case_id: Optional[str] = None,
        q: Optional[str] = None,
        sort: GallerySort = "latest",
        limit: int = 20,
        offset: int = 0,
    ) -> tuple[list[SavedBuildSummary], int]:
        needle = (q or "").strip().lower()
        raw_ids = self._r.zrevrange(self.INDEX_KEY, 0, -1)
        ids = [i.decode("utf-8") if isinstance(i, bytes) else str(i) for i in raw_ids]
        records: list[tuple[int, SavedBuildRecord]] = []
        for idx, bid in enumerate(ids):
            rec = self._decode(self._r.get(self.KEY.format(id=bid)))
            if rec is None:
                continue
            if case_id and rec.payload.caseId != case_id:
                continue
            if needle and needle not in _build_search_blob(bid, rec.payload):
                continue
            views, likes = self._read_stats(bid)
            records.append((idx, rec.model_copy(update={"views": views, "likes": likes})))
        if sort == "popular":
            records.sort(key=lambda pair: (pair[1].likes, pair[1].views, pair[1].createdAt, -pair[0]), reverse=True)
        total = len(records)
        page = [pair[1] for pair in records[offset : offset + limit]]
        return [to_summary(r) for r in page], total

    def like(self, build_id: str, voter_key: Optional[str] = None) -> Optional[tuple[int, bool]]:
        validate_build_id(build_id)
        if not self._r.exists(self.KEY.format(id=build_id)):
            return None
        vhash = _voter_hash(voter_key)
        if vhash is not None:
            added = int(self._r.sadd(self.VOTERS_KEY.format(id=build_id), vhash))
            if added == 0:
                _, likes = self._read_stats(build_id)
                return likes, True
        likes = int(self._r.hincrby(self.STATS_KEY.format(id=build_id), "likes", 1))
        return likes, False

    def count(self) -> int:
        return int(self._r.zcard(self.INDEX_KEY))


class RateLimiter:
    """Sliding-window limiter keyed by client IP (in-process), bounded in memory.

    ``limit_per_min`` is the number of hits allowed per ``window_sec`` (one minute by default).
    """

    def __init__(
        self,
        limit_per_min: int,
        clock: Callable[[], float] = time.monotonic,
        max_keys: int = 10_000,
        window_sec: float = 60.0,
    ):
        self.limit, self._clock, self.max_keys = limit_per_min, clock, max(16, max_keys)
        self.window = float(window_sec)
        self._hits: dict[str, deque] = defaultdict(deque)
        self._lock = threading.Lock()

    def _retry_after(self, q: deque, now: float) -> Optional[int]:
        while q and now - q[0] >= self.window:
            q.popleft()
        if len(q) >= self.limit:
            return max(1, int(self.window - (now - q[0])) + 1)
        return None

    def peek(self, key: str) -> Optional[int]:
        """Like :meth:`check`, but never records a hit."""
        now = self._clock()
        with self._lock:
            q = self._hits.get(key)
            return self._retry_after(q, now) if q else None

    def check(self, key: str) -> Optional[int]:
        """Return None if allowed, else seconds until retry."""
        now = self._clock()
        with self._lock:
            if len(self._hits) > 512:
                stale_keys = [k for k, dq in self._hits.items() if not dq or now - dq[-1] >= self.window]
                for k in stale_keys:
                    del self._hits[k]
            if key not in self._hits and len(self._hits) >= self.max_keys:
                # Hard cap: evict oldest-seen keys so distributed IP floods cannot exhaust RAM.
                drop = len(self._hits) - self.max_keys + 1
                oldest = sorted(self._hits.items(), key=lambda item: item[1][-1] if item[1] else 0.0)[:drop]
                for k, _ in oldest:
                    del self._hits[k]
            q = self._hits[key]
            retry = self._retry_after(q, now)
            if retry is None:
                q.append(now)
            return retry

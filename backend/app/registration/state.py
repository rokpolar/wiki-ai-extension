from __future__ import annotations

import sqlite3
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from app.registration.dc_client import GalleryPost
from app.registration.matcher import normalize_wiki_username


@dataclass(frozen=True)
class ApprovalPost:
    post_no: int
    title: str
    url: str
    author_uid: str | None
    status: str
    attempts: int
    wiki_username: str | None
    result_detail: str | None
    next_retry_at: float | None


class BindingConflict(RuntimeError):
    pass


class ApprovalState:
    def __init__(self, db_path: str):
        self.db_path = db_path
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        connection = sqlite3.connect(self.db_path, timeout=30)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 30000")
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def _initialize(self) -> None:
        with self._connection() as connection:
            connection.execute("PRAGMA journal_mode = WAL")
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS metadata (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS approval_posts (
                    post_no INTEGER PRIMARY KEY,
                    title TEXT NOT NULL,
                    url TEXT NOT NULL,
                    author_uid TEXT,
                    status TEXT NOT NULL DEFAULT 'discovered',
                    attempts INTEGER NOT NULL DEFAULT 0,
                    wiki_username TEXT,
                    result_detail TEXT,
                    next_retry_at REAL,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS approval_posts_status_retry
                    ON approval_posts(status, next_retry_at);
                CREATE TABLE IF NOT EXISTS approval_bindings (
                    post_no INTEGER NOT NULL UNIQUE,
                    dc_uid TEXT NOT NULL UNIQUE,
                    wiki_username TEXT NOT NULL,
                    wiki_username_key TEXT NOT NULL UNIQUE,
                    created_at REAL NOT NULL,
                    FOREIGN KEY(post_no) REFERENCES approval_posts(post_no)
                );
                """
            )

    def get_cursor(self) -> int | None:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT value FROM metadata WHERE key = 'gallery_cursor'"
            ).fetchone()
            return int(row["value"]) if row else None

    def set_cursor(self, post_no: int) -> None:
        with self._connection() as connection:
            connection.execute(
                """
                INSERT INTO metadata(key, value) VALUES('gallery_cursor', ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value
                """,
                (str(post_no),),
            )

    def register_post(self, post: GalleryPost) -> bool:
        now = time.time()
        with self._connection() as connection:
            cursor = connection.execute(
                """
                INSERT OR IGNORE INTO approval_posts(
                    post_no, title, url, author_uid, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                (post.post_no, post.title, post.url, post.author_uid, now, now),
            )
            return cursor.rowcount == 1

    def get_post(self, post_no: int) -> ApprovalPost | None:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT * FROM approval_posts WHERE post_no = ?",
                (post_no,),
            ).fetchone()
            return self._to_post(row) if row else None

    @staticmethod
    def _to_post(row: sqlite3.Row) -> ApprovalPost:
        return ApprovalPost(
            post_no=row["post_no"],
            title=row["title"],
            url=row["url"],
            author_uid=row["author_uid"],
            status=row["status"],
            attempts=row["attempts"],
            wiki_username=row["wiki_username"],
            result_detail=row["result_detail"],
            next_retry_at=row["next_retry_at"],
        )

    def mark_queued(self, post_no: int) -> bool:
        now = time.time()
        with self._connection() as connection:
            cursor = connection.execute(
                """
                UPDATE approval_posts
                SET status = 'queued', next_retry_at = NULL, updated_at = ?
                WHERE post_no = ?
                  AND (
                    status = 'discovered'
                    OR (status = 'retry' AND next_retry_at <= ?)
                  )
                """,
                (now, post_no, now),
            )
            return cursor.rowcount == 1

    def list_enqueueable(self, limit: int = 100) -> list[int]:
        now = time.time()
        with self._connection() as connection:
            rows = connection.execute(
                """
                SELECT post_no FROM approval_posts
                WHERE status = 'discovered'
                   OR (status = 'retry' AND next_retry_at <= ?)
                ORDER BY post_no ASC LIMIT ?
                """,
                (now, limit),
            ).fetchall()
            return [row["post_no"] for row in rows]

    def mark_running(self, post_no: int) -> bool:
        with self._connection() as connection:
            cursor = connection.execute(
                """
                UPDATE approval_posts
                SET status = 'running', attempts = attempts + 1, updated_at = ?
                WHERE post_no = ? AND status IN ('queued', 'discovered', 'retry')
                """,
                (time.time(), post_no),
            )
            return cursor.rowcount == 1

    def mark_retry(self, post_no: int, detail: str, delay_seconds: int) -> None:
        now = time.time()
        with self._connection() as connection:
            connection.execute(
                """
                UPDATE approval_posts
                SET status = 'retry', result_detail = ?, next_retry_at = ?, updated_at = ?
                WHERE post_no = ?
                """,
                (detail[:1000], now + delay_seconds, now, post_no),
            )

    def finish(
        self,
        post_no: int,
        status: str,
        detail: str,
        *,
        wiki_username: str | None = None,
    ) -> None:
        if status not in {"rejected", "private", "dry_run", "approved", "failed"}:
            raise ValueError(f"unsupported terminal status: {status}")
        with self._connection() as connection:
            connection.execute(
                """
                UPDATE approval_posts
                SET status = ?, result_detail = ?, wiki_username = ?,
                    next_retry_at = NULL, updated_at = ?
                WHERE post_no = ?
                """,
                (status, detail[:1000], wiki_username, time.time(), post_no),
            )

    def reserve_binding(self, post_no: int, dc_uid: str, wiki_username: str) -> None:
        try:
            with self._connection() as connection:
                connection.execute(
                    """
                    INSERT INTO approval_bindings(
                        post_no, dc_uid, wiki_username, wiki_username_key, created_at
                    ) VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        post_no,
                        dc_uid,
                        wiki_username,
                        normalize_wiki_username(wiki_username),
                        time.time(),
                    ),
                )
        except sqlite3.IntegrityError as exc:
            existing = self.binding_for_post(post_no)
            if existing == (dc_uid, wiki_username):
                return
            raise BindingConflict(
                "data-uid 또는 위키 계정이 이미 다른 가입 신청과 연결되어 있습니다."
            ) from exc

    def binding_for_post(self, post_no: int) -> tuple[str, str] | None:
        with self._connection() as connection:
            row = connection.execute(
                """
                SELECT dc_uid, wiki_username FROM approval_bindings WHERE post_no = ?
                """,
                (post_no,),
            ).fetchone()
            return (row["dc_uid"], row["wiki_username"]) if row else None

    def recover_stale(self, stale_after_seconds: int = 900) -> int:
        cutoff = time.time() - stale_after_seconds
        with self._connection() as connection:
            cursor = connection.execute(
                """
                UPDATE approval_posts
                SET status = 'retry', next_retry_at = ?, result_detail = 'stale task recovered'
                WHERE status IN ('running', 'queued') AND updated_at < ?
                """,
                (time.time(), cutoff),
            )
            return cursor.rowcount

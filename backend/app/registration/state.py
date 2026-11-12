from __future__ import annotations

import json
import sqlite3
import time
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

from app.core.errors import AppError
from app.integrations.dcinside import GalleryPost
from app.registration.matcher import normalize_wiki_username
from app.storage.db import open_sqlite, transaction
from app.storage.schema import initialize_group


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
        connection = open_sqlite(self.db_path, timeout=30)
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
            initialize_group(connection, "registration")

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
                ON CONFLICT(key) DO UPDATE SET value = CAST(MAX(CAST(metadata.value AS INTEGER),CAST(excluded.value AS INTEGER)) AS TEXT)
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
                    status IN ('discovered', 'uncertain')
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
                WHERE status IN ('discovered', 'uncertain')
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
                WHERE post_no = ? AND status IN ('queued', 'discovered', 'retry', 'uncertain')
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
        if status not in {
            "rejected",
            "private",
            "dry_run",
            "approved",
            "failed",
            "uncertain",
            "needs_review",
        }:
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

    def begin_attempt(self, post_no: int, username: str, groups) -> dict:
        now = time.time()
        attempt_id = "approval_" + uuid.uuid4().hex
        with self._connection() as connection:
            with transaction(connection):
                existing = connection.execute(
                    "SELECT * FROM approval_attempts WHERE post_no=? ORDER BY created_at DESC,rowid DESC LIMIT 1",
                    (post_no,),
                ).fetchone()
                if existing and existing["status"] in {"writing", "uncertain", "confirmed"}:
                    return dict(existing)
                connection.execute(
                    "INSERT INTO approval_attempts VALUES (?,?,?,?,?,?,?,?)",
                    (
                        attempt_id,
                        post_no,
                        username,
                        json.dumps(list(groups)),
                        "writing",
                        "{}",
                        now,
                        now,
                    ),
                )
        return {
            "attempt_id": attempt_id,
            "post_no": post_no,
            "username": username,
            "prior_groups": json.dumps(list(groups)),
            "status": "writing",
            "created_at": now,
        }

    def latest_attempt(self, post_no: int) -> dict | None:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT * FROM approval_attempts WHERE post_no=? ORDER BY created_at DESC,rowid DESC LIMIT 1",
                (post_no,),
            ).fetchone()
            return dict(row) if row else None

    def update_attempt(self, attempt_id: str, status: str, detail: dict) -> None:
        if status not in {"uncertain", "confirmed", "needs_review"}:
            raise AppError("invalid_approval_attempt_status")
        with self._connection() as connection:
            connection.execute(
                "UPDATE approval_attempts SET status=?,detail_json=?,updated_at=? WHERE attempt_id=?",
                (status, json.dumps(detail, ensure_ascii=False), time.time(), attempt_id),
            )

    def promote_dry_run(self, post_no: int, *, operator: str, reason: str) -> bool:
        if not operator.strip() or not reason.strip():
            raise AppError("operator_and_reason_required")
        with self._connection() as connection:
            with transaction(connection):
                row = connection.execute(
                    "SELECT status FROM approval_posts WHERE post_no=?", (post_no,)
                ).fetchone()
                if row is None:
                    raise AppError("approval_post_not_found")
                if row[0] != "dry_run":
                    if connection.execute(
                        "SELECT 1 FROM approval_events WHERE post_no=? AND action='promote_dry_run'",
                        (post_no,),
                    ).fetchone():
                        return False
                    raise AppError("dry_run_required")
                connection.execute(
                    "INSERT INTO approval_events(post_no,action,operator,detail_json,created_at) VALUES (?,?,?,?,?)",
                    (
                        post_no,
                        "promote_dry_run",
                        operator,
                        json.dumps({"reason": reason, "previous_status": "dry_run"}),
                        time.time(),
                    ),
                )
                connection.execute(
                    "UPDATE approval_posts SET status='discovered',next_retry_at=NULL,updated_at=? WHERE post_no=?",
                    (time.time(), post_no),
                )
                return True

    def scan_checkpoint(self) -> dict | None:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT value FROM metadata WHERE key='gallery_scan'"
            ).fetchone()
            return json.loads(row[0]) if row else None

    def save_scan(self, value: dict | None) -> None:
        with self._connection() as connection:
            if value is None:
                connection.execute("DELETE FROM metadata WHERE key='gallery_scan'")
            else:
                connection.execute(
                    "INSERT INTO metadata VALUES ('gallery_scan',?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                    (json.dumps(value),),
                )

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

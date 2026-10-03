"""플러그인의 영속 기록 — 이미지 후보, 업로드 사전 승인, 문서 없이 남은 업로드.

Redis는 캐시와 잠금에만 쓴다. 게시 판단에 쓰는 기록은 여기에 둔다.
SQLite 파일은 컨테이너 볼륨(PLUGIN_DB_PATH)에 있어야 재시작 후에도 남는다.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

from app.core.config import settings

_LOCK = threading.Lock()

_SCHEMA = """
CREATE TABLE IF NOT EXISTS image_candidates (
    candidate_id TEXT PRIMARY KEY,
    owner TEXT NOT NULL,
    product_id TEXT NOT NULL,
    source_page_url TEXT NOT NULL,
    image_url TEXT NOT NULL,
    match_evidence TEXT NOT NULL,
    rights_holder TEXT NOT NULL,
    reuse_basis TEXT NOT NULL,
    review_status TEXT NOT NULL,
    status TEXT NOT NULL,
    error_code TEXT,
    mime TEXT,
    width INTEGER,
    height INTEGER,
    sha256 TEXT,
    wiki_filename TEXT,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS upload_preapprovals (
    approval_id TEXT PRIMARY KEY,
    owner TEXT NOT NULL,
    scope_json TEXT NOT NULL,
    max_files INTEGER NOT NULL,
    used_files INTEGER NOT NULL DEFAULT 0,
    expires_at REAL NOT NULL,
    revoked_at REAL,
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS orphan_uploads (
    record_id TEXT PRIMARY KEY,
    owner TEXT NOT NULL,
    page_title TEXT NOT NULL,
    filenames_json TEXT NOT NULL,
    reason TEXT NOT NULL,
    created_at REAL NOT NULL
);
"""


def _path() -> str:
    return settings.PLUGIN_DB_PATH


@contextmanager
def connect():
    path = _path()
    if path != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    with _LOCK:
        conn = sqlite3.connect(path, timeout=10)
        conn.row_factory = sqlite3.Row
        try:
            conn.executescript(_SCHEMA)
            yield conn
            conn.commit()
        finally:
            conn.close()


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:16]}"


# ─── 이미지 후보 ─────────────────────────────────────────────────────────────


def save_image_candidate(record: dict) -> dict:
    now = time.time()
    row = {
        "candidate_id": record.get("candidate_id") or new_id("img"),
        "created_at": now,
        "updated_at": now,
        "error_code": None,
        "mime": None,
        "width": None,
        "height": None,
        "sha256": None,
        "wiki_filename": None,
        **record,
    }
    columns = ", ".join(row)
    marks = ", ".join(f":{key}" for key in row)
    with connect() as conn:
        conn.execute(f"INSERT INTO image_candidates ({columns}) VALUES ({marks})", row)
    return row


def get_image_candidate(candidate_id: str, owner: str) -> dict | None:
    with connect() as conn:
        found = conn.execute(
            "SELECT * FROM image_candidates WHERE candidate_id = ? AND owner = ?",
            (candidate_id, owner),
        ).fetchone()
    return dict(found) if found else None


def update_image_candidate(candidate_id: str, **fields) -> None:
    fields["updated_at"] = time.time()
    assignments = ", ".join(f"{key} = :{key}" for key in fields)
    with connect() as conn:
        conn.execute(
            f"UPDATE image_candidates SET {assignments} WHERE candidate_id = :candidate_id",
            {**fields, "candidate_id": candidate_id},
        )


# ─── 업로드 사전 승인 ────────────────────────────────────────────────────────


def create_preapproval(owner: str, *, scope: dict, max_files: int, ttl_sec: int) -> dict:
    now = time.time()
    row = {
        "approval_id": new_id("apr"),
        "owner": owner,
        "scope_json": json.dumps(scope, ensure_ascii=False, sort_keys=True),
        "max_files": max_files,
        "used_files": 0,
        "expires_at": now + ttl_sec,
        "revoked_at": None,
        "created_at": now,
    }
    with connect() as conn:
        conn.execute(
            "INSERT INTO upload_preapprovals VALUES "
            "(:approval_id, :owner, :scope_json, :max_files, :used_files, :expires_at, "
            ":revoked_at, :created_at)",
            row,
        )
    return row


def revoke_preapproval(approval_id: str, owner: str) -> bool:
    with connect() as conn:
        cursor = conn.execute(
            "UPDATE upload_preapprovals SET revoked_at = ? "
            "WHERE approval_id = ? AND owner = ? AND revoked_at IS NULL",
            (time.time(), approval_id, owner),
        )
    return cursor.rowcount > 0


def consume_preapproval(owner: str, *, source: str, namespace: int, count: int) -> dict | None:
    """범위·만료·수량이 맞는 사전 승인 하나를 count만큼 사용한다. 없으면 None."""
    now = time.time()
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM upload_preapprovals WHERE owner = ? AND revoked_at IS NULL "
            "AND expires_at > ? ORDER BY created_at",
            (owner, now),
        ).fetchall()
        for row in rows:
            scope = json.loads(row["scope_json"])
            if source not in scope.get("sources", []):
                continue
            if namespace not in scope.get("namespaces", [0]):
                continue
            if row["used_files"] + count > row["max_files"]:
                continue
            conn.execute(
                "UPDATE upload_preapprovals SET used_files = used_files + ? WHERE approval_id = ?",
                (count, row["approval_id"]),
            )
            return {**dict(row), "used_files": row["used_files"] + count}
    return None


# ─── 문서 없이 남은 업로드 ───────────────────────────────────────────────────


def record_orphan_upload(owner: str, page_title: str, filenames: list[str], reason: str) -> str:
    record_id = new_id("orph")
    with connect() as conn:
        conn.execute(
            "INSERT INTO orphan_uploads VALUES (?, ?, ?, ?, ?, ?)",
            (record_id, owner, page_title, json.dumps(filenames), reason[:500], time.time()),
        )
    return record_id


def list_orphan_uploads(owner: str) -> list[dict]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM orphan_uploads WHERE owner = ? ORDER BY created_at DESC", (owner,)
        ).fetchall()
    return [{**dict(row), "filenames": json.loads(row["filenames_json"])} for row in rows]

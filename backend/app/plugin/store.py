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
CREATE TABLE IF NOT EXISTS drafts (
    draft_id TEXT PRIMARY KEY,
    owner TEXT NOT NULL,
    page_title TEXT NOT NULL,
    mode TEXT NOT NULL,
    template_name TEXT,
    wikitext TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    base_revision_id INTEGER,
    policy_version TEXT NOT NULL,
    schema_version TEXT NOT NULL,
    validation_json TEXT NOT NULL,
    refs_json TEXT NOT NULL,
    status TEXT NOT NULL,
    published_revision_id INTEGER,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS publications (
    publication_id TEXT PRIMARY KEY,
    draft_id TEXT NOT NULL UNIQUE,
    owner TEXT NOT NULL,
    page_title TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    revision_id INTEGER,
    approval_source TEXT NOT NULL,
    published_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS product_records (
    product_id TEXT NOT NULL,
    owner TEXT NOT NULL,
    record_json TEXT NOT NULL,
    wiki_title TEXT,
    wiki_revision_id INTEGER,
    infobox_hash TEXT,
    updated_at REAL NOT NULL,
    PRIMARY KEY (product_id, owner)
);
CREATE TABLE IF NOT EXISTS gallery_posts (
    gallery_id TEXT NOT NULL,
    post_no INTEGER NOT NULL,
    url TEXT NOT NULL,
    title TEXT NOT NULL,
    posted_at TEXT,
    subject TEXT,
    body_hash TEXT,
    body_revisions INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL,
    error_code TEXT,
    fetched_at REAL,
    PRIMARY KEY (gallery_id, post_no)
);
CREATE TABLE IF NOT EXISTS collection_cursors (
    gallery_id TEXT PRIMARY KEY,
    next_page INTEGER NOT NULL,
    newest_post_no INTEGER,
    oldest_post_no INTEGER,
    updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS product_mentions (
    gallery_id TEXT NOT NULL,
    post_no INTEGER NOT NULL,
    candidate_key TEXT NOT NULL,
    raw_text TEXT NOT NULL,
    match_kind TEXT NOT NULL,
    is_build INTEGER NOT NULL,
    is_sale INTEGER NOT NULL,
    PRIMARY KEY (gallery_id, post_no, candidate_key)
);
CREATE TABLE IF NOT EXISTS work_items (
    item_id TEXT PRIMARY KEY,
    product_key TEXT NOT NULL UNIQUE,
    state TEXT NOT NULL,
    lease_owner TEXT,
    lease_expires_at REAL,
    attempts INTEGER NOT NULL DEFAULT 0,
    last_error TEXT,
    blocked_reason TEXT,
    draft_id TEXT,
    detail_json TEXT NOT NULL,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL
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


_IMAGE_COLUMNS = {
    "reuse_basis_type": "TEXT NOT NULL DEFAULT 'unknown'",
    "license_name": "TEXT NOT NULL DEFAULT ''",
    "license_url": "TEXT NOT NULL DEFAULT ''",
    "attribution_text": "TEXT NOT NULL DEFAULT ''",
    "rights_status": "TEXT NOT NULL DEFAULT 'needs_review'",
    "rights_evidence": "TEXT NOT NULL DEFAULT ''",
    "changes": "TEXT NOT NULL DEFAULT 'none'",
    "provenance_status": "TEXT",
    "uploaded_at": "REAL",
}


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
            # Additive migration: legacy approvals never become verified rights.
            columns = {row[1] for row in conn.execute("PRAGMA table_info(image_candidates)")}
            for name, declaration in _IMAGE_COLUMNS.items():
                if name not in columns:
                    conn.execute(f"ALTER TABLE image_candidates ADD COLUMN {name} {declaration}")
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
        "uploaded_at": None,
        "provenance_status": None,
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


# ─── 초안과 게시 원장 ───────────────────────────────────────────────────────


def save_draft(row: dict) -> dict:
    now = time.time()
    record = {
        "draft_id": row.get("draft_id") or new_id("drf"),
        "status": "validated" if row["validation"]["ok"] else "drafted",
        "published_revision_id": None,
        "created_at": now,
        "updated_at": now,
        **{key: value for key, value in row.items() if key not in {"validation", "refs"}},
        "validation_json": json.dumps(row["validation"], ensure_ascii=False),
        "refs_json": json.dumps(row.get("refs") or {}, ensure_ascii=False),
    }
    columns = ", ".join(record)
    marks = ", ".join(f":{key}" for key in record)
    with connect() as conn:
        conn.execute(f"INSERT INTO drafts ({columns}) VALUES ({marks})", record)
    return get_draft(record["draft_id"], row["owner"])


def get_draft(draft_id: str, owner: str) -> dict | None:
    with connect() as conn:
        found = conn.execute(
            "SELECT * FROM drafts WHERE draft_id = ? AND owner = ?", (draft_id, owner)
        ).fetchone()
    if not found:
        return None
    row = dict(found)
    row["validation"] = json.loads(row.pop("validation_json"))
    row["refs"] = json.loads(row.pop("refs_json"))
    return row


def mark_draft(draft_id: str, **fields) -> None:
    fields["updated_at"] = time.time()
    assignments = ", ".join(f"{key} = :{key}" for key in fields)
    with connect() as conn:
        conn.execute(
            f"UPDATE drafts SET {assignments} WHERE draft_id = :draft_id",
            {**fields, "draft_id": draft_id},
        )


def get_publication(draft_id: str) -> dict | None:
    with connect() as conn:
        found = conn.execute(
            "SELECT * FROM publications WHERE draft_id = ?", (draft_id,)
        ).fetchone()
    return dict(found) if found else None


def record_publication(draft: dict, revision_id: int | None, approval_source: str) -> dict:
    row = {
        "publication_id": new_id("pub"),
        "draft_id": draft["draft_id"],
        "owner": draft["owner"],
        "page_title": draft["page_title"],
        "content_hash": draft["content_hash"],
        "revision_id": revision_id,
        "approval_source": approval_source,
        "published_at": time.time(),
    }
    with connect() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO publications VALUES (:publication_id, :draft_id, :owner, "
            ":page_title, :content_hash, :revision_id, :approval_source, :published_at)",
            row,
        )
    mark_draft(draft["draft_id"], status="published", published_revision_id=revision_id)
    return get_publication(draft["draft_id"]) or row


# ─── 구조화 제품 기록 ───────────────────────────────────────────────────────


def save_product_record(
    owner: str,
    record: dict,
    *,
    wiki_title: str | None,
    wiki_revision_id: int | None,
    infobox_hash: str | None,
) -> None:
    with connect() as conn:
        conn.execute(
            "INSERT INTO product_records VALUES (?, ?, ?, ?, ?, ?, ?) "
            "ON CONFLICT(product_id, owner) DO UPDATE SET record_json = excluded.record_json, "
            "wiki_title = excluded.wiki_title, wiki_revision_id = excluded.wiki_revision_id, "
            "infobox_hash = excluded.infobox_hash, updated_at = excluded.updated_at",
            (
                record["product_id"],
                owner,
                json.dumps(record, ensure_ascii=False),
                wiki_title,
                wiki_revision_id,
                infobox_hash,
                time.time(),
            ),
        )


def get_product_record(product_id: str, owner: str) -> dict | None:
    with connect() as conn:
        found = conn.execute(
            "SELECT * FROM product_records WHERE product_id = ? AND owner = ?", (product_id, owner)
        ).fetchone()
    if not found:
        return None
    row = dict(found)
    row["record"] = json.loads(row.pop("record_json"))
    return row

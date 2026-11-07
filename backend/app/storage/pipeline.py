"""Shared SQLite connection lifecycle. Existing tables and transaction semantics are preserved."""

from __future__ import annotations

import os
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path

from app.core.config import settings

_LOCK = threading.RLock()
_INITIALIZED = set()

_SCHEMA = """
CREATE TABLE IF NOT EXISTS automation_run_contracts (
    owner TEXT NOT NULL, run_key TEXT NOT NULL, mode TEXT NOT NULL,
    draft_backend TEXT NOT NULL, PRIMARY KEY(owner,run_key)
);
CREATE TABLE IF NOT EXISTS source_extractions (
    job_id TEXT PRIMARY KEY, owner TEXT NOT NULL, request_key TEXT NOT NULL,
    fingerprint TEXT NOT NULL, input_json TEXT NOT NULL, status TEXT NOT NULL,
    result_json TEXT, error TEXT, created_at REAL NOT NULL, updated_at REAL NOT NULL,
    UNIQUE(owner,request_key)
);
CREATE TABLE IF NOT EXISTS wiki_draft_writes (
    draft_id TEXT PRIMARY KEY, title TEXT NOT NULL, binding_json TEXT NOT NULL,
    created_at REAL NOT NULL, status TEXT NOT NULL, revision_id INTEGER
);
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
CREATE TABLE IF NOT EXISTS pipeline_migrations (name TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS product_record_history (
    owner TEXT NOT NULL, product_id TEXT NOT NULL, record_hash TEXT NOT NULL,
    snapshot_json TEXT NOT NULL, created_at REAL NOT NULL,
    PRIMARY KEY(owner, product_id, record_hash)
);
CREATE TABLE IF NOT EXISTS pipeline_requests (
    owner TEXT NOT NULL, action TEXT NOT NULL, request_key TEXT NOT NULL,
    fingerprint TEXT NOT NULL, response_json TEXT NOT NULL,
    PRIMARY KEY(owner, action, request_key)
);
CREATE TABLE IF NOT EXISTS product_preparations (
    preparation_id TEXT PRIMARY KEY, owner TEXT NOT NULL, run_key TEXT NOT NULL,
    target_key TEXT NOT NULL, payload_json TEXT NOT NULL, created_at REAL NOT NULL,
    UNIQUE(owner, run_key, target_key)
);
CREATE TABLE IF NOT EXISTS collection_intents (
    owner TEXT NOT NULL, run_key TEXT NOT NULL, mode TEXT NOT NULL,
    PRIMARY KEY(owner, run_key)
);
CREATE TABLE IF NOT EXISTS product_write_locks (
    product_id TEXT PRIMARY KEY, owner TEXT NOT NULL, preparation_id TEXT NOT NULL,
    request_key TEXT NOT NULL, token TEXT NOT NULL, expires_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS product_contract_receipts (
    owner TEXT NOT NULL, run_key TEXT NOT NULL, contract_key TEXT NOT NULL,
    PRIMARY KEY(owner, run_key, contract_key)
);
CREATE TABLE IF NOT EXISTS product_submissions (
    preparation_id TEXT NOT NULL, request_key TEXT NOT NULL, fingerprint TEXT NOT NULL,
    claim_token TEXT, claim_expires_at REAL, result_json TEXT,
    PRIMARY KEY(preparation_id, request_key)
);
CREATE TABLE IF NOT EXISTS draft_fingerprints (
    owner TEXT NOT NULL, fingerprint TEXT NOT NULL, draft_id TEXT NOT NULL,
    PRIMARY KEY(owner, fingerprint)
);
CREATE TABLE IF NOT EXISTS draft_products (
    draft_id TEXT PRIMARY KEY, owner TEXT NOT NULL, product_id TEXT NOT NULL, record_hash TEXT
);
CREATE TABLE IF NOT EXISTS product_completions (
    owner TEXT NOT NULL, product_id TEXT NOT NULL, result_json TEXT NOT NULL,
    PRIMARY KEY(owner, product_id)
);
CREATE TABLE IF NOT EXISTS draft_completions (
    draft_id TEXT PRIMARY KEY, owner TEXT NOT NULL, result_json TEXT NOT NULL, updated_at REAL NOT NULL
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
CREATE TABLE IF NOT EXISTS work_runs (
    run_id TEXT PRIMARY KEY,
    owner TEXT NOT NULL,
    request_key TEXT NOT NULL,
    item_ids_json TEXT NOT NULL,
    parameters_json TEXT NOT NULL,
    created_at REAL NOT NULL,
    UNIQUE(owner, request_key)
);
CREATE TABLE IF NOT EXISTS orphan_uploads (
    record_id TEXT PRIMARY KEY,
    owner TEXT NOT NULL,
    page_title TEXT NOT NULL,
    filenames_json TEXT NOT NULL,
    reason TEXT NOT NULL,
    created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS work_item_recoveries (
    recovery_id INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id TEXT NOT NULL,
    operator TEXT NOT NULL,
    reason TEXT NOT NULL,
    previous_json TEXT NOT NULL,
    to_state TEXT NOT NULL,
    created_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS work_recovery_item ON work_item_recoveries(item_id,recovery_id);
"""


_IMAGE_COLUMNS = {
    "file_validation_json": "TEXT NOT NULL DEFAULT '{}'",
    "product_recheck_json": "TEXT NOT NULL DEFAULT '{}'",
    "reuse_basis_type": "TEXT NOT NULL DEFAULT 'unknown'",
    "license_name": "TEXT NOT NULL DEFAULT ''",
    "license_url": "TEXT NOT NULL DEFAULT ''",
    "attribution_text": "TEXT NOT NULL DEFAULT ''",
    "rights_status": "TEXT NOT NULL DEFAULT 'needs_review'",
    "rights_evidence": "TEXT NOT NULL DEFAULT ''",
    "changes": "TEXT NOT NULL DEFAULT 'none'",
    "provenance_status": "TEXT",
    "uploaded_at": "REAL",
    "match_status": "TEXT NOT NULL DEFAULT ''",
    "acquisition_job_id": "TEXT NOT NULL DEFAULT ''",
    "server_match_evidence": "TEXT NOT NULL DEFAULT ''",
    "account_id": "TEXT NOT NULL DEFAULT ''",
    "wiki_id": "TEXT NOT NULL DEFAULT ''",
}

_WORK_COLUMNS = {
    "workflow": "TEXT NOT NULL DEFAULT 'gallery'",
    "seed_batch_id": "TEXT",
    "seed_owner": "TEXT",
    "lease_token_hash": "TEXT",
}


def initialize(conn):
    from app.plugin import document_store, identity_aliases, publication_history
    from app.plugin.publication_store import initialize as initialize_publication
    from app.plugin.store import _migrate_pipeline

    conn.execute("PRAGMA journal_mode=WAL")
    conn.executescript(_SCHEMA)
    from app.plugin.image_authority import ensure as ensure_image_authority

    ensure_image_authority(conn)
    from app.plugin.image_job_runtime import ensure as ensure_image_job_runtime

    ensure_image_job_runtime(conn)
    from app.plugin.image_upload_receipts import ensure as ensure_image_upload_receipts

    ensure_image_upload_receipts(conn)
    columns = {row[1] for row in conn.execute("PRAGMA table_info(image_candidates)")}
    for name, declaration in _IMAGE_COLUMNS.items():
        if name not in columns:
            conn.execute(f"ALTER TABLE image_candidates ADD COLUMN {name} {declaration}")
    work_columns = {row[1] for row in conn.execute("PRAGMA table_info(work_items)")}
    for name in ("owner", "run_id"):
        if name not in work_columns:
            conn.execute(f"ALTER TABLE work_items ADD COLUMN {name} TEXT")
    # Preserve prior account ownership when upgrading a previously leased queue.
    conn.execute(
        "UPDATE work_items SET owner=lease_owner WHERE owner IS NULL AND lease_owner IS NOT NULL"
    )
    conn.execute(
        "UPDATE work_items SET owner=(SELECT owner FROM drafts WHERE drafts.draft_id=work_items.draft_id) "
        "WHERE owner IS NULL AND draft_id IS NOT NULL"
    )
    columns = {row[1] for row in conn.execute("PRAGMA table_info(work_items)")}
    for name, declaration in _WORK_COLUMNS.items():
        if name not in columns:
            conn.execute(f"ALTER TABLE work_items ADD COLUMN {name} {declaration}")
    conn.execute(
        "CREATE INDEX IF NOT EXISTS work_seed_queue ON work_items "
        "(workflow, seed_owner, seed_batch_id, state, created_at)"
    )
    _migrate_pipeline(conn)
    initialize_publication(conn)
    document_store.initialize(conn)
    publication_history.initialize(conn)
    identity_aliases.ensure(conn)
    from app.plugin.photo_acquisition import ensure

    ensure(conn)
    conn.commit()


@contextmanager
def read_connection():
    """Open an existing database without initialization, migrations or directory creation."""
    path = Path(settings.PLUGIN_DB_PATH)
    if not path.is_file():
        yield None
        return
    conn = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True, timeout=10)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA query_only=ON")
        yield conn
    finally:
        conn.close()


@contextmanager
def connect():
    path = settings.PLUGIN_DB_PATH
    if path != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    # Serialize first initialization across processes using a separate transaction lock.
    # The file lock is never held while calling MediaWiki or awaiting approval.
    conn = sqlite3.connect(path, timeout=10)
    conn.row_factory = sqlite3.Row
    try:
        with _LOCK:
            stat = Path(path).stat() if path != ":memory:" else None
            key = (
                (os.getpid(), str(Path(path).resolve()), stat.st_dev, stat.st_ino) if stat else None
            )
            if key is None or key not in _INITIALIZED:
                import fcntl

                lock_path = Path(path + ".initialize.lock") if stat else None
                lock_file = lock_path.open("a") if lock_path else None
                try:
                    if lock_file:
                        fcntl.flock(lock_file, fcntl.LOCK_EX)
                    initialize(conn)
                    if key:
                        _INITIALIZED.add(key)
                finally:
                    if lock_file:
                        lock_file.close()
        yield conn
        conn.commit()
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()

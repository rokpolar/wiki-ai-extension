"""SQLite DDL registry. Groups retain their original execution and migration boundaries."""

from typing import cast

from app.storage import legacy

SCHEMAS = {
    "pipeline": (
        "script",
        """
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
CREATE TABLE IF NOT EXISTS product_write_locks (
    product_id TEXT PRIMARY KEY, owner TEXT NOT NULL, preparation_id TEXT NOT NULL,
    request_key TEXT NOT NULL, token TEXT NOT NULL, expires_at REAL NOT NULL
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
CREATE TABLE IF NOT EXISTS draft_completions (
    draft_id TEXT PRIMARY KEY, owner TEXT NOT NULL, result_json TEXT NOT NULL, updated_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS orphan_uploads (
    record_id TEXT PRIMARY KEY,
    owner TEXT NOT NULL,
    page_title TEXT NOT NULL,
    filenames_json TEXT NOT NULL,
    reason TEXT NOT NULL,
    created_at REAL NOT NULL
);

""",
    ),
    "publication": (
        "script",
        """
CREATE TABLE IF NOT EXISTS draft_owner_accounts (
    owner TEXT PRIMARY KEY, wiki_id TEXT NOT NULL, user_id INTEGER NOT NULL,
    account_id TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS draft_versions (
    draft_id TEXT PRIMARY KEY, parent_draft_id TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS draft_approvals (
    approval_id TEXT PRIMARY KEY, draft_id TEXT NOT NULL, owner TEXT NOT NULL,
    account_id TEXT NOT NULL, binding_hash TEXT NOT NULL, binding_json TEXT NOT NULL,
    channel TEXT NOT NULL, status TEXT NOT NULL, created_at REAL NOT NULL,
    expires_at REAL NOT NULL, correlation_id TEXT, error_code TEXT
);
CREATE INDEX IF NOT EXISTS draft_approval_lookup
    ON draft_approvals(draft_id,account_id,binding_hash,created_at DESC);
CREATE TABLE IF NOT EXISTS draft_publish_attempts (
    attempt_id TEXT PRIMARY KEY, draft_id TEXT NOT NULL, owner TEXT NOT NULL,
    account_id TEXT NOT NULL, binding_hash TEXT NOT NULL, binding_json TEXT NOT NULL,
    approval_id TEXT NOT NULL, approval_channel TEXT NOT NULL, status TEXT NOT NULL,
    created_at REAL NOT NULL, submitted_at REAL NOT NULL, revision_id INTEGER,
    error_code TEXT, correlation_id TEXT
);
CREATE UNIQUE INDEX IF NOT EXISTS draft_single_active_publication
    ON draft_publish_attempts(draft_id)
    WHERE status IN ('publishing','uncertain','confirmed');
CREATE INDEX IF NOT EXISTS draft_owner_updated ON drafts(owner,updated_at,draft_id);
CREATE INDEX IF NOT EXISTS draft_owner_created ON drafts(owner,created_at,draft_id);
CREATE INDEX IF NOT EXISTS draft_owner_title ON drafts(owner,lower(page_title),draft_id);
CREATE INDEX IF NOT EXISTS draft_account_owners
    ON draft_owner_accounts(account_id,wiki_id,user_id,owner);
""",
    ),
    "documents": (
        "script",
        """
        CREATE TABLE IF NOT EXISTS document_preparations (
            preparation_id TEXT PRIMARY KEY, account_id TEXT NOT NULL, wiki_id TEXT NOT NULL,
            run_key TEXT NOT NULL, title_key TEXT NOT NULL, payload_json TEXT NOT NULL,
            UNIQUE(account_id,wiki_id,run_key,title_key)
        );
        CREATE TABLE IF NOT EXISTS document_submissions (
            submission_id TEXT PRIMARY KEY, preparation_id TEXT NOT NULL, request_key TEXT NOT NULL,
            fingerprint TEXT NOT NULL, payload_json TEXT NOT NULL, state TEXT NOT NULL,
            attempt_json TEXT, result_json TEXT, updated_at REAL NOT NULL,
            UNIQUE(preparation_id,request_key)
        );
        CREATE TABLE IF NOT EXISTS document_publications (
            submission_id TEXT PRIMARY KEY, owner TEXT NOT NULL, account_id TEXT NOT NULL,
            wiki_id TEXT NOT NULL, product_id TEXT, page_title TEXT NOT NULL,
            content_hash TEXT NOT NULL, revision_id INTEGER NOT NULL, url TEXT NOT NULL,
            published_at REAL NOT NULL, result_json TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS publication_targets (
            wiki_id TEXT NOT NULL, title_key TEXT NOT NULL, subject_id TEXT NOT NULL,
            PRIMARY KEY(wiki_id,title_key)
        );
    """,
    ),
    "publication_history": (
        "script",
        """
        CREATE TABLE IF NOT EXISTS publication_products (
            draft_id TEXT PRIMARY KEY, owner TEXT NOT NULL, product_id TEXT NOT NULL,
            record_hash TEXT NOT NULL, settled_record_hash TEXT,
            account_id TEXT, wiki_id TEXT
        );
        CREATE INDEX IF NOT EXISTS publication_product_owner
            ON publication_products(owner, product_id);
    """,
    ),
    "identity": (
        "script",
        """
        CREATE TABLE IF NOT EXISTS product_identity_aliases (
            owner TEXT NOT NULL,
            legacy_id TEXT NOT NULL,
            canonical_id TEXT NOT NULL,
            wiki_title TEXT NOT NULL,
            created_at REAL NOT NULL,
            PRIMARY KEY(owner, legacy_id),
            CHECK(legacy_id <> canonical_id)
        );
        CREATE INDEX IF NOT EXISTS identity_alias_canonical
            ON product_identity_aliases(owner, canonical_id);
        CREATE TABLE IF NOT EXISTS product_identity_migrations (
            owner TEXT NOT NULL,
            canonical_id TEXT NOT NULL,
            wiki_title TEXT NOT NULL,
            source_record_id TEXT NOT NULL,
            source_record_hash TEXT NOT NULL,
            publication_id TEXT NOT NULL,
            submission_id TEXT NOT NULL,
            publication_revision INTEGER NOT NULL,
            migrated_record_hash TEXT NOT NULL,
            original_record_json TEXT NOT NULL,
            migrated_record_json TEXT NOT NULL,
            created_at REAL NOT NULL,
            PRIMARY KEY(owner, canonical_id)
        );
        """,
    ),
    "image_authority": (
        "script",
        """
CREATE TABLE IF NOT EXISTS image_rights_documents (
 evidence_id TEXT PRIMARY KEY, owner TEXT NOT NULL, account_id TEXT NOT NULL, wiki_id TEXT NOT NULL,
 candidate_id TEXT NOT NULL, sha256 TEXT NOT NULL, kind TEXT NOT NULL, metadata_json TEXT NOT NULL,
 private_document_id TEXT NOT NULL, reviewer TEXT NOT NULL, created_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS image_authority_events (
 sequence INTEGER PRIMARY KEY AUTOINCREMENT, event_id TEXT UNIQUE NOT NULL,
 owner TEXT NOT NULL, account_id TEXT NOT NULL, wiki_id TEXT NOT NULL, candidate_id TEXT NOT NULL,
 sha256 TEXT NOT NULL, decision TEXT NOT NULL, evidence_id TEXT NOT NULL, reviewer TEXT NOT NULL,
 reason TEXT NOT NULL, created_at REAL NOT NULL
);
CREATE TRIGGER IF NOT EXISTS image_authority_no_update BEFORE UPDATE ON image_authority_events
 BEGIN SELECT RAISE(ABORT, 'immutable_image_authority'); END;
CREATE TRIGGER IF NOT EXISTS image_authority_no_delete BEFORE DELETE ON image_authority_events
 BEGIN SELECT RAISE(ABORT, 'immutable_image_authority'); END;
CREATE TRIGGER IF NOT EXISTS image_rights_no_update BEFORE UPDATE ON image_rights_documents
 BEGIN SELECT RAISE(ABORT, 'immutable_image_evidence'); END;
CREATE TRIGGER IF NOT EXISTS image_rights_no_delete BEFORE DELETE ON image_rights_documents
 BEGIN SELECT RAISE(ABORT, 'immutable_image_evidence'); END;
""",
    ),
    "image_runtime": (
        "execute",
        (
            """CREATE TABLE IF NOT EXISTS image_job_runs (
        run_id TEXT PRIMARY KEY, job_id TEXT NOT NULL, owner TEXT NOT NULL,
        account_id TEXT NOT NULL, wiki_id TEXT NOT NULL, started_at REAL NOT NULL,
        finished_at REAL, outcome TEXT NOT NULL, error_code TEXT NOT NULL DEFAULT '',
        request_count INTEGER NOT NULL DEFAULT 0, elapsed_seconds REAL
    )""",
        ),
    ),
    "image_uploads": (
        "execute",
        (
            """CREATE TABLE IF NOT EXISTS image_upload_receipts (
        scope TEXT PRIMARY KEY, owner TEXT NOT NULL, account_id TEXT NOT NULL, wiki_id TEXT NOT NULL,
        candidate_id TEXT NOT NULL, sha256 TEXT NOT NULL, page_title TEXT NOT NULL,
        state TEXT NOT NULL, token TEXT NOT NULL, lease_until REAL NOT NULL,
        result_json TEXT NOT NULL, created_at REAL NOT NULL, updated_at REAL NOT NULL
    )""",
        ),
    ),
    "photos": (
        "execute",
        (
            """CREATE TABLE IF NOT EXISTS image_jobs (
    job_id TEXT PRIMARY KEY,
    account_id TEXT NOT NULL,
    wiki_id TEXT NOT NULL,
    owner TEXT NOT NULL,
    target_key TEXT NOT NULL,
    product_id TEXT NOT NULL DEFAULT '',
    page_title TEXT NOT NULL DEFAULT '',
    page_id INTEGER,
    base_revision_id INTEGER,
    result_revision_id INTEGER,
    stages_json TEXT NOT NULL,
    match_status TEXT NOT NULL,
    rights_status TEXT NOT NULL,
    file_status TEXT NOT NULL,
    upload_status TEXT NOT NULL,
    reflect_status TEXT NOT NULL,
    selected_json TEXT NOT NULL,
    wiki_filename TEXT NOT NULL DEFAULT '',
    failure_reason TEXT NOT NULL DEFAULT '',
    attempts INTEGER NOT NULL DEFAULT 0,
    next_retry_at REAL,
    lock_json TEXT NOT NULL DEFAULT '{}',
    search_complete INTEGER NOT NULL DEFAULT 0,
    migration_review INTEGER NOT NULL DEFAULT 0,
    merged_into TEXT,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    UNIQUE (account_id, wiki_id, owner, target_key)
)""",
            """CREATE TABLE IF NOT EXISTS image_events (
    event_id TEXT PRIMARY KEY,
    source_ref TEXT NOT NULL UNIQUE,
    job_id TEXT,
    owner TEXT NOT NULL,
    account_id TEXT NOT NULL DEFAULT '',
    wiki_id TEXT NOT NULL DEFAULT '',
    product_id TEXT NOT NULL DEFAULT '',
    page_title TEXT NOT NULL DEFAULT '',
    page_id INTEGER,
    base_revision_id INTEGER,
    result_revision_id INTEGER,
    kind TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    created_at REAL NOT NULL
)""",
            """CREATE TABLE IF NOT EXISTS photo_identity_review (
    owner TEXT NOT NULL,
    product_id TEXT NOT NULL,
    snapshot_id TEXT NOT NULL,
    detail_json TEXT NOT NULL,
    reason TEXT NOT NULL,
    created_at REAL NOT NULL,
    PRIMARY KEY (owner, product_id, snapshot_id)
)""",
            """CREATE TABLE IF NOT EXISTS photo_apply_checkpoints (
    manifest_hash TEXT NOT NULL,
    target_key TEXT NOT NULL,
    state TEXT NOT NULL,
    result_json TEXT NOT NULL,
    updated_at REAL NOT NULL,
    PRIMARY KEY (manifest_hash, target_key)
)""",
            """CREATE TABLE IF NOT EXISTS photo_apply_leases (
    scope TEXT PRIMARY KEY, token TEXT NOT NULL, expires_at REAL NOT NULL
)""",
        ),
    ),
    "dataset": (
        "execute",
        (
            """CREATE TABLE IF NOT EXISTS dataset_snapshots (
        snapshot_id TEXT PRIMARY KEY, owner TEXT NOT NULL, product_id TEXT NOT NULL,
        record_json TEXT NOT NULL, body_wikitext TEXT NOT NULL, metadata_json TEXT NOT NULL,
        created_at REAL NOT NULL)""",
            """CREATE INDEX IF NOT EXISTS dataset_owner_product
        ON dataset_snapshots(owner, product_id, created_at)""",
            """CREATE TABLE IF NOT EXISTS dataset_outcomes (
        outcome_id TEXT PRIMARY KEY, owner TEXT NOT NULL, snapshot_id TEXT NOT NULL,
        result_json TEXT NOT NULL, photo_json TEXT NOT NULL, created_at REAL NOT NULL)""",
            """CREATE INDEX IF NOT EXISTS dataset_outcome_snapshot
        ON dataset_outcomes(owner, snapshot_id, created_at)""",
            "CREATE INDEX IF NOT EXISTS dataset_outcome_owner ON dataset_outcomes(owner)",
            """CREATE TABLE IF NOT EXISTS photo_backfill (
        owner TEXT NOT NULL, product_id TEXT NOT NULL, snapshot_id TEXT NOT NULL,
        status TEXT NOT NULL, reason TEXT NOT NULL, detail_json TEXT NOT NULL,
        created_at REAL NOT NULL, updated_at REAL NOT NULL,
        PRIMARY KEY(owner, product_id))""",
            "CREATE INDEX IF NOT EXISTS photo_backfill_queue ON photo_backfill(owner,status,updated_at,product_id)",
        ),
    ),
    "source_cache": (
        "split",
        """
CREATE TABLE IF NOT EXISTS source_cache (
 url TEXT PRIMARY KEY, result_json TEXT NOT NULL, expires_at REAL NOT NULL,
 stored_bytes INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS source_fetch_claims (
 url TEXT PRIMARY KEY, token TEXT NOT NULL, expires_at REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS source_host_slots (
 host TEXT PRIMARY KEY, next_at REAL NOT NULL
);
""",
    ),
    "registration": (
        "script",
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
                CREATE TABLE IF NOT EXISTS approval_attempts (
                    attempt_id TEXT PRIMARY KEY, post_no INTEGER NOT NULL,
                    username TEXT NOT NULL, prior_groups TEXT NOT NULL,
                    status TEXT NOT NULL, detail_json TEXT NOT NULL,
                    created_at REAL NOT NULL, updated_at REAL NOT NULL
                );
                CREATE INDEX IF NOT EXISTS approval_attempt_post
                    ON approval_attempts(post_no, created_at);
                CREATE TABLE IF NOT EXISTS approval_events (
                    event_id INTEGER PRIMARY KEY, post_no INTEGER NOT NULL,
                    action TEXT NOT NULL, operator TEXT NOT NULL,
                    detail_json TEXT NOT NULL, created_at REAL NOT NULL
                );
                """,
    ),
    "source_cache_derived": (
        "execute",
        (
            "CREATE INDEX IF NOT EXISTS source_cache_expiry ON source_cache(expires_at,url)",
            "CREATE INDEX IF NOT EXISTS source_claim_expiry ON source_fetch_claims(expires_at)",
            "CREATE INDEX IF NOT EXISTS source_slot_expiry ON source_host_slots(next_at)",
            "CREATE TABLE IF NOT EXISTS source_cache_totals (id INTEGER PRIMARY KEY CHECK(id=1), items INTEGER NOT NULL, bytes INTEGER NOT NULL)",
        ),
    ),
}

IMAGE_COLUMNS = {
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


def initialize_group(conn, name):
    mode, statements = SCHEMAS[name]
    if mode == "script":
        conn.executescript(statements)
    else:
        for statement in cast(str, statements).split(";") if mode == "split" else statements:
            if statement.strip():
                conn.execute(statement)
    if name == "source_cache":
        upgrade_source_cache(conn)


def initialize(conn):
    conn.execute("PRAGMA journal_mode=WAL")
    initialize_group(conn, "pipeline")
    initialize_group(conn, "image_authority")
    initialize_group(conn, "image_runtime")
    initialize_group(conn, "image_uploads")
    columns = {row[1] for row in conn.execute("PRAGMA table_info(image_candidates)")}
    for name, declaration in IMAGE_COLUMNS.items():
        if name not in columns:
            conn.execute(f"ALTER TABLE image_candidates ADD COLUMN {name} {declaration}")
    legacy._migrate_pipeline(conn)
    initialize_group(conn, "publication")
    initialize_group(conn, "documents")
    initialize_group(conn, "publication_history")
    legacy.backfill_publication_history(conn)
    initialize_group(conn, "identity")
    initialize_group(conn, "photos")
    conn.commit()


def upgrade_source_cache(conn):
    columns = {r[1] for r in conn.execute("PRAGMA table_info(source_cache)")}
    if "stored_bytes" not in columns:
        conn.execute("ALTER TABLE source_cache ADD COLUMN stored_bytes INTEGER NOT NULL DEFAULT 0")
    initialize_group(conn, "source_cache_derived")
    if not conn.execute("SELECT 1 FROM source_cache_totals WHERE id=1").fetchone():
        conn.execute("UPDATE source_cache SET stored_bytes=length(CAST(result_json AS BLOB))")
        conn.execute(
            "INSERT INTO source_cache_totals SELECT 1,COUNT(*),COALESCE(SUM(stored_bytes),0) FROM source_cache"
        )
    for operation, timing, update in (
        ("insert", "INSERT", "items=items+1,bytes=bytes+NEW.stored_bytes"),
        ("delete", "DELETE", "items=items-1,bytes=bytes-OLD.stored_bytes"),
        ("update", "UPDATE", "bytes=bytes+NEW.stored_bytes-OLD.stored_bytes"),
    ):
        conn.execute(
            f"CREATE TRIGGER IF NOT EXISTS source_cache_total_{operation} AFTER {timing} ON source_cache BEGIN UPDATE source_cache_totals SET {update} WHERE id=1; END"
        )

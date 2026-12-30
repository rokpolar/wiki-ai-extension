"""SQLite store for personal access tokens and upload sessions. Only SHA-256 digests are persisted."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import closing, contextmanager
from datetime import datetime, timedelta, timezone
import hashlib
import json
import logging
import re
import secrets
import sqlite3
import threading
from typing import Any, Optional

from ..config import StudioSettings
from ..domain.models import ALL_API_TOKEN_SCOPES, ApiTokenScope, ApiTokenSummary

logger = logging.getLogger(__name__)

TOKEN_PREFIX = "sff_pat_"
UPLOAD_SESSION_PREFIX = "sff_upl_"
_TOKEN_BYTES = 32
_DISPLAY_PREFIX_CHARS = 12
_MAX_NAME_CHARS = 60
_WRITE_TIMEOUT_SEC = 10
# Authentication must stay fast under write contention, so usage tracking gives up quickly.
_TOUCH_TIMEOUT_SEC = 0.25
_LAST_USED_INTERVAL = timedelta(seconds=60)
# token_urlsafe(32) is always 43 characters; anything else is rejected without a DB lookup.
_TOKEN_RE = re.compile(re.escape(TOKEN_PREFIX) + r"[A-Za-z0-9_-]{43}")
_UPLOAD_SESSION_RE = re.compile(re.escape(UPLOAD_SESSION_PREFIX) + r"[A-Za-z0-9_-]{43}")
_SUMMARY_COLUMNS = "id, name, prefix, scopes, created_at, expires_at, last_used_at, revoked_at"


class TokenLimitExceeded(ValueError):
    """The user already has the maximum number of active tokens."""


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(value: datetime) -> str:
    # Fixed width, always UTC, so stored timestamps compare correctly as strings.
    return value.astimezone(timezone.utc).isoformat(timespec="microseconds")


def _hash(raw_token: str) -> str:
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def _canonical_mw_username(username: str) -> str:
    """MediaWiki names ignore underscores/spacing and first-letter case; all other case is significant."""
    name = " ".join(username.replace("_", " ").split())
    return name[0].upper() + name[1:] if name else ""


def _owner_key(username: str, user_id: int | None) -> str:
    return f"id:{user_id}" if user_id is not None else f"name:{_canonical_mw_username(username)}"


def _owner_filter(username: str, user_id: int | None) -> tuple[str, tuple[str, ...]]:
    """The single ownership rule shared by listing, revocation and the active token limit.

    A known user id matches its own tokens plus those issued to the name without an id.
    Without an id only the canonical name is available to match on.
    """
    if user_id is not None:
        return "owner_key IN (?,?)", (_owner_key(username, user_id), _owner_key(username, None))
    return "username_norm=?", (_canonical_mw_username(username),)


def _summary(row: tuple) -> ApiTokenSummary:
    token_id, name, prefix, scopes, created_at, expires_at, last_used_at, revoked_at = row
    return ApiTokenSummary(
        id=token_id,
        name=name,
        prefix=prefix,
        scopes=json.loads(scopes),
        createdAt=created_at,
        expiresAt=expires_at,
        lastUsedAt=last_used_at,
        revokedAt=revoked_at,
    )


class TokenStore:
    _init_lock = threading.Lock()

    def __init__(self, settings: StudioSettings):
        self.db = settings.db_path
        self.lock = threading.Lock()
        self.ready = False

    def _connection(self, timeout: float = _WRITE_TIMEOUT_SEC):
        return closing(sqlite3.connect(self.db, timeout=timeout))

    def _ensure_ready(self) -> None:
        if self.ready:
            return
        with self._init_lock:
            if self.ready:
                return
            self.db.parent.mkdir(parents=True, exist_ok=True)
            with self._connection() as db, db:
                db.executescript("""
                    PRAGMA journal_mode=WAL;
                    CREATE TABLE IF NOT EXISTS studio_api_tokens (
                        id TEXT PRIMARY KEY,
                        username TEXT NOT NULL,
                        username_norm TEXT NOT NULL,
                        owner_key TEXT NOT NULL,
                        user_id INTEGER,
                        name TEXT NOT NULL,
                        prefix TEXT NOT NULL,
                        token_hash TEXT UNIQUE NOT NULL,
                        scopes TEXT NOT NULL,
                        created_at TEXT NOT NULL,
                        expires_at TEXT,
                        last_used_at TEXT,
                        revoked_at TEXT
                    );
                    CREATE INDEX IF NOT EXISTS studio_api_tokens_owner ON studio_api_tokens (owner_key);
                    CREATE INDEX IF NOT EXISTS studio_api_tokens_username ON studio_api_tokens (username_norm);
                    -- used_at stays NULL: a session is reusable until it expires.
                    CREATE TABLE IF NOT EXISTS studio_upload_sessions (
                        id TEXT PRIMARY KEY,
                        username TEXT NOT NULL,
                        user_id INTEGER,
                        wiki_title TEXT NOT NULL,
                        category TEXT NOT NULL,
                        token_hash TEXT UNIQUE NOT NULL,
                        created_at TEXT NOT NULL,
                        expires_at TEXT NOT NULL,
                        used_at TEXT,
                        is_admin INTEGER NOT NULL DEFAULT 0
                    );
                    CREATE INDEX IF NOT EXISTS studio_upload_sessions_expiry ON studio_upload_sessions (expires_at);
                """)
                columns = {
                    row[1] for row in db.execute("PRAGMA table_info(studio_upload_sessions)").fetchall()
                }
                if "is_admin" not in columns:
                    db.execute("ALTER TABLE studio_upload_sessions ADD COLUMN is_admin INTEGER NOT NULL DEFAULT 0")
            self.ready = True

    @contextmanager
    def _read(self) -> Iterator[sqlite3.Connection]:
        """Lock-free: WAL readers are not blocked by writers, so neither should our threads be."""
        self._ensure_ready()
        with self._connection() as db:
            yield db

    @contextmanager
    def _write(self) -> Iterator[sqlite3.Connection]:
        self._ensure_ready()
        with self.lock, self._connection() as db, db:
            db.execute("BEGIN IMMEDIATE")
            yield db

    def create_token(
        self,
        username: str,
        user_id: int | None,
        name: str,
        scopes: list[ApiTokenScope],
        expires_in_days: int | None = None,
        *,
        max_per_user: int = 10,
        default_ttl_days: int = 90,
        max_ttl_days: int = 365,
    ) -> tuple[str, ApiTokenSummary]:
        """Return ``(plaintext, record)``; the plaintext cannot be recovered afterwards."""
        username = username.strip()
        username_norm = _canonical_mw_username(username)
        if not username_norm:
            raise ValueError("username required")
        name = name.strip()
        if not 1 <= len(name) <= _MAX_NAME_CHARS:
            raise ValueError(f"name must be 1 to {_MAX_NAME_CHARS} characters")
        if not scopes or any(scope not in ALL_API_TOKEN_SCOPES for scope in scopes):
            raise ValueError("scopes must be a non-empty list of known scopes")
        if expires_in_days is None:
            ttl_days = min(default_ttl_days, max_ttl_days)
        elif 1 <= expires_in_days <= max_ttl_days:
            ttl_days = expires_in_days
        else:
            raise ValueError(f"expires_in_days must be between 1 and {max_ttl_days}")

        raw_token = TOKEN_PREFIX + secrets.token_urlsafe(_TOKEN_BYTES)
        owner_sql, owner_params = _owner_filter(username, user_id)
        # BEGIN IMMEDIATE makes the limit check and insert atomic across processes.
        with self._write() as db:
            now = _now()
            created_at = _iso(now)
            active = db.execute(
                f"SELECT count(*) FROM studio_api_tokens WHERE {owner_sql} AND revoked_at IS NULL"
                " AND (expires_at IS NULL OR expires_at>?)",
                (*owner_params, created_at),
            ).fetchone()[0]
            if active >= max_per_user:
                raise TokenLimitExceeded(f"active token limit reached ({max_per_user})")
            record = ApiTokenSummary(
                id=secrets.token_urlsafe(12),
                name=name,
                prefix=raw_token[:_DISPLAY_PREFIX_CHARS],
                scopes=list(dict.fromkeys(scopes)),
                createdAt=created_at,
                expiresAt=_iso(now + timedelta(days=ttl_days)),
            )
            db.execute(
                "INSERT INTO studio_api_tokens (id, username, username_norm, owner_key, user_id, name, prefix,"
                " token_hash, scopes, created_at, expires_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (
                    record.id,
                    username,
                    username_norm,
                    _owner_key(username, user_id),
                    user_id,
                    record.name,
                    record.prefix,
                    _hash(raw_token),
                    json.dumps(record.scopes),
                    record.createdAt,
                    record.expiresAt,
                ),
            )
        return raw_token, record

    def list_tokens(self, username: str, user_id: int | None = None) -> list[ApiTokenSummary]:
        owner_sql, owner_params = _owner_filter(username, user_id)
        with self._read() as db:
            rows = db.execute(
                f"SELECT {_SUMMARY_COLUMNS} FROM studio_api_tokens WHERE {owner_sql}"
                " ORDER BY created_at DESC, rowid DESC",
                owner_params,
            ).fetchall()
        return [_summary(row) for row in rows]

    def revoke_token(self, username: str, token_id: str, user_id: int | None = None) -> bool:
        owner_sql, owner_params = _owner_filter(username, user_id)
        with self._write() as db:
            cursor = db.execute(
                f"UPDATE studio_api_tokens SET revoked_at=? WHERE id=? AND revoked_at IS NULL AND {owner_sql}",
                (_iso(_now()), token_id, *owner_params),
            )
            return cursor.rowcount == 1

    def authenticate(self, raw_token: str) -> Optional[tuple[str, int | None, ApiTokenSummary]]:
        if not raw_token.startswith(TOKEN_PREFIX) or not _TOKEN_RE.fullmatch(raw_token):
            return None
        with self._read() as db:
            row = db.execute(
                f"SELECT username, user_id, {_SUMMARY_COLUMNS} FROM studio_api_tokens WHERE token_hash=?",
                (_hash(raw_token),),
            ).fetchone()
        if row is None:
            return None
        username, user_id = row[:2]
        record = _summary(row[2:])
        now = _now()
        if record.revokedAt is not None or (record.expiresAt is not None and record.expiresAt <= _iso(now)):
            return None
        if record.lastUsedAt is None or record.lastUsedAt < _iso(now - _LAST_USED_INTERVAL):
            if not self._touch(record, _iso(now)):
                return None
        return username, user_id, record

    def _touch(self, record: ApiTokenSummary, now: str) -> bool:
        """Best-effort usage tracking; False only if the token was revoked since it was read.

        Deliberately skips ``self.lock``, which a stalled writer may hold for seconds.
        """
        try:
            with self._connection(_TOUCH_TIMEOUT_SEC) as db, db:
                updated = db.execute(
                    "UPDATE studio_api_tokens SET last_used_at=? WHERE id=? AND revoked_at IS NULL",
                    (now, record.id),
                ).rowcount
        except sqlite3.OperationalError as exc:
            logger.warning("could not update last_used_at for token %s: %s", record.id, exc)
            return True
        if updated != 1:
            return False
        record.lastUsedAt = now
        return True

    # --- upload sessions --------------------------------------------------------------------

    def create_upload_session(self, username: str, user_id: int | None, wiki_title: str, category: str,
                              ttl_minutes: int = 15, *, is_admin: bool = False) -> tuple[str, dict[str, Any]]:
        """Return ``(plaintext, session)``; the session is reusable until it expires, never renewed."""
        username, wiki_title = username.strip(), wiki_title.strip()
        if not username or not wiki_title or not category:
            raise ValueError("username, wiki_title and category required")
        if ttl_minutes < 1:
            raise ValueError("ttl_minutes must be positive")
        raw_token = UPLOAD_SESSION_PREFIX + secrets.token_urlsafe(_TOKEN_BYTES)
        session_id = secrets.token_urlsafe(12)
        admin_flag = bool(is_admin)
        now = _now()
        created_at, expires_at = _iso(now), _iso(now + timedelta(minutes=ttl_minutes))
        with self._write() as db:
            db.execute("DELETE FROM studio_upload_sessions WHERE expires_at<=?", (created_at,))
            db.execute(
                "INSERT INTO studio_upload_sessions (id, username, user_id, wiki_title, category, token_hash,"
                " created_at, expires_at, is_admin) VALUES (?,?,?,?,?,?,?,?,?)",
                (session_id, username, user_id, wiki_title, category, _hash(raw_token),
                 created_at, expires_at, int(admin_flag)),
            )
        return raw_token, dict(sessionId=session_id, username=username, userId=user_id,
                               wikiTitle=wiki_title, category=category, expiresAt=expires_at,
                               isAdmin=admin_flag)

    def authenticate_upload_session(self, raw_token: str) -> Optional[dict[str, Any]]:
        if not _UPLOAD_SESSION_RE.fullmatch(raw_token):
            return None
        with self._read() as db:
            row = db.execute(
                "SELECT id, username, user_id, wiki_title, category, expires_at, is_admin"
                " FROM studio_upload_sessions WHERE token_hash=? AND expires_at>?",
                (_hash(raw_token), _iso(_now())),
            ).fetchone()
        if row is None:
            return None
        session_id, username, user_id, wiki_title, category, expires_at, is_admin = row
        return dict(
            sessionId=session_id,
            username=username,
            userId=user_id,
            wikiTitle=wiki_title,
            category=category,
            expiresAt=expires_at,
            isAdmin=bool(is_admin),
        )

"""Personal access token store: hashing, lifecycle, ownership and limits."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timedelta, timezone
import hashlib
import re
import sqlite3
import time

import pytest
from pydantic import ValidationError

from app.adapters import tokens
from app.adapters.tokens import TokenLimitExceeded, TokenStore
from app.config import StudioSettings
from app.domain.auth_types import Actor
from app.domain.models import ALL_API_TOKEN_SCOPES, ApiTokenCreateRequest
from app.domain.ports import TokenRepository


@pytest.fixture
def store(tmp_path):
    return TokenStore(StudioSettings(_env_file=None, STUDIO_DB_PATH=str(tmp_path / "studio.db")))


@pytest.fixture
def clock(monkeypatch):
    """Controllable time; whole seconds also exercise the fixed-width timestamp format."""

    class Clock:
        now = datetime(2026, 1, 1, tzinfo=timezone.utc)

        def advance(self, **kwargs):
            self.now += timedelta(**kwargs)

    value = Clock()
    monkeypatch.setattr(tokens, "_now", lambda: value.now)
    return value


def create(store, username="Alice", **kwargs):
    return store.create_token(username, 42, "CI", ["models:read", "models:submit"], **kwargs)


def test_create_returns_plaintext_and_summary(store, clock):
    raw, record = create(store)
    assert isinstance(store, TokenRepository)
    assert re.fullmatch(r"sff_pat_[A-Za-z0-9_-]{43}", raw)
    assert record.prefix == raw[:12]
    assert record.name == "CI"
    assert record.scopes == ["models:read", "models:submit"]
    assert record.createdAt == "2026-01-01T00:00:00.000000+00:00"
    assert datetime.fromisoformat(record.expiresAt) == clock.now + timedelta(days=90)
    assert record.lastUsedAt is None and record.revokedAt is None
    assert create(store)[0] != raw


def test_only_hash_is_persisted(store):
    raw, record = create(store)
    with closing(sqlite3.connect(store.db)) as db:
        assert db.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        assert db.execute("SELECT token_hash FROM studio_api_tokens WHERE id=?", (record.id,)).fetchone() == (
            hashlib.sha256(raw.encode()).hexdigest(),
        )
        files = list(store.db.parent.glob("studio.db*"))
        contents = b"".join(path.read_bytes() for path in files)
    assert record.id.encode() in contents
    assert raw.encode() not in contents
    # Beyond the display prefix, no part of the secret may leak either.
    assert raw[12:].encode() not in contents


def test_authenticate_valid_updates_last_used(store, clock):
    raw, record = create(store)
    clock.advance(hours=1)
    username, user_id, summary = store.authenticate(raw)
    assert (username, user_id, summary.id) == ("Alice", 42, record.id)
    assert datetime.fromisoformat(summary.lastUsedAt) == clock.now
    assert store.list_tokens("Alice") == [summary]


@pytest.mark.parametrize("raw", [
    "", "garbage", "sff_pat_", "sff_pat_short", "sff_pat_" + "A" * 43, "SFF_PAT_" + "A" * 43,
    "sff_pat_" + "A" * 100_000, "sff_pat_" + "\ud800" * 43,
])
def test_authenticate_rejects_unknown_and_malformed(store, raw):
    create(store)
    assert store.authenticate(raw) is None


def test_authenticate_rejects_altered_token(store):
    raw, record = create(store)
    assert store.authenticate(raw + "\n") is None
    assert store.authenticate(raw.removeprefix("sff_pat_")) is None
    assert store.authenticate(hashlib.sha256(raw.encode()).hexdigest()) is None
    assert store.authenticate(record.prefix) is None


def test_expired_token_rejected_at_boundary(store, clock):
    raw, _ = create(store, expires_in_days=1)
    clock.advance(days=1, microseconds=-1)
    assert store.authenticate(raw) is not None
    clock.advance(microseconds=1)
    assert store.authenticate(raw) is None


def test_revoked_token_rejected(store):
    raw, record = create(store)
    assert store.revoke_token("Alice", record.id) is True
    assert store.authenticate(raw) is None
    revoked_at = store.list_tokens("Alice")[0].revokedAt
    assert revoked_at is not None
    assert store.revoke_token("Alice", record.id) is False
    assert store.revoke_token("Alice", "missing") is False
    assert store.list_tokens("Alice")[0].revokedAt == revoked_at


@pytest.mark.parametrize("fresh_process", [False, True])
def test_authenticate_is_fast_while_database_is_write_locked(store, fresh_process):
    raw, record = create(store)
    if fresh_process:
        store = TokenStore(StudioSettings(_env_file=None, STUDIO_DB_PATH=str(store.db)))
    with closing(sqlite3.connect(store.db)) as blocker, ThreadPoolExecutor(2) as pool:
        blocker.execute("BEGIN IMMEDIATE")
        try:
            # A writer stuck on the external lock holds store.lock; auth and listing must not queue behind it.
            writer = pool.submit(create, store)
            deadline = time.monotonic() + 5
            while not store.lock.locked():
                assert time.monotonic() < deadline
                time.sleep(0.005)
            started = time.monotonic()
            auth = pool.submit(store.authenticate, raw)
            listed = store.list_tokens("Alice")
            list_elapsed = time.monotonic() - started
            result = auth.result(timeout=5)
            auth_elapsed = time.monotonic() - started
            assert not writer.done()
        finally:
            blocker.rollback()
        writer.result(timeout=10)
    assert list_elapsed < 1.5
    assert auth_elapsed < 1.5
    assert [t.id for t in listed] == [record.id]
    assert result is not None and result[2].id == record.id
    assert result[2].lastUsedAt is None


def test_last_used_updates_at_most_once_a_minute(store, clock):
    raw, _ = create(store)
    first = store.authenticate(raw)[2].lastUsedAt
    clock.advance(seconds=60)
    assert store.authenticate(raw)[2].lastUsedAt == first
    clock.advance(seconds=1)
    latest = store.authenticate(raw)[2].lastUsedAt
    assert datetime.fromisoformat(latest) == clock.now
    assert store.list_tokens("Alice")[0].lastUsedAt == latest


def test_revocation_applies_immediately_within_last_used_interval(store):
    raw, record = create(store)
    assert store.authenticate(raw) is not None
    assert store.revoke_token("Alice", record.id)
    assert store.authenticate(raw) is None


def test_revocation_racing_with_authentication_wins(store, monkeypatch):
    raw, record = create(store)
    touch = store._touch

    def revoke_first(*args):
        assert store.revoke_token("Alice", record.id)
        return touch(*args)

    monkeypatch.setattr(store, "_touch", revoke_first)
    assert store.authenticate(raw) is None


def test_active_token_limit(store, clock):
    _, first = create(store, max_per_user=2, expires_in_days=1)
    _, second = create(store, max_per_user=2)
    with pytest.raises(TokenLimitExceeded):
        create(store, " alice ", max_per_user=2)
    store.create_token("Bob", 43, "CI", ["models:read"], max_per_user=2)
    # Revoked and expired tokens free their slots.
    assert store.revoke_token("Alice", second.id)
    create(store, max_per_user=2)
    with pytest.raises(TokenLimitExceeded):
        create(store, max_per_user=2)
    clock.advance(days=1)
    create(store, max_per_user=2)
    assert len(store.list_tokens("Alice")) == 4


def test_limit_holds_under_concurrency_across_stores(store):
    settings = StudioSettings(_env_file=None, STUDIO_DB_PATH=str(store.db))
    stores = [TokenStore(settings) for _ in range(4)]

    def attempt(i):
        try:
            create(stores[i % 4], max_per_user=3)
            return True
        except TokenLimitExceeded:
            return False

    with ThreadPoolExecutor(8) as pool:
        assert sum(pool.map(attempt, range(16))) == 3


def test_cross_user_revoke_denied(store):
    raw, record = create(store)
    assert store.revoke_token("Bob", record.id) is False
    assert store.authenticate(raw) is not None
    assert store.list_tokens("Bob") == []


@pytest.mark.parametrize("ids", [(1, 2), (None, None)])
def test_names_differing_beyond_first_letter_are_separate_owners(store, ids):
    alice, shouty = ("Alice", ids[0]), ("ALICE", ids[1])
    records = {}
    for name, user_id in (alice, shouty):
        _, records[name] = store.create_token(name, user_id, "CI", ["models:read"], max_per_user=1)
    for (name, user_id), other in ((alice, "ALICE"), (shouty, "Alice")):
        assert [t.id for t in store.list_tokens(name, user_id)] == [records[name].id]
        assert store.revoke_token(name, records[other].id, user_id) is False
        with pytest.raises(TokenLimitExceeded):
            store.create_token(name, user_id, "CI", ["models:read"], max_per_user=1)
    assert store.revoke_token("Alice", records["Alice"].id, ids[0]) is True
    assert store.list_tokens("ALICE", ids[1])[0].revokedAt is None


@pytest.mark.parametrize("stored, alias", [
    ("Alice", "alice"), ("alice", " Alice "), ("Foo bar", "foo_bar"), ("foo__bar_", "Foo  bar"), ("éric", "Éric"),
])
def test_equivalent_mediawiki_names_match(store, stored, alias):
    raw, record = store.create_token(stored, None, "CI", ["models:read"], max_per_user=1)
    assert [t.id for t in store.list_tokens(alias)] == [record.id]
    with pytest.raises(TokenLimitExceeded):
        store.create_token(alias, None, "CI", ["models:read"], max_per_user=1)
    assert store.authenticate(raw)[0] == stored
    assert store.revoke_token(alias, record.id) is True


def test_user_id_ownership_and_name_fallback(store):
    _, with_id = store.create_token("Alice", 1, "CI", ["models:read"])
    _, without_id = store.create_token("Alice", None, "CI", ["models:read"])

    def ids(*owner):
        return {t.id for t in store.list_tokens(*owner)}

    assert ids("Alice", 1) == ids("Alice") == {with_id.id, without_id.id}
    # The id survives a rename; a different id never matches despite an identical name.
    assert ids("Renamed", 1) == {with_id.id}
    assert ids("Alice", 2) == {without_id.id}
    assert store.revoke_token("Alice", with_id.id, 2) is False
    # The limit counts exactly what the owner can list.
    with pytest.raises(TokenLimitExceeded):
        store.create_token("Alice", 1, "CI", ["models:read"], max_per_user=2)
    store.create_token("Alice", 2, "CI", ["models:read"], max_per_user=2)
    assert store.revoke_token("alice", without_id.id, 1) is True


@pytest.mark.parametrize("username, name, scopes", [
    ("  ", "CI", ["models:read"]), ("_", "CI", ["models:read"]),
    ("Alice", "  ", ["models:read"]), ("Alice", "x" * 61, ["models:read"]),
    ("Alice", "CI", []), ("Alice", "CI", ["models:read", "admin"]),
])
def test_create_rejects_invalid_input(store, username, name, scopes):
    with pytest.raises(ValueError):
        store.create_token(username, 1, name, scopes)
    assert store.list_tokens(username, 1) == []


def test_create_normalizes_name_and_scopes(store):
    _, record = store.create_token("Alice", 1, " " + "x" * 60 + " ", ["models:read", "models:read"])
    assert record.name == "x" * 60
    assert record.scopes == ["models:read"]


@pytest.mark.parametrize("setting", [
    "STUDIO_PAT_MAX_PER_USER", "STUDIO_PAT_MAX_TTL_DAYS", "STUDIO_PAT_DEFAULT_TTL_DAYS",
    "STUDIO_VALIDATE_RATE_LIMIT_PER_MIN",
])
def test_settings_must_be_positive(setting):
    with pytest.raises(ValidationError):
        StudioSettings(_env_file=None, **{setting: 0})


def test_list_newest_first_without_hash(store, clock):
    raw, first = create(store)
    clock.advance(seconds=1)
    _, second = create(store)
    listed = store.list_tokens("Alice")
    assert [t.id for t in listed] == [second.id, first.id]
    dumped = "".join(t.model_dump_json() for t in listed)
    assert raw not in dumped
    assert hashlib.sha256(raw.encode()).hexdigest() not in dumped


def test_ttl_bounds(store, clock):
    _, record = create(store, default_ttl_days=90, max_ttl_days=30)
    assert datetime.fromisoformat(record.expiresAt) == clock.now + timedelta(days=30)
    for days in (0, -1, 31):
        with pytest.raises(ValueError):
            create(store, expires_in_days=days, max_ttl_days=30)


def test_create_request_validation():
    request = ApiTokenCreateRequest(name="  CI  ", scopes=["models:submit", "models:read", "models:submit"])
    assert request.name == "CI"
    assert request.scopes == ["models:submit", "models:read"]
    assert request.expiresInDays is None
    assert ApiTokenCreateRequest(name=" " + "x" * 60 + " ", scopes=["models:read"]).name == "x" * 60
    valid = {"name": "CI", "scopes": ["models:read"]}
    for bad in ({"name": "   "}, {"name": "x" * 61}, {"scopes": []}, {"scopes": ["admin"]},
                {"expiresInDays": 0}, {"expiresInDays": 366}):
        with pytest.raises(ValidationError):
            ApiTokenCreateRequest(**{**valid, **bad})


def test_actor_scopes_and_verified():
    pat = Actor("pat", "Alice", token_id="t1", scopes=("models:read",))
    assert pat.verified
    assert pat.has_scope("models:read")
    assert not pat.has_scope("models:submit")
    assert not Actor("pat", "Alice").has_scope("models:read")
    for kind in ("admin", "service", "browser"):
        assert all(Actor(kind).has_scope(scope) for scope in ALL_API_TOKEN_SCOPES)
        assert Actor(kind, "Alice").verified
    for kind in ("anonymous", "unknown"):
        assert not Actor(kind, scopes=("models:read",)).has_scope("models:read")
        assert not Actor(kind, "Alice").verified
    for kind in ("admin", "service", "pat", "browser"):
        assert not Actor(kind).verified

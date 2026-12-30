"""Short-lived upload sessions: minting, page/category binding, expiry, and the agent upload loop."""
# ruff: noqa: F401, F811  (pytest fixtures imported from test_studio_tokens)

from contextlib import closing
from datetime import datetime, timedelta, timezone
import sqlite3

import pytest
from fastapi.testclient import TestClient

from app.adapters.converter import ConversionResult
from app.adapters.tokens import TokenStore
from app.adapters.wiki_auth import ANONYMOUS, WikiAuthUnavailable, WikiUser
from app.api.main import create_app
from app.domain.ports import TokenRepository
from test_model_submissions import (
    ADMIN,
    API,
    CARD,
    QUEUE,
    RENDER_PAYLOAD,
    auth_client,
    browser,
    own_card,
    pack,
    scene,
    upload,
)
from test_studio_tokens import (
    ALICE,
    BLOCKED_ALICE,
    PENDING_ALICE,
    TOKENS,
    assert_error,
    bearer,
    settings,
    studio,
    token,
)

SESSIONS = API + "/upload-sessions"
SERVICE = {"X-Studio-Service-Token": "svc-token", "X-Studio-On-Behalf-Of": "Alice"}
ADMIN_FOR_ALICE = {**ADMIN, "X-Studio-On-Behalf-Of": "Alice"}
UNKNOWN = "sff_upl_" + "x" * 43


def mint(client, headers=SERVICE, title=CARD, category="gpu", **fields):
    return client.post(SESSIONS, headers=headers, json={"wikiTitle": title, "category": category, **fields})


def session(client, **kwargs):
    res = mint(client, **kwargs)
    assert res.status_code == 201, res.text
    return bearer(res.json()["token"])


def validate(client, headers, category="gpu", data=None, **fields):
    return client.post(API + "/validate", headers=headers, data={"category": category, **fields},
                       files={"file": ("card.glb", pack(scene(category)) if data is None else data)})


def convert(client, headers, category="gpu"):
    return client.post(API + "/convert", headers=headers, data={"category": category},
                       files={"file": ("part.stl", b"solid x")})


# --- minting ----------------------------------------------------------------------------------


@pytest.mark.parametrize("headers", [SERVICE, ADMIN_FOR_ALICE, browser("alice")])
def test_create(studio, settings, headers):
    res = mint(studio, headers, title=f" {CARD.replace(' ', '_')} ")
    assert res.status_code == 201, res.text
    assert res.headers["cache-control"] == "no-store"
    body = res.json()
    raw = body.pop("token")
    assert raw.startswith("sff_upl_")
    ttl = datetime.fromisoformat(body.pop("expiresAt")) - datetime.now(timezone.utc)
    assert timedelta(minutes=14) < ttl <= timedelta(minutes=15)
    assert body.pop("sessionId")
    assert body == {
        "wikiTitle": CARD, "category": "gpu", "validateUrl": API + "/validate",
        "convertUrl": API + "/convert", "submitUrl": API + "/submissions",
    }
    with closing(sqlite3.connect(settings.db_path)) as db:
        row = db.execute("SELECT * FROM studio_upload_sessions").fetchone()
    assert raw not in map(str, row) and "Alice" in row
    me = studio.get(API + "/me", headers=bearer(raw)).json()
    assert me["authType"] == "upload_session" and me["username"] == "Alice" and me["userId"] == 1
    assert me["boundWikiTitle"] == CARD and me["boundCategory"] == "gpu"


@pytest.mark.parametrize("fields", [
    {"ttlMinutes": 4}, {"ttlMinutes": 61}, {"title": ""}, {"title": "User:Bob"}, {"category": "toaster"}])
def test_create_rejects_bad_input(studio, fields):
    assert mint(studio, **fields).status_code == 422


def test_create_requires_a_trusted_caller(studio):
    assert_error(mint(studio, browser("nobody")), 401, "login_required")
    assert_error(mint(studio, browser("alice", Origin="https://evil.example")), 403, "csrf_failed")
    assert mint(studio, {**SERVICE, "X-Studio-Service-Token": "wrong"}).status_code == 403
    assert mint(studio, {"X-Studio-Service-Token": "svc-token"}).status_code == 422
    assert mint(studio, ADMIN).status_code == 422  # a session always acts as somebody


def test_tokens_cannot_create_sessions(studio):
    for headers in (token(studio), session(studio), bearer(UNKNOWN)):
        for extra in ({}, browser("alice"), SERVICE):
            assert_error(mint(studio, {**extra, **headers}), 403, "token_cannot_create_upload_session")


def test_create_checks_the_live_account(studio):
    studio.live.user = BLOCKED_ALICE
    assert_error(mint(studio), 403, "account_blocked")
    assert_error(mint(studio, ADMIN_FOR_ALICE), 403, "account_blocked")
    assert_error(mint(studio, browser("blocked")), 403, "account_blocked")
    studio.live.user = ANONYMOUS
    assert_error(mint(studio), 422, "wiki_user_not_found")
    studio.live.user = WikiAuthUnavailable("timeout")
    assert_error(mint(studio), 503, "auth_unavailable")


def test_create_is_rate_limited(settings):
    settings.STUDIO_WIKI_RATE_LIMIT_PER_MIN = 1
    client, _ = auth_client(settings, alice=ALICE)
    with client:
        assert mint(client).status_code == 201
        assert mint(client).status_code == 429


# --- authentication ---------------------------------------------------------------------------


def test_store_expiry_and_purge(settings):
    store = TokenStore(settings)
    assert isinstance(store, TokenRepository)
    raw, record = store.create_upload_session("Alice", 1, CARD, "gpu")
    assert store.authenticate_upload_session(raw) == record
    assert store.authenticate(raw) is None
    for bad in ("", raw[:-1], raw + "x", raw.replace("sff_upl_", "sff_pat_"), UNKNOWN):
        assert store.authenticate_upload_session(bad) is None
    with closing(sqlite3.connect(settings.db_path)) as db, db:
        db.execute("UPDATE studio_upload_sessions SET expires_at='2020-01-01T00:00:00.000000+00:00'")
    assert store.authenticate_upload_session(raw) is None
    store.create_upload_session("Alice", 1, CARD, "gpu")
    with closing(sqlite3.connect(settings.db_path)) as db:
        assert db.execute("SELECT count(*) FROM studio_upload_sessions").fetchone() == (1,)


def test_expired_or_unknown_session(studio, settings):
    headers = session(studio)
    assert validate(studio, headers).status_code == 200
    with closing(sqlite3.connect(settings.db_path)) as db, db:
        db.execute("UPDATE studio_upload_sessions SET expires_at='2020-01-01T00:00:00.000000+00:00'")
    # A valid cookie on the same request must not help.
    for bad in (headers, bearer(UNKNOWN), browser("alice", **headers)):
        assert_error(validate(studio, bad), 401, "invalid_token")
        assert_error(upload(studio, headers=bad), 401, "invalid_token")


@pytest.mark.parametrize("user,status,code", [
    (BLOCKED_ALICE, 403, "account_blocked"),
    (ANONYMOUS, 401, "invalid_token"),
    (WikiUser(True, "Alice", 99, ("*", "user")), 401, "invalid_token"),
    (WikiAuthUnavailable("timeout"), 503, "auth_unavailable"),
])
def test_owner_is_rechecked_on_every_use(studio, user, status, code):
    headers = session(studio)
    studio.live.user = user
    assert_error(validate(studio, headers), status, code)
    assert_error(convert(studio, headers), status, code)
    assert_error(upload(studio, headers=headers), status, code)


# --- binding ----------------------------------------------------------------------------------


def test_binding_is_enforced(studio):
    headers = session(studio)
    assert_error(validate(studio, headers, "cooler"), 403, "upload_session_mismatch")
    assert_error(convert(studio, headers, "cooler"), 403, "upload_session_mismatch")
    assert_error(upload(studio, category="cooler", headers=headers), 403, "upload_session_mismatch")
    detail = assert_error(upload(studio, "Other Card", headers=headers), 403, "upload_session_mismatch")
    assert detail["wikiTitle"] == CARD and detail["category"] == "gpu"
    assert studio.get(QUEUE, headers=ADMIN).json()["total"] == 0


def test_validate_title_is_bound_when_given(studio):
    headers = session(studio)
    assert_error(validate(studio, headers, wikiTitle="Other Card"), 403, "upload_session_mismatch")
    for title in ("", "  ", CARD, f" {CARD.replace(' ', '_')} "):
        res = validate(studio, headers, wikiTitle=title)
        assert res.status_code == 200, res.text
        assert res.json()["wikiTitle"] == (CARD if title.strip() else None)


def test_title_spelling_is_normalized(studio):
    headers = session(studio, title="Brand New Card")
    res = upload(studio, "brand_New  Card", headers=headers, draft="true")
    assert res.status_code == 201, res.text


def test_other_submissions_are_out_of_reach(studio):
    """The owner's drafts for other pages stay private to a leaked session token."""
    draft = upload(studio, "Other Card", headers=browser("alice"), draft="true").json()
    headers = session(studio)
    url = f"{QUEUE}/{draft['id']}"
    for res in (
        studio.get(url, headers=headers),
        studio.get(url + "/file", headers=headers),
        studio.post(url + "/publish", headers=headers),
        studio.delete(url, headers=headers),
    ):
        assert_error(res, 403, "upload_session_mismatch")
    assert studio.get(url, headers=browser("alice")).json()["status"] == "draft"


def test_forbidden_routes(studio):
    headers = session(studio)
    for res in (
        studio.post(f"{API}/models/rtx-5090-fe/rollback", headers=headers, json={"targetRevision": 1}),
        studio.delete(f"{API}/models/rtx-5090-fe", headers=headers),
        studio.post(API + "/render", headers=headers, json=RENDER_PAYLOAD),
        studio.get(f"{API}/render/{'a' * 24}", headers=headers),
        studio.post(f"{API}/render/{'a' * 24}/register", headers=headers),
        studio.get(QUEUE + "/mine", headers=headers),
    ):
        assert_error(res, 403, "upload_session_not_allowed")
    for res in (
        studio.get(TOKENS, headers=browser("alice", **headers)),
        studio.post(TOKENS, headers=browser("alice", **headers), json={"name": "x", "scopes": ["models:read"]}),
    ):
        assert_error(res, 403, "pat_cannot_manage_tokens")


# --- the upload loop --------------------------------------------------------------------------


def test_validate_fix_draft_publish(studio):
    own_card(studio, "Alice")
    headers = session(studio)
    assert validate(studio, headers, data=b"broken").json()["eligible"] is False
    assert validate(studio, headers).json()["eligible"] is True
    draft = upload(studio, headers=headers, draft="true")
    assert draft.status_code == 201, draft.text
    draft = draft.json()
    assert draft["status"] == "draft" and draft["sourceChannel"] == "api_token"
    assert draft["author"] == "Alice" and draft["verifiedAuthor"] and draft["wikiUserId"] == 1
    url = f"{QUEUE}/{draft['id']}"
    assert studio.get(url, headers=headers).status_code == 200
    assert studio.get(url + "/file", headers=headers).status_code == 200
    published = studio.post(url + "/publish", headers=headers)
    assert published.status_code == 200, published.text
    assert published.json()["status"] == "approved"


def test_direct_publish_and_discard(studio):
    own_card(studio, "Alice")
    headers = session(studio)
    draft = upload(studio, headers=headers, draft="true").json()
    assert studio.delete(f"{QUEUE}/{draft['id']}", headers=headers).json()["deleted"] is True
    assert upload(studio, headers=headers).json()["status"] == "approved"


def test_other_peoples_models_and_pending_accounts_go_to_review(studio):
    own_card(studio, "Bob")
    headers = session(studio)
    assert upload(studio, headers=headers).json()["status"] == "pending"
    studio.live.user = PENDING_ALICE
    data = pack(scene("cooler"))
    pending = session(studio, title="Brand New Cooler", category="cooler")
    assert upload(studio, "Brand New Cooler", "cooler", data, headers=pending).json()["status"] == "pending"


def test_admin_upload_session_publishes_replacements_and_keeps_scope_guards(studio):
    own_card(studio, "Bob")
    admin_session = session(studio, headers=ADMIN_FOR_ALICE)

    # Direct replacement of another member's model publishes immediately (not pending review).
    direct = upload(studio, headers=admin_session)
    assert direct.status_code == 201, direct.text
    assert direct.json()["status"] == "approved"
    assert direct.json()["author"] == "Alice"

    # Draft -> publish replacement also publishes immediately.
    own_card(studio, "Bob")
    draft = upload(studio, headers=admin_session, draft="true").json()
    assert draft["status"] == "draft"
    published = studio.post(f"{QUEUE}/{draft['id']}/publish", headers=admin_session)
    assert published.status_code == 200, published.text
    assert published.json()["status"] == "approved"

    # Scope, binding, validation, and other-owner draft isolation remain strictly enforced.
    assert_error(upload(studio, "Other Card", headers=admin_session), 403, "upload_session_mismatch")
    assert_error(upload(studio, category="cooler", headers=admin_session), 403, "upload_session_mismatch")
    assert_error(studio.delete(f"{API}/models/rtx-5090-fe", headers=admin_session), 403, "upload_session_not_allowed")
    assert_error(
        studio.post(f"{API}/models/rtx-5090-fe/rollback", headers=admin_session, json={"targetRevision": 1}),
        403, "upload_session_not_allowed",
    )
    assert upload(studio, data=b"broken", headers=admin_session).status_code == 422

    # Another user's private draft on the same page/category cannot be read, published, or deleted.
    bob_draft = upload(
        studio, headers={"X-Studio-Service-Token": "svc-token", "X-Studio-On-Behalf-Of": "Bob"}, draft="true"
    ).json()
    bob_url = f"{QUEUE}/{bob_draft['id']}"
    assert_error(studio.get(bob_url, headers=admin_session), 403, "not_submission_owner")
    assert_error(studio.post(bob_url + "/publish", headers=admin_session), 403, "not_submission_owner")
    assert_error(studio.delete(bob_url, headers=admin_session), 403, "not_submission_owner")

    # Demoting the account to pending immediately revokes admin publishing even on an active session.
    own_card(studio, "Bob")
    studio.live.user = PENDING_ALICE
    assert upload(studio, headers=admin_session).json()["status"] == "pending"


def test_service_token_cannot_escalate_sysop_to_admin_upload_session(settings):
    sysop = WikiUser(True, "Alice", 1, ("*", "user", "sysop"))
    client, auth = auth_client(settings, sysop=sysop)
    auth.service_user = lambda _username: sysop
    with client:
        own_card(client, "Bob")
        # Even for a sysop account, X-Studio-Service-Token mints a non-admin upload session.
        svc_session = session(client, headers=SERVICE)
        svc_res = upload(client, headers=svc_session)
        assert svc_res.status_code == 201, svc_res.text
        assert svc_res.json()["status"] == "pending"

        # A logged-in browser sysop session does carry admin publish authority.
        browser_session = session(client, headers=browser("sysop"))
        doc = scene("gpu")
        doc["asset"]["extras"] = {"rev": 2}
        browser_res = upload(client, data=pack(doc), headers=browser_session)
        assert browser_res.status_code == 201, browser_res.text
        assert browser_res.json()["status"] == "approved"


def test_store_migrates_legacy_upload_sessions_table(settings):
    settings.db_path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(settings.db_path)) as db, db:
        db.executescript("""
            CREATE TABLE studio_upload_sessions (
                id TEXT PRIMARY KEY,
                username TEXT NOT NULL,
                user_id INTEGER,
                wiki_title TEXT NOT NULL,
                category TEXT NOT NULL,
                token_hash TEXT UNIQUE NOT NULL,
                created_at TEXT NOT NULL,
                expires_at TEXT NOT NULL,
                used_at TEXT
            );
        """)
    store = TokenStore(settings)
    raw_admin, admin_rec = store.create_upload_session("Alice", 1, CARD, "gpu", is_admin=True)
    raw_member, member_rec = store.create_upload_session("Alice", 1, CARD, "gpu")
    assert admin_rec["isAdmin"] is True
    assert member_rec["isAdmin"] is False
    assert store.authenticate_upload_session(raw_admin) == admin_rec
    assert store.authenticate_upload_session(raw_member) == member_rec


def test_convert(settings):
    _, auth = auth_client(settings, alice=ALICE)
    calls = []

    def converter(_settings, data, ext, category, interface):
        calls.append((ext, category))
        return ConversionResult(pack(scene(category)))

    with TestClient(create_app(settings, wiki_auth=auth, converter=converter)) as converting:
        res = convert(converting, session(converting))
    assert res.status_code == 200, res.text
    assert calls == [(".stl", "gpu")] and res.content[:4] == b"glTF"


# --- rollback limit ---------------------------------------------------------------------------


def test_rollback_is_rate_limited(settings):
    settings.STUDIO_RENDER_RATE_LIMIT_PER_MIN = 1
    client, _ = auth_client(settings, alice=ALICE)
    with client:
        url = f"{API}/models/rtx-5090-fe/rollback"
        assert client.post(url, headers=browser("alice"), json={"targetRevision": 1}).status_code == 403
        limited = client.post(url, headers=browser("alice"), json={"targetRevision": 1})
        assert_error(limited, 429, "render_rate_limited")
        assert int(limited.headers["retry-after"]) > 0
        assert client.post(url, headers=ADMIN, json={"targetRevision": 1}).status_code != 429

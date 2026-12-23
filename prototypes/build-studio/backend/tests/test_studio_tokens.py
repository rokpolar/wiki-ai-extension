"""Personal access tokens over HTTP: management routes, Bearer authentication, scopes and publishing."""

from contextlib import closing
import json
import sqlite3

import pytest
from fastapi.testclient import TestClient

from app.adapters.converter import ConversionResult
from app.adapters.storage import RateLimiter
from app.adapters.tokens import TokenStore
from app.adapters.wiki_auth import ANONYMOUS, WikiAuthUnavailable, WikiUser
from app.api.main import create_app
from app.config import StudioSettings
from app.domain.models import ALL_API_TOKEN_SCOPES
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
    render_ready,
    scene,
    upload,
)

TOKENS = API + "/tokens"
ALICE = WikiUser(True, "Alice", 1, ("*", "user"))
SHOUTY_ALICE = WikiUser(True, "ALICE", 2, ("*", "user"))
PENDING_ALICE = WikiUser(True, "Alice", 1, ("*", "user", "pending"))
BLOCKED_ALICE = WikiUser(True, "Alice", 1, ("*", "user"), blocked=True)
UNKNOWN_TOKEN = "sff_pat_" + "x" * 43


@pytest.fixture
def settings(tmp_path):
    return StudioSettings(
        _env_file=None,
        STUDIO_DB_PATH=str(tmp_path / "studio.db"),
        STUDIO_JOBS_DIR=tmp_path / "jobs",
        STUDIO_SUBMISSIONS_DIR=str(tmp_path / "uploads"),
        STUDIO_ADMIN_TOKEN="test-token",
        STUDIO_SERVICE_TOKEN="svc-token",
        STUDIO_UPLOAD_RATE_LIMIT_PER_MIN=1000,
        STUDIO_AUTH_MISS_RATE_LIMIT_PER_MIN=1000,
        SFFWIKI_FILTER_API_URL=None,
        SFFWIKI_MEDIAWIKI_API_URL=None,
    )


class Live:
    """The live wiki account state behind the tokens; tests swap ``user`` after minting."""

    def __init__(self, auth):
        self.user = ALICE
        self.lookups = []
        auth.service_user = self.service_user

    def service_user(self, username):
        self.lookups.append(username)
        if isinstance(self.user, Exception):
            raise self.user
        return self.user


@pytest.fixture
def studio(settings):
    client, auth = auth_client(settings, alice=ALICE, shouty=SHOUTY_ALICE, pending=PENDING_ALICE,
                               blocked=BLOCKED_ALICE, down=WikiAuthUnavailable("timeout"))
    with client:
        client.live = Live(auth)
        yield client


def mint(client, scopes=ALL_API_TOKEN_SCOPES, session="alice", name="CI", **fields):
    return client.post(TOKENS, headers=browser(session), json={"name": name, "scopes": list(scopes), **fields})


def bearer(raw):
    return {"Authorization": f"Bearer {raw}"}


def token(client, *scopes, **kwargs):
    res = mint(client, scopes or ALL_API_TOKEN_SCOPES, **kwargs)
    assert res.status_code == 201, res.text
    return bearer(res.json()["token"])


def assert_error(res, status, code):
    assert res.status_code == status, res.text
    assert res.json()["detail"]["code"] == code
    return res.json()["detail"]


def convert(client, headers):
    return client.post(API + "/convert", headers=headers, data={"category": "cooler"},
                       files={"file": ("part.stl", b"solid x", "application/octet-stream")})


# --- management routes ------------------------------------------------------------------------


def test_create_list_revoke(studio):
    created = mint(studio, ["models:read"], name="  Laptop ", expiresInDays=7)
    assert created.status_code == 201 and created.headers["cache-control"] == "no-store"
    raw, record = created.json()["token"], created.json()["record"]
    assert raw.startswith("sff_pat_") and record["name"] == "Laptop" and record["scopes"] == ["models:read"]

    # Listing is a safe GET, so it needs the session cookie but no CSRF headers.
    listed = studio.get(TOKENS, headers={"Cookie": "sffwiki_session=alice"})
    assert listed.status_code == 200 and listed.headers["cache-control"] == "no-store"
    assert listed.json() == {"tokens": [record]} and raw not in listed.text

    revoked = studio.delete(f"{TOKENS}/{record['id']}", headers=browser("alice"))
    assert revoked.status_code == 200 and revoked.headers["cache-control"] == "no-store"
    assert revoked.json() == {"revoked": True, "id": record["id"]}
    assert studio.get(TOKENS, headers=browser("alice")).json()["tokens"][0]["revokedAt"]
    assert_error(studio.delete(f"{TOKENS}/{record['id']}", headers=browser("alice")), 404, "token_not_found")


@pytest.mark.parametrize("override", [{"Origin": "https://evil.example"}, {"X-Studio-Client": "bot"}])
def test_changes_require_csrf(studio, override):
    token_id = mint(studio).json()["record"]["id"]
    headers = browser("alice", **override)
    body = {"name": "CI", "scopes": ["models:read"]}
    assert_error(studio.post(TOKENS, headers=headers, json=body), 403, "csrf_failed")
    assert_error(studio.delete(f"{TOKENS}/{token_id}", headers=headers), 403, "csrf_failed")
    listed = studio.get(TOKENS, headers=browser("alice")).json()["tokens"]
    assert [t["id"] for t in listed] == [token_id] and listed[0]["revokedAt"] is None


@pytest.mark.parametrize("require_auth", [True, False])
@pytest.mark.parametrize("session,status,code", [
    ("nobody", 401, "login_required"), ("blocked", 403, "account_blocked"), ("down", 503, "auth_unavailable")])
def test_management_always_requires_a_usable_login(studio, settings, require_auth, session, status, code):
    settings.STUDIO_REQUIRE_AUTH = require_auth
    assert_error(mint(studio, session=session), status, code)
    assert_error(studio.get(TOKENS, headers=browser(session)), status, code)
    assert_error(studio.delete(f"{TOKENS}/abc", headers=browser(session)), status, code)


def test_pending_account_may_manage_tokens(studio):
    created = mint(studio, session="pending")
    assert created.status_code == 201
    assert len(studio.get(TOKENS, headers=browser("pending")).json()["tokens"]) == 1
    assert studio.delete(f"{TOKENS}/{created.json()['record']['id']}", headers=browser("pending")).status_code == 200


def test_limit_and_ttl(studio, settings):
    settings.STUDIO_PAT_MAX_PER_USER = 1
    settings.STUDIO_PAT_MAX_TTL_DAYS = 30
    assert_error(mint(studio, expiresInDays=31), 422, "invalid_token_request")
    assert mint(studio, expiresInDays=366).status_code == 422
    first = mint(studio, expiresInDays=30)
    assert first.status_code == 201
    assert_error(mint(studio), 409, "token_limit_exceeded")
    studio.delete(f"{TOKENS}/{first.json()['record']['id']}", headers=browser("alice"))
    assert mint(studio).status_code == 201


def test_accounts_are_isolated(studio):
    """MediaWiki names are case sensitive after the first letter: Alice and ALICE are different people."""
    token_id = mint(studio).json()["record"]["id"]
    assert studio.get(TOKENS, headers=browser("shouty")).json() == {"tokens": []}
    for unknown in (token_id, "unknown", "bad.id", "x" * 65):
        assert_error(studio.delete(f"{TOKENS}/{unknown}", headers=browser("shouty")), 404, "token_not_found")
    assert studio.get(TOKENS, headers=browser("alice")).json()["tokens"][0]["revokedAt"] is None


@pytest.mark.parametrize("value", [None, "Bearer", "bearer nonsense"])
def test_tokens_cannot_manage_tokens(studio, value):
    created = mint(studio).json()
    # A valid cookie on the same request must not help.
    headers = browser("alice", Authorization=value or f"Bearer {created['token']}")
    body = {"name": "CI", "scopes": ["models:read"]}
    for res in (
        studio.post(TOKENS, headers=headers, json=body),
        studio.get(TOKENS, headers=headers),
        studio.delete(f"{TOKENS}/{created['record']['id']}", headers=headers),
    ):
        assert_error(res, 403, "pat_cannot_manage_tokens")


def test_cors_allows_revoking(studio):
    res = studio.options(f"{TOKENS}/abc", headers={
        "Origin": "http://localhost:5178", "Access-Control-Request-Method": "DELETE"})
    assert res.status_code == 200 and "DELETE" in res.headers["access-control-allow-methods"]


# --- Bearer authentication --------------------------------------------------------------------


def test_me(studio):
    headers = token(studio, "models:read")
    res = studio.get(API + "/me", headers=headers)
    assert res.status_code == 200 and res.headers["cache-control"] == "no-store"
    me = res.json()
    assert me["authenticated"] and me["authType"] == "pat"
    assert me["username"] == "Alice" and me["userId"] == 1
    assert me["tokenId"] and me["scopes"] == ["models:read"]
    assert me["canUpload"] and me["canPublishImmediately"] and not me["pending"] and not me["blocked"]

    studio.live.user = PENDING_ALICE
    me = studio.get(API + "/me", headers=headers).json()
    assert me["pending"] and me["canUpload"] and not me["canPublishImmediately"]
    assert me["reason"] == "approval_pending"


def bearer_requests(client, headers):
    """Every route that accepts a Bearer token."""
    return [
        client.get(API + "/me", headers=headers),
        upload(client, headers=headers),
        convert(client, headers),
        client.post(API + "/render", headers=headers, json=RENDER_PAYLOAD),
        client.get(API + "/render/abcdefgh1234", headers=headers),
        client.post(API + "/render/abcdefgh1234/register", headers=headers),
    ]


@pytest.mark.parametrize("require_auth", [True, False])
@pytest.mark.parametrize("value", [
    "Bearer", "Bearer ", "bearer nonsense", "Bearer\tnonsense", "Bearer a b", f"BEARER {UNKNOWN_TOKEN}"])
def test_bad_bearer_never_falls_back(studio, settings, require_auth, value):
    settings.STUDIO_REQUIRE_AUTH = require_auth
    for headers in ({"Authorization": value}, browser("alice", Authorization=value)):
        for res in bearer_requests(studio, headers):
            assert_error(res, 401, "invalid_token")
    assert studio.live.lookups == []
    assert studio.get(QUEUE, headers=ADMIN).json()["total"] == 0


def test_duplicate_authorization_headers_are_rejected(studio):
    raw = token(studio)["Authorization"]
    headers = [("Authorization", "Basic abc"), ("Authorization", raw)]
    assert_error(studio.get(API + "/me", headers=headers), 401, "invalid_token")


def test_other_schemes_are_ignored(studio):
    me = studio.get(API + "/me", headers=browser("alice", Authorization="Basic abc")).json()
    assert me["authenticated"] and "authType" not in me


@pytest.mark.parametrize("state", ["revoked", "expired"])
def test_dead_token(studio, settings, state):
    created = mint(studio).json()
    headers = browser("alice", **bearer(created["token"]))
    assert studio.get(API + "/me", headers=headers).json()["authType"] == "pat"
    if state == "revoked":
        studio.delete(f"{TOKENS}/{created['record']['id']}", headers=browser("alice"))
    else:
        with closing(sqlite3.connect(settings.db_path)) as db, db:
            db.execute("UPDATE studio_api_tokens SET expires_at='2000-01-01T00:00:00.000000+00:00'")
    for res in bearer_requests(studio, headers):
        assert_error(res, 401, "invalid_token")


@pytest.mark.parametrize("user,status,code", [
    (BLOCKED_ALICE, 403, "account_blocked"),
    (WikiAuthUnavailable("timeout"), 503, "auth_unavailable"),
    (ANONYMOUS, 401, "invalid_token"),  # account deleted
    (WikiUser(True, "Alice", 99, ("user",)), 401, "invalid_token"),  # name reused by another account
])
def test_live_account_is_rechecked(studio, user, status, code):
    headers = token(studio)
    studio.live.user = user
    for res in bearer_requests(studio, headers):
        assert_error(res, status, code)
    assert studio.get(QUEUE, headers=ADMIN).json()["total"] == 0


def test_admin_and_service_tokens_take_precedence(studio, settings):
    bad = bearer("nonsense")
    service = {"X-Studio-Service-Token": "svc-token", "X-Studio-On-Behalf-Of": "Member"}
    for headers, owner in ((ADMIN, None), (service, "Member")):
        res = studio.post(API + "/render", headers={**bad, **headers}, json=RENDER_PAYLOAD)
        assert res.status_code == 200
        meta = json.loads((settings.STUDIO_JOBS_DIR / res.json()["job_id"] / "meta.json").read_text())
        assert meta["owner"] == owner


def test_scopes(studio, settings):
    read, conv, submit, validate = (
        token(studio, f"models:{scope}", name=scope) for scope in ("read", "convert", "submit", "validate"))
    job = render_ready(studio, settings, submit)
    render, register = f"{API}/render/{job}", f"{API}/render/{job}/register"

    for headers in (read, conv, validate):
        for res in (
            upload(studio, headers=headers),
            studio.post(API + "/render", headers=headers, json=RENDER_PAYLOAD),
            studio.post(register, headers=headers),
        ):
            assert assert_error(res, 403, "insufficient_scope")["requiredScope"] == "models:submit"
    for headers in (read, submit, validate):
        assert assert_error(convert(studio, headers), 403, "insufficient_scope")["requiredScope"] == "models:convert"
    for headers in (conv, validate):
        detail = assert_error(studio.get(render, headers=headers), 403, "insufficient_scope")
        assert detail["requiredScope"] == "models:read"
    for headers in (read, submit):
        assert studio.get(render, headers=headers).json()["status"] == "ready"
    assert studio.get(QUEUE, headers=ADMIN).json()["total"] == 0


def test_anonymous_mode_is_not_scope_limited(studio, settings):
    settings.STUDIO_REQUIRE_AUTH = False
    assert upload(studio, headers={}).status_code == 201


# --- uploads and renders ----------------------------------------------------------------------


def test_approved_upload_publishes(studio):
    own_card(studio, "Alice")
    res = upload(studio, headers=token(studio, "models:submit"), author="Spoofed", sourceChannel="web_upload")
    assert res.status_code == 201, res.text
    sub = res.json()
    assert sub["status"] == "approved" and sub["publishedGlbUrl"]
    assert sub["author"] == "Alice" and sub["verifiedAuthor"] is True and sub["wikiUserId"] == 1
    assert sub["sourceChannel"] == "api_token"


def test_approved_upload_is_still_validated(studio):
    res = upload(studio, headers=token(studio), data=pack(scene("cooler")), autoApprove="true")
    assert_error(res, 422, "glb_validation_failed")


def test_approved_upload_without_wiki_page(studio):
    """A token carries no wiki session, so the page cannot be created on the user's behalf."""
    res = upload(studio, "Brand New Cooler", "cooler", data=pack(scene("cooler")), headers=token(studio))
    assert_error(res, 422, "wiki_page_required")
    assert studio.get(QUEUE, headers=ADMIN).json()["total"] == 0


def test_pending_upload_is_queued(studio):
    headers = token(studio)  # minted while approved: only the live status counts
    studio.live.user = PENDING_ALICE
    sub = upload(studio, headers=headers, autoApprove="true").json()
    assert sub["status"] == "pending" and sub["sourceChannel"] == "api_token" and sub["verifiedAuthor"]
    sub = upload(studio, "Brand New Cooler", "cooler", data=pack(scene("cooler")), headers=headers).json()
    assert sub["status"] == "pending" and sub["wikiPageMissing"] is True


def test_render_and_register(studio, settings):
    own_card(studio, "Alice")
    headers = token(studio)
    job = render_ready(studio, settings, headers)
    polled = studio.get(f"{API}/render/{job}", headers=headers)
    assert polled.status_code == 200 and polled.json()["design"]["title"] == CARD

    res = studio.post(f"{API}/render/{job}/register", headers=headers, json={"publish": True})
    assert res.status_code == 200, res.text
    sub = res.json()
    assert sub["status"] == "approved" and sub["renderJobId"] == job
    assert sub["author"] == "Alice" and sub["verifiedAuthor"] and sub["wikiUserId"] == 1
    assert sub["sourceChannel"] == "api_token"


def test_render_jobs_belong_to_their_owner(studio, settings):
    service = {"X-Studio-Service-Token": "svc-token", "X-Studio-On-Behalf-Of": "Member"}
    job = render_ready(studio, settings, service)
    headers = token(studio)
    assert_error(studio.get(f"{API}/render/{job}", headers=headers), 403, "job_owner_mismatch")
    assert_error(studio.post(f"{API}/render/{job}/register", headers=headers), 403, "job_owner_mismatch")


def test_pending_register_is_queued(studio, settings):
    headers = token(studio)
    studio.live.user = PENDING_ALICE
    job = render_ready(studio, settings, headers)
    res = studio.post(f"{API}/render/{job}/register", headers=headers, json={"publish": True})
    assert res.status_code == 200, res.text
    assert res.json()["status"] == "pending" and res.json()["publishedGlbUrl"] is None


def test_pending_render_publish_is_queued(studio, monkeypatch):
    own_card(studio, "Alice")
    padding = iter((b"", b"\0" * 4))  # identical files are refused as duplicates

    def finish(job, timeout):
        (job / "model.glb").write_bytes(pack(scene()) + next(padding))
        return {"status": "ready"}

    monkeypatch.setattr("app.api.submission_api.wait_for_job", finish)
    headers = token(studio)
    payload = {**RENDER_PAYLOAD, "wait": True, "publish": True}
    studio.live.user = PENDING_ALICE
    res = studio.post(API + "/render", headers=headers, json=payload)
    assert res.status_code == 200, res.text
    assert res.json()["submission"]["status"] == "pending"
    studio.live.user = ALICE
    res = studio.post(API + "/render", headers=headers, json=payload)
    assert res.status_code == 200, res.text
    assert res.json()["submission"]["status"] == "approved"


# --- rate limits ------------------------------------------------------------------------------


class TokenOnlyLimiter(RateLimiter):
    """Ignores user and IP keys to isolate the per-token budget."""

    def check(self, key):
        return super().check(key) if key.startswith("token:") else None


def test_convert_per_token_rate_limit(settings):
    from test_model_submissions import FakeWikiAuth, FakeWikiEditor

    auth = FakeWikiAuth(users={"alice": ALICE})
    app = create_app(
        settings, wiki_auth=auth, wiki_editor=FakeWikiEditor(), render_limiter=TokenOnlyLimiter(2),
        converter=lambda *args: ConversionResult(b"glTF-converted", {"autoMatePrimary": True}),
    )
    with TestClient(app) as client:
        first, second = token(client, "models:convert"), token(client, "models:convert")
        for _ in range(2):
            res = convert(client, first)
            assert res.status_code == 200 and res.content == b"glTF-converted"
        limited = convert(client, first)
        assert_error(limited, 429, "render_rate_limited")
        assert int(limited.headers["retry-after"]) > 0
        assert convert(client, second).status_code == 200


def test_create_app_opens_token_store_lazily(settings, monkeypatch):
    def fail(self):
        raise AssertionError("token database opened")

    monkeypatch.setattr(TokenStore, "_ensure_ready", fail)
    with TestClient(create_app(settings)) as client:
        assert client.get(API + "/spec-rules").status_code == 200

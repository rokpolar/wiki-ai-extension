"""Dry-run validation, model detail lookup, and the draft submission lifecycle."""
# ruff: noqa: F401, F811  (pytest fixtures imported from test_studio_tokens)

import sqlite3

import pytest
from fastapi.testclient import TestClient

from app.adapters.storage import RateLimiter
from app.adapters.submissions import SubmissionConflict, SubmissionStore
from app.adapters.wiki_auth import WikiAuthUnavailable, WikiEditFailed, WikiSessionAuth, WikiUser
from app.api.main import create_app
from app.domain.glb_validator import RULES
from app.domain.ports import SubmissionRepository, WikiAuthPort
from test_model_submissions import (
    ADMIN,
    API,
    CARD,
    QUEUE,
    FakeWikiAuth,
    FakeWikiEditor,
    auth_client,
    browser,
    own_card,
    pack,
    scene,
    upload,
)
from test_studio_tokens import (
    ALICE,
    PENDING_ALICE,
    SHOUTY_ALICE,
    assert_error,
    bearer,
    settings,
    studio,
    token,
)

VALIDATE = API + "/validate"
MINE = QUEUE + "/mine"
SERVICE = {"X-Studio-Service-Token": "svc-token", "X-Studio-On-Behalf-Of": "Alice"}
NEW_COOLER = "Brand New Cooler"
COOKIE = {"Cookie": "sffwiki_session=alice"}


def validate(client, headers, data=None, category="gpu", filename="card.glb", **fields):
    return client.post(
        VALIDATE, headers=headers, data={"category": category, **fields},
        files={"file": (filename, pack(scene(category)) if data is None else data, "model/gltf-binary")})


def checks(body):
    return {c["id"]: c["severity"] for c in body["validation"]["checks"]}


def save_draft(client, headers=None, title=CARD, category="gpu", **fields):
    res = upload(client, title, category, headers=headers or browser("alice"), draft="true", **fields)
    assert res.status_code == 201, res.text
    assert res.json()["status"] == "draft"
    return res.json()


def publish(client, sub, headers, **kwargs):
    return client.post(f"{QUEUE}/{sub['id']}/publish", headers=headers, **kwargs)


def discard(client, sub, headers):
    return client.delete(f"{QUEUE}/{sub['id']}", headers=headers)


def stored(settings, folder, sub):
    return settings.submissions_dir / folder / f"{sub['id']}.glb"


def ids(res):
    assert res.status_code == 200, res.text
    assert res.json()["total"] == len(res.json()["items"])
    return [item["id"] for item in res.json()["items"]]


def test_adapters_satisfy_ports(settings):
    assert isinstance(SubmissionStore(settings), SubmissionRepository)
    assert isinstance(WikiSessionAuth(settings), WikiAuthPort)


# --- POST /validate ---------------------------------------------------------------------------


def test_validate_pass_stores_nothing(studio, settings):
    for headers in (token(studio, "models:validate"), browser("alice"), browser("pending"), ADMIN):
        res = validate(studio, headers)
        assert res.status_code == 200, res.text
        body = res.json()
        assert body["eligible"] and body["verdict"] == "pass" and body["category"] == "gpu"
        assert body["wikiTitle"] is body["wikiExists"] is body["specDimensionsMm"] is None
        assert body["validation"]["metrics"]["triangles"] == 1
    assert studio.get(QUEUE, headers=ADMIN).json()["total"] == 0
    assert not settings.submissions_dir.exists()


def test_validate_missing_nodes(studio):
    doc = scene("mobo")
    doc["scenes"][0]["nodes"].remove(2)
    body = validate(studio, browser("alice"), pack(doc), "mobo").json()
    assert not body["eligible"] and body["verdict"] == "fail" and checks(body)["nodes"] == "fail"


@pytest.mark.parametrize("data", [b"", b"not a glb", pack(scene())[:-10]])
def test_validate_unreadable_glb_is_a_normal_failure(studio, data):
    res = validate(studio, browser("alice"), data)
    assert res.status_code == 200, res.text
    body = res.json()
    assert not body["eligible"] and body["verdict"] == "fail" and checks(body) == {"parse": "fail"}
    assert not body["validation"]["eligibleForSubmission"]
    metrics = body["validation"]["metrics"]
    assert metrics["fileBytes"] == len(data) and metrics["triangles"] == 0 and metrics["dimensionsMm"] == [0, 0, 0]


def test_validate_rejects_bad_requests(studio, settings):
    assert validate(studio, browser("alice"), filename="card.stl").status_code == 422
    assert validate(studio, browser("alice"), filename="../card.glb").status_code == 422
    assert validate(studio, browser("alice"), category="toaster", data=b"x").status_code == 422
    assert validate(studio, browser("alice"), wikiTitle="User:Bob").status_code == 422
    settings.STUDIO_MAX_UPLOAD_BYTES = 100
    assert validate(studio, browser("alice")).status_code == 413


def test_validate_bounds_the_request_body(settings):
    settings.STUDIO_MAX_UPLOAD_BYTES = 128
    with TestClient(create_app(settings)) as client:
        res = client.post(VALIDATE, content=iter([b"--x\r\n", b"a" * 140000]),
                          headers={"Content-Type": "multipart/form-data; boundary=x"})
        assert res.status_code == 413


def test_validate_compares_wiki_dimensions(studio):
    body = validate(studio, browser("alice"), wikiTitle=f" {CARD} ").json()
    assert body["wikiTitle"] == CARD and body["wikiExists"] is True
    assert 304 in body["specDimensionsMm"] and checks(body)["db-dims"] == "pass"

    doc = scene()
    doc["accessors"][0]["max"][2] += 0.1  # 100 mm too long
    body = validate(studio, browser("alice"), pack(doc), wikiTitle=CARD).json()
    assert not body["eligible"] and checks(body)["db-dims"] == "fail"

    body = validate(studio, browser("alice"), wikiTitle="Unknown Card").json()
    assert body["eligible"] and body["wikiExists"] is False and body["specDimensionsMm"] is None
    assert "db-dims" not in checks(body)


def test_validate_reports_unknown_when_wiki_is_down(settings):
    from app.adapters.sffwiki_adapter import SffwikiAdapter
    from app.adapters.wiki_verifier import WikiPageVerifier

    def down(url):
        raise OSError("offline")

    settings.SFFWIKI_MEDIAWIKI_API_URL = "https://sffwiki.org/api.php"
    adapter = SffwikiAdapter(settings)
    app = create_app(settings, adapter=adapter, wiki_verifier=WikiPageVerifier(settings, adapter, down))
    with TestClient(app) as client:
        body = validate(client, ADMIN, wikiTitle=CARD).json()
        assert body["eligible"] and body["wikiExists"] is None


def test_validate_authorization(studio):
    detail = assert_error(validate(studio, token(studio, "models:read", "models:submit")), 403, "insufficient_scope")
    assert detail["requiredScope"] == "models:validate"
    assert_error(validate(studio, browser("alice", Authorization="Bearer nonsense")), 401, "invalid_token")
    assert_error(validate(studio, browser("nobody")), 401, "login_required")
    assert_error(validate(studio, browser("alice", Origin="https://evil.example")), 403, "csrf_failed")


def test_validate_rate_limits(settings):
    auth = FakeWikiAuth(users={"alice": ALICE})
    app = create_app(settings, wiki_auth=auth, wiki_editor=FakeWikiEditor(), validate_limiter=RateLimiter(2))
    with TestClient(app) as client:
        assert [validate(client, browser("alice")).status_code for _ in range(2)] == [200, 200]
        limited = validate(client, browser("alice"))
        assert_error(limited, 429, "validate_rate_limited")
        assert int(limited.headers["retry-after"]) > 0


def test_injected_validate_limit_also_applies_before_parsing(settings):
    limiter = RateLimiter(2)
    app = create_app(settings, wiki_auth=FakeWikiAuth(users={}), validate_limiter=limiter)
    with TestClient(app) as client:
        # Refused callers never reach the route limiter, yet are capped at the same limit.
        assert [validate(client, {}).status_code for _ in range(3)] == [403, 403, 429]
    assert not limiter._hits


def test_validate_has_its_own_budget_before_parsing(settings):
    settings.STUDIO_UPLOAD_RATE_LIMIT_PER_MIN = 1
    settings.STUDIO_VALIDATE_RATE_LIMIT_PER_MIN = 2
    with TestClient(create_app(settings, wiki_auth=FakeWikiAuth(users={}))) as client:
        assert [validate(client, {}).status_code for _ in range(2)] == [403, 403]
        assert_error(validate(client, {}), 429, "validate_rate_limited")
        assert upload(client, headers={}).status_code == 403  # the upload budget is untouched


# --- GET /models/{part_id} --------------------------------------------------------------------


def test_model_detail_seed(studio):
    catalog = studio.get(API + "/catalog").json()
    case = catalog["cases"][0]
    body = studio.get(f"{API}/models/{case['id']}").json()
    assert body["kind"] == body["category"] == "case" and body["name"] == case["name"]
    assert body["dimensionsMm"] == case["dimensionsMm"] and body["mountInterface"] == "case.chassis.v1"
    assert body["requiredNodes"] == ["mate_primary", "socket_mobo_itx"] and body["datumSpecVersion"] == "2.0"
    assert body["source"] == "seed" and body["owner"] is body["latestSubmissionId"] is None

    body = studio.get(f"{API}/models/rtx-5090-fe").json()
    assert body["kind"] == "part" and body["category"] == "gpu" and body["wikiTitle"] == CARD
    assert body["glbUrl"] and 304 in body["dimensionsMm"] and body["mountInterface"] == "pcie.x16.v1"
    assert body["source"] == "seed" and body["owner"] is None


@pytest.mark.parametrize("title,category,part_id", [
    (CARD, "gpu", "rtx-5090-fe"), (NEW_COOLER, "cooler", "brand-new-cooler"),
    ("Brand New Chassis", "case", "brand-new-chassis")])
def test_model_detail_community(studio, title, category, part_id):
    if title == CARD:
        own_card(studio, "Alice")
    sub = upload(studio, title, category, headers=browser("alice")).json()
    assert sub["status"] == "approved", sub
    body = studio.get(f"{API}/models/{part_id}").json()
    assert body["source"] == "community" and body["owner"] == "Alice"
    assert body["latestSubmissionId"] == sub["id"] and body["glbUrl"] == sub["publishedGlbUrl"]
    assert body["requiredNodes"] == RULES["categories"][category]["requiredNodes"]
    newer = upload(studio, title, category, headers=browser("shouty")).json()
    assert newer["status"] == "pending"
    assert studio.get(f"{API}/models/{part_id}").json() == body
    assert studio.post(f"{QUEUE}/{newer['id']}/approve", headers=ADMIN).status_code == 200
    body = studio.get(f"{API}/models/{part_id}").json()
    assert body["latestSubmissionId"] == newer["id"] and body["owner"] == "ALICE"


def test_model_detail_aio(studio):
    """AIOs are catalogued as coolers but follow the "aio" datum rules."""
    nodes = ["mate_primary", "port_tube_1", "port_tube_2"]
    body = studio.get(f"{API}/models/cm-atmos-240").json()
    assert body["category"] == "aio" and body["requiredNodes"] == nodes and body["source"] == "seed"
    part = next(p for p in studio.get(API + "/catalog").json()["parts"] if p["id"] == "cm-atmos-240")
    assert part["radiatorGlbUrl"] and body["radiatorGlbUrl"] == part["radiatorGlbUrl"]

    sub = upload(studio, "Brand New AIO", "aio", headers=browser("alice")).json()
    assert sub["status"] == "approved", sub
    body = studio.get(f"{API}/models/brand-new-aio").json()
    assert body["category"] == "aio" and body["requiredNodes"] == nodes and body["source"] == "community"
    assert body["latestSubmissionId"] == sub["id"] and body["radiatorGlbUrl"] is None

    upload(studio, NEW_COOLER, "cooler", headers=browser("alice"))
    body = studio.get(f"{API}/models/brand-new-cooler").json()
    assert body["category"] == "cooler" and body["requiredNodes"] == ["mate_primary"]


def test_model_detail_errors(studio):
    url = API + "/models/rtx-5090-fe"
    assert_error(studio.get(API + "/models/unknown"), 404, "model_not_found")
    assert_error(studio.get(url, headers=bearer("nonsense")), 401, "invalid_token")
    detail = assert_error(studio.get(url, headers=token(studio, "models:submit")), 403, "insufficient_scope")
    assert detail["requiredScope"] == "models:read"
    assert studio.get(url, headers=token(studio, "models:read")).status_code == 200


# --- saving and reading drafts ----------------------------------------------------------------


@pytest.mark.parametrize("kind", ["pat", "browser", "service", "admin"])
def test_draft_is_stored_privately(studio, settings, kind):
    headers = {"pat": lambda: token(studio, "models:submit"), "browser": lambda: browser("alice"),
               "service": lambda: SERVICE, "admin": lambda: ADMIN}[kind]()
    before = studio.get(API + "/catalog").json()
    sub = save_draft(studio, headers, autoApprove="true")
    assert sub["previewUrl"] == f"/build-studio/?preview={sub['id']}"
    assert sub["publishedGlbUrl"] is None and sub["reviewedAt"] is None
    assert stored(settings, "drafts", sub).read_bytes() == pack(scene())
    assert not stored(settings, "pending", sub).exists()
    assert studio.get(API + "/catalog").json() == before
    assert ids(studio.get(QUEUE)) == [] and ids(studio.get(QUEUE, headers=ADMIN)) == []
    assert studio.get(QUEUE, params={"status": "draft"}).status_code == 403
    assert ids(studio.get(QUEUE, params={"status": "draft"}, headers=ADMIN)) == [sub["id"]]


def test_draft_never_creates_the_wiki_page(settings):
    editor = FakeWikiEditor()
    client, _ = auth_client(settings, editor=editor, alice=ALICE)
    with client:
        sub = save_draft(client, title=NEW_COOLER, category="cooler")
        assert sub["wikiPageMissing"] is True and editor.created == []


def test_draft_is_validated(studio, settings):
    res = upload(studio, headers=browser("alice"), data=pack(scene("cooler")), draft="true")
    assert_error(res, 422, "glb_validation_failed")
    settings.STUDIO_REQUIRE_AUTH = False
    assert_error(upload(studio, headers={}, draft="true"), 401, "login_required")


def test_mine_lists_only_own_submissions(studio):
    draft = save_draft(studio)
    approved = upload(studio, headers=browser("alice")).json()
    other = save_draft(studio, browser("shouty"))
    for headers in (COOKIE, token(studio, "models:read"), token(studio, "models:submit")):
        res = studio.get(MINE, headers=headers)
        assert ids(res) == [approved["id"], draft["id"]] and res.headers["cache-control"] == "no-store"
    assert ids(studio.get(MINE, params={"status": "draft"}, headers=COOKIE)) == [draft["id"]]
    page = studio.get(MINE, params={"limit": 1, "offset": 1}, headers=COOKIE).json()
    assert page["total"] == 2 and [i["id"] for i in page["items"]] == [draft["id"]]
    assert ids(studio.get(MINE, headers=browser("shouty"))) == [other["id"]]
    assert ids(studio.get(MINE, headers=ADMIN)) == []
    assert ids(studio.get(MINE, headers={**ADMIN, "X-Studio-On-Behalf-Of": "Alice"})) == [approved["id"], draft["id"]]


def test_mine_for_service_callers(studio, settings):
    own = save_draft(studio)
    save_draft(studio, browser("shouty"))
    store = SubmissionStore(settings)
    fields = dict(fileName="a.glb", category="gpu", wikiTitle=CARD, wikiUrl="https://x", initial_status="draft",
                  author="Alice", verifiedAuthor=True, validation=own["validation"])
    legacy = store.create_submission(b"1", **fields).id
    reused = store.create_submission(b"2", wikiUserId=9, **fields).id

    res = studio.get(MINE, headers=SERVICE)
    assert ids(res) == [legacy, own["id"]] and res.headers["cache-control"] == "no-store"
    studio.live.user = WikiAuthUnavailable("timeout")  # no id: canonical name only
    assert ids(studio.get(MINE, headers=SERVICE)) == [reused, legacy, own["id"]]
    studio.live.user = WikiUser(True, "Alice", 1, ("*", "user"), blocked=True)
    assert_error(studio.get(MINE, headers=SERVICE), 403, "account_blocked")
    assert studio.get(MINE, headers={**SERVICE, "X-Studio-Service-Token": "wrong"}).status_code == 403
    assert studio.get(MINE, headers={"X-Studio-Service-Token": "svc-token"}).status_code == 422


@pytest.mark.parametrize("require_auth", [True, False])
def test_mine_requires_identity(studio, settings, require_auth):
    settings.STUDIO_REQUIRE_AUTH = require_auth
    assert_error(studio.get(MINE), 401, "login_required")
    assert_error(studio.get(MINE, headers=browser("nobody")), 401, "login_required")
    assert_error(studio.get(MINE, headers=browser("blocked")), 403, "account_blocked")
    assert_error(studio.get(MINE, headers=browser("down")), 503, "auth_unavailable")
    assert_error(studio.get(MINE, headers={**COOKIE, **bearer("nonsense")}), 401, "invalid_token")
    assert_error(studio.get(MINE, headers=token(studio, "models:validate")), 403, "insufficient_scope")
    assert studio.get(MINE, headers={"X-Studio-Admin-Token": "wrong"}).status_code == 403


def test_store_owner_matching(settings, studio):
    """An id beats the name; the name is only used when either side has no id."""
    store = SubmissionStore(settings)
    fields = dict(fileName="a.glb", category="gpu", wikiTitle=CARD, wikiUrl="https://x", initial_status="draft",
                  verifiedAuthor=True, validation=save_draft(studio, browser("shouty"))["validation"])
    renamed = store.create_submission(b"1", author="Old Name", wikiUserId=1, **fields).id
    legacy = store.create_submission(b"2", author="alice_B", **fields).id
    reused = store.create_submission(b"3", author="Alice B", wikiUserId=9, **fields).id
    store.create_submission(b"4", author="ALICE B", **fields)
    store.create_submission(b"5", author="", **fields)
    store.create_submission(b"6", author="Alice B", **{**fields, "verifiedAuthor": False})  # a claim, not an owner

    def owned(*args):
        return {i.id for i in store.list_submissions_by_owner(*args).items}

    assert owned("Alice  B", 1) == {renamed, legacy}
    assert owned("Alice_B") == {legacy, reused}
    assert owned("") == owned(" _", 77) == set()


def test_reading_a_draft(studio):
    sub = save_draft(studio)
    url = f"{QUEUE}/{sub['id']}"
    for headers in (COOKIE, token(studio, "models:read"), token(studio, "models:submit"), ADMIN):
        res = studio.get(url, headers=headers)
        assert res.status_code == 200 and res.json()["id"] == sub["id"]
        assert res.headers["cache-control"] == "no-store"
        file = studio.get(url + "/file", headers=headers)
        assert file.status_code == 200 and file.content == pack(scene())
        assert file.headers["cache-control"] == "no-store"
    for path in (url, url + "/file"):
        for headers in ({}, browser("shouty"), browser("nobody")):
            assert_error(studio.get(path, headers=headers), 403, "not_submission_owner")
        assert_error(studio.get(path, headers=token(studio, "models:read", session="shouty", name="x")), 401,
                     "invalid_token")  # Live says the token's account is now Alice (id 1)
        assert_error(studio.get(path, headers={**COOKIE, **bearer("nonsense")}), 401, "invalid_token")
        assert_error(studio.get(path, headers=token(studio, "models:validate")), 403, "insufficient_scope")
        assert studio.get(path, headers={**COOKIE, "X-Studio-Admin-Token": "wrong"}).status_code == 403
    studio.live.user = SHOUTY_ALICE
    other = token(studio, "models:read", session="shouty")
    assert_error(studio.get(url, headers=other), 403, "not_submission_owner")


def test_public_record_stays_public(studio):
    own_card(studio, "Alice")
    sub = upload(studio, headers=browser("alice")).json()
    for path in (f"{QUEUE}/{sub['id']}", f"{QUEUE}/{sub['id']}/file"):
        for headers in ({}, browser("down"), browser("blocked"), {"X-Studio-Admin-Token": "stale"}):
            res = studio.get(path, headers=headers)
            assert res.status_code == 200 and res.headers.get("cache-control") != "no-store"
        assert_error(studio.get(path, headers=bearer("nonsense")), 401, "invalid_token")
    assert studio.get(f"{QUEUE}/unknown-id").status_code == 404
    assert studio.get(f"{QUEUE}/bad").status_code == 422


# --- publishing -------------------------------------------------------------------------------


@pytest.mark.parametrize("kind", ["pat", "browser", "service", "admin"])
def test_approved_caller_publishes_immediately(studio, settings, kind):
    owned = own_card(studio, "Alice")
    sub = save_draft(studio, note="first")
    headers = {"pat": lambda: token(studio, "models:submit"), "browser": lambda: browser("alice"),
               "service": lambda: SERVICE, "admin": lambda: ADMIN}[kind]()
    res = publish(studio, sub, headers, json={"note": "final"})
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["id"] == sub["id"] and body["status"] == "approved" and body["note"] == "final"
    assert body["author"] == "Alice" and body["publishedGlbUrl"] and body["submissionType"] == "update"
    part = next(p for p in studio.get(API + "/catalog").json()["parts"] if p["id"] == "rtx-5090-fe")
    assert part["glbUrl"] == body["publishedGlbUrl"]
    assert ids(studio.get(QUEUE)) == [sub["id"], owned["id"]] and not stored(settings, "drafts", sub).exists()
    assert_error(publish(studio, sub, headers), 409, "not_a_draft")
    assert_error(discard(studio, sub, headers), 409, "not_a_draft")


@pytest.mark.parametrize("kind", ["pat", "browser", "service"])
def test_pending_owner_queues_for_review(studio, settings, kind):
    headers = {"pat": lambda: token(studio), "browser": lambda: browser("pending"), "service": lambda: SERVICE}[kind]()
    studio.live.user = PENDING_ALICE
    sub = save_draft(studio, headers, title=NEW_COOLER, category="cooler", note="kept")
    res = publish(studio, sub, headers)
    assert res.status_code == 200, res.text
    assert res.json()["status"] == "pending" and res.json()["wikiPageMissing"] and res.json()["note"] == "kept"
    assert stored(settings, "pending", sub).exists() and not stored(settings, "drafts", sub).exists()
    assert ids(studio.get(QUEUE, params={"status": "pending", "q": "kept"}, headers=ADMIN)) == [sub["id"]]
    assert_error(publish(studio, sub, headers), 409, "not_a_draft")
    assert_error(discard(studio, sub, headers), 409, "not_a_draft")
    assert studio.get(f"{QUEUE}/{sub['id']}/file", headers=COOKIE).status_code == 200


def test_missing_wiki_page(settings):
    editor = FakeWikiEditor(fail=WikiEditFailed("wiki_unavailable"))
    client, auth = auth_client(settings, editor=editor, alice=ALICE)
    auth.service_user = lambda username: ALICE
    with client:
        sub = save_draft(client, title=NEW_COOLER, category="cooler")
        for headers in (token(client), SERVICE, ADMIN):
            assert_error(publish(client, sub, headers), 422, "wiki_page_required")
        assert_error(publish(client, sub, browser("alice")), 503, "wiki_page_create_failed")
        assert client.get(f"{QUEUE}/{sub['id']}", headers=COOKIE).json()["status"] == "draft"
        editor.fail = None
        body = publish(client, sub, browser("alice")).json()
        assert body["status"] == "approved" and body["wikiPageMissing"] is False
        assert editor.created == [(NEW_COOLER, {"sffwiki_session": "alice"})]


def test_admin_publishes_without_a_wiki_api(settings):
    with TestClient(create_app(settings, wiki_auth=FakeWikiAuth(users={}))) as client:
        assert publish(client, save_draft(client, ADMIN), ADMIN).json()["status"] == "approved"


def test_publish_rechecks_the_draft(studio, settings, monkeypatch):
    sub = save_draft(studio)
    with monkeypatch.context() as patch:
        patch.setitem(RULES["categories"]["gpu"], "requiredNodes", ["mate_primary", "port_new"])
        assert_error(publish(studio, sub, browser("alice")), 422, "glb_validation_failed")
    stored(settings, "drafts", sub).write_bytes(b"corrupt")
    assert_error(publish(studio, sub, browser("alice")), 422, "glb_validation_failed")
    stored(settings, "drafts", sub).unlink()
    assert publish(studio, sub, browser("alice")).status_code == 404
    assert studio.get(f"{QUEUE}/{sub['id']}", headers=COOKIE).json()["status"] == "draft"


def test_stale_new_draft_does_not_replace_a_model(studio):
    sub = save_draft(studio, title=NEW_COOLER, category="cooler")
    assert upload(studio, NEW_COOLER, "cooler", headers=browser("shouty")).json()["status"] == "approved"
    assert_error(publish(studio, sub, browser("alice")), 422, "model_already_exists")


def test_publish_conflicts_with_an_identical_pending_submission(studio, settings):
    first, second = save_draft(studio, browser("pending")), save_draft(studio, browser("pending"))
    assert publish(studio, first, browser("pending")).json()["status"] == "pending"
    assert publish(studio, second, browser("pending")).status_code == 409
    assert stored(settings, "drafts", second).exists() and not stored(settings, "pending", second).exists()
    assert discard(studio, second, browser("alice")).status_code == 200


def test_publish_failures(studio, settings):
    sub = save_draft(studio)
    for call in (publish, discard):
        assert_error(call(studio, sub, browser("shouty")), 403, "not_submission_owner")
        assert_error(call(studio, sub, {**SERVICE, "X-Studio-On-Behalf-Of": "ALICE"}), 403, "not_submission_owner")
        assert_error(call(studio, sub, token(studio, "models:read")), 403, "insufficient_scope")
        assert_error(call(studio, sub, browser("alice", Origin="https://evil.example")), 403, "csrf_failed")
        assert_error(call(studio, sub, browser("alice", **bearer("nonsense"))), 401, "invalid_token")
        assert call(studio, {"id": "unknown-id"}, browser("alice")).status_code == 404
        assert call(studio, {"id": "bad"}, browser("alice")).status_code == 422
    assert publish(studio, sub, browser("alice"), json={"note": "x" * 2001}).status_code == 422
    studio.live.user = WikiUser(True, "Alice", 1, ("*", "user"), blocked=True)
    assert_error(publish(studio, sub, SERVICE), 403, "account_blocked")
    studio.live.user = WikiAuthUnavailable("timeout")
    assert_error(publish(studio, sub, SERVICE), 503, "auth_unavailable")
    settings.STUDIO_REQUIRE_AUTH = False
    assert_error(publish(studio, sub, {}), 403, "not_submission_owner")
    assert studio.get(f"{QUEUE}/{sub['id']}", headers=ADMIN).json()["status"] == "draft"


def test_drafts_cannot_be_reviewed(studio, settings):
    sub = save_draft(studio)
    store = SubmissionStore(settings)
    for action in ("approve", "reject"):
        assert studio.post(f"{QUEUE}/{sub['id']}/{action}", headers=ADMIN).status_code == 409
        with pytest.raises(SubmissionConflict):
            getattr(store, action + "_submission")(sub["id"])
    assert store.get_submission(sub["id"]).status == "draft" and stored(settings, "drafts", sub).exists()


# --- discarding -------------------------------------------------------------------------------


@pytest.mark.parametrize("kind", ["pat", "browser", "admin"])
def test_owner_discards_draft(studio, settings, kind):
    sub = save_draft(studio)
    headers = {"pat": lambda: token(studio, "models:submit"), "browser": lambda: browser("alice"),
               "admin": lambda: ADMIN}[kind]()
    res = discard(studio, sub, headers)
    assert res.status_code == 200 and res.json() == {"deleted": True, "id": sub["id"]}
    assert not stored(settings, "drafts", sub).exists()
    assert ids(studio.get(MINE, headers=COOKIE)) == []
    assert studio.get(f"{QUEUE}/{sub['id']}", headers=COOKIE).status_code == 404
    assert discard(studio, sub, headers).status_code == 404


def test_store_draft_transitions(settings, studio, monkeypatch):
    store = SubmissionStore(settings)
    assert store.promote_draft_to_pending("unknown-id") is None and store.delete_draft("unknown-id") is False
    sub = save_draft(studio)

    def fail(*args, **kwargs):
        raise OSError("disk full")

    with monkeypatch.context() as patch:
        patch.setattr("app.adapters.submissions._atomic_write", fail)
        with pytest.raises(OSError):
            store.promote_draft_to_pending(sub["id"])
    assert store.get_submission(sub["id"]).status == "draft" and stored(settings, "drafts", sub).exists()

    assert store.promote_draft_to_pending(sub["id"], note="n").note == "n"
    with sqlite3.connect(settings.db_path) as db:
        assert db.execute("SELECT status FROM studio_model_submissions").fetchall() == [("pending",)]
    for call in (store.promote_draft_to_pending, store.delete_draft):
        with pytest.raises(SubmissionConflict):
            call(sub["id"])


# --- render polling ---------------------------------------------------------------------------


def test_render_polling_is_rate_limited(settings):
    with TestClient(create_app(settings, read_limiter=RateLimiter(1))) as client:
        assert client.get(API + "/render/abcdefgh1234", headers=ADMIN).status_code == 404
        assert client.get(API + "/render/abcdefgh1234", headers=ADMIN).status_code == 429

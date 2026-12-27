"""Model revision history, rollback, and the policy that protects models from other people's updates."""
# ruff: noqa: F401, F811  (pytest fixtures imported from test_studio_tokens)

import base64
import io
import sqlite3
from contextlib import closing

import pytest
from PIL import Image

from app.adapters.submissions import ActiveRevisionChanged, SubmissionConflict, SubmissionStore
from app.adapters.wiki_auth import WikiAuthUnavailable
from test_model_submissions import (
    ADMIN,
    API,
    CARD,
    QUEUE,
    SERVICE as MEMBER_SERVICE,
    browser,
    own_card,
    pack,
    render_ready,
    scene,
    upload,
)
from test_studio_tokens import (
    BLOCKED_ALICE,
    PENDING_ALICE,
    SHOUTY_ALICE,
    assert_error,
    bearer,
    settings,
    studio,
    token,
)

COOLER = "Brand New Cooler"
COOLER_ID = "brand-new-cooler"
CARD_ID = "rtx-5090-fe"
SEED_GLB = "/models/RTX5090FE.glb"
SERVICE = {**MEMBER_SERVICE, "X-Studio-On-Behalf-Of": "Alice"}


def thumbnail(shade):
    buf = io.BytesIO()
    Image.new("RGB", (8, 8), (shade, shade, shade)).save(buf, format="WEBP")
    return "data:image/webp;base64," + base64.b64encode(buf.getvalue()).decode()


def send(client, headers, version, title=COOLER, category="cooler", **fields):
    """Upload a GLB (and preview) whose bytes are unique to ``version``."""
    res = upload(client, title, category, data=pack(scene(category)) + b"\0" * (4 * version), headers=headers,
                 previewThumbnail=thumbnail(version * 20), **fields)
    assert res.status_code == 201, res.text
    return res.json()


def approve(client, sub):
    res = client.post(f"{QUEUE}/{sub['id']}/approve", headers=ADMIN)
    assert res.status_code == 200, res.text
    return res.json()


def detail(client, part_id=COOLER_ID):
    res = client.get(f"{API}/models/{part_id}")
    assert res.status_code == 200, res.text
    return res.json()


def history(client, part_id=COOLER_ID, headers=None):
    res = client.get(f"{API}/models/{part_id}/revisions", headers=headers or {})
    assert res.status_code == 200, res.text
    assert res.json()["partId"] == part_id
    return res.json()


def numbers(client, part_id=COOLER_ID):
    return [(rev["revision"], rev["active"]) for rev in history(client, part_id)["revisions"]]


def rollback(client, headers, target, part_id=COOLER_ID, **body):
    return client.post(f"{API}/models/{part_id}/rollback", headers=headers, json={"targetRevision": target, **body})


def assert_serving(client, sub, part_id=COOLER_ID):
    """Every public view of the model shows ``sub``'s GLB and preview."""
    item = next(p for p in client.get(API + "/catalog").json()["parts"] if p["id"] == part_id)
    listed = next(m for m in client.get(API + "/available-models").json()["models"] if m["id"] == part_id)
    shown = detail(client, part_id)
    for view in (item, listed, shown):
        assert view["glbUrl"] == sub["publishedGlbUrl"] and view["previewUrl"] == sub["publishedPreviewUrl"]
    assert shown["latestSubmissionId"] == sub["id"] and shown["owner"] == sub["author"]
    assert client.get(sub["publishedGlbUrl"]).status_code == 200


@pytest.fixture
def two(studio):
    """Alice's own community model at revision 2."""
    first = send(studio, browser("alice"), 1)
    second = send(studio, browser("alice"), 2)
    assert first["status"] == second["status"] == "approved"
    return first, second


# --- history ----------------------------------------------------------------------------------


@pytest.mark.parametrize("title,category,part_id", [
    (COOLER, "cooler", COOLER_ID), ("Brand New Chassis", "case", "brand-new-chassis"),
    ("새로운 쿨러", "cooler", "새로운쿨러"), ("Brand New AIO", "aio", "brand-new-aio")])
def test_new_model_starts_a_history(studio, title, category, part_id):
    sub = send(studio, browser("alice"), 1, title, category, note="first")
    assert sub["status"] == "approved"
    body = history(studio, part_id)
    assert body["activeRevision"] == 1 and len(body["revisions"]) == 1
    assert body["revisions"][0] == {
        "partId": part_id, "assetSlot": "primary", "revision": 1, "submissionId": sub["id"], "wikiTitle": title, "category": category,
        "author": "Alice", "wikiUserId": 1, "publishedGlbUrl": sub["publishedGlbUrl"],
        "publishedPreviewUrl": sub["publishedPreviewUrl"], "sha256": sub["sha256"],
        "createdAt": sub["reviewedAt"], "active": True, "rolledBackFrom": None, "note": "first"}
    shown = detail(studio, part_id)
    assert shown["activeRevision"] == shown["revisionCount"] == 1 and shown["owner"] == "Alice"


def test_seed_model_has_no_history(studio):
    assert history(studio, CARD_ID) == {"partId": CARD_ID, "activeRevision": None, "revisions": []}
    shown = detail(studio, CARD_ID)
    assert shown["activeRevision"] is None and shown["revisionCount"] == 0


def test_owner_updates_own_model(studio, settings, two):
    first, second = two
    assert numbers(studio) == [(2, True), (1, False)]
    assert_serving(studio, second)
    assert detail(studio)["revisionCount"] == 2 and detail(studio)["activeRevision"] == 2
    approved = settings.submissions_dir / "approved"
    for sub in two:
        name = sub["publishedGlbUrl"].rsplit("/", 1)[-1]
        assert (approved / name).is_file() and studio.get(sub["publishedGlbUrl"]).status_code == 200


# --- update protection ------------------------------------------------------------------------


def by_upload(client, settings, headers, **target):
    return send(client, headers, 3, **target)


def by_draft(client, settings, headers, **target):
    draft = send(client, headers, 3, draft="true", **target)
    res = client.post(f"{QUEUE}/{draft['id']}/publish", headers=headers)
    assert res.status_code == 200, res.text
    return res.json()


def by_render(client, settings, headers, title=COOLER, category="cooler"):
    job = render_ready(client, settings, headers, glb=pack(scene(category)) + b"\0" * 12,
                       title=title, category=category)
    res = client.post(f"{API}/render/{job}/register", headers=headers, json={"publish": True})
    assert res.status_code == 200, res.text
    return res.json()


def shouty_pat(client):
    client.live.user = SHOUTY_ALICE
    return token(client, session="shouty")


@pytest.mark.parametrize("path,headers", [
    (by_upload, lambda c: browser("shouty")), (by_upload, lambda c: browser()), (by_upload, shouty_pat),
    (by_draft, lambda c: browser("shouty")), (by_draft, shouty_pat), (by_render, shouty_pat)])
def test_updates_by_others_need_review(studio, settings, two, path, headers):
    """ALICE (id 2) is not Alice (id 1)."""
    sub = path(studio, settings, headers(studio))
    assert sub["status"] == "pending" and sub["publishedGlbUrl"] is None and sub["submissionType"] == "update"
    assert sub["wikiPageMissing"] is False
    assert_serving(studio, two[1])
    assert numbers(studio) == [(2, True), (1, False)]

    third = approve(studio, sub)
    assert_serving(studio, third)
    assert numbers(studio) == [(3, True), (2, False), (1, False)]
    # The previous owner's updates now need a review too.
    assert send(studio, browser("alice"), 4)["status"] == "pending"


@pytest.mark.parametrize("path,headers", [
    (by_upload, lambda c: token(c)), (by_draft, lambda c: browser("alice")), (by_render, lambda c: token(c)),
    (by_draft, lambda c: SERVICE), (by_render, lambda c: SERVICE)])
def test_owner_updates_on_every_path(studio, settings, two, path, headers):
    sub = path(studio, settings, headers(studio))
    assert sub["status"] == "approved"
    assert detail(studio)["activeRevision"] == 3 and detail(studio)["glbUrl"] == sub["publishedGlbUrl"]


@pytest.mark.parametrize("path,headers", [
    (by_upload, lambda c: browser("alice")), (by_upload, lambda c: token(c)), (by_draft, lambda c: browser("alice")),
    (by_draft, lambda c: SERVICE), (by_render, lambda c: token(c)), (by_render, lambda c: SERVICE)])
def test_seed_model_updates_need_review(studio, settings, path, headers):
    sub = path(studio, settings, headers(studio), title=CARD, category="gpu")
    assert sub["status"] == "pending"
    assert detail(studio, CARD_ID)["glbUrl"] == SEED_GLB and detail(studio, CARD_ID)["source"] == "seed"
    approve(studio, sub)
    assert detail(studio, CARD_ID)["source"] == "community" and numbers(studio, CARD_ID) == [(1, True)]


def test_service_update_still_refuses_unapproved_accounts(studio):
    for user, code in ((PENDING_ALICE, "approval_pending"), (BLOCKED_ALICE, "account_blocked")):
        studio.live.user = user
        res = upload(studio, headers=SERVICE, autoApprove="true")
        assert_error(res, 403, code)
    assert studio.get(QUEUE, headers=ADMIN).json()["total"] == 0


def test_another_title_cannot_target_a_community_chassis(studio):
    """Approved chassis participate in the same wiki title checks as built-in cases."""
    own = send(studio, browser("alice"), 1, "Brand New Chassis", "case")
    res = upload(studio, "Another Chassis", "case", data=pack(scene("case")) + b"\0" * 8,
                 headers=browser("shouty"), partId="brand-new-chassis")
    assert res.status_code == 422 and res.json()["detail"] == "partId does not match wiki page"
    assert detail(studio, "brand-new-chassis")["glbUrl"] == own["publishedGlbUrl"]


def test_unverified_author_name_is_not_ownership(studio):
    res = upload(studio, COOLER, "cooler", headers=ADMIN, author="Alice", autoApprove="true")
    assert res.json()["status"] == "approved" and res.json()["verifiedAuthor"] is False
    assert send(studio, browser("alice"), 2)["status"] == "pending"


def test_model_published_during_the_request_is_not_replaced(studio, settings, monkeypatch):
    """Two members race to publish the same new product: the later approval must not win."""
    original = SubmissionStore.approve_submission
    raced = []

    def approve_after_rival(self, submission_id, *args, **kwargs):
        if not raced:
            raced.append(None)
            raced.append(send(studio, browser("shouty"), 1))
        return original(self, submission_id, *args, **kwargs)

    monkeypatch.setattr(SubmissionStore, "approve_submission", approve_after_rival)
    late = send(studio, browser("alice"), 2)
    assert raced[1]["status"] == "approved" and late["status"] == "pending"
    assert_serving(studio, raced[1])
    assert numbers(studio) == [(1, True)]


# --- rollback ---------------------------------------------------------------------------------


def test_admin_rolls_back(studio, two):
    first, _ = two
    third = approve(studio, send(studio, browser("shouty"), 3))
    assert_serving(studio, third)

    res = rollback(studio, ADMIN, 1, note="broken fins")
    assert res.status_code == 200, res.text
    revision = res.json()["revision"]
    assert res.json()["partId"] == COOLER_ID
    assert (revision["revision"], revision["rolledBackFrom"], revision["active"]) == (4, 1, True)
    assert revision["author"] == "admin" and revision["note"] == "broken fins"
    for field in ("submissionId", "publishedGlbUrl", "publishedPreviewUrl", "sha256", "wikiTitle", "category"):
        assert revision[field] == history(studio)["revisions"][-1][field]
    assert_serving(studio, first)
    assert numbers(studio) == [(4, True), (3, False), (2, False), (1, False)]
    assert history(studio)["activeRevision"] == 4 and detail(studio)["revisionCount"] == 4

    # The model belongs to the submitter of the restored revision again, not to the admin.
    assert send(studio, browser("shouty"), 5)["status"] == "pending"
    fifth = send(studio, browser("alice"), 6)
    assert fifth["status"] == "approved" and numbers(studio)[0] == (5, True)
    assert_serving(studio, fifth)


@pytest.mark.parametrize("headers", [
    lambda c: browser("alice"), lambda c: token(c, "models:submit"), lambda c: SERVICE])
def test_owner_rolls_back(studio, two, headers):
    res = rollback(studio, headers(studio), 1)
    assert res.status_code == 200, res.text
    assert res.json()["revision"]["revision"] == 3 and res.json()["revision"]["author"] == "Alice"
    assert_serving(studio, two[0])


def test_rollback_requires_ownership(studio, settings, two):
    for headers in (browser("shouty"), browser("pending"), browser()):
        assert_error(rollback(studio, headers, 1), 403, "not_model_owner")
    assert_error(rollback(studio, token(studio, "models:read"), 1), 403, "insufficient_scope")
    assert_error(rollback(studio, browser("alice", Origin="https://evil.example"), 1), 403, "csrf_failed")
    assert_error(rollback(studio, browser("nobody"), 1), 401, "login_required")
    assert_error(rollback(studio, browser("alice", **bearer("nonsense")), 1), 401, "invalid_token")
    assert rollback(studio, {"X-Studio-Admin-Token": "wrong"}, 1).status_code == 403
    pat = token(studio)
    studio.live.user = PENDING_ALICE
    assert_error(rollback(studio, pat, 1), 403, "not_model_owner")
    assert_error(rollback(studio, SERVICE, 1), 403, "approval_pending")
    studio.live.user = WikiAuthUnavailable("timeout")
    assert_error(rollback(studio, pat, 1), 503, "auth_unavailable")
    settings.STUDIO_REQUIRE_AUTH = False
    assert_error(rollback(studio, {}, 1), 403, "not_model_owner")
    assert numbers(studio) == [(2, True), (1, False)]


def test_rollback_errors(studio, two):
    assert rollback(studio, ADMIN, 2).status_code == 409
    assert_error(rollback(studio, ADMIN, 9), 404, "revision_not_found")
    assert_error(rollback(studio, ADMIN, 1, part_id="unknown"), 404, "model_not_found")
    assert_error(rollback(studio, ADMIN, 1, part_id=CARD_ID), 404, "revision_not_found")
    assert_error(rollback(studio, browser("alice"), 1, part_id=CARD_ID), 403, "not_model_owner")
    assert rollback(studio, ADMIN, 0).status_code == 422
    assert rollback(studio, ADMIN, 1, note="x" * 501).status_code == 422
    assert numbers(studio) == [(2, True), (1, False)]

    assert rollback(studio, ADMIN, 1).status_code == 200
    # Revision 3 already serves revision 1's files.
    assert rollback(studio, ADMIN, 1).status_code == 409
    assert numbers(studio) == [(3, True), (2, False), (1, False)]


def test_rollback_needs_the_asset(studio, settings, two):
    (settings.submissions_dir / "approved" / two[0]["publishedGlbUrl"].rsplit("/", 1)[-1]).unlink()
    res = rollback(studio, ADMIN, 1)
    assert res.status_code == 409 and "missing" in res.json()["detail"]
    assert_serving(studio, two[1])


def test_store_guards_against_concurrent_changes(settings, two):
    store = SubmissionStore(settings)
    with pytest.raises(ActiveRevisionChanged):
        store.rollback_revision(COOLER_ID, 1, actor_name="Alice", expected_active=1)
    with pytest.raises(SubmissionConflict):
        store.rollback_revision(COOLER_ID, 2, actor_name="Alice")
    assert store.rollback_revision(COOLER_ID, 7, actor_name="Alice") is None
    assert store.list_active_revisions() == {COOLER_ID: store.get_active_revision(COOLER_ID)}


def test_rollback_of_a_seed_model_update(studio):
    first = own_card(studio, "Alice")
    second = send(studio, browser("alice"), 2, CARD, "gpu")
    assert second["status"] == "approved" and numbers(studio, CARD_ID) == [(2, True), (1, False)]
    assert rollback(studio, browser("alice"), 1, part_id=CARD_ID).status_code == 200
    assert detail(studio, CARD_ID)["glbUrl"] == first["publishedGlbUrl"]


# --- submissions approved before revisions existed --------------------------------------------


def test_legacy_approvals_keep_working(studio, settings, two):
    with closing(sqlite3.connect(settings.db_path)) as db, db:
        db.execute("DELETE FROM studio_model_revisions")
    assert_serving(studio, two[1])  # newest approval wins
    assert history(studio) == {"partId": COOLER_ID, "activeRevision": None, "revisions": []}
    assert_error(rollback(studio, browser("alice"), 1), 403, "not_model_owner")
    assert send(studio, browser("shouty"), 3)["status"] == "pending"

    updated = send(studio, browser("alice"), 4)
    assert updated["status"] == "approved" and numbers(studio) == [(1, True)]
    assert_serving(studio, updated)
    models = studio.get(API + "/available-models").json()["models"]
    assert [m["id"] for m in models if m["wikiTitle"] == COOLER] == [COOLER_ID]


def test_legacy_models_with_the_same_slug_stay_separate(studio, settings):
    """Both titles slugify to "abc"; giving one a history must not hide the other."""
    subs = [send(studio, browser("alice"), n, title) for n, title in ((1, "쿨러 ABC"), (2, "히트싱크 ABC"))]
    with closing(sqlite3.connect(settings.db_path)) as db, db:
        db.execute("DELETE FROM studio_model_revisions")
    updated = send(studio, browser("alice"), 3, "쿨러 ABC")
    assert_serving(studio, updated, "abc")
    assert_serving(studio, subs[1], "abc-" + subs[1]["id"])


# --- reading ----------------------------------------------------------------------------------


def test_revisions_authorization(studio, two):
    url = f"{API}/models/{COOLER_ID}/revisions"
    assert_error(studio.get(url, headers=bearer("nonsense")), 401, "invalid_token")
    assert_error(studio.get(url, headers=browser("alice", **bearer("nonsense"))), 401, "invalid_token")
    denied = assert_error(studio.get(url, headers=token(studio, "models:submit")), 403, "insufficient_scope")
    assert denied["requiredScope"] == "models:read"
    assert history(studio, headers=token(studio, "models:read")) == history(studio)
    assert_error(studio.get(API + "/models/unknown/revisions"), 404, "model_not_found")


def test_approved_case_is_selectable_without_seed_or_restart(studio):
    title, key = "Community Case", "community-case"

    def matches():
        return [c for c in studio.get(API + "/catalog").json()["cases"] if c["id"] == key]

    assert not matches()
    doc = scene("case")
    doc["nodes"].append({"name": "socket_psu_sfx", "extras": {"mountInterface": "psu.sfx.v1"}})
    doc["scenes"][0]["nodes"].append(len(doc["nodes"]) - 1)
    sub = upload(studio, title, "case", data=pack(doc), headers=browser("alice")).json()
    assert sub["status"] == "approved"
    case, = matches()
    assert case["glbUrl"] == sub["publishedGlbUrl"]
    assert case["dimensionsMm"] == pytest.approx([170, 330, 262])
    assert case["defaultFinish"] == case["finishes"][0]["id"] == "original"
    assert case["supportedPsuInterfaces"] == ["psu.sfx.v1"]
    assert set(case["supportedCategories"]) == {"mobo", "gpu", "ram", "cooler", "psu", "fan_rear"}
    payload = {"caseId": key, "selection": {"gpu": CARD_ID, "cooler": "pa120-mini"}}
    result = studio.post(API + "/compatibility", json=payload)
    assert result.status_code == 200
    assert not any("초과" in n["message"] for n in result.json()["notices"])
    assert studio.post(API + "/compatibility", json={**payload, "caseId": "unknown"}).status_code == 422
    saved = studio.post(API + "/builds", json={**payload, "studioConfig": {}, "airflow": {}})
    assert saved.status_code == 201
    assert studio.get(API + "/builds", params={"caseId": key}).json()["total"] == 1
    pending = send(studio, browser("shouty"), 2, title, "case")
    assert pending["status"] == "pending" and matches() == [case]
    updated = approve(studio, pending)
    assert [c["glbUrl"] for c in matches()] == [updated["publishedGlbUrl"]]
    assert rollback(studio, ADMIN, 1, key).status_code == 200
    assert matches() == [case]


@pytest.fixture
def catalog_delete(studio, two):
    def invoke(phase="check", headers=SERVICE, **overrides):
        body = dict(operationId="a" * 32, wikiTitle=COOLER, expectedRevision=2, pageId=two[1]["wikiPageId"], phase=phase)
        return studio.post(f"{API}/models/{COOLER_ID}/catalog-deletion", headers=headers, json={**body, **overrides})

    return invoke


def test_catalog_delete_guards(studio, two, catalog_delete):
    for headers in ({}, browser("alice"), bearer(token(studio))):
        assert catalog_delete("stage", headers=headers).status_code in (401, 403)
    for mismatch in (dict(expectedRevision=1), dict(pageId=41), dict(wikiTitle="Another")):
        assert catalog_delete("stage", **mismatch).status_code == 409
    studio.live.user = BLOCKED_ALICE
    assert catalog_delete("stage").status_code == 403
    studio.live.user = SHOUTY_ALICE
    assert catalog_delete("stage", headers={**SERVICE, "X-Studio-On-Behalf-Of": "ALICE"}).status_code == 403
    assert catalog_delete(headers=ADMIN).status_code == 200
    assert_serving(studio, two[1])


def test_catalog_delete_restores_exact_revision(studio, two, catalog_delete):
    assert catalog_delete("stage").status_code == 200
    assert numbers(studio) == [(2, False), (1, False)]
    assert rollback(studio, ADMIN, 1).status_code == 404
    assert catalog_delete("restore", operationId="b" * 32).status_code == 409
    assert catalog_delete("restore").status_code == 200
    assert catalog_delete("restore").status_code == 200
    assert catalog_delete("commit").status_code == 409
    assert_serving(studio, two[1])


def test_catalog_delete_hides_all_versions_without_touching_other_models(studio, two, catalog_delete):
    other = send(studio, browser("alice"), 3, "Another Chassis", "case")
    assert catalog_delete("stage").status_code == 200
    assert catalog_delete("commit").status_code == 200
    assert catalog_delete("commit").status_code == 200
    assert catalog_delete("restore").status_code == 409
    assert all(i["id"] != COOLER_ID for i in studio.get(API + "/catalog").json()["parts"])
    assert all(i["id"] != COOLER_ID for i in studio.get(API + "/available-models").json()["models"])
    assert detail(studio, "another-chassis")["glbUrl"] == other["publishedGlbUrl"]
    assert numbers(studio) == [(2, False), (1, False)]

def test_catalog_delete_case_and_preserve_draft(studio, settings):
    title = "Brand New Chassis"
    published = send(studio, browser("alice"), 1, title, "case")
    draft = send(studio, browser("alice"), 2, title, "case", draft="true")
    body = dict(operationId="c" * 32, wikiTitle=title, expectedRevision=1, pageId=published["wikiPageId"])
    path = API + "/models/brand-new-chassis/catalog-deletion"
    for phase in ["check", "stage", "commit"]:
        response = studio.post(path, headers=SERVICE, json={**body, "phase": phase})
        assert response.status_code == 200, response.text
    assert all(c["id"] != "brand-new-chassis" for c in studio.get(API + "/catalog").json()["cases"])
    assert SubmissionStore(settings).get_submission(draft["id"]).status == "draft"
    assert not studio.get(API + "/asset-by-page", params={"title": title}).json()["found"]

"""Deleting a published model: it leaves the public catalog, while files, history, and the wiki page stay."""
# ruff: noqa: F401, F811  (pytest fixtures imported from other test modules)

import sqlite3
from contextlib import closing

import pytest

from app.adapters.sffwiki_adapter import SffwikiAdapter
from app.adapters.submissions import ActiveRevisionChanged, SubmissionConflict, SubmissionStore
from app.adapters.wiki_auth import WikiAuthUnavailable
from test_aio_radiators import ALICE, OTHER, PART, SEED, TITLE, block, delete as delete_page, radiator, seed_aio
from test_model_submissions import ADMIN, API, CARD, browser, own_card, upload
from test_studio_revisions import (
    CARD_ID,
    COOLER,
    COOLER_ID,
    SEED_GLB,
    SERVICE,
    approve,
    assert_serving,
    catalog_delete,
    detail,
    numbers,
    rollback,
    send,
    two,
)
from test_studio_tokens import PENDING_ALICE, assert_error, bearer, settings, studio, token

SEED_CASE = "lp-p8"


def remove(client, headers, part_id=COOLER_ID, **params):
    return client.delete(f"{API}/models/{part_id}", headers=headers, params=params)


def removed(client, headers, part_id=COOLER_ID, **params):
    res = remove(client, headers, part_id, **params)
    assert res.status_code == 200, res.text
    assert res.json()["partId"] == part_id
    return res.json()


def item(client, part_id):
    catalog = client.get(API + "/catalog").json()
    return next((i for i in [*catalog["cases"], *catalog["parts"]] if i["id"] == part_id), None)


def assert_gone(client, part_id, title):
    assert item(client, part_id) is None
    assert part_id not in {m["id"] for m in client.get(API + "/available-models").json()["models"]}
    assert not client.get(API + "/asset-by-page", params={"title": title}).json()["found"]
    assert title in client.get(API + "/resolve-parts", params={"title": title}).json()["unresolved"]
    assert_error(client.get(f"{API}/models/{part_id}"), 404, "model_not_found")


def forget_history(settings):
    """Leave the approvals as they were before revisions existed."""
    with closing(sqlite3.connect(settings.db_path)) as db, db:
        db.execute("DELETE FROM studio_model_revisions")


# --- owners -----------------------------------------------------------------------------------


@pytest.mark.parametrize("slot", ["all", "primary"])
@pytest.mark.parametrize("caller", [lambda c: browser("alice"), token, lambda c: SERVICE])
def test_owner_deletes_and_publishes_again(studio, two, slot, caller):
    assert removed(studio, caller(studio), slot=slot, note="잘못 올림") == {
        "partId": COOLER_ID, "removedSlots": ["primary"], "unlistedFromCatalog": True,
        "previousRevisions": {"primary": 2}, "note": "잘못 올림"}
    assert_gone(studio, COOLER_ID, COOLER)
    assert numbers(studio) == [(2, False), (1, False)]
    for sub in two:
        assert studio.get(sub["publishedGlbUrl"]).status_code == 200
    assert_error(remove(studio, browser("alice")), 404, "model_not_found")

    again = send(studio, browser("alice"), 3)
    assert again["status"] == "approved"
    assert_serving(studio, again)
    assert numbers(studio) == [(3, True), (2, False), (1, False)]


def test_another_member_may_publish_after_a_deletion(studio, two):
    removed(studio, browser("alice"))
    sub = send(studio, browser("shouty"), 3)
    assert sub["status"] == "approved"
    assert_serving(studio, sub)


def test_community_case(studio):
    title, part_id = "Brand New Chassis", "brand-new-chassis"
    send(studio, ALICE, 1, title, "case")
    assert removed(studio, ALICE, part_id)["unlistedFromCatalog"]
    assert_gone(studio, part_id, title)


def test_owner_gets_the_official_model_back(studio):
    before = item(studio, CARD_ID)
    own_card(studio, "Alice")
    assert item(studio, CARD_ID)["glbUrl"] != SEED_GLB
    result = removed(studio, ALICE, CARD_ID)
    assert not result["unlistedFromCatalog"] and result["previousRevisions"] == {"primary": 1}
    assert item(studio, CARD_ID) == before
    assert_error(remove(studio, ALICE, CARD_ID), 403, "not_model_owner")


# --- submissions approved before revisions existed --------------------------------------------


def test_owner_deletes_a_legacy_model(studio, settings, two):
    forget_history(settings)
    assert removed(studio, browser("alice"))["previousRevisions"] == {"primary": None}
    assert_gone(studio, COOLER_ID, COOLER)  # the older approval does not take its place
    assert_serving(studio, send(studio, browser("alice"), 3))
    removed(studio, browser("alice"))
    assert_gone(studio, COOLER_ID, COOLER)


def test_legacy_deletion_never_hides_the_official_model(studio, settings):
    before = item(studio, CARD_ID)
    own_card(studio, "Alice")
    forget_history(settings)
    assert item(studio, CARD_ID)["glbUrl"] != SEED_GLB
    assert not removed(studio, ALICE, CARD_ID)["unlistedFromCatalog"]
    assert item(studio, CARD_ID) == before


def test_deletion_does_not_bring_back_a_superseded_legacy_model(studio, settings):
    send(studio, OTHER, 1)
    forget_history(settings)
    approve(studio, send(studio, ALICE, 2))
    assert removed(studio, ALICE)["unlistedFromCatalog"]
    assert_gone(studio, COOLER_ID, COOLER)


def test_admin_deletes_a_legacy_model(studio, settings, two):
    forget_history(settings)
    assert removed(studio, ADMIN)["unlistedFromCatalog"]
    assert_gone(studio, COOLER_ID, COOLER)


# --- AIO halves -------------------------------------------------------------------------------


def test_radiator_only(studio):
    first = block(studio)
    before = item(studio, PART)
    radiator(studio, version=2)
    assert removed(studio, ALICE, PART, slot="radiator")["removedSlots"] == ["radiator"]
    after = item(studio, PART)
    assert after["radiatorGlbUrl"] is None and after["glbUrl"] == first["publishedGlbUrl"]
    assert after == before
    assert detail(studio, PART)["radiatorActiveRevision"] is None
    assert detail(studio, PART)["radiatorRevisionCount"] == 1
    assert_error(remove(studio, ALICE, PART, slot="radiator"), 404, "model_not_found")


def test_waterblock_only(studio):
    block(studio)
    rad = radiator(studio, version=2)
    assert removed(studio, ALICE, PART, slot="primary")["unlistedFromCatalog"]
    after = item(studio, PART)
    assert after["glbUrl"] is None and after["radiatorGlbUrl"] == rad["publishedGlbUrl"]
    assert after["previewUrl"] == rad["publishedPreviewUrl"]
    assert PART not in {m["id"] for m in studio.get(API + "/available-models").json()["models"]}
    assert block(studio, version=3)["status"] == "approved"
    assert item(studio, PART)["glbUrl"] and item(studio, PART)["radiatorGlbUrl"]


def test_both_halves(studio):
    block(studio)
    radiator(studio, version=2)
    radiator(studio, version=3)
    result = removed(studio, ALICE, PART)
    assert result["removedSlots"] == ["primary", "radiator"]
    assert result["previousRevisions"] == {"primary": 1, "radiator": 2}
    assert_gone(studio, PART, TITLE)


def test_all_needs_ownership_of_every_half(studio):
    seed = seed_aio(studio)
    approve(studio, radiator(studio, title=seed["wikiTitle"]))
    assert_error(remove(studio, ALICE, SEED), 403, "not_model_owner")
    assert_error(remove(studio, ALICE, SEED, slot="primary"), 403, "not_model_owner")
    assert not removed(studio, ALICE, SEED, slot="radiator")["unlistedFromCatalog"]
    assert seed_aio(studio) == seed

    block(studio)
    approve(studio, radiator(studio, OTHER, 2))
    for headers in (ALICE, OTHER):
        assert_error(remove(studio, headers, PART), 403, "not_model_owner")
    assert removed(studio, OTHER, PART, slot="radiator")["unlistedFromCatalog"]


def test_admin_deletes_one_official_half(studio):
    seed = seed_aio(studio)
    assert removed(studio, ADMIN, SEED, slot="radiator")["unlistedFromCatalog"]
    assert seed_aio(studio) == {**seed, "radiatorGlbUrl": None}
    assert removed(studio, ADMIN, SEED)["removedSlots"] == ["primary"]
    assert item(studio, SEED) is None


def test_community_radiator_outlives_the_official_waterblock(studio):
    rad = approve(studio, radiator(studio, title=seed_aio(studio)["wikiTitle"]))
    removed(studio, ADMIN, SEED, slot="primary")
    left = item(studio, SEED)
    assert left["glbUrl"] is None and left["radiatorGlbUrl"] == rad["publishedGlbUrl"]
    assert detail(studio, SEED)["owner"] == "Alice" and detail(studio, SEED)["source"] == "community"


# --- authorization ----------------------------------------------------------------------------


def test_authorization(studio, settings, two):
    for headers in (browser("shouty"), browser("pending"), browser()):
        assert_error(remove(studio, headers), 403, "not_model_owner")
    assert_error(remove(studio, token(studio, "models:read")), 403, "insufficient_scope")
    assert_error(remove(studio, browser("alice", Origin="https://evil.example")), 403, "csrf_failed")
    assert_error(remove(studio, browser("nobody")), 401, "login_required")
    assert_error(remove(studio, browser("alice"), CARD_ID), 403, "not_model_owner")
    session = studio.post(API + "/upload-sessions", headers=SERVICE, json={"wikiTitle": COOLER, "category": "cooler"})
    assert_error(remove(studio, bearer(session.json()["token"])), 403, "upload_session_not_allowed")
    pat = token(studio)
    studio.live.user = PENDING_ALICE
    assert_error(remove(studio, pat), 403, "not_model_owner")
    assert_error(remove(studio, SERVICE), 403, "approval_pending")
    studio.live.user = WikiAuthUnavailable("timeout")
    assert_error(remove(studio, pat), 503, "auth_unavailable")
    settings.STUDIO_REQUIRE_AUTH = False
    assert_error(remove(studio, {}), 403, "not_model_owner")
    assert_serving(studio, two[1])


def test_bad_requests(studio, two):
    assert_error(remove(studio, ADMIN, "unknown"), 404, "model_not_found")
    assert_error(remove(studio, ADMIN, slot="radiator"), 404, "model_not_found")
    assert remove(studio, ADMIN, slot="fans").status_code == 422
    assert remove(studio, ADMIN, note="x" * 501).status_code == 422
    assert_serving(studio, two[1])


# --- admins -----------------------------------------------------------------------------------


@pytest.mark.parametrize("part_id", [CARD_ID, SEED_CASE])
def test_admin_deletes_an_official_model_without_any_submission(studio, settings, part_id):
    store = SubmissionStore(settings)
    title, version = item(studio, part_id)["wikiTitle"], store.catalog_version()
    assert not store.list_approved_for_catalog()
    result = removed(studio, ADMIN, part_id, note="라이선스")
    assert result["unlistedFromCatalog"] and result["previousRevisions"] == {"primary": None}
    assert_gone(studio, part_id, title)
    assert store.catalog_version() != version
    assert store.list_unlisted_slots() == {(part_id, "primary")}
    assert_error(remove(studio, ADMIN, part_id), 404, "model_not_found")


def test_publishing_again_lists_an_official_product(studio, settings):
    removed(studio, ADMIN, CARD_ID)
    sub = send(studio, ALICE, 1, CARD, "gpu")
    assert sub["status"] == "approved"
    assert_serving(studio, sub, CARD_ID)


def test_admin_deletes_a_community_version_of_an_official_model(studio, settings):
    first = own_card(studio, "Alice")
    removed(studio, ADMIN, CARD_ID)
    assert_gone(studio, CARD_ID, CARD)
    assert numbers(studio, CARD_ID) == [(1, False)]
    assert_error(rollback(studio, ALICE, 1, CARD_ID), 403, "not_model_owner")
    assert_error(rollback(studio, ADMIN, 7, CARD_ID), 404, "revision_not_found")
    assert rollback(studio, ADMIN, 1, CARD_ID).status_code == 200
    assert detail(studio, CARD_ID)["glbUrl"] == first["publishedGlbUrl"]
    assert SubmissionStore(settings).list_unlisted_slots() == set()


def test_history_under_another_id(studio, settings):
    """An official product added later, with an id of its own, does not surface when the model is deleted."""
    own_card(studio, "Alice")
    with closing(sqlite3.connect(settings.db_path)) as db, db:
        db.execute("UPDATE studio_model_revisions SET part_id='older-id'")
    studio.adapter.invalidate_cache()
    assert item(studio, CARD_ID)["glbUrl"] != SEED_GLB
    assert removed(studio, ADMIN, CARD_ID)["unlistedFromCatalog"]
    assert_gone(studio, CARD_ID, CARD)
    assert rollback(studio, ADMIN, 1, "older-id").status_code == 200
    assert item(studio, CARD_ID)["glbUrl"] != SEED_GLB


# --- other workers and concurrent changes -----------------------------------------------------


@pytest.mark.parametrize("headers", [ALICE, ADMIN])
def test_other_workers_notice(studio, settings, two, headers):
    other = SffwikiAdapter(settings, submission_store=SubmissionStore(settings))

    def listed():
        return COOLER_ID in {part.id for part in other.get_catalog().parts}

    assert listed()
    removed(studio, headers)
    assert not listed()
    assert rollback(studio, ADMIN, 1).status_code == 200
    assert listed()


def test_store_guards(settings, two):
    store = SubmissionStore(settings)
    with pytest.raises(ActiveRevisionChanged):
        store.unlist_model(COOLER_ID, ["primary"], actor_name="Alice", expected_active={"primary": 1},
                           suppress_fallback=True)
    assert store.get_active_revision(COOLER_ID).revision == 2 and not store.list_unlisted_slots()
    for note in ("a", "b"):
        store.unlist_model("x", ["primary", "radiator"], actor_name="admin", note=note, suppress_fallback=True)
    with closing(sqlite3.connect(settings.db_path)) as db:
        assert db.execute("SELECT part_id,asset_slot,actor,note FROM studio_unlisted_models ORDER BY 2").fetchall() == [
            ("x", "primary", "admin", "b"), ("x", "radiator", "admin", "b")]


def test_model_published_during_the_request_is_not_deleted(studio, monkeypatch, two):
    original, raced = SubmissionStore.unlist_model, []

    def unlist_after_rival(self, *args, **kwargs):
        if not raced:
            raced.append(send(studio, browser("alice"), 3))
        return original(self, *args, **kwargs)

    monkeypatch.setattr(SubmissionStore, "unlist_model", unlist_after_rival)
    assert remove(studio, browser("alice")).status_code == 409
    assert_serving(studio, raced[0])


# --- together with page deletion --------------------------------------------------------------


def test_page_deletion_in_progress(studio, settings, two, catalog_delete):
    assert catalog_delete("stage").status_code == 200
    for headers in (browser("alice"), ADMIN):
        assert remove(studio, headers).status_code == 409
    with pytest.raises(SubmissionConflict):
        SubmissionStore(settings).unlist_model(COOLER_ID, ["primary"], actor_name="admin")
    assert catalog_delete("restore").status_code == 200
    assert_serving(studio, two[1])
    removed(studio, browser("alice"))


def test_page_deletion_cannot_be_rolled_back_but_a_later_model_deletion_can(studio, two, catalog_delete):
    assert catalog_delete("stage").status_code == catalog_delete("commit").status_code == 200
    assert_error(remove(studio, ADMIN), 404, "model_not_found")
    assert_error(rollback(studio, ADMIN, 1), 404, "model_not_found")
    send(studio, browser("alice"), 3)
    removed(studio, browser("alice"))
    assert rollback(studio, ADMIN, 3).status_code == 200


def test_page_deletion_after_a_radiator_was_deleted(studio):
    sub = block(studio)
    radiator(studio, version=2)
    removed(studio, ALICE, PART, slot="radiator")
    assert delete_page(studio, sub, "stage").status_code == 200
    assert delete_page(studio, sub, "restore").status_code == 200
    assert item(studio, PART)["glbUrl"] and item(studio, PART)["radiatorGlbUrl"] is None

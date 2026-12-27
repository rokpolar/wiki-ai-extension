"""Models stay with their document, and with their owner, when the wiki page is moved or replaced."""
# ruff: noqa: F401, F811  (pytest fixtures imported from test_studio_tokens)

import json
import sqlite3
from contextlib import closing
from urllib.parse import unquote, urlencode

import pytest

from app.adapters.submissions import SubmissionStore
from app.adapters.wiki_auth import WikiAuthUnavailable
from app.adapters.wiki_identity import WikiLookupFailed, WikiPageIndex, fetch_titles
from fake_mediawiki import FakeMediaWiki
from test_model_submissions import ADMIN, API, QUEUE, auth_client, browser, pack, render_ready, scene, upload
from test_studio_revisions import (
    COOLER,
    COOLER_ID,
    approve,
    by_draft,
    by_render,
    by_upload,
    detail,
    history,
    numbers,
    rollback,
    send,
    shouty_pat,
)
from test_studio_tokens import (
    ALICE,
    BLOCKED_ALICE,
    PENDING_ALICE,
    SHOUTY_ALICE,
    Live,
    assert_error,
    settings,
    token,
)

NEW = "Renamed Cooler 2"
BOARD, BOARD_ID, NEW_BOARD = "ASUS ROG STRIX B850-I GAMING WIFI", "rog-b850i", "ASUS ROG STRIX B850-I V2"


@pytest.fixture
def rows():
    """Product titles the Filter database lists, by group; tests edit it like the wiki."""
    return {}


@pytest.fixture
def studio(settings, rows):
    def filter_get(url):
        group = unquote(url.rsplit("/", 1)[-1])
        return {"items": [{"page_title": title, "display": {"높이": "50mm"}} for title in rows.get(group, [])]}

    settings.SFFWIKI_FILTER_API_URL = "https://filter.example"
    client, auth = auth_client(settings, filter_get=filter_get, alice=ALICE, shouty=SHOUTY_ALICE,
                               pending=PENDING_ALICE, blocked=BLOCKED_ALICE, down=WikiAuthUnavailable("timeout"))
    with client:
        client.live = Live(auth)
        yield client


def refresh(client):
    """Let the catalog and page caches expire."""
    client.adapter.invalidate_cache(live=True)
    client.adapter.wiki_pages.expire()
    client.adapter.wiki_pages._retry_at = 0


def asset(client, title):
    return client.get(API + "/asset-by-page", params={"title": title}).json()


def resolve(client, title):
    return client.get(API + "/resolve-parts", params={"titles": title}).json()["resolved"].get(title, {}).get("id")


def verify(client, title, category="cooler"):
    return client.get(API + "/wiki/verify", params={"title": title, "category": category}).json()


def forget_page_ids(settings):
    """Turn submissions into records from before wikiPageId existed."""
    with closing(sqlite3.connect(settings.db_path)) as db, db:
        db.execute("UPDATE studio_model_submissions SET payload=json_remove(payload,'$.wikiPageId')")


def assert_follows(client, part_id, *titles, category="cooler"):
    glb = detail(client, part_id)["glbUrl"]
    available = client.get(API + "/available-models").json()["byWikiTitle"]
    ids = {model["id"] for model in available.values() if model["glbUrl"] == glb}
    assert ids == {part_id}
    for title in titles:
        found = asset(client, title)
        assert found["found"] and found["id"] == part_id and found["glbUrl"] == glb, title
        assert resolve(client, title) == part_id
        page = verify(client, title, category)
        assert page["exists"] and page["hasExistingModel"] and page["matchedId"] == part_id
        assert page["existingGlbUrl"] == glb


# --- moved pages ------------------------------------------------------------------------------


@pytest.mark.parametrize("legacy", [False, True])
@pytest.mark.parametrize("listed", [(), (NEW,), (COOLER, NEW)])
def test_model_follows_a_moved_page(studio, settings, rows, legacy, listed):
    first, second = send(studio, browser("alice"), 1), send(studio, browser("alice"), 2)
    assert first["wikiPageId"] == second["wikiPageId"] == studio.wiki.add(COOLER)
    if legacy:
        forget_page_ids(settings)
    studio.wiki.move(COOLER, NEW)
    rows["CPU쿨러"] = list(listed)
    refresh(studio)

    assert_follows(studio, COOLER_ID, COOLER, NEW)
    shown = detail(studio)
    assert shown["wikiTitle"] == shown["name"] == NEW and shown["wikiUrl"].endswith("/Renamed_Cooler_2")
    assert shown["owner"] == "Alice" and shown["glbUrl"] == second["publishedGlbUrl"]
    # The record of the new title is the same product, not a second one.
    parts = studio.get(API + "/catalog").json()["parts"]
    assert [p["id"] for p in parts if p["wikiTitle"] in (NEW, COOLER)] == [COOLER_ID]

    # Everybody else still needs a review under either title, on every path.
    for title in (NEW, COOLER):
        other = send(studio, browser("shouty"), 3 if title == NEW else 4, title)
        assert other["status"] == "pending" and other["submissionType"] == "update"
    # The owner keeps updating the same history.
    third = send(studio, browser("alice"), 5, NEW)
    assert third["status"] == "approved" and numbers(studio) == [(3, True), (2, False), (1, False)]
    assert send(studio, browser("alice"), 6)["status"] == "approved"
    assert_error(rollback(studio, browser("shouty"), 1), 403, "not_model_owner")
    assert rollback(studio, browser("alice"), 1).status_code == 200
    assert_follows(studio, COOLER_ID, COOLER, NEW)
    assert detail(studio)["glbUrl"] == first["publishedGlbUrl"]


@pytest.mark.parametrize("path,headers", [
    (by_upload, lambda c: browser("shouty")), (by_draft, lambda c: browser("shouty")), (by_render, shouty_pat)])
@pytest.mark.parametrize("cached", [False, True])
def test_no_takeover_right_after_a_move(studio, settings, rows, path, headers, cached):
    """A stale catalog that does not know about the move must not make the product look new."""
    owned = send(studio, browser("alice"), 1)
    detail(studio)
    studio.wiki.move(COOLER, NEW)
    rows["CPU쿨러"] = [NEW]
    if cached:
        # The product list is current but the page lookups are not.
        studio.adapter.invalidate_cache(live=True)
        studio.adapter.wiki_pages._retry_at = float("inf")
    sub = path(studio, settings, headers(studio), title=NEW)
    assert sub["status"] == "pending"
    refresh(studio)
    assert detail(studio)["glbUrl"] == owned["publishedGlbUrl"] and numbers(studio) == [(1, True)]
    approve(studio, sub)
    assert numbers(studio) == [(2, True), (1, False)]


def test_page_moved_twice(studio, settings):
    send(studio, browser("alice"), 1)
    forget_page_ids(settings)
    studio.wiki.move(COOLER, "Middle Name")
    studio.wiki.move("Middle Name", NEW)
    assert send(studio, browser("shouty"), 2, NEW)["status"] == "pending"  # before the caches catch up
    refresh(studio)
    assert_follows(studio, COOLER_ID, COOLER, "Middle Name", NEW)


def test_move_without_a_redirect_needs_the_page_id(studio, settings):
    send(studio, browser("alice"), 1)
    studio.wiki.move(COOLER, NEW, redirect=False)
    refresh(studio)
    assert_follows(studio, COOLER_ID, NEW)
    assert send(studio, browser("shouty"), 2, NEW)["status"] == "pending"
    # Older records have nothing that ties them to the new title.
    forget_page_ids(settings)
    refresh(studio)
    assert not asset(studio, NEW)["found"] and asset(studio, COOLER)["id"] == COOLER_ID


def test_seed_model_follows_a_moved_page(studio, rows):
    before = detail(studio, BOARD_ID)
    studio.wiki.move(BOARD, NEW_BOARD)
    # Before any cache refresh the redirect is found from the new title.
    assert asset(studio, NEW_BOARD)["id"] == resolve(studio, NEW_BOARD) == BOARD_ID
    rows["Motherboard"] = [NEW_BOARD]
    assert send(studio, browser("alice"), 1, NEW_BOARD, "mobo")["status"] == "pending"
    refresh(studio)
    assert_follows(studio, BOARD_ID, BOARD, NEW_BOARD, category="mobo")
    shown = detail(studio, BOARD_ID)
    assert shown["wikiTitle"] == NEW_BOARD and shown["glbUrl"] == before["glbUrl"]
    sub = send(studio, browser("alice"), 2, NEW_BOARD, "mobo")
    assert sub["status"] == "pending" and sub["partId"] == BOARD_ID
    approve(studio, sub)
    assert detail(studio, BOARD_ID)["glbUrl"] != before["glbUrl"] and numbers(studio, BOARD_ID) == [(1, True)]
    assert detail(studio, BOARD_ID)["name"] == NEW_BOARD


def test_variants_on_one_page_keep_their_names_after_a_move(studio):
    title, moved, part_id = "TeamGroup T-CREATE EXPERT DDR5", "TeamGroup T-CREATE EXPERT DDR5 2024", "tcreate-expert-black"
    before = detail(studio, part_id)
    studio.wiki.move(title, moved)
    refresh(studio)
    approve(studio, send(studio, browser("alice"), 1, moved, "ram", partId=part_id))
    after = detail(studio, part_id)
    assert after["glbUrl"] != before["glbUrl"] and after["name"] == before["name"]


def test_color_variants_keep_their_order_after_a_move(studio, rows):
    title, moved = "TeamGroup T-CREATE EXPERT DDR5", "TeamGroup T-CREATE EXPERT DDR5 2024"
    studio.wiki.move(title, moved)
    rows["DRAM"] = [moved]
    refresh(studio)
    for name in (title, moved, title + " Black"):
        assert asset(studio, name)["id"] == "tcreate-expert-black"
    assert asset(studio, title + " White")["id"] == "tcreate-expert-white"


# --- pages that are not the same document -----------------------------------------------------


def test_reused_title_is_a_different_product(studio, rows):
    owned = send(studio, browser("alice"), 1)
    studio.wiki.move(COOLER, NEW, redirect=False)
    studio.wiki.add(COOLER)
    rows["CPU쿨러"] = [COOLER, NEW]
    refresh(studio)
    assert_follows(studio, COOLER_ID, NEW)
    assert not asset(studio, COOLER)["found"] and resolve(studio, COOLER) not in (None, COOLER_ID)
    assert not verify(studio, COOLER)["hasExistingModel"]
    other = send(studio, browser("shouty"), 2)
    assert other["status"] == "approved" and other["submissionType"] == "new"
    assert detail(studio)["glbUrl"] == owned["publishedGlbUrl"]
    assert asset(studio, COOLER)["glbUrl"] == other["publishedGlbUrl"]


@pytest.mark.parametrize("session", ["alice", "shouty"])
def test_recreated_page_needs_a_decision(studio, session):
    owned = send(studio, browser("alice"), 1)
    studio.wiki.delete(COOLER)
    studio.wiki.add(COOLER)
    refresh(studio)
    assert not asset(studio, COOLER)["found"] and detail(studio)["glbUrl"] == owned["publishedGlbUrl"]
    sub = send(studio, browser(session), 2)
    assert sub["status"] == "pending"
    url = f"{QUEUE}/{sub['id']}/approve"
    conflict = assert_error(studio.post(url, headers=ADMIN), 409, "model_target_conflict")
    assert conflict["reason"] == "page_mismatch" and conflict["candidates"][0] == COOLER_ID
    assert_error(studio.post(url, headers=ADMIN, json={"targetPartId": BOARD_ID}), 422, "invalid_model_target")
    assert numbers(studio) == [(1, True)]
    done = studio.post(url, headers=ADMIN, json={"targetPartId": COOLER_ID})
    assert done.status_code == 200 and numbers(studio) == [(2, True), (1, False)]
    assert asset(studio, COOLER)["glbUrl"] == done.json()["publishedGlbUrl"]


def test_article_turned_into_a_redirect_is_not_a_move(studio):
    """Anybody can redirect one product to another; that must not transfer or merge models."""
    target = "Other Cooler"
    studio.wiki.add(target)
    send(studio, browser("alice"), 1)
    studio.wiki.turn_into_redirect(COOLER, target)
    refresh(studio)
    assert not asset(studio, target)["found"]
    for headers in (browser("alice"), browser("shouty")):
        assert send(studio, headers, 2 if headers == browser("alice") else 3, target)["status"] == "pending"


def test_redirect_older_than_its_target_is_not_a_former_title(studio, settings):
    send(studio, browser("alice"), 1)
    forget_page_ids(settings)
    studio.wiki.add("Other Cooler")  # newer than the article that now redirects to it
    studio.wiki.turn_into_redirect(COOLER, "Other Cooler")
    refresh(studio)
    assert send(studio, browser("alice"), 2, "Other Cooler")["status"] == "pending"


def test_section_redirect_and_loop(studio, settings):
    send(studio, browser("alice"), 1)
    forget_page_ids(settings)
    studio.wiki.add("Cooler Lineup")
    studio.wiki.turn_into_redirect(COOLER, "Cooler Lineup", fragment="Models")
    refresh(studio)
    assert not asset(studio, "Cooler Lineup")["found"] and asset(studio, COOLER)["id"] == COOLER_ID
    assert send(studio, browser("alice"), 2, "Cooler Lineup")["status"] == "pending"
    studio.wiki.turn_into_redirect("Cooler Lineup", COOLER)
    res = upload(studio, COOLER, "cooler", data=pack(scene("cooler")) + b"\0" * 12, headers=browser("alice"))
    assert_error(res, 503, "wiki_unavailable")


def test_two_models_on_one_page_need_a_decision(studio, settings):
    send(studio, browser("alice"), 1)
    rival = send(studio, browser("shouty"), 2, "Rival Cooler")
    forget_page_ids(settings)
    studio.wiki.delete(COOLER)
    studio.wiki.add(COOLER, to="Rival Cooler")
    refresh(studio)
    assert asset(studio, "Rival Cooler")["glbUrl"] == rival["publishedGlbUrl"]  # the native model wins
    assert detail(studio)["wikiTitle"] == COOLER
    for session, version in (("alice", 3), ("shouty", 4)):
        sub = send(studio, browser(session), version, "Rival Cooler")
        assert sub["status"] == "pending"
    conflict = assert_error(studio.post(f"{QUEUE}/{sub['id']}/approve", headers=ADMIN), 409, "model_target_conflict")
    assert {COOLER_ID, "rival-cooler"} <= set(conflict["candidates"])


def test_similar_spelling_is_not_the_same_page(studio):
    """Titles that differ only in punctuation compare equal in lookups but are separate documents."""
    send(studio, browser("alice"), 1, "Cooler X-1")
    studio.wiki.add("Cooler X1")
    for session, version in (("alice", 2), ("shouty", 3)):
        sub = send(studio, browser(session), version, "Cooler X1")
        assert sub["status"] == "pending"
    conflict = assert_error(studio.post(f"{QUEUE}/{sub['id']}/approve", headers=ADMIN), 409, "model_target_conflict")
    assert conflict["reason"] == "similar_title"
    fresh = next(key for key in conflict["candidates"] if key != "cooler-x-1")
    done = studio.post(f"{QUEUE}/{sub['id']}/approve", headers=ADMIN, json={"targetPartId": fresh}).json()
    assert asset(studio, "Cooler X1")["glbUrl"] == done["publishedGlbUrl"]
    assert asset(studio, "Cooler X-1")["id"] == "cooler-x-1"


# --- outages ----------------------------------------------------------------------------------


def test_outage_never_publishes(studio):
    owned = send(studio, browser("alice"), 1)
    waiting = send(studio, browser("shouty"), 2)
    studio.wiki.down = True
    for title in (COOLER, "Never Seen Cooler"):
        for headers in (browser("alice"), browser("shouty")):
            res = upload(studio, title, "cooler", data=pack(scene("cooler")) + b"\0" * 12, headers=headers)
            assert_error(res, 503, "wiki_unavailable")
    assert_error(studio.post(f"{QUEUE}/{waiting['id']}/approve", headers=ADMIN), 503, "wiki_unavailable")
    # An administrator's automatic approval waits as well.
    res = upload(studio, "Never Seen Cooler", "cooler", headers=ADMIN, autoApprove="true")
    assert res.status_code == 201 and res.json()["status"] == "pending"
    # The catalog keeps serving, and an unanswered question is not "no model".
    assert detail(studio)["glbUrl"] == owned["publishedGlbUrl"]
    known, unknown = verify(studio, COOLER), verify(studio, "Never Seen Cooler")
    assert not known["exists"] and known["hasExistingModel"] and known["matchedId"] == COOLER_ID
    assert not unknown["exists"] and unknown["reason"]
    job = studio.post(API + "/render", headers=ADMIN, json={
        "title": "Never Seen Cooler", "category": "cooler", "wait": False,
        "shapes": [{"kind": "box", "name": "body", "center": [0, 0, 0], "size": [9, 9, 9]}]}).json()
    assert job["existing_model"]["wikiUnavailable"] and "suggestedSubmissionType" not in job["existing_model"]


def test_outage_between_the_check_and_the_approval(studio, monkeypatch):
    original = SubmissionStore.create_submission

    def create_then_fail(self, *args, **kwargs):
        studio.wiki.down = True
        return original(self, *args, **kwargs)

    monkeypatch.setattr(SubmissionStore, "create_submission", create_then_fail)
    assert send(studio, browser("alice"), 1)["status"] == "pending"


def test_move_between_the_check_and_the_approval(studio, monkeypatch):
    """The page of another member's model takes over the title while the request is running."""
    owned = send(studio, browser("alice"), 1)
    original = SubmissionStore.create_submission

    def create_then_move(self, *args, **kwargs):
        studio.wiki.delete("Second Cooler")
        studio.wiki.move(COOLER, "Second Cooler")
        return original(self, *args, **kwargs)

    monkeypatch.setattr(SubmissionStore, "create_submission", create_then_move)
    assert send(studio, browser("shouty"), 2, "Second Cooler")["status"] == "pending"
    refresh(studio)
    assert detail(studio)["glbUrl"] == owned["publishedGlbUrl"]


@pytest.mark.parametrize("payload", [None, [], {}, {"error": {"code": "maxlag"}}, {"query": {"pages": {}}},
                                     {"query": {"pages": [{"ns": 0, "title": COOLER}]}}])
def test_malformed_answers_are_failures(payload):
    with pytest.raises(WikiLookupFailed):
        fetch_titles(lambda **params: payload, [COOLER])


# --- lookups ----------------------------------------------------------------------------------


def test_page_index_batches_caches_and_backs_off():
    now = [0.0]
    wiki = FakeMediaWiki([f"쿨러 {n}" for n in range(120)])
    index = WikiPageIndex(lambda **params: wiki.get("https://wiki.example/api.php?" + urlencode(params)),
                          ttl=300, max_stale=1000, clock=lambda: now[0])
    titles = [f"쿨러 {n}" for n in range(120)]
    assert len(index.titles(titles)) == 120
    batches = len(wiki.queries)
    assert 3 <= batches <= 5
    index.titles(titles)
    assert len(wiki.queries) == batches

    now[0], wiki.down = 400, True
    assert len(index.titles(titles)) == 120  # stale, after a single failed request
    index.titles(titles)
    assert len(wiki.queries) == batches + 1
    now[0] = 1100
    assert index.titles(titles) == {}  # too old to serve
    now[0], wiki.down = 1200, False
    assert len(index.titles(titles)) == 120


def test_submission_payload_without_page_id_still_loads(studio, settings):
    sub = send(studio, browser("alice"), 1)
    forget_page_ids(settings)
    record = SubmissionStore(settings).get_submission(sub["id"])
    assert record.wikiPageId is None and "wikiPageId" in json.loads(record.model_dump_json())
    assert history(studio)["activeRevision"] == 1

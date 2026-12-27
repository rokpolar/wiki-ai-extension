"""AIO radiators: a second model of the same cooler, with its own revisions, owner checks, and rollback."""
# ruff: noqa: F401, F811  (pytest fixtures imported from other test modules)

import sqlite3
from contextlib import closing
from pathlib import Path
from urllib.parse import unquote

import pytest

from app.adapters.submissions import SubmissionStore
from app.adapters.wiki_auth import WikiUser
from app.domain.glb_validator import validate_glb_bytes
from test_model_submissions import ADMIN, API, QUEUE, auth_client, browser, pack, scene, upload
from test_studio_revisions import (
    SERVICE,
    approve,
    by_draft,
    by_render,
    by_upload,
    detail,
    rollback,
    send,
)
from test_studio_tokens import assert_error, settings, studio

MODELS = Path(__file__).resolve().parents[2] / "public" / "models"
TITLE, PART = "Brand New AIO", "brand-new-aio"
SEED = "cm-atmos-240"
ALICE, OTHER = browser("alice"), browser("shouty")


def radiator(client, headers=ALICE, version=1, title=TITLE, **fields):
    return send(client, headers, version, title, "aio_rad", **fields)


def block(client, headers=ALICE, version=1, title=TITLE, **fields):
    return send(client, headers, version, title, "aio", **fields)


def catalog(client, title=TITLE):
    return [p for p in client.get(API + "/catalog").json()["parts"] if p["wikiTitle"] == title]


def seed_aio(client):
    return next(p for p in client.get(API + "/catalog").json()["parts"] if p["id"] == SEED)


def revisions(client, slot, part_id=PART):
    res = client.get(f"{API}/models/{part_id}/revisions", params={"slot": slot})
    assert res.status_code == 200, res.text
    body = res.json()
    assert {rev["assetSlot"] for rev in body["revisions"]} <= {slot}
    assert body["activeRevision"] == next((r["revision"] for r in body["revisions"] if r["active"]), None)
    return [(rev["revision"], rev["active"]) for rev in body["revisions"]]


# --- validation -------------------------------------------------------------------------------


@pytest.mark.parametrize("name", [
    "EK-Nucleus-CR240-White-Rad-82267970.glb", "Atmos240-Black-Rad.glb", "Atmos240-White-Rad.glb",
    "KrakenCore240-Rad.glb"])
def test_real_radiators_are_accepted(name):
    result = validate_glb_bytes((MODELS / name).read_bytes(), "aio_rad")
    assert result.eligibleForSubmission and not [c for c in result.checks if c.severity == "fail"]
    assert result.metrics.mountInterface == "rad.240.v1"
    assert {c.id for c in result.checks if c.severity == "warn"} <= {"materials", "opposing-faces"}  # double-sided EK parts


@pytest.mark.parametrize("interface,ok", [
    *((f"rad.{size}.v1", True) for size in (120, 140, 240, 280, 360, 420)), ("cooler.cpu.v1", False)])
def test_radiator_interfaces(interface, ok):
    doc = scene("aio_rad")
    doc["nodes"][1]["extras"]["mountInterface"] = interface
    assert validate_glb_bytes(pack(doc), "aio_rad").eligibleForSubmission is ok


def test_waterblock_dimensions_are_not_compared(studio):
    title = seed_aio(studio)["wikiTitle"]
    res = studio.post(API + "/validate", headers=ALICE, data=dict(category="aio_rad", wikiTitle=title),
                      files={"file": ("rad.glb", pack(scene("aio_rad")), "model/gltf-binary")})
    assert res.status_code == 200, res.text
    assert "db-dims" not in {c["id"] for c in res.json()["validation"]["checks"] if c["severity"] != "pass"}


# --- publishing both halves -------------------------------------------------------------------


def test_waterblock_then_radiator(studio):
    first = block(studio)
    before, = catalog(studio)
    second = radiator(studio, version=2)
    assert first["status"] == second["status"] == "approved"
    after, = catalog(studio)
    assert after["id"] == PART and after["radiatorGlbUrl"] == second["publishedGlbUrl"]
    assert after["specs"].pop("radiatorSizeMm") == 240
    before["specs"].pop("radiatorSizeMm")
    assert {**after, "radiatorGlbUrl": None} == before  # nothing else about the waterblock moved
    assert after["glbUrl"] == first["publishedGlbUrl"] and after["mountInterface"] == "cooler.cpu.v1"
    for url in (after["glbUrl"], after["radiatorGlbUrl"]):
        assert studio.get(url).status_code == 200

    shown = detail(studio, PART)
    assert (shown["category"], shown["owner"], shown["latestSubmissionId"]) == ("aio", "Alice", first["id"])
    assert shown["glbUrl"] == first["publishedGlbUrl"] and shown["radiatorGlbUrl"] == second["publishedGlbUrl"]
    assert [shown[k] for k in ("activeRevision", "revisionCount", "radiatorActiveRevision", "radiatorRevisionCount")
            ] == [1, 1, 1, 1]
    assert revisions(studio, "primary") == revisions(studio, "radiator") == [(1, True)]


def test_radiator_then_waterblock(studio):
    second = radiator(studio)
    alone, = catalog(studio)
    assert alone["id"] == PART and alone["glbUrl"] is None and alone["category"] == "cooler"
    assert alone["radiatorGlbUrl"] == second["publishedGlbUrl"] and alone["mountInterface"] == "cooler.cpu.v1"
    assert alone["specs"]["coolerStyle"] == "aio" and alone["specs"]["radiatorSizeMm"] == 240
    assert alone["specs"]["heightMm"] is None  # the radiator's bounds are not the waterblock's
    shown = detail(studio, PART)
    assert shown["category"] == "aio" and shown["owner"] == "Alice" and shown["latestSubmissionId"] == second["id"]
    assert shown["activeRevision"] is None and shown["radiatorActiveRevision"] == 1

    first = block(studio, version=2)
    both, = catalog(studio)
    assert first["status"] == "approved" and both["id"] == PART
    assert both["glbUrl"] == first["publishedGlbUrl"] and both["previewUrl"] == first["publishedPreviewUrl"]
    assert both["radiatorGlbUrl"] == second["publishedGlbUrl"] and both["mountInterface"] == "cooler.cpu.v1"
    assert both["specs"]["heightMm"] == 47


# A community-only cooler: neither half is in the seed, so only the wiki title ties them together.
EK, EK_ID = "EK-Nucleus AIO CR240 Lux D-RGB White", "ek-nucleus-aio-cr240-lux-d-rgb-white"
EK_RADIATOR = MODELS / "EK-Nucleus-CR240-White-Rad-82267970.glb"


@pytest.fixture(params=[False, True], ids=["no-wiki-row", "wiki-row"])
def ek(request, settings):
    """A studio whose wiki has the EK page and a redirect to it, with or without a product database row."""
    def filter_get(url):
        listed = request.param and unquote(url).endswith("/CPU쿨러")
        return {"items": [{"page_title": EK, "display": {"높이": "61.6mm", "라디에이터크기": "240mm"}}] if listed else []}

    settings.SFFWIKI_FILTER_API_URL = "https://filter.example"
    client, _ = auth_client(settings, filter_get=filter_get, alice=WikiUser(True, "Alice", 1, ("*", "user")))
    with client:
        client.wiki.add(EK)
        client.wiki.add("EK CR240 Lux White", to=EK)
        yield client


def send_ek(client, category, title=EK):
    data = EK_RADIATOR.read_bytes() if category == "aio_rad" else None
    res = upload(client, title, category, data=data, headers=ALICE)
    assert res.status_code == 201, res.text
    return res.json()


def nucleus(client):
    return {p["id"]: p for p in client.get(API + "/catalog").json()["parts"] if "nucleus" in p["id"]}


@pytest.mark.parametrize("order", [("aio", "aio_rad"), ("aio_rad", "aio")])
@pytest.mark.parametrize("title", [EK, EK.replace(" ", "_"), "EK CR240 Lux White"], ids=["same", "underscores", "redirect"])
def test_community_aio_halves_are_linked_in_either_order(ek, order, title):
    subs = {order[0]: send_ek(ek, order[0]), order[1]: send_ek(ek, order[1], title)}
    assert [sub["status"] for sub in subs.values()] == ["approved", "approved"]
    parts = nucleus(ek)
    assert list(parts) == [EK_ID]
    part = parts[EK_ID]
    assert part["wikiTitle"] == EK and part["mountInterface"] == "cooler.cpu.v1"
    assert part["glbUrl"] == subs["aio"]["publishedGlbUrl"]
    assert part["radiatorGlbUrl"] == subs["aio_rad"]["publishedGlbUrl"]
    assert part["specs"]["coolerStyle"] == "aio" and part["specs"]["radiatorSizeMm"] == 240


@pytest.mark.parametrize("order", [("aio", "aio_rad"), ("aio_rad", "aio")])
def test_another_colour_is_another_product(ek, order):
    send_ek(ek, order[0])
    send_ek(ek, order[1], EK.replace("White", "Black"))
    parts = nucleus(ek)
    assert set(parts) == {EK_ID, EK_ID.replace("white", "black")}
    assert all(bool(part["glbUrl"]) != bool(part["radiatorGlbUrl"]) for part in parts.values())


def test_a_similar_title_waits_for_a_review(ek):
    """The wiki does not tie this spelling to the page, so the radiator is not attached on a guess."""
    send_ek(ek, "aio")
    assert send_ek(ek, "aio_rad", "EK Nucleus AIO CR240 Lux D RGB White")["status"] == "pending"
    assert nucleus(ek)[EK_ID]["radiatorGlbUrl"] is None


def test_updates_stay_in_their_slot(studio):
    block(studio)
    radiator(studio, version=2)
    newer = radiator(studio, version=3)
    assert newer["status"] == "approved"
    assert revisions(studio, "primary") == [(1, True)] and revisions(studio, "radiator") == [(2, True), (1, False)]
    latest = block(studio, version=4)
    part, = catalog(studio)
    assert part["glbUrl"] == latest["publishedGlbUrl"] and part["radiatorGlbUrl"] == newer["publishedGlbUrl"]
    assert revisions(studio, "primary") == [(2, True), (1, False)]


def test_radiator_of_a_seed_aio(studio):
    before = seed_aio(studio)
    title = before["wikiTitle"]
    sub = radiator(studio, title=title)
    assert sub["status"] == "pending"
    assert seed_aio(studio) == before
    approve(studio, sub)
    after = seed_aio(studio)
    assert after["radiatorGlbUrl"].endswith(".glb") and after["radiatorGlbUrl"] != before["radiatorGlbUrl"]
    assert {**after, "radiatorGlbUrl": before["radiatorGlbUrl"]} == before
    shown = detail(studio, SEED)
    assert shown["source"] == "seed" and shown["activeRevision"] is None and shown["radiatorActiveRevision"] == 1
    # The new radiator belongs to its author from now on, the seed waterblock still to nobody.
    assert radiator(studio, version=2, title=title)["status"] == "approved"
    assert block(studio, version=3, title=title)["status"] == "pending"


def test_radiator_of_a_waterblock_approved_before_revisions(studio, settings):
    first = block(studio)
    with closing(sqlite3.connect(settings.db_path)) as db, db:
        db.execute("DELETE FROM studio_model_revisions")
    second = radiator(studio, version=2)
    part, = catalog(studio)
    assert second["status"] == "approved"
    assert (part["glbUrl"], part["radiatorGlbUrl"]) == (first["publishedGlbUrl"], second["publishedGlbUrl"])
    assert detail(studio, PART)["radiatorRevisionCount"] == 1
    third = block(studio, version=3)
    part, = catalog(studio)
    assert (part["glbUrl"], part["radiatorGlbUrl"]) == (third["publishedGlbUrl"], second["publishedGlbUrl"])


def test_existing_model_is_the_radiator(studio):
    """The upload form for a radiator must not offer the waterblock as the model being replaced."""
    def verify(category):
        return studio.get(API + "/wiki/verify", params={"title": TITLE, "category": category}).json()

    first = block(studio)
    assert verify("aio")["existingGlbUrl"] == first["publishedGlbUrl"]
    assert not verify("aio_rad")["hasExistingModel"] and verify("aio_rad")["existingGlbUrl"] is None
    second = radiator(studio, version=2)
    assert verify("aio_rad")["existingGlbUrl"] == second["publishedGlbUrl"]
    assert verify("aio")["existingGlbUrl"] == first["publishedGlbUrl"]


# --- ownership --------------------------------------------------------------------------------


@pytest.mark.parametrize("path", [by_upload, by_draft, by_render])
@pytest.mark.parametrize("first,second", [("aio", "aio_rad"), ("aio_rad", "aio")])
def test_other_half_needs_the_owner_or_a_review(studio, settings, path, first, second):
    mine = send(studio, ALICE, 1, TITLE, first)
    sub = path(studio, settings, SERVICE if path is by_render else OTHER, title=TITLE, category=second)
    if path is by_render:
        assert sub["status"] == "approved"  # Alice through the bot
        return
    key = {"aio": "glbUrl", "aio_rad": "radiatorGlbUrl"}
    part, = catalog(studio)
    assert sub["status"] == "pending" and part[key[second]] is None
    approve(studio, sub)
    part, = catalog(studio)
    assert part[key[first]] == mine["publishedGlbUrl"] and part[key[second]]


def test_each_half_belongs_to_its_author(studio):
    block(studio)
    approve(studio, radiator(studio, OTHER, 2))
    assert radiator(studio, ALICE, 3)["status"] == "pending"
    assert radiator(studio, OTHER, 4)["status"] == "approved"
    assert block(studio, OTHER, 5)["status"] == "pending"
    assert block(studio, ALICE, 6)["status"] == "approved"


# --- rollback ---------------------------------------------------------------------------------


@pytest.mark.parametrize("slot,other", [("radiator", "primary"), ("primary", "radiator")])
def test_rollback_is_per_slot(studio, slot, other):
    make = {"primary": block, "radiator": radiator}
    key = {"primary": "glbUrl", "radiator": "radiatorGlbUrl"}
    old = make[slot](studio, version=1)
    make[slot](studio, version=2)
    make[other](studio, version=3)
    make[other](studio, version=4)
    before, = catalog(studio)
    res = rollback(studio, ALICE, 1, PART, assetSlot=slot)
    assert res.status_code == 200, res.text
    assert res.json()["revision"]["assetSlot"] == slot and res.json()["revision"]["rolledBackFrom"] == 1
    after, = catalog(studio)
    assert after[key[slot]] == old["publishedGlbUrl"] and after[key[other]] == before[key[other]]
    assert revisions(studio, slot) == [(3, True), (2, False), (1, False)]
    assert revisions(studio, other) == [(2, True), (1, False)]


def test_rollback_checks_the_slot_owner(studio):
    block(studio)
    approve(studio, radiator(studio, OTHER, 2))
    radiator(studio, OTHER, 3)
    assert_error(rollback(studio, ALICE, 1, PART, assetSlot="radiator"), 403, "not_model_owner")
    assert rollback(studio, OTHER, 1, PART, assetSlot="radiator").status_code == 200
    assert rollback(studio, ADMIN, 9, PART, assetSlot="radiator").status_code == 404
    assert rollback(studio, ADMIN, 1, PART, assetSlot="fans").status_code == 422
    assert studio.get(f"{API}/models/{PART}/revisions", params={"slot": "fans"}).status_code == 422


# --- concurrency ------------------------------------------------------------------------------


@pytest.mark.parametrize("rival,status", [(ALICE, "approved"), (OTHER, "pending")])
def test_other_half_published_during_the_request(studio, monkeypatch, rival, status):
    original, raced = SubmissionStore.approve_submission, []

    def approve_after_rival(self, submission_id, *args, **kwargs):
        if not raced:
            raced.append(None)
            raced.append(block(studio, rival, 1))
        return original(self, submission_id, *args, **kwargs)

    monkeypatch.setattr(SubmissionStore, "approve_submission", approve_after_rival)
    late = radiator(studio, version=2)
    assert raced[1]["status"] == "approved" and late["status"] == status
    assert revisions(studio, "primary") == [(1, True)]
    assert revisions(studio, "radiator") == ([(1, True)] if status == "approved" else [])


# --- upload sessions --------------------------------------------------------------------------


def test_upload_session_for_a_radiator(studio):
    studio.wiki.add(TITLE)
    res = studio.post(API + "/upload-sessions", headers=SERVICE, json={"wikiTitle": TITLE, "category": "aio_rad"})
    assert res.status_code in (200, 201), res.text
    headers = {"Authorization": f"Bearer {res.json()['token']}"}
    assert_error(upload(studio, TITLE, "aio", headers=headers), 403, "upload_session_mismatch")
    sub = upload(studio, TITLE, "aio_rad", headers=headers)
    assert sub.status_code == 201 and sub.json()["status"] == "approved", sub.text
    assert catalog(studio)[0]["radiatorGlbUrl"] == sub.json()["publishedGlbUrl"]


# --- catalog deletion -------------------------------------------------------------------------


def delete(client, sub, phase, headers=SERVICE):
    return client.post(f"{API}/models/{PART}/catalog-deletion", headers=headers, json=dict(
        operationId="a" * 32, wikiTitle=TITLE, expectedRevision=1, pageId=sub["wikiPageId"], phase=phase))


@pytest.mark.parametrize("phase", ["restore", "commit"])
def test_deletion_covers_both_halves(studio, phase):
    sub = block(studio)
    radiator(studio, version=2)
    radiator(studio, version=3)
    before = catalog(studio)
    assert delete(studio, sub, "stage").status_code == 200
    assert not catalog(studio)
    assert revisions(studio, "primary") == [(1, False)]
    assert revisions(studio, "radiator") == [(2, False), (1, False)]
    assert delete(studio, sub, phase).status_code == 200
    assert catalog(studio) == (before if phase == "restore" else [])
    if phase == "restore":
        assert revisions(studio, "radiator") == [(2, True), (1, False)]


def test_deletion_needs_the_radiator_owner_too(studio):
    sub = block(studio)
    approve(studio, radiator(studio, OTHER, 2))
    before = catalog(studio)
    assert delete(studio, sub, "stage").status_code == 403
    assert catalog(studio) == before
    assert delete(studio, sub, "stage", ADMIN).status_code == 200 and not catalog(studio)


def test_deletion_of_a_radiator_only_part_is_refused(studio):
    sub = radiator(studio)
    before = catalog(studio)
    assert delete(studio, sub, "stage", ADMIN).status_code in (404, 409)
    assert catalog(studio) == before


# --- database upgrade -------------------------------------------------------------------------

# The tables as they were created before radiators had their own history.
OLD_SCHEMA = """
    CREATE TABLE studio_model_revisions (
        id TEXT PRIMARY KEY, part_id TEXT NOT NULL, revision INTEGER NOT NULL,
        submission_id TEXT NOT NULL, wiki_title TEXT NOT NULL, category TEXT NOT NULL,
        author TEXT NOT NULL, wiki_user_id INTEGER, published_glb_url TEXT NOT NULL,
        published_preview_url TEXT, sha256 TEXT NOT NULL, created_at TEXT NOT NULL,
        active INTEGER NOT NULL DEFAULT 0, rolled_back_from INTEGER,
        note TEXT NOT NULL DEFAULT '', UNIQUE(part_id, revision)
    );
    CREATE UNIQUE INDEX active_revision ON studio_model_revisions (part_id) WHERE active=1;
    CREATE TABLE studio_catalog_deletions (
        operation_id TEXT PRIMARY KEY, part_id TEXT NOT NULL, revision INTEGER NOT NULL,
        page_id INTEGER NOT NULL, actor TEXT NOT NULL, created_at TEXT NOT NULL,
        state TEXT NOT NULL CHECK (state IN ('staged','committed','restored'))
    );
    CREATE UNIQUE INDEX pending_catalog_deletion ON studio_catalog_deletions(part_id) WHERE state='staged';
    CREATE UNIQUE INDEX pending_page_deletion ON studio_catalog_deletions(page_id) WHERE state='staged';
"""
OLD_COLUMNS = {
    "studio_model_revisions": "rowid,id,part_id,revision,submission_id,wiki_title,category,author,wiki_user_id,"
                              "published_glb_url,published_preview_url,sha256,created_at,active,rolled_back_from,note",
    "studio_catalog_deletions": "rowid,operation_id,part_id,revision,page_id,actor,created_at,state",
}


def dump(db):
    return {table: db.execute(f"SELECT {names} FROM {table} ORDER BY rowid").fetchall()
            for table, names in OLD_COLUMNS.items()}


@pytest.fixture
def old_database(studio, settings):
    """A database in the old format with real history, a rowid gap, and finished and open deletions."""
    block(studio)
    block(studio, version=2)
    assert rollback(studio, ALICE, 1, PART).status_code == 200
    send(studio, ALICE, 3, "Brand New Cooler")
    with closing(sqlite3.connect(settings.db_path)) as db, db:
        db.execute("UPDATE studio_model_revisions SET rowid=rowid+40 WHERE part_id='brand-new-cooler'")
        db.executemany("INSERT INTO studio_catalog_deletions VALUES (?,?,?,?,'Alice','2026-01-01',?,NULL)", [
            ("a" * 32, "gone", 1, 901, "committed"), ("b" * 32, "leaving", 2, 902, "staged")])
        rows = dump(db)
        for table in OLD_COLUMNS:
            db.execute(f"DROP TABLE {table}")
        db.executescript(OLD_SCHEMA)
        for table, names in OLD_COLUMNS.items():
            marks = ",".join("?" * len(names.split(",")))
            db.executemany(f"INSERT INTO {table} ({names}) VALUES ({marks})", rows[table])
        assert dump(db) == rows and len(rows["studio_model_revisions"]) == 4
    return rows


def assert_upgraded(settings, rows):
    with closing(sqlite3.connect(settings.db_path)) as db:
        assert dump(db) == rows
        assert db.execute("SELECT DISTINCT asset_slot FROM studio_model_revisions").fetchall() == [("primary",)]
        assert db.execute("SELECT DISTINCT radiator_revision FROM studio_catalog_deletions").fetchall() == [(None,)]
        assert not db.execute("SELECT 1 FROM sqlite_master WHERE name LIKE '%_new'").fetchall()
        assert db.execute("PRAGMA integrity_check").fetchall() == [("ok",)]
        with pytest.raises(sqlite3.IntegrityError):  # still one active revision per slot
            db.execute("UPDATE studio_model_revisions SET active=1")


def test_old_database_is_upgraded_without_loss(studio, settings, old_database):
    store = SubmissionStore(settings)
    assert [(r.revision, r.active, r.assetSlot, r.rolledBackFrom) for r in store.list_revisions(PART)] == [
        (3, True, "primary", 1), (2, False, "primary", None), (1, False, "primary", None)]
    assert_upgraded(settings, old_database)
    SubmissionStore(settings).list_all_revisions()  # opening it again changes nothing
    assert_upgraded(settings, old_database)

    sub = radiator(studio, version=5)
    assert sub["status"] == "approved"
    assert revisions(studio, "radiator") == [(1, True)]
    assert revisions(studio, "primary") == [(3, True), (2, False), (1, False)]


def test_concurrent_upgrades(settings, old_database):
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(4) as pool:  # one store per server process
        results = list(pool.map(lambda _: len(SubmissionStore(settings).list_all_revisions()), range(4)))
    assert results == [4] * 4
    assert_upgraded(settings, old_database)


def test_failed_upgrade_leaves_the_old_tables(settings, old_database, monkeypatch):
    from app.adapters import submissions

    monkeypatch.setattr(submissions, "_REVISIONS_TABLE", submissions._REVISIONS_TABLE.replace(
        "asset_slot TEXT NOT NULL DEFAULT 'primary'", "asset_slot TEXT NOT NULL"))
    with pytest.raises(sqlite3.IntegrityError):
        SubmissionStore(settings).list_all_revisions()
    with closing(sqlite3.connect(settings.db_path)) as db:
        assert dump(db) == old_database
        assert "asset_slot" not in [row[1] for row in db.execute("PRAGMA table_info(studio_model_revisions)")]
    monkeypatch.undo()
    SubmissionStore(settings).list_all_revisions()
    assert_upgraded(settings, old_database)

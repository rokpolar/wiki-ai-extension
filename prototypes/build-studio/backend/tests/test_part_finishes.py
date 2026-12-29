"""Official colorways on parts: GLB extras, PUT /models/{part_id}/finishes, wiki colors, and saved builds."""
# ruff: noqa: F401, F811  (pytest fixtures imported from other test modules)

import json
import sqlite3
from contextlib import closing

import pytest
from pydantic import ValidationError

from app.adapters.case_appearance import extract_part_finishes_from_color_text
from app.adapters.sffwiki_adapter import SffwikiAdapter, load_seed
from app.adapters.sffwiki_parser import parse_sffwiki_group_payload
from app.adapters.storage import RedisBuildStore, SqliteBuildStore
from app.config import StudioSettings
from app.domain.glb_validator import validate_glb_bytes
from app.domain.models import FanSlotOverride, SavedBuildPayload, normalize_case_finishes
from test_aio_radiators import ALICE, OTHER
from test_model_submissions import ADMIN, API, pack, scene
from test_studio_api import build_payload, client
from test_studio_revisions import detail
from test_studio_tokens import assert_error, settings, studio

FINISHES = [
    {"label": "chromax.black", "id": "chromax-black", "albedoHex": "#303136", "metalness": 0.08, "roughness": 0.53},
    {"label": "Classic Brown", "albedoHex": "#d8bc97", "secondaryHex": "#754632"},
]
FIXED = [{"role": "pads", "hex": "#252427", "materialMatch": ["SFF_Case_Fixed_Rubber"]}]


def part_glb(category, finishes=None, fixed_parts=None):
    doc = scene(category)
    extras = next(n for n in doc["nodes"] if n.get("name") == "mate_primary")["extras"]
    if finishes is not None:
        extras["finishes"] = finishes
    if fixed_parts is not None:
        extras["fixedParts"] = fixed_parts
    return pack(doc)


def publish(client, title, category, **extras):
    res = client.post(
        API + "/submissions", headers=ALICE,
        data={"category": category, "wikiTitle": title, "autoApprove": "true"},
        files={"file": ("part.glb", part_glb(category, **extras), "model/gltf-binary")},
    )
    assert res.status_code == 201, res.text
    assert res.json()["status"] == "approved"


def catalog_part(client, part_id):
    return next(p for p in client.get(API + "/catalog").json()["parts"] if p["id"] == part_id)


def ids(finishes):
    return [f["id"] if isinstance(f, dict) else f.id for f in finishes]


# --- GLB validation ---------------------------------------------------------------------------


@pytest.mark.parametrize("category", ["fan_top", "fan_rear", "cooler", "aio", "aio_rad", "gpu", "ram", "psu", "mobo"])
def test_part_glb_finishes_are_extracted(category):
    result = validate_glb_bytes(part_glb(category, FINISHES, FIXED), category)
    assert next(c for c in result.checks if c.id == "finishes").severity == "pass"
    assert ids(result.metrics.finishes) == ["chromax-black", "classic-brown"]
    assert result.metrics.fixedParts[0].role == "pads"


@pytest.mark.parametrize("category", ["fan_top", "cooler"])
def test_malformed_part_finishes_fail_and_absent_ones_add_no_check(category):
    bad = validate_glb_bytes(part_glb(category, [{"label": "Bad", "albedoHex": "white"}]), category)
    assert next(c for c in bad.checks if c.id == "finishes").severity == "fail"
    assert bad.eligibleForSubmission is False
    plain = validate_glb_bytes(part_glb(category), category)
    assert all(c.id != "finishes" for c in plain.checks)


# --- catalog and PUT /models/{part_id}/finishes -----------------------------------------------


@pytest.mark.parametrize("category", ["fan_top", "cooler"])
def test_owner_sets_and_clears_part_finishes(studio, category):
    publish(studio, "Palette Part", category, finishes=FINISHES, fixed_parts=FIXED)
    part_id = "palette-part"
    entry = catalog_part(studio, part_id)
    assert (ids(entry["finishes"]), entry["defaultFinish"], entry["appearanceSource"]) == (
        ["chromax-black", "classic-brown"], "chromax-black", "model")
    asset = studio.get(API + "/asset-by-page", params={"title": "Palette Part"}).json()
    assert ids(asset["finishes"]) == ids(entry["finishes"]) and asset["fixedParts"][0]["role"] == "pads"

    url = f"{API}/models/{part_id}/finishes"
    body = {"finishes": [{"label": "Arctic White", "albedoHex": "#e6e8ea"}]}
    assert_error(studio.put(url, headers=OTHER, json=body), 403, "not_model_owner")
    res = studio.put(url, headers=ALICE, json=body)
    assert res.status_code == 200, res.text
    assert (res.json()["defaultFinish"], res.json()["source"]) == ("arctic-white", "model")
    assert ids(catalog_part(studio, part_id)["finishes"]) == ["arctic-white"]
    assert ids(detail(studio, part_id)["finishes"]) == ["arctic-white"]

    cleared = studio.put(url, headers=ALICE, json={"clear": True})
    assert cleared.status_code == 200, cleared.text
    assert ids(catalog_part(studio, part_id)["finishes"]) == ["chromax-black", "classic-brown"]


def test_admin_overrides_a_seed_part_and_clears_back(studio):
    url = f"{API}/models/nf-a12x25-brown/finishes"
    before = catalog_part(studio, "nf-a12x25-brown")
    assert studio.put(url, headers=ADMIN, json={"finishes": FINISHES[:1]}).status_code == 200
    assert ids(catalog_part(studio, "nf-a12x25-brown")["finishes"]) == ["chromax-black"]
    cleared = studio.put(url, headers=ADMIN, json={"clear": True}).json()
    assert (cleared["defaultFinish"], cleared["source"]) == ("classic-brown", "seed")
    assert catalog_part(studio, "nf-a12x25-brown") == before


def test_clearing_a_part_without_finishes_reports_the_default(studio):
    publish(studio, "Plain Fan", "fan_top")
    res = studio.put(f"{API}/models/plain-fan/finishes", headers=ALICE, json={"clear": True})
    assert res.status_code == 200, res.text
    assert (res.json()["finishes"], res.json()["defaultFinish"]) == ([], "default")


def test_radiator_palette_is_used_until_the_waterblock_has_one(studio):
    publish(studio, "Palette AIO", "aio_rad", finishes=FINISHES[1:])
    assert ids(catalog_part(studio, "palette-aio")["finishes"]) == ["classic-brown"]
    publish(studio, "Palette AIO", "aio", finishes=FINISHES[:1])
    assert ids(catalog_part(studio, "palette-aio")["finishes"]) == ["chromax-black"]


def test_waterblock_palette_keeps_the_radiators_fixed_parts(studio):
    radiator_pad = {**FIXED[0], "materialMatch": ["SFF_Rad_Pad"]}
    publish(studio, "Fixed AIO", "aio", finishes=FINISHES[:1], fixed_parts=FIXED)
    publish(studio, "Fixed AIO", "aio_rad", finishes=FINISHES[1:], fixed_parts=[*FIXED, radiator_pad])
    entry = catalog_part(studio, "fixed-aio")
    assert ids(entry["finishes"]) == ["chromax-black"]
    assert [f["materialMatch"] for f in entry["fixedParts"]] == [["SFF_Case_Fixed_Rubber"], ["SFF_Rad_Pad"]]


def test_radiator_only_aio_belongs_to_the_radiator_owner_until_a_waterblock_exists(studio):
    publish(studio, "Split AIO", "aio_rad")
    url, body = f"{API}/models/split-aio/finishes", {"finishes": FINISHES}
    assert_error(studio.put(url, headers=OTHER, json=body), 403, "not_model_owner")
    res = studio.put(url, headers=ALICE, json=body)
    assert res.status_code == 200, res.text
    # Somebody else's waterblock takes over the authority.
    res = studio.post(API + "/submissions", headers=OTHER, data={"category": "aio", "wikiTitle": "Split AIO"},
                      files={"file": ("part.glb", part_glb("aio"), "model/gltf-binary")})
    assert res.status_code == 201, res.text
    approved = studio.post(f"{API}/submissions/{res.json()['id']}/approve", headers=ADMIN)
    assert approved.status_code == 200, approved.text
    assert_error(studio.put(url, headers=ALICE, json=body), 403, "not_model_owner")
    assert studio.put(url, headers=OTHER, json=body).status_code == 200


def test_default_finish_id_is_reserved_for_the_native_look():
    native = {"label": "Default", "albedoHex": "#111111"}
    assert ids(normalize_case_finishes([native, FINISHES[0]])) == ["default", "chromax-black"]
    with pytest.raises(ValueError, match="reserved"):
        normalize_case_finishes([FINISHES[0], native])


def test_seed_part_finishes_are_valid():
    parts = [p for p in load_seed()["parts"] if p.get("finishes")]
    assert len(parts) == 13
    for part in parts:
        assert [f.model_dump(exclude_none=True) for f in normalize_case_finishes(part["finishes"])] == part["finishes"]
        assert part["defaultFinish"] == part["finishes"][0]["id"]


# --- wiki colors ------------------------------------------------------------------------------


@pytest.mark.parametrize("text,name,expected", [
    ("블랙, 화이트", "", ["black", "white"]),
    ("블랙, 화이트", "Some Cooler White", ["white", "black"]),
    ("Black, White, Silver", "AXP90 Silver", ["silver", "black", "white"]),
    ("브라운, 블랙", "NF-A12x25 chromax.black", ["black", "brown"]),
    ("블랙, 브라운", "NF-A12x25 (Classic Brown)", ["brown", "black"]),
    ("코퍼, 블랙, 화이트", "AXP90-X47", ["copper", "black", "white"]),
    ("블랙 / 화이트 / 코퍼", "AXP90-X47 Full Copper", ["copper", "black", "white"]),
    ("그레이, 블랙", "T30-120", ["grey", "black"]),
    ("블랙, 화이트", "Red Devil", ["black", "white"]),
    ("블랙, Black", "", []),
    ("블랙 (화이트 LED)", "", []),
    ("블랙 (화이트 LED), 화이트", "", ["black", "white"]),
    ("블랙/실버 투톤", "", []),
    ("Black/White 2-tone", "", []),
    ("2톤 (블랙, 화이트, 실버)", "", []),
    ("Black/White 2-tone, Black, White", "", ["black", "white"]),
    ("Black frame / White blades", "", []),
    ("블랙 프레임, 화이트 블레이드", "", []),
    ("Black, White (LED only)", "", []),
    ("Black, White (RGB)", "", []),
    ("블랙, 화이트 (ARGB)", "", []),
    ("Black, White lighting", "", []),
    ("Black, White RGB LED", "", []),
    ("블랙, 화이트 RGB 조명", "", []),
    ("Black, White, Red RGB LED", "", ["black", "white"]),
    ("Colored, Blackout", "", []),
    ("", "Black", []),
])
def test_part_finishes_from_color_text(text, name, expected):
    finishes = extract_part_finishes_from_color_text(text, name)
    assert ids(finishes) == expected
    if finishes:
        normalize_case_finishes(finishes)


def test_live_part_colors_fill_only_parts_without_calibrated_finishes(tmp_path, monkeypatch):
    def rows(template):
        if template != "Fan":
            return []
        return [{"title": title, "fields": {"제조사": "Brand", "팬 크기": "120mm", "색상": color}} for title, color in (
            ("Noctua NF-A12x25 PWM", "블랙, 화이트"), ("Brand Breeze White", "블랙, 화이트"),
            ("Brand Mono", "블랙"))]

    parsed = parse_sffwiki_group_payload("Fan", rows("Fan"))
    assert [rec["colorText"] for rec in parsed] == ["블랙, 화이트", "블랙, 화이트", "블랙"]
    adapter = SffwikiAdapter(StudioSettings(
        _env_file=None, STUDIO_DB_PATH=str(tmp_path / "b.db"), SFFWIKI_FILTER_API_URL="https://filter.example"))
    monkeypatch.setattr(adapter, "_fetch_one", lambda base, t: (parse_sffwiki_group_payload(t, rows(t)), True))
    parts = {p.name: p for p in adapter.get_catalog().parts}
    live = parts["Brand Breeze White"]
    assert (ids(live.finishes), live.defaultFinish, live.appearanceSource) == (
        ["white", "black"], "white", "wiki-rules")
    assert parts["Brand Mono"].finishes == [] and parts["Brand Mono"].defaultFinish is None
    seed = next(p for p in parts.values() if p.id == "nf-a12x25-brown")
    assert (seed.finishes[0].id, seed.appearanceSource) == ("classic-brown", "seed")


# --- saved builds -----------------------------------------------------------------------------


def test_fan_slot_finish_id():
    assert FanSlotOverride(finishId="  chromax-black ").finishId == "chromax-black"
    assert FanSlotOverride(finishId="  ").finishId is None
    assert FanSlotOverride(finishId=None).finishId is None
    for bad in ("Bad Id", "-x", "a" * 49, 3):
        with pytest.raises(ValidationError):
            FanSlotOverride(finishId=bad)


def test_part_finishes_validation():
    def finishes(value):
        return SavedBuildPayload.model_validate(build_payload(partFinishes=value)).partFinishes

    assert finishes({"cooler": " white ", "fan_top": "a" * 48}) == {"cooler": "white", "fan_top": "a" * 48}
    for bad in ({"case": "white"}, {"cooler": ""}, {"cooler": "a" * 49}, {"cooler": "Not Ok"}, {"cooler": None},
                {f"k{i}": "white" for i in range(17)}):
        with pytest.raises(ValidationError):
            finishes(bad)


def test_finishes_persist_with_a_saved_build(client):
    slots = {"socket_fan_top_1": {"partId": "nf-a12x15-slim", "finishId": "white"},
             "socket_fan_rear_1": {"direction": "intake"}}
    res = client.post("/api/studio/builds", json=build_payload(
        partFinishes={"cooler": "white", "fan_top": "classic-brown"},
        studioConfig={"mountOptions": {"fanSlots": slots}}))
    assert res.status_code == 201, res.text
    payload = client.get(f"/api/studio/builds/{res.json()['id']}").json()["payload"]
    assert payload["partFinishes"] == {"cooler": "white", "fan_top": "classic-brown"}
    assert payload["studioConfig"]["mountOptions"]["fanSlots"] == slots


def test_blank_fan_slot_finish_is_not_stored(client):
    slots = {"socket_fan_top_1": {"partId": None, "finishId": ""}, "socket_fan_rear_1": {"finishId": None}}
    res = client.post("/api/studio/builds", json=build_payload(studioConfig={"mountOptions": {"fanSlots": slots}}))
    assert res.status_code == 201, res.text
    assert res.json()["payload"]["studioConfig"]["mountOptions"]["fanSlots"] == {"socket_fan_top_1": {"partId": None}}


LEGACY_FINISHES = {"cooler": "White", "gpu": "Matte Black", "psu": "화이트", "ram": 3, "fan": "white"}


def test_legacy_part_finishes_stay_readable_but_cannot_be_saved(client, tmp_path):
    assert client.post("/api/studio/builds", json=build_payload(partFinishes=LEGACY_FINISHES)).status_code == 422
    path = tmp_path / "legacy.db"
    store = SqliteBuildStore(str(path))
    build_id = store.create(SavedBuildPayload.model_validate(build_payload())).id
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("UPDATE studio_builds SET payload = ?", (json.dumps(build_payload(partFinishes=LEGACY_FINISHES)),))
    record = store.get(build_id)
    assert record is not None and record.payload.partFinishes == {"cooler": "white", "gpu": "matte-black"}
    assert [b.id for b in store.list_builds()[0]] == [build_id]

    raw = json.dumps({**record.model_dump(mode="json"), "payload": build_payload(partFinishes=LEGACY_FINISHES)})
    decoded = RedisBuildStore(None)._decode(raw)
    assert decoded is not None and decoded.payload.partFinishes == record.payload.partFinishes


def test_valid_stored_finish_ids_round_trip_verbatim(tmp_path):
    finishes = {"cooler": "white-", "fan_top": "gold_"}
    store = SqliteBuildStore(str(tmp_path / "b.db"))
    build_id = store.create(SavedBuildPayload.model_validate(build_payload(partFinishes=finishes))).id
    record = store.get(build_id)
    assert record is not None and record.payload.partFinishes == finishes

"""Data-driven custom and two-tone case finishes (GLB extras + PUT /models/{part_id}/finishes)."""
# ruff: noqa: F401, F811  (pytest fixtures imported from other test modules)

import pytest

from app.adapters.model_jobs import Design
from app.domain.glb_validator import validate_glb_bytes
from app.domain.models import derive_mount_interface, normalize_case_finishes
from test_aio_radiators import ALICE, OTHER, block, radiator
from test_model_submissions import ADMIN, API, browser, pack, scene
from test_studio_revisions import CARD_ID, SERVICE, detail
from test_studio_tokens import PENDING_ALICE, assert_error, bearer, settings, studio, token

SEED_CASE = "lp-p8"

TWO_TONE_FINISHES = [
    {
        "label": "Snow White",
        "albedoHex": "#f4f5f7",
        "secondaryHex": "#e6e9ef",
        "metalness": 0.25,
        "roughness": 0.42,
    },
    {
        "label": "Panda",
        "albedoHex": "#f2f3f5",
        "secondaryHex": "#1c2026",
        "swatchHex": "#f2f3f5",
        "metalness": 0.28,
        "roughness": 0.45,
        "isTwoTone": True,
    },
    {
        "label": "Matcha",
        "albedoHex": "#a3b593",
        "secondaryHex": "#202428",
        "metalness": 0.26,
        "roughness": 0.44,
    },
]

FIXED_PARTS = [
    {"role": "feet", "label": "Rubber Feet", "hex": "#181a1f", "materialMatch": ["SFF_Case_Fixed_Feet"]},
]


def case_glb(*, finishes=None, fixed_parts=None):
    doc = scene("case")
    mate = next(n for n in doc["nodes"] if n.get("name") == "mate_primary")
    if finishes is not None:
        mate["extras"]["finishes"] = finishes
    if fixed_parts is not None:
        mate["extras"]["fixedParts"] = fixed_parts
    return pack(doc)


def upload_case(client, headers, title="Custom Color Case", *, finishes=None, fixed_parts=None):
    res = client.post(
        API + "/submissions",
        headers=headers,
        data={"category": "case", "wikiTitle": title, "autoApprove": "true"},
        files={"file": ("case.glb", case_glb(finishes=finishes, fixed_parts=fixed_parts), "model/gltf-binary")},
    )
    assert res.status_code == 201, res.text
    return res.json()


def catalog_case(client, part_id):
    catalog = client.get(API + "/catalog").json()
    return next((c for c in catalog["cases"] if c["id"] == part_id), None)


# --- GLB validator & Design -------------------------------------------------------------------


def test_glb_validator_extracts_valid_custom_finishes_and_fixed_parts():
    result = validate_glb_bytes(case_glb(finishes=TWO_TONE_FINISHES, fixed_parts=FIXED_PARTS), "case")
    assert result.eligibleForSubmission is True
    check = next(c for c in result.checks if c.id == "finishes")
    assert check.severity == "pass"
    assert [f.id for f in result.metrics.finishes] == ["snow-white", "panda", "matcha"]
    assert result.metrics.finishes[1].isTwoTone is True
    assert result.metrics.finishes[2].isTwoTone is True  # auto-inferred from secondaryHex != albedoHex
    assert len(result.metrics.fixedParts) == 1
    assert result.metrics.fixedParts[0].role == "feet"


@pytest.mark.parametrize(
    "bad_finishes",
    [
        [],
        [{"label": "Bad Hex", "albedoHex": "white"}],
        [{"id": "dup", "label": "A", "albedoHex": "#ffffff"}, {"id": "dup", "label": "B", "albedoHex": "#111111"}],
        [{"label": "OOB", "albedoHex": "#ffffff", "metalness": 1.5}],
    ],
)
def test_glb_validator_rejects_malformed_finishes(bad_finishes):
    result = validate_glb_bytes(case_glb(finishes=bad_finishes), "case")
    assert result.eligibleForSubmission is False
    check = next(c for c in result.checks if c.id == "finishes")
    assert check.severity == "fail"


def test_design_accepts_partial_finishes_for_cases_and_parts():
    design = Design(
        title="Test Case",
        category="case",
        finishes=[{"label": "Snow White", "albedoHex": "#f4f5f7"}],
        fixed_parts=FIXED_PARTS,
        shapes=[{"kind": "box", "name": "body", "center": [0, 50, 0], "size": [100, 100, 100]}],
    )
    assert design.finishes is not None and design.finishes[0].id == "snow-white"
    assert design.finishes[0].secondaryHex == "#f4f5f7"

    part = Design(
        title="Test GPU",
        category="gpu",
        finishes=[{"label": "White", "albedoHex": "#ffffff"}],
        shapes=[{"kind": "box", "name": "body", "center": [0, 0, 0], "size": [100, 20, 100]}],
    )
    assert part.finishes is not None and part.finishes[0].id == "white"


# --- End-to-end GLB extras & PUT /models/{part_id}/finishes -----------------------------------


def test_glb_embedded_finishes_appear_in_catalog_and_model_detail(studio):
    sub = upload_case(studio, ALICE, title="Palette Case", finishes=TWO_TONE_FINISHES, fixed_parts=FIXED_PARTS)
    assert sub["status"] == "approved"
    part_id = "palette-case"

    entry = catalog_case(studio, part_id)
    assert entry is not None
    assert entry["appearanceSource"] == "model"
    assert entry["defaultFinish"] == "snow-white"
    assert [f["label"] for f in entry["finishes"]] == ["Snow White", "Panda", "Matcha"]
    assert entry["fixedParts"][0]["role"] == "feet"

    asset = studio.get(API + "/asset-by-page", params={"title": "Palette Case"}).json()
    assert asset["found"] is True
    assert [f["id"] for f in asset["finishes"]] == ["snow-white", "panda", "matcha"]

    info = detail(studio, part_id)
    assert [f["id"] for f in info["finishes"]] == ["snow-white", "panda", "matcha"]
    assert info["fixedParts"][0]["role"] == "feet"


@pytest.mark.parametrize("caller", [lambda c: browser("alice"), token, lambda c: SERVICE])
def test_put_model_finishes_owner_updates_immediately_and_clears(studio, caller):
    sub = upload_case(studio, ALICE, title="Live Finish Case", finishes=TWO_TONE_FINISHES[:2])
    assert sub["status"] == "approved"
    part_id = "live-finish-case"

    new_palette = [
        {"label": "Black Cherry", "albedoHex": "#7a1b2d", "secondaryHex": "#14161a"},
        {"label": "Taro Milk", "albedoHex": "#b5a6cc", "secondaryHex": "#202228"},
    ]
    res = studio.put(
        f"{API}/models/{part_id}/finishes",
        headers=caller(studio),
        json={"finishes": new_palette, "fixedParts": FIXED_PARTS},
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["partId"] == part_id
    assert body["source"] == "model"
    assert body["defaultFinish"] == "black-cherry"
    assert [f["label"] for f in body["finishes"]] == ["Black Cherry", "Taro Milk"]

    # Immediately reflected in catalog and model detail without restart
    entry = catalog_case(studio, part_id)
    assert [f["id"] for f in entry["finishes"]] == ["black-cherry", "taro-milk"]
    assert detail(studio, part_id)["finishes"][0]["id"] == "black-cherry"

    # Clear override -> falls back to GLB-embedded finishes
    cleared = studio.put(f"{API}/models/{part_id}/finishes", headers=caller(studio), json={"clear": True})
    assert cleared.status_code == 200, cleared.text
    assert [f["id"] for f in cleared.json()["finishes"]] == ["snow-white", "panda"]
    assert [f["id"] for f in catalog_case(studio, part_id)["finishes"]] == ["snow-white", "panda"]


def test_put_model_finishes_permissions_and_validation(studio):
    sub = upload_case(studio, ALICE, title="Owned Case")
    assert sub["status"] == "approved"
    part_id = "owned-case"
    payload = {"finishes": [{"label": "Pitch Black", "albedoHex": "#1c1f24"}]}

    # Unauthenticated, non-owner, read-only token, upload session, missing model
    assert_error(studio.put(f"{API}/models/{part_id}/finishes", headers=browser("nobody"), json=payload), 401, "login_required")
    assert_error(studio.put(f"{API}/models/{part_id}/finishes", headers=OTHER, json=payload), 403, "not_model_owner")
    read_tok = token(studio, "models:read")
    assert_error(studio.put(f"{API}/models/{part_id}/finishes", headers=read_tok, json=payload), 403, "insufficient_scope")
    upl = studio.post(API + "/upload-sessions", headers=SERVICE, json={"wikiTitle": "Owned Case", "category": "case"})
    assert_error(studio.put(f"{API}/models/{part_id}/finishes", headers=bearer(upl.json()["token"]), json=payload), 403, "upload_session_not_allowed")
    part_res = studio.put(f"{API}/models/{CARD_ID}/finishes", headers=ADMIN, json=payload)
    assert part_res.status_code == 200 and part_res.json()["defaultFinish"] == "pitch-black"
    assert_error(studio.put(f"{API}/models/does-not-exist/finishes", headers=ADMIN, json=payload), 404, "model_not_found")
    assert studio.put(f"{API}/models/{part_id}/finishes", headers=ALICE, json={"finishes": []}).status_code == 422

    # Pending user via service token
    studio.live.user = PENDING_ALICE
    assert_error(studio.put(f"{API}/models/{part_id}/finishes", headers=SERVICE, json=payload), 403, "approval_pending")

    # Admin can update a seed case and clear back to seed finishes
    seed_before = [f["id"] for f in catalog_case(studio, SEED_CASE)["finishes"]]
    res = studio.put(f"{API}/models/{SEED_CASE}/finishes", headers=ADMIN, json=payload)
    assert res.status_code == 200, res.text
    assert [f["id"] for f in catalog_case(studio, SEED_CASE)["finishes"]] == ["pitch-black"]
    assert studio.put(f"{API}/models/{SEED_CASE}/finishes", headers=ADMIN, json={"clear": True}).status_code == 200
    assert [f["id"] for f in catalog_case(studio, SEED_CASE)["finishes"]] == seed_before


def test_aio_360_model_detail_reports_radiator_mount_interface(studio):
    title = "Titan 360 AIO"
    block_sub = studio.post(
        API + "/submissions",
        headers=ALICE,
        data={"category": "aio", "wikiTitle": title, "autoApprove": "true"},
        files={"file": ("block.glb", pack(scene("aio")), "model/gltf-binary")},
    )
    assert block_sub.status_code == 201, block_sub.text

    rad_doc = scene("aio_rad")
    mate = next(n for n in rad_doc["nodes"] if n.get("name") == "mate_primary")
    mate["extras"]["mountInterface"] = "rad.360.v1"
    rad_sub = studio.post(
        API + "/submissions",
        headers=ALICE,
        data={"category": "aio_rad", "wikiTitle": title, "autoApprove": "true"},
        files={"file": ("rad.glb", pack(rad_doc), "model/gltf-binary")},
    )
    assert rad_sub.status_code == 201, rad_sub.text

    info = detail(studio, "titan-360-aio")
    assert info["mountInterface"] == "cooler.cpu.v1"
    assert info["radiatorMountInterface"] == "rad.360.v1"


def test_finishes_keep_the_secondary_surface():
    finish = {"label": "Panda", "albedoHex": "#f2f3f5", "secondaryMetalness": 0.1, "secondaryRoughness": 0.9}
    kept, shared = normalize_case_finishes([finish, {"label": "Snow", "albedoHex": "#f4f5f7"}])
    assert (kept.secondaryMetalness, kept.secondaryRoughness) == (0.1, 0.9)
    assert (shared.secondaryMetalness, shared.secondaryRoughness) == (None, None)
    with pytest.raises(ValueError, match="secondaryRoughness"):
        normalize_case_finishes([{**finish, "secondaryRoughness": 2}])


@pytest.mark.parametrize("size,interface", [
    (80, "fan.80.v1"), (92, "fan.92.v1"), (120, "fan.120.v1"), (140, "fan.140.v1"), (180, "fan.180.v1"),
    (None, "fan.120.v1"),
])
def test_fan_interface_follows_its_size(size, interface):
    assert derive_mount_interface("fan_top", None, size) == interface

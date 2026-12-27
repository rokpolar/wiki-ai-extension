"""Lofts, perforation patterns and chassis layout, from the render request to the exported GLB."""

from itertools import pairwise
import json
import math
import os
from pathlib import Path
import shutil
import struct
from types import SimpleNamespace
import zlib

from pydantic import ValidationError
import pytest

from app.adapters.model_jobs import Design, enqueue, process
from app.adapters.sffwiki_adapter import SffwikiAdapter
from app.config import StudioSettings
from app.domain.glb_validator import validate_glb_bytes
from test_model_submissions import ADMIN, API, RENDER_PAYLOAD, auth_client

SQUARE = [[-10, -10], [10, -10], [10, 10], [-10, 10]]
BOX = {"kind": "box", "name": "body", "center": [0, 0, 0], "size": [100, 40, 200]}


def loft(*sections, **over):
    return {"kind": "loft", "name": "skin", "center": [0, 0, 0],
            "sections": [{"y_mm": y, "profile": profile} for y, profile in sections], **over}


def design(*shapes, **over):
    return Design.model_validate({"title": "X", "category": "gpu", "shapes": list(shapes), **over})


# ---------- validation
def test_loft_accepts_and_normalizes_sections():
    closed = [*SQUARE, SQUARE[0]]
    shape = design(loft((-5, SQUARE), (0, closed), (30.5, SQUARE), bevel=1, repeat=2, step=[50, 0, 0])).shapes[0]
    assert shape.size == (1, 1, 1)
    assert [len(section.profile) for section in shape.sections] == [4, 4, 4]


@pytest.mark.parametrize("shape, message", [
    (loft((0, SQUARE), (10, SQUARE[:3])), "same number of vertices"),
    (loft((0, SQUARE), (10, SQUARE[::-1])), "same direction"),
    (loft((0, SQUARE), (0, SQUARE)), "strictly increasing"),
    (loft((0, SQUARE), (10, SQUARE), (5, SQUARE)), "strictly increasing"),
    (loft((-1500, SQUARE), (1500, SQUARE)), "span at most 2000"),
    (loft((0, SQUARE), (2001, SQUARE)), "less than or equal to 2000"),
    (loft((0, SQUARE), (10, [[0, 0], [10, 10], [10, 0], [0, 10]])), "section 1 profile"),
    (loft((0, SQUARE), (10, [[-10, 0], [10, 20], [10, 0], [-10, 21]])), "must not self-intersect"),
    (loft((0, SQUARE), (10, [[0, 0], [1, 0]])), "at least 3 items"),
    (loft((0, SQUARE)), "at least 2 items"),
    (loft(), "at least 2 items"),
    ({"kind": "loft", "name": "skin", "center": [0, 0, 0]}, "requires sections"),
    ({**BOX, "sections": loft((0, SQUARE), (10, SQUARE))["sections"]}, "only allowed on loft"),
    ({**loft((0, SQUARE), (10, SQUARE)), "kind": "marker"}, "only allowed on loft"),
])
def test_loft_rejects_unusable_sections(shape, message):
    with pytest.raises(ValidationError, match=message):
        design(BOX, shape)


@pytest.mark.parametrize("fields", [
    {"perf_pattern": "hex"}, {"perf_pattern": "hex", "perf_open_ratio": 0.94},
    {"perf_pattern": "round", "perf_pitch_mm": 1, "perf_open_ratio": 0.9},
    {"perf_pattern": "slot", "perf_pitch_mm": 50, "perf_open_ratio": 0.06}, {"perf_pattern": None},
])
def test_perforation_accepts(fields):
    assert design({**BOX, **fields}).shapes[0].perf_pattern == fields["perf_pattern"]


@pytest.mark.parametrize("fields, message", [
    ({"perf_pitch_mm": 4}, "require perf_pattern"),
    ({"perf_open_ratio": 0.5}, "require perf_pattern"),
    ({"perf_pattern": "star"}, "'hex', 'round' or 'slot'"),
    ({"perf_pattern": "hex", "perf_pitch_mm": 0.9}, "greater than or equal to 1"),
    ({"perf_pattern": "hex", "perf_pitch_mm": 51}, "less than or equal to 50"),
    ({"perf_pattern": "hex", "perf_open_ratio": 0.05}, "greater than 0.05"),
    ({"perf_pattern": "hex", "perf_open_ratio": 0.95}, "less than 0.95"),
    ({"perf_pattern": "round", "perf_open_ratio": 0.92}, "at most 0.9"),
    ({"perf_pattern": "slot", "perf_open_ratio": 0.92}, "at most 0.9"),
    ({"perf_pattern": "hex", "operation": "subtract", "target": "body"}, "additive mesh"),
    ({"perf_pattern": "hex", "kind": "marker"}, "additive mesh"),
])
def test_perforation_rejects(fields, message):
    with pytest.raises(ValidationError, match=message):
        design(BOX, {**BOX, "name": "panel", **fields})


def test_chassis_layout_is_optional_and_closed():
    assert design(BOX).chassis_layout is None
    assert design(BOX, chassis_layout="sandwich").chassis_layout == "sandwich"
    with pytest.raises(ValidationError, match="'direct' or 'sandwich'"):
        design(BOX, chassis_layout="diagonal")


def test_render_endpoint_queues_the_new_fields(tmp_path):
    settings = StudioSettings(
        _env_file=None, STUDIO_DB_PATH=str(tmp_path / "s.db"), STUDIO_JOBS_DIR=tmp_path / "jobs",
        STUDIO_SUBMISSIONS_DIR=str(tmp_path / "uploads"), STUDIO_ADMIN_TOKEN="test-token")
    mesh = {**BOX, "name": "mesh", "perf_pattern": "slot", "perf_pitch_mm": 6, "perf_open_ratio": 0.5}
    body = {**RENDER_PAYLOAD, "shapes": [loft((0, SQUARE), (10, SQUARE)), mesh], "chassis_layout": "sandwich"}
    client, _ = auth_client(settings)
    with client:
        response = client.post(API + "/render", headers=ADMIN, json=body)
        assert response.status_code == 200, response.text
        assert client.post(API + "/render", headers=ADMIN, json={**body, "chassis_layout": "x"}).status_code == 422
    queued = json.loads((settings.STUDIO_JOBS_DIR / response.json()["job_id"] / "design.json").read_text())
    assert queued["chassis_layout"] == "sandwich"
    assert queued["shapes"][0]["sections"][1] == {"y_mm": 10, "profile": SQUARE}
    assert {key: queued["shapes"][1][key] for key in mesh} == mesh


# ---------- Blender
def find_blender():
    mac = "/Applications/Blender.app/Contents/MacOS/Blender"
    return os.getenv("BLENDER") or shutil.which("blender") or (mac if Path(mac).is_file() else None)


def panel(part, role, travel):
    return {"extras": {"part": part, "label": role, "panelRole": role, "travelSpace": "gltf", "travel": travel}}


def arc(depth):
    """A shallow curved sheet, 3 mm thick, bulging ``depth`` mm toward -X."""
    outer = [[-depth * math.cos(math.radians(a)), 80 * math.sin(math.radians(a))] for a in range(-90, 91, 15)]
    return outer + [[x + 3, z] for x, z in reversed(outer)]


FIXED = panel(1, "fixed", [0, 0, 0])
MESH = {"kind": "box", "material": "SFF_Perf_Mesh", "color": "c03020"}
CASE = {
    "title": "Zephyr Quill Nine", "category": "case", "chassis_layout": "sandwich",
    "shapes": [
        {"kind": "box", "name": "floor", "center": [0, 2, 0], "size": [140, 4, 170], **FIXED},
        loft((0, arc(4)), (60, arc(16)), (120, arc(8)), name="left_skin", center=[-70, 4, 0], bevel=0.5,
             material="SFF_Case_Primary", **panel(2, "left", [-140, 0, 0])),
        {"kind": "box", "name": "skin_window", "center": [-80, 64, -55], "size": [60, 20, 26],
         "operation": "subtract", "target": "left_skin"},
        {**MESH, "name": "right_mesh", "center": [70, 64, 0], "size": [1, 120, 160], "perf_pattern": "hex",
         "perf_pitch_mm": 8, "perf_open_ratio": 0.6, **panel(3, "right", [140, 0, 0])},
        loft((-10, SQUARE), (10, SQUARE), name="mesh_cut", center=[70, 64, 0], operation="subtract",
             target="right_mesh"),
        {**MESH, "name": "top_mesh", "center": [0, 124, -50], "size": [120, 1, 40], "perf_pattern": "round",
         "bevel": 0.2, "repeat": 2, "step": [0, 0, 100], **panel(4, "top", [0, 100, 0])},
        {**MESH, "name": "front_mesh", "center": [0, 64, 80], "size": [120, 100, 1], "perf_pattern": "slot",
         "perf_pitch_mm": 5, "perf_open_ratio": 0.3, **panel(5, "front", [0, 0, 100])},
        {"kind": "marker", "name": "socket_mobo_itx", "center": [20, 60, 0],
         "extras": {"mountInterface": "mobo.atx_family.v1"}},
        {"kind": "marker", "name": "socket_gpu_riser", "center": [-20, 60, 0],
         "extras": {"mountInterface": "pcie.x16.v1"}},
    ],
}


def png_rgba(data):
    """Rows of an 8-bit RGBA PNG, top first."""
    chunks, at = {}, 8
    while at < len(data):
        size, kind = struct.unpack_from(">I4s", data, at)
        chunks[kind] = chunks.get(kind, b"") + data[at + 8:at + 8 + size]
        at += size + 12
    width, height, depth, color = struct.unpack_from(">IIBB", chunks[b"IHDR"])
    assert (depth, color) == (8, 6)
    raw, stride, rows, last = zlib.decompress(chunks[b"IDAT"]), width * 4, [], bytes(width * 4)
    for y in range(height):
        kind, line = raw[y * (stride + 1)], bytearray(raw[y * (stride + 1) + 1:(y + 1) * (stride + 1)])
        for i in range(stride):
            a, b, c = line[i - 4] if i > 3 else 0, last[i], last[i - 4] if i > 3 else 0
            nearest = min((abs(b - c), 0, a), (abs(a - c), 1, b), (abs(a + b - 2 * c), 2, c))[2]
            line[i] = (line[i] + (0, a, b, (a + b) // 2, nearest)[kind]) & 255
        rows.append([tuple(line[i:i + 4]) for i in range(0, stride, 4)])
        last = line
    return rows


class Glb:
    def __init__(self, data):
        size, = struct.unpack_from("<I", data, 12)
        self.doc, self.bin = json.loads(data[20:20 + size]), data[28 + size:]

    def view(self, index):
        view = self.doc["bufferViews"][index]
        return self.bin[view.get("byteOffset", 0):][:view["byteLength"]]

    def accessor(self, index):
        acc = self.doc["accessors"][index]
        code, width = {5126: ("f", 4), 5125: ("I", 4), 5123: ("H", 2)}[acc["componentType"]]
        n = {"SCALAR": 1, "VEC2": 2, "VEC3": 3}[acc["type"]]
        data = self.view(acc["bufferView"])[acc.get("byteOffset", 0):][:acc["count"] * n * width]
        return list(struct.iter_unpack(f"<{n}{code}", data))

    def node(self, name):
        return next(node for node in self.doc["nodes"] if node.get("name") == name)

    def primitive(self, name):
        primitive, = self.doc["meshes"][self.node(name)["mesh"]]["primitives"]
        return primitive, self.doc["materials"][primitive["material"]]

    def attribute(self, name, key):
        return self.accessor(self.primitive(name)[0]["attributes"][key])

    def tile(self, name):
        texture = self.doc["textures"][self.primitive(name)[1]["pbrMetallicRoughness"]["baseColorTexture"]["index"]]
        return png_rgba(self.view(self.doc["images"][texture["source"]]["bufferView"]))


@pytest.fixture(scope="module")
def rendered(tmp_path_factory):
    blender = find_blender()
    if not blender:
        pytest.skip("Blender is not installed")
    job = enqueue(tmp_path_factory.mktemp("jobs"), Design.model_validate(CASE))
    result = process(job, blender)
    assert result == {"status": "ready"}, result
    data = (job / "model.glb").read_bytes()
    return SimpleNamespace(job=job, glb=Glb(data), validation=validate_glb_bytes(data, "case"))


def test_rendered_case_is_eligible_and_states_its_layout(rendered):
    validation = rendered.validation
    assert validation.eligibleForSubmission, validation.checks
    assert validation.metrics.chassisLayout == "sandwich"
    assert rendered.glb.node("mate_primary")["extras"]["chassisLayout"] == "sandwich"
    assert "failed_cuts" not in json.loads((rendered.job / "metrics.json").read_text())
    assert (rendered.job / "preview.webp").is_file() and (rendered.job / "sheet.webp").is_file()

    sub = SimpleNamespace(wikiTitle=CASE["title"], validation=validation)
    common = dict(id="x", name=CASE["title"], brand="Zephyr", subtitle="SFFWiki Community", wikiTitle=CASE["title"])
    assert SffwikiAdapter._community_case(sub, {}, common).layout == "sandwich"


@pytest.mark.parametrize("name, ratio", [("right_mesh", 0.6), ("top_mesh", 0.32), ("front_mesh", 0.3)])
def test_perforated_material_can_be_recolored(rendered, name, ratio):
    material = rendered.glb.primitive(name)[1]
    pbr = material["pbrMetallicRoughness"]
    assert material["name"].startswith("SFF_Perf_Mesh") and material["alphaMode"] == "MASK"
    # The tint lives in the factor; a white texture multiplies it without changing a new finish.
    assert pbr["baseColorFactor"][:3] == pytest.approx([0.527, 0.0296, 0.0144], abs=0.002)
    pixels = [pixel for row in rendered.glb.tile(name) for pixel in row]
    assert {pixel[:3] for pixel in pixels} == {(255, 255, 255)}
    assert 1 - sum(pixel[3] for pixel in pixels) / 255 / len(pixels) == pytest.approx(ratio, abs=0.01)
    texture = rendered.glb.doc["textures"][pbr["baseColorTexture"]["index"]]
    sampler = rendered.glb.doc["samplers"][texture["sampler"]]
    assert sampler.get("wrapS", 10497) == sampler.get("wrapT", 10497) == 10497  # REPEAT


def test_each_pattern_has_its_own_material(rendered):
    names = {rendered.glb.primitive(name)[1]["name"] for name in ("right_mesh", "top_mesh", "front_mesh")}
    assert names == {"SFF_Perf_Mesh", "SFF_Perf_Mesh__2", "SFF_Perf_Mesh__3"}
    assert len(rendered.glb.doc["images"]) == 3
    left = rendered.glb.primitive("left_skin")[1]
    assert left["name"] == "SFF_Case_Primary" and "baseColorTexture" not in left["pbrMetallicRoughness"]


@pytest.mark.parametrize("name, across, up, tile", [
    ("right_mesh", 2, 1, (8, 8 * math.sqrt(3))), ("top_mesh", 0, 2, (4, 4 * math.sqrt(3))),
    ("front_mesh", 0, 1, (10, 15)),
])
def test_perforation_uvs_are_in_real_millimetres(rendered, name, across, up, tile):
    face = 3 - across - up
    corners = [(p, uv) for p, n, uv in zip(*(rendered.glb.attribute(name, key)
                                             for key in ("POSITION", "NORMAL", "TEXCOORD_0"))) if n[face] > 0.99]
    assert len(corners) >= 4
    origin, uv0 = corners[0]
    for position, uv in corners:
        for axis, k in ((across, 0), (up, 1)):
            moved = abs(position[axis] - origin[axis]) * 1000
            assert abs(uv[k] - uv0[k]) * tile[k] == pytest.approx(moved, abs=0.01)


def test_cut_and_repeated_mesh_panels(rendered):
    # The loft cutter opens a 20 x 20 mm window, whose rim must be on the panel's own UV grid too.
    rim = [p for p in rendered.glb.attribute("right_mesh", "POSITION")
           if abs(p[1]) < 0.0101 and abs(p[2]) < 0.0101]
    assert len(rim) >= 8
    uvs = rendered.glb.attribute("right_mesh", "TEXCOORD_0")
    assert max(u for u, _ in uvs) == pytest.approx(80 / 8, abs=0.01)
    meshes = {node["mesh"] for node in rendered.glb.doc["nodes"] if node.get("name", "").startswith("top_mesh")}
    assert len(meshes) == 1


def test_loft_follows_its_sections(rendered):
    glb = rendered.glb
    points = glb.attribute("left_skin", "POSITION")
    lows, highs = ([1000 * pick(p[i] for p in points) for i in range(3)] for pick in (min, max))
    # The middle section bulges furthest, 16 mm; the bevel may shave the rim by half a millimetre.
    assert lows == pytest.approx([-16, 0, -80], abs=0.6) and highs == pytest.approx([3, 120, 80], abs=0.6)
    at_middle = [p[0] * 1000 for p in points if abs(p[1] - 0.06) < 1e-4]
    assert min(at_middle) == pytest.approx(-16, abs=0.1)
    # The bulge shades smoothly, while the caps stay flat.
    normals = glb.attribute("left_skin", "NORMAL")
    outer = {}
    for p, n in zip(points, normals):
        if n[0] < -0.5 and abs(p[2]) < 0.045 and abs(p[1] - 0.06) < 1e-4 and p[0] < -0.012:
            outer.setdefault(tuple(round(v, 5) for v in p), []).append(n)
    assert outer
    for group in outer.values():
        assert all(sum(a * b for a, b in zip(m, n)) > 0.999 for m, n in pairwise(group))
    assert any(n[1] > 0.9999 for n in normals) and any(n[1] < -0.9999 for n in normals)


def test_loft_rejects_collapsed_sides_and_excess_work():
    with pytest.raises(ValidationError, match="collapses"):
        design(loft((0, SQUARE), (10, SQUARE[2:] + SQUARE[:2])))
    with pytest.raises(ValidationError, match="collapses between sections 1 and 2"):  # coordinates rounded by the caller
        design(loft((0, SQUARE), (5, SQUARE), (10, [[10, 10.004], [-10, 10], [-10, -10.004], [10, -10]])))
    quarter_turn = SQUARE[1:] + SQUARE[:1]
    assert design(loft((0, SQUARE), (10, quarter_turn)))
    with pytest.raises(ValidationError, match="precision"):
        design(loft((1000, SQUARE), (1000.000001, SQUARE)))
    with pytest.raises(ValidationError, match="expanded loft"):
        design(*[loft(*[(y, SQUARE) for y in range(32)], repeat=256) for _ in range(3)])

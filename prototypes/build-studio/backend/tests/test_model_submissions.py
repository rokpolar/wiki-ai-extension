"""Stage 1 integration tests. No external HTTP or shared catalog state."""

import json
import struct
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.config import StudioSettings
from app.glb_validator import GlbParseError, validate_glb_bytes
from app.main import create_app
from app.models import CaseSpec, HardwarePartSpec
from app.sffwiki_adapter import SffwikiAdapter, load_seed
from app.submissions import SubmissionStore
from app.wiki_auth import ANONYMOUS, WikiAuthUnavailable, WikiUser
from app.wiki_verifier import WikiPageVerifier, build_wiki_page_url
from fake_mediawiki import FakeMediaWiki

API = "/api/studio"
QUEUE = API + "/submissions"
ADMIN = {"X-Studio-Admin-Token": "test-token"}
MEMBER = WikiUser(True, "Assembler", 42, ("*", "user", "autoconfirmed"))
# Pending (DC approval waiting) accounts submit to the review queue; legacy queue tests use them.
QUEUE_USER = WikiUser(True, "Assembler", 42, ("*", "user", "pending"))
BROWSER = {
    "Origin": "http://localhost:5178",
    "X-Studio-Client": "web",
    "Cookie": "sffwiki_session=queue-session",
}
CARD = "NVIDIA GeForce RTX 5090 Founders Edition"
REQUIRED = {
    "case": ["mate_primary", "socket_mobo_*"],
    "mobo": ["mate_primary", "socket_cooler_cpu", "socket_dimm_1", "socket_gpu_pcie"],
    "aio": ["mate_primary", "port_tube_1", "port_tube_2"],
    "aio_rad": ["mate_primary", "port_rad_1", "port_rad_2"],
    "gpu": ["mate_primary"],
    "cooler": ["mate_primary"],
    "psu": ["mate_primary"],
    "ram": ["mate_primary"],
    "fan_top": ["mate_primary"],
    "fan_rear": ["mate_primary"],
}
INTERFACES = {
    "case": "case.chassis.v1",
    "mobo": "mobo.atx_family.v1",
    "gpu": "pcie.x16.v1",
    "cooler": "cooler.cpu.v1",
    "aio": "cooler.cpu.v1",
    "aio_rad": "rad.240.v1",
    "psu": "psu.sfx.v1",
    "ram": "dimm.ddr5.v1",
    "fan_top": "fan.120.v1",
    "fan_rear": "fan.120.v1",
}


def scene(category="gpu"):
    bounds = {
        "gpu": ([-0.135, -0.036, -0.0875], [0.002, 0.004, 0.2165]),
        "mobo": ([0.0, 0.0, 0.0], [0.17, 0.03, 0.17]),
        "case": ([-0.075, 0.0, -0.165], [0.075, 0.262, 0.165]),
        "psu": ([-0.0625, -0.03175, 0.0], [0.0625, 0.03175, 0.1]),
        "ram": ([-0.067, 0.0, -0.004], [0.067, 0.044, 0.004]),
        "fan_top": ([-0.06, 0.0, -0.06], [0.06, 0.025, 0.06]),
        "fan_rear": ([-0.06, 0.0, -0.06], [0.06, 0.025, 0.06]),
        "aio_rad": ([-0.06, 0.0, -0.1385], [0.06, 0.052, 0.1385]),
    }.get(category, ([-0.0475, 0.0, -0.04725], [0.0475, 0.047, 0.04725]))
    bmin, bmax = bounds
    nodes = [{"mesh": 0}]
    for i, n in enumerate(REQUIRED[category]):
        n = n.replace("*", "itx")
        if n == "mate_primary":
            nodes.append(
                dict(
                    name="mate_primary",
                    translation=[0, 0, 0],
                    extras=dict(role="mate", mountInterface=INTERFACES[category], assetSpecVersion="2.0"),
                )
            )
        else:
            nodes.append(dict(name=n, translation=[i * 0.01, 0, 0]))
    if category == "case":
        nodes.append(
            dict(
                name="socket_gpu_pcie",
                translation=[0, 0.08, -0.05],
                extras=dict(role="socket", mountInterface="pcie.x16.v1", assetSpecVersion="2.0"),
            )
        )
        nodes.append(dict(name="socket_fan_rear_1", translation=[0, 0.05, 0]))
        nodes[0]["translation"] = [-0.01, 0, 0]
        nodes[0]["extras"] = dict(part=1, label="Left", panelRole="left", travelSpace="gltf", travel=[-120, 0, 0])
        nodes.append(dict(mesh=0, translation=[0.01, 0, 0], extras=dict(part=2, label="Right", panelRole="right",
                                             travelSpace="gltf", travel=[120, 0, 0])))
    return dict(
        asset={"version": "2.0"},
        scene=0,
        scenes=[{"nodes": list(range(len(nodes)))}],
        nodes=nodes,
        meshes=[{"primitives": [{"attributes": {"POSITION": 0}, "material": 0}]}],
        materials=[{"name": "SFF_PCB_Matte"}],
        accessors=[
            dict(count=3, componentType=5126, type="VEC3", min=bmin, max=bmax, bufferView=0)
        ],
        buffers=[dict(byteLength=36)],
        bufferViews=[dict(buffer=0, byteLength=36)],
    )


def pack(doc):
    raw = json.dumps(doc).encode()
    raw += b" " * (-len(raw) % 4)
    bmin = doc["accessors"][0]["min"]
    bmax = doc["accessors"][0]["max"]
    binary = struct.pack("<9f", *bmin, *bmax, bmin[0], bmax[1], bmax[2])
    return (
        struct.pack("<4sIII4s", b"glTF", 2, 28 + len(raw) + len(binary), len(raw), b"JSON")
        + raw
        + struct.pack("<I4s", len(binary), b"BIN\0")
        + binary
    )


class FakeWikiAuth:
    """Maps the sffwiki_session cookie value to a WikiUser (or an exception)."""

    def __init__(self, settings=None, users=None):
        self.users = {"member-session": MEMBER, "queue-session": QUEUE_USER} if users is None else users
        self.calls = 0

    def service_user(self, username):
        if username == "Member":
            return self.users.get("service-member", MEMBER)
        return next((user for user in self.users.values() if getattr(user, "username", None) == username), ANONYMOUS)

    def resolve(self, cookie_header):
        self.calls += 1
        session = next(
            (c.split("=", 1)[1] for c in cookie_header.split("; ") if c.startswith("sffwiki_session=")),
            None,
        )
        user = self.users.get(session, ANONYMOUS) if session else ANONYMOUS
        if isinstance(user, Exception):
            raise user
        return user


class FakeWikiEditor:
    """Records createonly page creations instead of calling MediaWiki."""

    def __init__(self, settings=None, fail=None):
        self.created = []
        self.fail = fail

    def create_if_missing(self, title, cookies):
        if self.fail:
            raise self.fail
        self.created.append((title, dict(cookies)))
        return "created"


@pytest.fixture(autouse=True)
def fake_wiki_auth(monkeypatch):
    monkeypatch.setattr("app.main.WikiSessionAuth", FakeWikiAuth)
    monkeypatch.setattr("app.main.WikiPageCreator", FakeWikiEditor)


@pytest.fixture
def settings(tmp_path):
    return StudioSettings(
        _env_file=None,
        STUDIO_DB_PATH=str(tmp_path / "studio.db"),
        STUDIO_JOBS_DIR=tmp_path / "jobs",
        STUDIO_SUBMISSIONS_DIR=str(tmp_path / "uploads"),
        STUDIO_ADMIN_TOKEN="test-token",
        SFFWIKI_FILTER_API_URL=None,
        SFFWIKI_MEDIAWIKI_API_URL=None,
    )


@pytest.fixture
def client(settings):
    with TestClient(create_app(settings)) as c:
        yield c


def test_rules(client):
    rules = client.get(API + "/spec-rules").json()
    assert rules["specVersion"] == "2.0"
    assert len(rules["standardMaterialPrefixes"]) == 14
    assert len(rules["categories"]) == 10
    assert rules["categories"]["aio"]["targetPartCategory"] == "cooler"
    assert rules["categories"]["aio_rad"]["targetPartCategory"] == "cooler"
    assert {(r["childCategory"], r["parentCategory"], r["parentNode"]) for r in rules["matingRelationships"]} >= {
        ("aio_rad", "case", "socket_rad_top"), ("aio", "aio_rad", "port_rad_1"), ("aio", "aio_rad", "port_rad_2")}
    assert rules["categories"]["case"]["budgets"]["maxUploadBytes"] == 50 * 1024**2
    assert rules["categories"]["psu"]["mountInterfaces"] == [
        "psu.sfx.v1", "psu.atx.v1", "psu.flex_atx.v1", "psu.tfx.v1"]
    for key, names in REQUIRED.items():
        assert rules["categories"][key]["requiredNodes"] == names
    assert "socket_mobo_itx" in {r["parentNode"] for r in rules["matingRelationships"]}
    assert "socket_psu_atx" in {r["parentNode"] for r in rules["matingRelationships"]}
    modeling = rules["modelingRules"]
    assert modeling["standardSocketPoses"]["case"]["socket_mobo_itx"]["standard_left_window"]["rotationDeg"] == [0, -90, 90]
    assert modeling["standardSocketPoses"]["case"]["socket_gpu"]["direct_horizontal"]["fromStandardMoboOffsetMm"] == [-8.64, -159.0, 88.5]
    assert set(modeling["standardSocketPoses"]["mobo"]) >= {
        "socket_cooler_cpu", "socket_dimm_1", "socket_dimm_2", "socket_gpu_pcie", "port_atx24"
    }
    assert len(modeling["noManualFallbackRules"]["evidenceHierarchy"]) >= 4
    assert set(modeling["noManualFallbackRules"]["categories"]) == set(rules["categories"])
    assert modeling["requiredReferenceViews"]["sufficiencyPolicy"]
    assert set(modeling["requiredReferenceViews"]["categories"]) == set(rules["categories"])
    assert all(len(v) >= 3 for v in modeling["requiredReferenceViews"]["categories"].values())
    assert set(modeling["craftsmanshipRules"]) >= {
        "geometryFirst",
        "texturesAndLabels",
        "portsAndSlots",
        "surfaceAndMesh",
        "interiorSilhouettes",
        "protrusions",
        "cadImportHygiene",
        "uvAndOrientation",
        "selfRefinement",
    }
    fit_check = modeling["visualFitCheck"]
    assert set(fit_check["appliesTo"]) == {"case", "mobo"}
    assert len(fit_check["procedure"]) >= 3
    seed_titles = {p.get("wikiTitle") for p in load_seed()["parts"] if p.get("wikiTitle")}
    assert set(fit_check["canonicalReferenceParts"].values()) <= seed_titles


@pytest.mark.parametrize("schema,key", [(CaseSpec, "cases"), (HardwarePartSpec, "parts")])
def test_link_required(schema, key):
    data = load_seed()[key][0]
    assert schema(**data).wikiUrl == build_wiki_page_url(data["wikiTitle"])
    with pytest.raises(ValidationError, match="3D model requires"):
        schema(**dict(data, wikiTitle=" ", glbUrl="/model.glb"))


def test_offline(client):
    audit = client.get(API + "/wiki/audit").json()
    assert audit["allLinked"] and audit["totalModels"] == audit["validModels"] > 3
    assert audit["missingWikiCount"] == 0
    page = client.get(API + "/wiki/verify", params={"title": "rtx-5090-fe"}).json()
    assert page["exists"] and page["source"] == "seed" and page["wikiTitle"] == CARD
    assert page["specs"]["lengthMm"] == 304
    for title in ("unknown", "rtx-5080-fe"):
        page = client.get(API + "/wiki/verify", params={"title": title}).json()
        assert not page["exists"] and page["source"] == "offline"
    assert all(
        i["kind"] == "case" for i in client.get(API + "/wiki/search?category=case").json()["items"]
    )
    assert (
        client.get(API + "/wiki/search?category=aio&q=Atmos").json()["items"][0]["category"] == "cooler"
    )
    assert build_wiki_page_url(" A:B / C ") == "https://sffwiki.org/index.php/A:B_%2F_C"


@pytest.mark.parametrize("title", ["", " ", "User:Bob", "파일:예시", " :Product", " File__talk:X", "사용자_토론:X", "TEMPLATE:abc", "A\nB", "A|B"])
def test_invalid_title(client, title):
    assert client.get(API + "/wiki/verify", params={"title": title}).status_code == 422


def media_client(settings, missing, **kw):
    settings.SFFWIKI_MEDIAWIKI_API_URL = "https://sffwiki.org/api.php"
    adapter = SffwikiAdapter(settings)

    wiki = FakeMediaWiki(auto=True, missing=missing)
    wiki.add("nonmain", ns=1)
    wiki.add(CARD)
    wiki.add("redirect", to=CARD)

    def get(url):
        params = parse_qs(urlsplit(url).query)
        if params["action"] == ["opensearch"]:
            assert params["namespace"] == ["0"]
            return ["NVIDIA", [CARD, "NVIDIA New", "NVIDIA New", "File:Other"], [], []]
        result = wiki.get(url)
        for page in result["query"]["pages"]:
            page["fullurl"] = "https://invalid.example"
        return result

    return TestClient(
        create_app(settings, adapter=adapter, wiki_verifier=WikiPageVerifier(settings, adapter, get), **kw)
    )


def test_mediawiki(settings):
    gone = {"Lost Page"}
    with media_client(settings, gone) as c:
        page = c.get(API + "/wiki/verify?title=redirect").json()
        assert page["source"] == "mediawiki" and page["matchedId"] == "rtx-5090-fe"
        assert page["wikiUrl"] == build_wiki_page_url(CARD)
        assert c.get(API + "/wiki/verify?title=nonmain").status_code == 422
        missing = c.get(API + "/wiki/verify?title=Lost+Page").json()
        assert missing["createUrl"] == "https://sffwiki.org/index.php/Lost_Page?action=edit"
        assert not missing["exists"]
        gone.add(CARD)
        assert c.get(API + "/wiki/audit?live=true").status_code == 403
        assert c.get(API + "/wiki/audit?live=true", headers=ADMIN).json()["missingWikiCount"] == 1
        items = c.get(API + "/wiki/search?q=NVIDIA").json()["items"]
        titles = [i["wikiTitle"] for i in items]
        assert CARD in titles and "NVIDIA New" in titles
        assert titles.index(CARD) < titles.index("NVIDIA New")


@pytest.mark.parametrize("error", [httpx.ConnectError("offline"), httpx.ReadTimeout("timed out")])
def test_filter_fallback(settings, error):
    def unavailable(url):
        raise error

    settings.SFFWIKI_MEDIAWIKI_API_URL = "https://sffwiki.org/api.php"
    page = WikiPageVerifier(settings, SffwikiAdapter(settings), unavailable).verify_page(CARD)
    assert not page.exists and page.reason == "SFFWiki 문서 존재 여부를 확인할 수 없습니다."
    settings.SFFWIKI_FILTER_API_URL = "https://filter"
    adapter = SffwikiAdapter(
        settings,
        http_get=lambda url: [dict(title="Live GPU", num={"길이": 300})]
        if url.endswith("/GPU")
        else [],
    )
    for title in (CARD, "Live_GPU"):
        page = WikiPageVerifier(settings, adapter, unavailable).verify_page(title, "gpu")
        assert not page.exists and page.source == "mediawiki"
        assert page.reason == "SFFWiki 문서 존재 여부를 확인할 수 없습니다."

    settings.SFFWIKI_MEDIAWIKI_API_URL = None
    page = WikiPageVerifier(settings, adapter, unavailable).verify_page("Live_GPU", "gpu")
    assert page.exists and page.source == "sffwiki-filter"


def levels(result):
    return {c.id: c.severity for c in result.checks}


@pytest.mark.parametrize(
    "category", ["case", "gpu", "mobo", "cooler", "aio", "aio_rad", "ram", "psu", "fan_top", "fan_rear"]
)
def test_valid_scene(category):
    result = validate_glb_bytes(pack(scene(category)), category)
    assert result.verdict == "pass" and result.eligibleForSubmission
    assert (
        result.metrics.triangles == result.metrics.meshes == (2 if category == "case" else 1)
        and result.metrics.standardMaterialCount == 1
    )


@pytest.mark.parametrize("category", REQUIRED)
def test_required_nodes(category):
    doc = scene(category)
    doc["scenes"][0]["nodes"].remove(1)
    result = validate_glb_bytes(pack(doc), category)
    assert result.verdict == "fail" and not result.eligibleForSubmission
    assert levels(result)["nodes"] == "fail"


def test_transforms():
    doc = scene()
    doc["accessors"][0]["min"] = [0, 0, 0]
    doc["accessors"][0]["max"] = [0.137, 0.04, 0.304]
    doc["nodes"] = [
        dict(translation=[0.01, 0, 0], rotation=[0, 0, 2**-0.5, 2**-0.5], children=[1]),
        dict(mesh=0, scale=[2, 1, 1]),
    ]
    doc["scenes"][0]["nodes"] = [0]
    result = validate_glb_bytes(pack(doc), "gpu")
    assert result.metrics.bboxMinMm == pytest.approx([-30, 0, 0])
    assert result.metrics.dimensionsMm == pytest.approx([40, 274, 304])
    assert levels(result)["scale"] == "warn"
    for transform in [
        dict(scale=[-1, -1, 1]),
        dict(matrix=[-1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1]),
    ]:
        doc["nodes"][1] = dict(mesh=0, **transform)
        assert levels(validate_glb_bytes(pack(doc), "gpu"))["scale"] == "fail"


def test_extras_and_nodes():
    doc = scene("case")
    fan = next(n for n in doc["nodes"] if n.get("name") == "socket_fan_rear_1")
    fan["extras"] = dict(zone="rear", sizes_mm=[92], max_thickness_mm=25, default_dir="exhaust")
    assert levels(validate_glb_bytes(pack(doc), "case"))["fan-sockets"] == "pass"
    fan["extras"]["sizes_mm"] = [100]
    fan["translation"] = [1, 0, 0]
    checks = levels(validate_glb_bytes(pack(doc), "case"))
    assert checks["fan-sockets"] == checks["nodes"] == "warn"
    for category in ("aio", "aio_rad"):
        doc = scene(category)
        doc["nodes"][3]["translation"] = [0.01, 0, 0]
        assert levels(validate_glb_bytes(pack(doc), category))["nodes"] == "warn"


def test_budgets_dimensions_materials():
    doc = scene()
    for target, severity in [
        ([304, 137], "pass"),
        ([45], "pass"),
        ([55], "warn"),
        ([304, 190], "warn"),
        ([304, 304], "fail"),
    ]:
        assert levels(validate_glb_bytes(pack(doc), "gpu", target))["db-dims"] == severity
    # The threshold applies to the exact difference, although 5.04 mm is shown as 5.0, and to models of any size.
    for size, target, severity in [(24.96, 30, "warn"), (25.0, 30, "pass"), (2100, 2100, "pass"), (2100, 300, "fail")]:
        sized = scene()
        sized["accessors"][0].update(min=[0, 0, 0], max=[0.1, 0.1, size / 1000])
        assert levels(validate_glb_bytes(pack(sized), "gpu", [target]))["db-dims"] == severity, (size, target)
    doc["accessors"].append(dict(count=900003))
    doc["meshes"][0]["primitives"][0]["indices"] = 1
    doc["materials"] = [
        dict(
            doubleSided=True, pbrMetallicRoughness=dict(baseColorFactor=[0, 0, 0, 1], roughnessFactor=0)
        )
    ]
    result = validate_glb_bytes(pack(doc), "gpu")
    assert levels(result)["tris"] == "fail" and levels(result)["materials"] == "warn"
    assert len(result.metrics.materialIssues) == 3


@pytest.mark.parametrize("name,interface,passes", [
    ("socket_mobo_atx", "mobo.atx.v1", True), ("socket_mobo_matx", "mobo.matx.v1", True),
    ("socket_mobo_itx", "mobo.atx_family.v1", True), ("socket_mobo_atx", None, True),
    ("socket_mobo_atx", "psu.atx.v1", False), ("socket_mobo_", "mobo.atx.v1", False),
    ("socket_mobo_atx.001", "mobo.atx.v1", False), ("socket_board", "mobo.atx.v1", False)])
def test_case_needs_a_board_socket_of_any_size(name, interface, passes):
    doc = scene("case")
    node = next(n for n in doc["nodes"] if n.get("name") == "socket_mobo_itx")
    node.update(name=name, extras={"role": "socket", **({"mountInterface": interface} if interface else {})})
    result = validate_glb_bytes(pack(doc), "case")
    assert (levels(result)["nodes"] != "fail") is passes and (result.verdict != "fail") is passes
    detail = next(check.detail for check in result.checks if check.id == "nodes")
    assert ("socket_mobo_*" in detail) is not passes


def test_nodes_excluded_from_body_bounds():
    doc = scene()
    doc["nodes"] += [dict(extras=dict(excludeFromBodyBounds=True), children=[len(doc["nodes"]) + 1]),
                     dict(mesh=0, translation=[0, 0, 0.1])]  # the flag covers descendants
    doc["scenes"][0]["nodes"].append(len(doc["nodes"]) - 2)
    result = validate_glb_bytes(pack(doc), "gpu", [304, 137, 40])
    assert levels(result)["db-dims"] == "pass" and result.metrics.dimensionsMm[2] == pytest.approx(404)
    doc["nodes"][-2]["extras"]["excludeFromBodyBounds"] = "yes"
    assert levels(validate_glb_bytes(pack(doc), "gpu", [304, 137, 40]))["db-dims"] == "fail"
    doc["nodes"][-2]["extras"]["excludeFromBodyBounds"] = doc["nodes"][0].setdefault(
        "extras", {})["excludeFromBodyBounds"] = True
    assert levels(validate_glb_bytes(pack(doc), "gpu", [404]))["db-dims"] == "pass"  # nothing left: full size


def with_triangles(doc, faces):
    """``doc`` drawing ``faces`` of a 4-vertex sheet, each with vertices of its own as flat shading exports them."""
    low, high = doc["accessors"][0]["min"], doc["accessors"][0]["max"]
    corners = [low, [high[0], low[1], low[2]], high, [low[0], high[1], high[2]]]
    points = [corners[i] for face in faces for i in face]
    binary = struct.pack(f"<{3 * len(points)}f", *(v for point in points for v in point))
    doc["accessors"][0]["count"] = len(points)
    doc["bufferViews"][0]["byteLength"] = doc["buffers"][0]["byteLength"] = len(binary)
    raw = json.dumps(doc).encode()
    raw += b" " * (-len(raw) % 4)
    return (struct.pack("<4sIII4s", b"glTF", 2, 28 + len(raw) + len(binary), len(raw), b"JSON") + raw
            + struct.pack("<I4s", len(binary), b"BIN\0") + binary)


def test_opposing_faces_only_warn():
    result = validate_glb_bytes(with_triangles(scene(), [(0, 1, 2), (0, 2, 3), (1, 0, 2)]), "gpu")
    assert levels(result)["opposing-faces"] == "warn" and result.eligibleForSubmission
    for faces in ([(0, 1, 2), (0, 2, 3)], [(0, 1, 2), (1, 2, 0)]):
        assert "opposing-faces" not in levels(validate_glb_bytes(with_triangles(scene(), faces), "gpu"))
    # Mesh data that cannot be read is not a new reason to reject a file.
    doc = scene()
    doc["meshes"].append({"primitives": [{}]})
    doc["bufferViews"] = []
    assert validate_glb_bytes(pack(doc), "gpu").eligibleForSubmission


def test_case_socket_outside_the_chassis_only_warns():
    doc = scene("case")
    socket = next(n for n in doc["nodes"] if n.get("name") == "socket_mobo_itx")
    socket["translation"] = [0.095, 0.05, 0]  # 10 mm outside
    assert "socket-bounds" not in levels(validate_glb_bytes(pack(doc), "case"))
    socket["translation"] = [0.105, 0.05, 0]
    result = validate_glb_bytes(pack(doc), "case")
    assert levels(result)["socket-bounds"] == "warn" and result.eligibleForSubmission


@pytest.mark.parametrize("title,expected", [
    ("Fan 120 ARGB White", True), ("CR240 Lux D-RGB", True), ("Beast rgb", True), ("RGB팬", True),
    ("Fan 120 White", False), ("Non-RGB Kit", False), ("RGBX", False), (None, False)])
def test_rgb_title_without_led_material_only_warns(title, expected):
    doc = scene("fan_top")
    result = validate_glb_bytes(pack(doc), "fan_top", wiki_title=title)
    assert ("led-material" in levels(result)) is expected and result.eligibleForSubmission
    doc["materials"].append({"name": "SFF_LED_ARGB"})
    assert "led-material" not in levels(validate_glb_bytes(pack(doc), "fan_top", wiki_title=title))


@pytest.mark.parametrize(
    "uri",
    [
        "https://example.org/model",
        "../buffer.bin",
        "data:image/svg+xml;base64,YQ==",
        "data:image/png;base64,!!!",
    ],
)
def test_uri(uri):
    doc = scene()
    for key in ("buffers", "images"):
        with pytest.raises(GlbParseError):
            validate_glb_bytes(pack(dict(doc, **{key: [dict(uri=uri)]})), "gpu")
    assert validate_glb_bytes(
        pack(dict(doc, images=[dict(uri="data:image/png;base64,YQ==")])), "gpu"
    ).eligibleForSubmission


def test_malformed():
    doc = scene()
    raw = pack(doc)
    doc["nodes"][0]["children"] = [0]
    cycle = pack(doc)
    doc = scene()
    doc["accessors"].append(dict(count=5000000))
    for data in [
        pack(doc),
        cycle,
        raw[:18],
        raw[:-1],
        b"FAIL" + raw[4:],
        raw.replace(b"BIN", b"IMG"),
        raw.replace(b"JSON", b"TEXT"),
    ]:
        with pytest.raises(GlbParseError):
            validate_glb_bytes(data, "gpu")


def upload(c, title=CARD, category="gpu", data=None, filename="card.glb", headers=BROWSER, **fields):
    return c.post(
        QUEUE,
        headers=headers,
        data=dict(wikiTitle=title, category=category, **fields),
        files={
            "file": (filename, pack(scene(category)) if data is None else data, "model/gltf-binary")
        },
    )


def own_card(c, username, title=CARD, category="gpu"):
    """An admin publishes a model for ``username``, who may then update it without a review."""
    res = upload(c, title, category, data=pack(scene(category)) + b"\0" * 64, autoApprove="true",
                 headers={**ADMIN, "X-Studio-On-Behalf-Of": username})
    assert res.status_code == 201 and res.json()["status"] == "approved", res.text
    return res.json()


def test_upload_errors(client):
    for response, code in [
        (upload(client, data=b"not glb"), "glb_validation_failed"),
        (upload(client, data=pack(scene("cooler"))), "glb_validation_failed"),
    ]:
        assert response.status_code == 422 and response.json()["detail"]["code"] == code
    assert upload(client, filename="../card.glb").status_code == 422
    assert upload(client, partId="rog-b850i").status_code == 422
    assert upload(client, suggestedRotDeg="[0,1]").status_code == 422
    assert client.get(QUEUE).json()["total"] == 0


def test_queue_and_publication(settings, client):
    response = upload(client, author="Assembler", suggestedRotDeg="[0,0,90]")
    assert response.status_code == 201, response.text
    sub = response.json()
    url = QUEUE + "/" + sub["id"]
    assert sub["status"] == "pending" and sub["suggestedRotDeg"] == [0, 0, 90]
    assert upload(client, "rtx-5090-fe").status_code == 409
    assert client.get(url).status_code == 403
    assert client.get(QUEUE + "?status=pending").status_code == 403
    assert client.get(QUEUE).json()["items"] == []
    assert client.get(url, headers=ADMIN).json() == sub
    assert client.get(QUEUE + "?q=assembler&category=gpu&status=pending", headers=ADMIN).json()["items"] == [sub]
    assert client.get(QUEUE + "?offset=1", headers=ADMIN).json()["items"] == []
    raw = pack(scene())
    assert client.get(url + "/file").status_code == 403
    file = client.get(url + "/file", headers=ADMIN)
    assert file.content == raw and file.headers["x-content-type-options"] == "nosniff"
    assert client.post(url + "/approve", headers={"X-Studio-Admin-Token": "wrong"}).status_code == 403
    response = client.post(url + "/approve", headers=ADMIN, json={"reviewNote": "ready"})
    assert response.status_code == 200
    record = response.json()
    assert record["reviewedAt"] and record["reviewNote"] == "ready" and record["status"] == "approved"
    published = record["publishedGlbUrl"]
    assert published.endswith(sub["id"] + "_" + sub["sha256"][:12] + ".glb")
    assert client.post(url + "/reject", headers=ADMIN).status_code == 409
    with TestClient(create_app(settings)) as restarted:
        for c in [client, restarted]:
            asset = c.get(published)
            assert asset.content == raw and asset.headers["content-type"] == "model/gltf-binary"
            assert asset.headers["cache-control"] == "public, max-age=31536000, immutable"
            lookup = c.get(API + "/asset-by-page", params={"title": CARD}).json()
            assert (
                lookup["found"]
                and lookup["fileSizeBytes"] == len(raw)
                and lookup["glbUrl"] == published
            )
            part = next(i for i in c.get(API + "/catalog").json()["parts"] if i["id"] == "rtx-5090-fe")
            assert part["glbUrl"] == published and part["modelTier"] == "glb"


def test_review_rejection(client, settings):
    sub = upload(client).json()
    url = QUEUE + "/" + sub["id"]
    settings.STUDIO_ADMIN_TOKEN = None
    assert client.post(url + "/approve", headers=ADMIN).status_code == 503
    settings.STUDIO_ADMIN_TOKEN = "test-token"
    assert client.post(url + "/reject", headers=ADMIN).json()["status"] == "rejected"
    assert client.get(url + "/file").status_code == 403
    assert client.get(url + "/file", headers=ADMIN).status_code == 404
    assert client.get("/docs").status_code == 404
    assert client.get("/openapi.json").status_code == 404
    assert not list((settings.submissions_dir / "pending").iterdir())
    assert upload(client).status_code == 201
    assert client.get(QUEUE + "/bad").status_code == 422
    assert SubmissionStore(settings).get_approved_asset_path("../pending/x.glb") is None


def test_live_approval(settings):
    missing = set()
    with media_client(settings, missing) as c:
        title = "New AIO"
        sub = upload(c, title, "aio").json()
        url = QUEUE + "/" + sub["id"] + "/approve"
        missing.add(title)
        assert c.post(url, headers=ADMIN).status_code == 422
        missing.clear()
        assert c.post(url, headers=ADMIN).status_code == 200
        part = next(i for i in c.get(API + "/catalog").json()["parts"] if i["id"] == "new-aio")
        assert part["category"] == "cooler" and part["source"] == "community"
        assert part["specs"]["coolerStyle"] == "aio"
        assert c.get(API + "/asset-by-page?title=New_AIO").json()["found"]


def test_limits(settings):
    settings.STUDIO_MAX_UPLOAD_BYTES = 100
    settings.STUDIO_UPLOAD_RATE_LIMIT_PER_MIN = 1
    with TestClient(create_app(settings)) as c:
        assert upload(c).status_code == 413
        assert upload(c).status_code == 429


def test_existing_parametric_part(settings, seed_with_dev_parts):
    with media_client(settings, set()) as c:
        original = c.get(API + "/catalog").json()["parts"]
        part = next(p for p in original if p["id"] == "rtx-5080-fe")
        assert part["modelTier"] == "parametric"
        sub = upload(c, part["name"], partId=part["id"]).json()
        assert levels_from_json(sub)["db-dims"] == "pass"
        reviewed = c.post(QUEUE + "/" + sub["id"] + "/approve", headers=ADMIN).json()
        parts = c.get(API + "/catalog").json()["parts"]
        assert len(parts) == len(original)
        upgraded = next(p for p in parts if p["id"] == part["id"])
        assert upgraded["glbUrl"] == reviewed["publishedGlbUrl"]
        assert upgraded["wikiTitle"] == part["name"] and upgraded["modelTier"] == "glb"


def levels_from_json(sub):
    return {c["id"]: c["severity"] for c in sub["validation"]["checks"]}


def test_chunked_limit(settings):
    settings.STUDIO_MAX_UPLOAD_BYTES = 128
    with TestClient(create_app(settings)) as c:
        chunks = iter([b"--x\r\n", b"a" * 140000])
        response = c.post(
            QUEUE, content=chunks, headers={"Content-Type": "multipart/form-data; boundary=x"}
        )
        assert response.status_code == 413


def test_case_upgrade(client):
    sub = upload(client, "lp-p8", "case").json()
    result = client.post(QUEUE + "/" + sub["id"] + "/approve", headers=ADMIN).json()
    lookup = client.get(API + "/asset-by-page?title=lp-p8").json()
    assert lookup["glbUrl"] == result["publishedGlbUrl"]
    assert lookup["fileSizeBytes"] == sub["fileSizeBytes"]


def test_depth_limit():
    doc = scene()
    doc["nodes"] = [{"children": [i + 1]} for i in range(64)] + [{"mesh": 0}]
    with pytest.raises(GlbParseError, match="deeply nested"):
        validate_glb_bytes(pack(doc), "gpu")


def test_origin_units_and_file_budget():
    doc = scene()
    doc["nodes"][0]["translation"] = [0, 0, 0.1]
    raw = pack(doc)
    assert levels(validate_glb_bytes(raw, "gpu"))["origin"] == "warn"
    for size, expected in [(8 * 1024**2, "pass"), (9 * 1024**2, "warn"), (50 * 1024**2, "warn")]:
        assert levels(validate_glb_bytes(raw.ljust(size, b"\0"), "gpu"))["size"] == expected
    with pytest.raises(ValueError, match="Invalid GLB size"):
        validate_glb_bytes(raw.ljust(50 * 1024**2 + 1, b"\0"), "gpu")
    doc["accessors"][0]["max"][2] = 304
    assert levels(validate_glb_bytes(pack(doc), "gpu"))["units"] == "fail"


def test_concurrent_duplicate(settings):
    from concurrent.futures import ThreadPoolExecutor
    from app.submissions import SubmissionConflict

    raw = pack(scene())
    validation = validate_glb_bytes(raw, "gpu")

    def submit(index):
        try:
            SubmissionStore(settings).create_submission(
                raw,
                fileName="gpu.glb",
                category="gpu",
                validation=validation,
                wikiTitle=CARD if index else CARD.replace(" ", "_"),
                wikiUrl=build_wiki_page_url(CARD),
            )
        except SubmissionConflict:
            return False
        return True

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sum(pool.map(submit, range(2))) == 1
    assert len(list((settings.submissions_dir / "pending").glob("*.glb"))) == 1


def test_approved_submission_publishes_preview_for_wiki_turntable(settings):
    import base64

    import io
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (16, 16)).save(buf, format="WEBP")
    webp_bytes = buf.getvalue()
    thumb_uri = "data:image/webp;base64," + base64.b64encode(webp_bytes).decode()
    with media_client(settings, set()) as c:
        res = c.post(
            API + "/submissions",
            headers=BROWSER,
            files={"file": ("custom.glb", pack(scene()), "model/gltf-binary")},
            data={
                "category": "gpu",
                "wikiTitle": "NVIDIA Custom Preview Card",
                "previewThumbnail": thumb_uri,
            },
        )
        assert res.status_code == 201, res.text
        sub_id = res.json()["id"]
        with TestClient(create_app(settings)) as reader:
            index_url = API + "/available-models"
            title_key = "nvidiacustompreviewcard"
            before = reader.get(index_url).json()
            assert title_key not in before["byWikiTitle"]
            approved = c.post(
                f"{API}/submissions/{sub_id}/approve",
                headers={"X-Studio-Admin-Token": settings.STUDIO_ADMIN_TOKEN},
            )
            assert approved.status_code == 200
            after = reader.get(index_url).json()
            assert after["count"] == before["count"] + 1
            model = after["byWikiTitle"][title_key]
            assert model in after["models"]
            assert model["source"] == "community"
            assert model["wikiTitle"] == "NVIDIA Custom Preview Card"
            assert model["mountInterface"] == "pcie.x16.v1"
            assert model["previewUrl"] == approved.json()["publishedPreviewUrl"]
            assert model["glbUrl"] == approved.json()["publishedGlbUrl"]
            assert model["dimensionsMm"] == pytest.approx([137, 304, 40])
            resolved = reader.get(API + "/resolve-parts", params={"titles": "nvidiacustompreviewcard"})
            assert resolved.json()["resolved"][title_key]["id"] == model["id"]
        lookup = c.get(API + "/asset-by-page", params={"title": "NVIDIA Custom Preview Card"})
        assert lookup.status_code == 200
        data = lookup.json()
        assert data["found"] is True
        assert data["glbUrl"].startswith("/api/studio/assets/community/")
        assert data["previewUrl"] and data["previewUrl"].endswith(".webp")
        img = c.get(data["previewUrl"])
        assert img.status_code == 200
        assert img.headers["content-type"] == "image/webp"
        assert img.content == webp_bytes


def test_available_models_includes_new_community_chassis(settings):
    with media_client(settings, set()) as c:
        sub = upload(c, "New Community Chassis", "case")
        assert sub.status_code == 201, sub.text
        approved = c.post(
            f"{QUEUE}/{sub.json()['id']}/approve",
            headers=ADMIN,
        )
        assert approved.status_code == 200, approved.text
        data = c.get(API + "/available-models").json()
        model = data["byWikiTitle"]["newcommunitychassis"]
        assert (model["id"], model["kind"], model["source"]) == ("new-community-chassis", "case", "community")
        assert model["dimensionsMm"] == pytest.approx([170, 330, 262])
        assert model["glbUrl"] == approved.json()["publishedGlbUrl"]
        assert c.get(API + "/asset-by-page", params={"title": "New Community Chassis"}).json()["id"] == model["id"]


def test_available_models_uses_psu_mate_interface(settings):
    doc = scene("psu")
    doc["nodes"][1]["extras"]["mountInterface"] = "psu.atx.v1"
    with media_client(settings, set()) as c:
        sub = upload(c, "New ATX PSU", "psu", data=pack(doc))
        assert sub.status_code == 201, sub.text
        approved = c.post(f"{QUEUE}/{sub.json()['id']}/approve", headers=ADMIN)
        assert approved.status_code == 200, approved.text
        data = c.get(API + "/available-models").json()
        assert data["byWikiTitle"]["newatxpsu"]["mountInterface"] == "psu.atx.v1"


def test_r2_publish_and_direct_registration(settings, monkeypatch, tmp_path):
    from app import r2

    settings.STUDIO_JOBS_DIR = tmp_path / "jobs"
    settings.STUDIO_R2_ACCOUNT = "a" * 32
    settings.STUDIO_R2_BUCKET = "test"
    monkeypatch.setattr(r2, "upload", lambda settings, name, data, **_: f"https://models.sffwiki.org/community/{name}")

    with TestClient(create_app(settings)) as c:
        # Direct upload + autoApprove in one request
        res = c.post(
            QUEUE,
            headers=ADMIN,
            data={"wikiTitle": CARD, "category": "gpu", "author": "admin", "autoApprove": "true"},
            files={"file": ("card.glb", pack(scene()), "model/gltf-binary")},
        )
        assert res.status_code == 201, res.text
        record = res.json()
        assert record["status"] == "approved" and record["publishedGlbUrl"]
        name = record["publishedGlbUrl"].rsplit("/", 1)[-1]
        redirect = c.get(f"{API}/assets/community/{name}", follow_redirects=False)
        assert redirect.status_code == 302 and redirect.headers["location"] == record["publishedGlbUrl"]

        # Minimal render enqueue + register
        payload = {
            "title": CARD,
            "category": "gpu",
            "shapes": [{"kind": "box", "name": "card", "center": [0, 0, 0], "size": [137, 40, 304]}],
            "wait": False,
        }
        job = c.post(API + "/render", headers=ADMIN, json=payload).json()
        assert job["status"] == "queued"
        job_dir = settings.STUDIO_JOBS_DIR / job["job_id"]
        (job_dir / "model.glb").write_bytes(pack(scene()))
        reg = c.post(f"{API}/render/{job['job_id']}/register", headers=ADMIN, json={"publish": True})
        assert reg.status_code == 200 and reg.json()["status"] == "approved"
        model = c.get(API + "/available-models").json()["byWikiTitle"]["nvidiageforcertx5090foundersedition"]
        assert model["id"] == "rtx-5090-fe"
        assert model["source"] == "community"
        assert model["glbUrl"] == reg.json()["publishedGlbUrl"]


@pytest.mark.parametrize("outcome", ["smaller", "equal", "oversized", "failed", "invalid", "lost_metadata"])
def test_glb_optimizer(monkeypatch, outcome):
    from app import glb_optimizer

    original = pack(dict(scene(), asset={"version": "2.0", "generator": "x" * 500}))
    doc = scene()
    doc["extensionsUsed"] = ["EXT_meshopt_compression"]
    if outcome == "oversized":
        doc["asset"]["generator"] = "x" * 1000
    if outcome == "lost_metadata":
        del doc["nodes"][1]["extras"]
    candidate = b"invalid candidate with sufficient length" if outcome == "invalid" else pack(doc)
    if outcome == "equal":
        doc["asset"]["generator"] = ""
        doc["asset"]["generator"] = "x" * (len(original) - len(pack(doc)))
        candidate = pack(doc)
        assert len(candidate) == len(original)

    monkeypatch.setattr(glb_optimizer.shutil, "which", lambda name: "/bin/gltfpack" if name == "gltfpack" else None)

    def run(command, **kwargs):
        assert command[0:2] == ["/bin/gltfpack", "-i"]
        assert Path(command[2]).read_bytes() == original
        assert command[3] == "-o"
        assert command[5:] == ["-cc", "-kn", "-km", "-ke"]
        assert kwargs["check"] and kwargs["timeout"] > 0
        if outcome == "failed":
            raise subprocess.CalledProcessError(1, command)
        Path(command[4]).write_bytes(candidate)

    monkeypatch.setattr(glb_optimizer.subprocess, "run", run)
    data, meta = glb_optimizer.optimize_glb(original, "gpu")
    accepted = outcome in ("smaller", "equal")
    assert data == (candidate if accepted else original)
    assert meta.model_dump() == {
        "optimized": accepted,
        "method": "gltfpack" if accepted else "original",
        "originalBytes": len(original),
        "finalBytes": len(data),
    }


def test_approval_pipeline_r2(settings, client, monkeypatch):
    from app import glb_optimizer, preview_generator
    from app.models import GlbOptimization

    raw = pack(dict(scene(), asset={"version": "2.0", "generator": "x" * 500}))
    optimized = pack(dict(scene(), extensionsUsed=["EXT_meshopt_compression"]))
    webp = b"RIFF\x04\x00\x00\x00WEBP"
    optimizer = Mock(return_value=(optimized, GlbOptimization(
        optimized=True, method="gltfpack", originalBytes=len(raw), finalBytes=len(optimized),
    )))
    renderer = Mock(return_value=webp)
    monkeypatch.setattr(glb_optimizer, "optimize_glb", optimizer)
    monkeypatch.setattr(preview_generator, "generate_preview", renderer)
    s3 = Mock()
    create_s3 = Mock(return_value=s3)
    class S3Error(Exception):
        pass

    monkeypatch.setitem(sys.modules, "boto3", SimpleNamespace(client=create_s3))
    monkeypatch.setitem(sys.modules, "botocore.config", SimpleNamespace(Config=Mock()))
    monkeypatch.setitem(sys.modules, "botocore.exceptions",
                        SimpleNamespace(BotoCoreError=S3Error, ClientError=S3Error))

    # Warm the catalog and approve an asset before turning on R2.
    previous = upload(client).json()
    legacy = client.post(f"{QUEUE}/{previous['id']}/approve", headers=ADMIN).json()
    s3.put_object.assert_not_called()
    assert client.get(API + "/health").json()["r2Enabled"] is False
    assert client.get(API + "/asset-by-page", params={"title": CARD}).json()["glbUrl"] == legacy["publishedGlbUrl"]
    optimizer.reset_mock()
    renderer.reset_mock()

    settings.STUDIO_R2_ACCOUNT = "a" * 32
    settings.STUDIO_R2_BUCKET = "studio-test"
    settings.STUDIO_R2_PUBLIC_URL = "https://assets.test"
    # A stale object mapping must not override the approved record's local URLs.
    for field, body in (("publishedGlbUrl", optimized), ("publishedPreviewUrl", webp)):
        local_url = legacy[field]
        assert local_url.startswith(f"{API}/assets/community/")
        filename = Path(local_url).name
        with SubmissionStore(settings)._connection(write=True) as db:
            db.execute(
                "INSERT INTO studio_objects VALUES (?, ?)",
                (filename, f"https://assets.test/community/{filename}"),
            )
        local_file = client.get(local_url, follow_redirects=False)
        assert local_file.status_code == 200
        assert local_file.content == body
    monkeypatch.setenv("AWS_ACCESS_KEY_ID", "test-access")
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "test-secret")
    sub = upload(client, data=raw).json()
    approve_url = f"{QUEUE}/{sub['id']}/approve"
    s3.put_object.side_effect = [None, S3Error("preview upload failed")]
    assert client.post(approve_url, headers=ADMIN).status_code == 503
    assert client.get(f"{QUEUE}/{sub['id']}", headers=ADMIN).json()["status"] == "pending"
    first_attempt = [call.kwargs["Key"] for call in s3.put_object.call_args_list]
    for key in first_attempt:
        assert client.get(f"{API}/assets/{key}", follow_redirects=False).status_code == 404
    s3.put_object.reset_mock(side_effect=True)
    optimizer.reset_mock()
    renderer.reset_mock()

    response = client.post(approve_url, headers=ADMIN)
    assert [call.kwargs["Key"] for call in s3.put_object.call_args_list] == first_attempt
    assert response.status_code == 200, response.text
    approved = response.json()
    optimizer.assert_called_once_with(raw, "gpu")
    renderer.assert_called_once_with(settings, raw)
    assert approved["optimization"] == optimizer.return_value[1].model_dump()

    expected = [
        (approved["publishedGlbUrl"], optimized, "model/gltf-binary"),
        (approved["publishedPreviewUrl"], webp, "image/webp"),
    ]
    assert s3.put_object.call_count == len(expected)
    names = []
    for call, (url, body, content_type) in zip(s3.put_object.call_args_list, expected):
        name = url.rsplit("/", 1)[-1]
        names.append(name)
        assert url == f"https://assets.test/community/{name}"
        assert call.kwargs == dict(
            Bucket="studio-test", Key=f"community/{name}", Body=body,
            ContentType=content_type, CacheControl="public, max-age=31536000, immutable",
        )
        # Redirects work without the local mirror.
        (settings.submissions_dir / "approved" / name).unlink()
        redirect = client.get(f"{API}/assets/community/{name}", follow_redirects=False)
        assert redirect.status_code == 302 and redirect.headers["location"] == url
    assert Path(names[0]).stem == Path(names[1]).stem and names[1].endswith(".webp")
    assert create_s3.call_args.kwargs["endpoint_url"] == f"https://{'a' * 32}.r2.cloudflarestorage.com"

    lookup = client.get(API + "/asset-by-page", params={"title": CARD}).json()
    assert lookup["fileSizeBytes"] == len(optimized)
    part = next(p for p in client.get(API + "/catalog").json()["parts"] if p["id"] == "rtx-5090-fe")
    for entry in (lookup, part):
        assert entry["glbUrl"] == approved["publishedGlbUrl"]
        assert entry["previewUrl"] == approved["publishedPreviewUrl"]
    health = client.get(API + "/health")
    assert health.json()["r2Enabled"] is True
    assert all(secret not in health.text for secret in ("test-access", "test-secret"))


def test_approval_without_compressor_or_renderer(settings, client, monkeypatch):
    from app import glb_optimizer

    monkeypatch.setattr(glb_optimizer.shutil, "which", lambda name: None)
    sub = upload(client).json()
    response = client.post(f"{QUEUE}/{sub['id']}/approve", headers=ADMIN)
    assert response.status_code == 200
    approved = response.json()
    assert approved["optimization"]["optimized"] is False
    assert approved["publishedPreviewUrl"] is None
    assert approved["publishedGlbUrl"].startswith(API + "/assets/community/")
    assert client.get(approved["publishedGlbUrl"]).content == pack(scene())
    assert client.get(API + "/health").json()["r2Enabled"] is False


@pytest.mark.parametrize("ready", [True, False])
def test_approval_preview_job(settings, monkeypatch, ready):
    from app import model_jobs, preview_generator

    raw = pack(scene())
    image = b"RIFF\x04\x00\x00\x00WEBP"
    settings.STUDIO_JOBS_DIR.mkdir()
    (settings.STUDIO_JOBS_DIR / model_jobs.WORKER_HEARTBEAT).touch()
    settings.STUDIO_APPROVAL_PREVIEW_TIMEOUT_SEC = 2

    def wait(job, timeout):
        assert (job / "preview-input.glb").read_bytes() == raw
        assert (job / "preview.deadline").is_file()
        assert timeout == 2
        if ready:
            (job / "preview.webp").write_bytes(image)
            return {"status": "ready"}
        return None

    monkeypatch.setattr(preview_generator, "wait_for_job", wait)
    assert preview_generator.generate_preview(settings, raw) == (image if ready else None)
    assert not list((settings.STUDIO_JOBS_DIR / model_jobs.PREVIEW_QUEUE).iterdir())


def test_glb_optimizer_restores_scene_extras(monkeypatch):
    from app import glb_optimizer

    doc = scene()
    doc["asset"]["generator"] = "x" * 500
    scene_extras = {"datum": {"assetSpecVersion": "2.0", "mountInterface": "pcie.x16.v1"}}
    doc["scenes"][0]["extras"] = scene_extras
    original = pack(doc)
    del doc["scenes"][0]["extras"]
    del doc["asset"]["generator"]
    doc["extensionsUsed"] = ["EXT_meshopt_compression"]
    compressed = pack(doc)
    monkeypatch.setattr(glb_optimizer.shutil, "which", lambda name: "/bin/gltfpack")
    monkeypatch.setattr(glb_optimizer.subprocess, "run",
                        lambda command, **kwargs: Path(command[4]).write_bytes(compressed))

    result, metadata = glb_optimizer.optimize_glb(original, "gpu")
    assert metadata.optimized
    assert glb_optimizer._document(result, len(result))["scenes"][0]["extras"] == scene_extras


def test_glb_optimizer_keeps_the_original_after_cli_failure(monkeypatch):
    from app import glb_optimizer

    original = pack(dict(scene(), asset={"version": "2.0", "generator": "x" * 500}))
    monkeypatch.setattr(glb_optimizer.shutil, "which", lambda name: f"/bin/{name}")

    def run(command, **kwargs):
        assert command[0] == "/bin/gltfpack"  # no other tool is part of the deployment
        raise subprocess.TimeoutExpired(command, kwargs["timeout"])

    process = Mock(side_effect=run)
    monkeypatch.setattr(glb_optimizer.subprocess, "run", process)
    result, metadata = glb_optimizer.optimize_glb(original, "gpu")
    assert process.call_count == 1
    assert result == original and not metadata.optimized and metadata.method == "original"

    # An unreadable model never reaches the external tool.
    process.reset_mock()
    assert glb_optimizer.optimize_glb(b"broken" * 20, "gpu")[0] == b"broken" * 20
    process.assert_not_called()


def test_design_rich_shapes_and_render_qa_response(settings, client, monkeypatch):
    from pydantic import ValidationError

    from app import model_jobs, submission_api

    design = model_jobs.Design(
        title=CARD,
        category="gpu",
        shapes=[
            {
                "kind": "extrude",
                "name": "shroud",
                "center": [-58, -20, 150],
                "size": [1, 38, 1],
                "profile": [[-50, -140], [50, -140], [55, 130], [-55, 130]],
                "material": "SFF_Alu_Anodized_Black",
                "metallic": 0.9,
                "roughness": 0.25,
            },
            {
                "kind": "cylinder",
                "name": "fan_well",
                "center": [-58, -32, 100],
                "size": [90, 20, 90],
                "operation": "subtract",
                "target": "shroud",
            },
            {
                "kind": "cone",
                "name": "fan_hub",
                "center": [-58, -30, 100],
                "size": [30, 10, 30],
                "top_ratio": 0.75,
                "material": "SFF_LED_ARGB",
                "emissive_strength": 3.0,
            },
            {
                "kind": "marker",
                "name": "port_12v2x6",
                "center": [-115, -10, 160],
                "extras": {"role": "port", "mountInterface": "power.12v2x6.v1", "extraTravel": [0.0, 0.05, 0.0], "spineFactor": 0.5},
            },
        ],
    )
    assert len(design.shapes) == 4

    # Closing duplicate vertex on extrude profile is normalized cleanly
    closed = model_jobs.Design(
        title=CARD,
        category="gpu",
        shapes=[{
            "kind": "extrude",
            "name": "closed_poly",
            "center": [0, 0, 0],
            "size": [1, 10, 1],
            "profile": [[0, 0], [20, 0], [20, 20], [0, 20], [0, 0]],
        }],
    )
    assert len(closed.shapes[0].profile) == 4

    for bad_shapes in (
        # Missing extrude profile
        [{"kind": "extrude", "name": "bad_extrude", "center": [0, 0, 0], "size": [1, 10, 1]}],
        # Self-intersecting bow-tie profile
        [{"kind": "extrude", "name": "bowtie", "center": [0, 0, 0], "size": [1, 10, 1],
          "profile": [[0, 0], [20, 20], [20, 0], [0, 20]]}],
        # Missing subtract target
        [
            {"kind": "box", "name": "body", "center": [0, 0, 0], "size": [10, 10, 10]},
            {"kind": "box", "name": "cut", "center": [0, 0, 0], "size": [5, 5, 5], "operation": "subtract", "target": "missing"},
        ],
        # Boolean ops cap (> 64 target instances * subtract shapes)
        [
            {"kind": "box", "name": "fin", "center": [0, 0, 0], "size": [10, 10, 1], "repeat": 70, "step": [0, 0, 2]},
            {"kind": "box", "name": "cut", "center": [0, 0, 0], "size": [5, 5, 5], "operation": "subtract", "target": "fin"},
        ],
        # Duplicate marker names
        [
            {"kind": "box", "name": "body", "center": [0, 0, 0], "size": [10, 10, 10]},
            {"kind": "marker", "name": "port_1", "center": [0, 0, 0]},
            {"kind": "marker", "name": "port_1", "center": [1, 0, 0]},
        ],
        # Marker repeat > 1
        [
            {"kind": "box", "name": "body", "center": [0, 0, 0], "size": [10, 10, 10]},
            {"kind": "marker", "name": "port_1", "center": [0, 0, 0], "repeat": 2},
        ],
        # Reserved mate_primary mesh name
        [{"kind": "box", "name": "mate_primary", "center": [0, 0, 0], "size": [10, 10, 10]}],
        # Torus self-intersecting tube_mm
        [{"kind": "torus", "name": "ring", "center": [0, 0, 0], "size": [20, 10, 20], "tube_mm": 12}],
        # Coordinate out of bounds
        [{"kind": "box", "name": "far", "center": [9000, 0, 0], "size": [10, 10, 10]}],
    ):
        with pytest.raises(ValidationError):
            model_jobs.Design(title=CARD, category="gpu", shapes=bad_shapes)

    def fake_wait(job, timeout=35.0):
        (job / "model.glb").write_bytes(pack(scene()))
        (job / "preview.webp").write_bytes(b"RIFF\x04\x00\x00\x00WEBP")
        (job / "sheet.webp").write_bytes(b"RIFF\x08\x00\x00\x00WEBPsheet")
        (job / "metrics.json").write_text(json.dumps({"dimensions_mm": [137.0, 40.0, 304.0], "triangle_count": 2048}))
        (job / "result.json").write_text(json.dumps({"status": "ready"}))
        return {"status": "ready"}

    monkeypatch.setattr(submission_api, "wait_for_job", fake_wait)
    res = client.post(
        API + "/render",
        headers=ADMIN,
        json={
            "title": CARD,
            "category": "gpu",
            "shapes": [{"kind": "box", "name": "card", "center": [0, 0, 0], "size": [137, 40, 304]}],
            "wait": True,
        },
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["status"] == "ready"
    assert body["preview"] and body["inspection_sheet"]
    assert body["metrics"]["dimensions_mm"] == [137.0, 40.0, 304.0]
    assert "verdict" in body["validation"]

    # GET /render/{job_id} returns job artifacts and status
    polled = client.get(f"{API}/render/{body['job_id']}", headers=ADMIN)
    assert polled.status_code == 200 and polled.json()["inspection_sheet"]

    # Registering with mismatched category is rejected
    bad_cat = client.post(
        f"{API}/render/{body['job_id']}/register",
        headers=ADMIN,
        json={"category": "psu", "publish": True},
    )
    assert bad_cat.status_code == 422

    # Ineligible GLB (missing required nodes for case) blocks publish=True on /render and /register
    def fake_wait_bad(job, timeout=35.0):
        (job / "model.glb").write_bytes(pack(scene("gpu")))
        (job / "result.json").write_text(json.dumps({"status": "ready"}))
        return {"status": "ready"}

    monkeypatch.setattr(submission_api, "wait_for_job", fake_wait_bad)
    blocked = client.post(
        API + "/render",
        headers=ADMIN,
        json={
            "title": "Test Case",
            "category": "case",
            "shapes": [{"kind": "box", "name": "shell", "center": [0, 100, 0], "size": [150, 200, 300]}],
            "publish": True,
            "wait": True,
        },
    )
    assert blocked.status_code == 200
    assert blocked.json().get("publish_blocked") is True
    assert "submission" not in blocked.json()
    reg_blocked = client.post(
        f"{API}/render/{blocked.json()['job_id']}/register",
        headers=ADMIN,
        json={"publish": True},
    )
    assert reg_blocked.status_code == 422


# --- SFFWiki account policy for community uploads -------------------------------------------
#  anonymous → 401 / blocked → 403 / pending → review queue / approved → validated immediate publish

PENDING = WikiUser(True, "Newbie", 7, ("*", "user", "pending"))
BLOCKED = WikiUser(True, "Vandal", 9, ("*", "user"), blocked=True)
SERVICE = {"X-Studio-Service-Token": "svc-token", "X-Studio-On-Behalf-Of": "Member"}


def auth_client(settings, editor=None, filter_get=None, **users):
    auth = FakeWikiAuth(users={"member-session": MEMBER, "queue-session": QUEUE_USER, **users})
    editor = editor or FakeWikiEditor()
    adapter = SffwikiAdapter(settings, http_get=filter_get)
    settings.SFFWIKI_MEDIAWIKI_API_URL = "https://sffwiki.org/api.php"
    wiki = FakeMediaWiki(seed=True, created=lambda: [name for name, _ in editor.created])
    verifier = WikiPageVerifier(settings, adapter, wiki.get)
    client = TestClient(create_app(settings, adapter=adapter, wiki_verifier=verifier,
                                   wiki_auth=auth, wiki_editor=editor))
    client.wiki, client.adapter = wiki, adapter
    return client, auth


def browser(session="member-session", **extra):
    return {**BROWSER, "Cookie": f"sffwiki_session={session}", **extra}


@pytest.fixture
def invalidations(monkeypatch):
    calls = []
    original = SffwikiAdapter.invalidate_cache

    def spy(self):
        calls.append(self)
        return original(self)

    monkeypatch.setattr(SffwikiAdapter, "invalidate_cache", spy)
    return calls


def test_upload_requires_login(settings):
    settings.STUDIO_ALLOW_ANON_SUBMISSIONS = False
    c, _ = auth_client(settings)
    with c:
        anonymous = {k: v for k, v in BROWSER.items() if k != "Cookie"}
        res = upload(c, headers=anonymous, author="Spoofed")
        assert res.status_code == 401
        detail = res.json()["detail"]
        assert detail["code"] == "login_required"
        assert detail["message"] == "3D 모델을 업로드하려면 SFFWiki에 로그인해야 합니다."
        assert detail["loginUrl"] == "https://sffwiki.org/index.php?title=Special:UserLogin"
        assert detail["signupUrl"] == "https://sffwiki.org/index.php?title=Special:CreateAccount"
        assert upload(c, headers=browser("expired")).status_code == 401
        assert c.get(QUEUE, headers=ADMIN).json()["total"] == 0


@pytest.mark.parametrize(
    "user,status,code",
    [(BLOCKED, 403, "account_blocked"), (WikiAuthUnavailable("timeout"), 503, "auth_unavailable")],
)
def test_upload_rejects_blocked_or_unverifiable(settings, user, status, code):
    c, _ = auth_client(settings, other=user)
    with c:
        res = upload(c, headers=browser("other"))
        assert res.status_code == status
        assert res.json()["detail"]["code"] == code
        assert c.get(QUEUE, headers=ADMIN).json()["total"] == 0


def test_pending_account_submits_to_review_queue(settings, invalidations):
    editor = FakeWikiEditor()
    c, _ = auth_client(settings, editor=editor, pending=PENDING)
    with c:
        invalidations.clear()
        res = upload(c, headers=browser("pending"), author="ignored")
        assert res.status_code == 201, res.text
        sub = res.json()
        assert sub["status"] == "pending" and sub["author"] == "Newbie" and sub["verifiedAuthor"]
        assert sub["sourceChannel"] == "web_upload" and sub["wikiPageMissing"] is False
        # Pending accounts cannot edit MediaWiki, so a missing page does not block the queue.
        res = upload(c, "Brand New Cooler", "cooler", data=pack(scene("cooler")), headers=browser("pending"))
        assert res.status_code == 201, res.text
        missing = res.json()
        assert missing["status"] == "pending" and missing["wikiPageMissing"] is True
        assert missing["wikiUrl"] == build_wiki_page_url("Brand New Cooler")
        assert missing["submissionType"] == "new"
        assert editor.created == [] and invalidations == []


def test_approved_member_publishes_immediately(settings, invalidations):
    c, _ = auth_client(settings)
    with c:
        own_card(c, "Assembler")
        invalidations.clear()
        res = upload(c, headers=browser(), author="Someone Else", sourceChannel="gpt_plugin")
        assert res.status_code == 201, res.text
        sub = res.json()
        assert sub["status"] == "approved" and sub["publishedGlbUrl"]
        assert sub["author"] == "Assembler" and sub["verifiedAuthor"] and sub["wikiUserId"] == 42
        # Browser uploads are always recorded as direct web uploads.
        assert sub["sourceChannel"] == "web_upload"
        assert invalidations, "catalog cache must be invalidated right after publishing"
        part = next(i for i in c.get(API + "/catalog").json()["parts"] if i["id"] == "rtx-5090-fe")
        assert part["glbUrl"] == sub["publishedGlbUrl"]
        # Members never bypass Datum v2 validation.
        bad = upload(c, headers=browser(), data=pack(scene("cooler")), filename="bad.glb")
        assert bad.status_code == 422 and bad.json()["detail"]["code"] == "glb_validation_failed"


def test_approved_member_creates_missing_wiki_page(settings, invalidations):
    editor = FakeWikiEditor()
    c, _ = auth_client(settings, editor=editor)
    with c:
        for fields in ({"data": b"bad"}, {"submissionType": "update"}):
            assert upload(c, "Brand New Cooler", "cooler", headers=browser(), **fields).status_code == 422
        assert not editor.created
        res = upload(c, "Brand New Cooler", "cooler", data=pack(scene("cooler")), headers=browser())
        assert res.status_code == 201, res.text
        sub = res.json()
        assert sub["status"] == "approved" and sub["wikiPageMissing"] is False
        assert sub["wikiUrl"] == build_wiki_page_url("Brand New Cooler")
        assert editor.created == [("Brand New Cooler", {"sffwiki_session": "member-session"})]


def test_wiki_page_creation_failure_blocks_publish(settings):
    from app.wiki_auth import WikiEditFailed

    c, _ = auth_client(settings, editor=FakeWikiEditor(fail=WikiEditFailed("wiki_unavailable")))
    with c:
        res = upload(c, "Brand New Cooler", "cooler", data=pack(scene("cooler")), headers=browser())
        assert res.status_code == 503
        assert res.json()["detail"]["code"] == "wiki_page_create_failed"
        assert c.get(QUEUE, headers=ADMIN).json()["total"] == 0


def test_submission_type_consistency(settings):
    c, _ = auth_client(settings)
    with c:
        # CARD already has a seed model → "new" is refused, auto/explicit "update" works.
        res = upload(c, headers=browser(), submissionType="new")
        assert res.status_code == 422
        detail = res.json()["detail"]
        assert detail["code"] == "model_already_exists" and detail["existingGlbUrl"] == "/models/RTX5090FE.glb"
        first = own_card(c, "Assembler")
        assert first["submissionType"] == "update" and first["replacedGlbUrl"] == "/models/RTX5090FE.glb"
        page = c.get(API + "/wiki/verify", params={"title": CARD, "category": "gpu"}).json()
        assert page["hasExistingModel"] and page["existingGlbUrl"] == first["publishedGlbUrl"]
        second = upload(c, headers=browser(), submissionType="update", data=pack(scene()) + b"\0" * 4)
        assert second.status_code == 201, second.text
        assert second.json()["replacedGlbUrl"] == first["publishedGlbUrl"]
        # A product without a model cannot be "updated".
        res = upload(c, "Brand New Cooler", "cooler", data=pack(scene("cooler")), headers=browser(),
                     submissionType="update")
        assert res.status_code == 422 and res.json()["detail"]["code"] == "existing_model_required"


def test_verify_reports_existing_render_job(settings):
    settings.STUDIO_SERVICE_TOKEN = "svc-token"
    c, _ = auth_client(settings)
    with c:
        own_card(c, "Member")
        job = render_ready(c, settings, headers=SERVICE)
        reg = c.post(f"{API}/render/{job}/register", headers=SERVICE, json={"publish": True})
        assert reg.status_code == 200, reg.text
        page = c.get(API + "/wiki/verify", params={"title": CARD, "category": "gpu"}).json()
        assert page["existingGlbUrl"] == reg.json()["publishedGlbUrl"]
        assert page["existingRenderJobId"] == job


@pytest.mark.parametrize(
    "headers",
    [
        {"Origin": "https://evil.example"},
        {"Origin": "null"},
        {"Origin": None, "Referer": "https://evil.example/page"},
        {"Origin": None},
        {"X-Studio-Client": None},
        {"X-Studio-Client": "bot"},
    ],
)
def test_upload_csrf(settings, headers):
    c, auth = auth_client(settings)
    with c:
        merged = {k: v for k, v in {**BROWSER, **headers}.items() if v is not None}
        res = upload(c, headers=merged)
        assert res.status_code == 403 and res.json()["detail"]["code"] == "csrf_failed"
        assert auth.calls == 0


@pytest.mark.parametrize(
    "headers",
    [
        {"Origin": "https://sffwiki.org"},
        {"Origin": None, "Referer": "https://sffwiki.org/build-studio/?model=1"},
        {"X-Studio-Client": None, "X-Requested-With": "XMLHttpRequest"},
    ],
)
def test_upload_csrf_allowed_sources(settings, headers):
    c, _ = auth_client(settings)
    with c:
        merged = {k: v for k, v in {**BROWSER, **headers}.items() if v is not None}
        assert upload(c, headers=merged).status_code == 201


def test_admin_and_service_tokens(settings, invalidations):
    settings.STUDIO_SERVICE_TOKEN = "svc-token"
    settings.STUDIO_UPLOAD_RATE_LIMIT_PER_MIN = 100
    c, auth = auth_client(settings)
    with c:
        res = upload(c, headers=ADMIN, author="admin")
        assert res.status_code == 201
        assert res.json()["author"] == "admin" and res.json()["verifiedAuthor"] is False
        assert res.json()["status"] == "pending" and res.json()["sourceChannel"] == "web_upload"
        res = upload(
            c, "lp-p8", "case", headers={**ADMIN, "X-Studio-On-Behalf-Of": "%ED%99%8D%EA%B8%B8%EB%8F%99"},
            author="ignored",
        )
        assert res.status_code == 201
        assert res.json()["author"] == "홍길동" and res.json()["verifiedAuthor"] is True
        assert res.json()["sourceChannel"] == "gpt_plugin"
        assert upload(c, headers={"X-Studio-Admin-Token": "wrong"}).status_code == 403
        assert upload(c, headers={**ADMIN, "X-Studio-On-Behalf-Of": "Bad|Name"}).status_code == 422

        # Service token: review queue by default …
        queued = upload(c, "New Cooler", "cooler", data=pack(scene("cooler")), headers=SERVICE)
        assert queued.status_code == 201, queued.text
        body = queued.json()
        assert body["status"] == "pending" and body["author"] == "Member" and body["verifiedAuthor"]
        assert body["sourceChannel"] == "gpt_plugin" and body["wikiPageMissing"] is True
        # … immediate publish for approved members (validated, page must already exist).
        own_card(c, "Member")
        invalidations.clear()
        published = upload(c, headers=SERVICE, autoApprove="true", data=pack(scene()) + b"\0" * 8)
        assert published.status_code == 201, published.text
        assert published.json()["status"] == "approved" and invalidations
        bad = upload(c, headers=SERVICE, autoApprove="true", data=pack(scene("cooler")), filename="x.glb")
        assert bad.status_code == 422 and bad.json()["detail"]["code"] == "glb_validation_failed"
        missing = upload(c, "Another Cooler", "cooler", data=pack(scene("cooler")), headers=SERVICE,
                         autoApprove="true")
        assert missing.status_code == 422 and missing.json()["detail"]["code"] == "wiki_page_required"

        assert upload(c, headers={"X-Studio-Service-Token": "svc-token"}).status_code == 422
        assert upload(c, headers={**SERVICE, "X-Studio-Service-Token": "wrong"}).status_code == 403
        settings.STUDIO_SERVICE_TOKEN = None
        assert upload(c, headers=SERVICE).status_code == 403
        assert auth.calls == 0


def test_admin_auto_approve_invalidates_cache(settings, invalidations):
    c, _ = auth_client(settings)
    with c:
        invalidations.clear()
        res = c.post(
            QUEUE,
            headers=ADMIN,
            data={"wikiTitle": CARD, "category": "gpu", "autoApprove": "true"},
            files={"file": ("card.glb", pack(scene()), "model/gltf-binary")},
        )
        assert res.status_code == 201 and res.json()["status"] == "approved"
        assert invalidations


def test_admin_approval_invalidates_cache(settings, invalidations):
    c, _ = auth_client(settings)
    with c:
        sub = upload(c).json()
        invalidations.clear()
        assert c.post(QUEUE + "/" + sub["id"] + "/approve", headers=ADMIN).status_code == 200
        assert invalidations


def test_auth_can_be_disabled(settings):
    settings.STUDIO_REQUIRE_AUTH = False
    c, _ = auth_client(settings)
    with c:
        res = upload(c, headers={}, author="Anon")
        assert res.status_code == 201
        assert res.json()["author"] == "Anon" and res.json()["verifiedAuthor"] is False
        assert res.json()["status"] == "pending"
        assert upload(c, "missing", headers={}).json()["detail"]["code"] == "wiki_page_required"
        me = c.get(API + "/me").json()
        assert me["canUpload"] is True and me["canPublishImmediately"] is True and me["authRequired"] is False


def test_me_endpoint(settings):
    settings.STUDIO_ALLOW_ANON_SUBMISSIONS = False
    c, _ = auth_client(settings, pending=PENDING, blocked=BLOCKED, down=WikiAuthUnavailable("x"))
    with c:
        anon = c.get(API + "/me")
        assert anon.status_code == 200 and anon.headers["cache-control"] == "no-store"
        body = anon.json()
        assert body["authenticated"] is False and body["canUpload"] is False
        assert body["canPublishImmediately"] is False
        assert body["reason"] == "login_required" and body["authUnavailable"] is False
        assert body["loginUrl"].endswith("Special:UserLogin")
        assert body["signupUrl"].endswith("Special:CreateAccount")

        member = c.get(API + "/me", headers={"Cookie": "sffwiki_session=member-session"}).json()
        assert member["authenticated"] and member["canUpload"] and member["canPublishImmediately"]
        assert member["username"] == "Assembler" and member["userId"] == 42 and member["reason"] is None

        pending = c.get(API + "/me", headers={"Cookie": "sffwiki_session=pending"}).json()
        assert pending["pending"] and pending["canUpload"] and not pending["canPublishImmediately"]
        assert pending["reason"] == "approval_pending"
        blocked = c.get(API + "/me", headers={"Cookie": "sffwiki_session=blocked"}).json()
        assert blocked["blocked"] and not blocked["canUpload"] and blocked["reason"] == "account_blocked"
        down = c.get(API + "/me", headers={"Cookie": "sffwiki_session=down"})
        assert down.status_code == 200
        assert down.json()["authUnavailable"] and not down.json()["canUpload"]


def test_site_url_setting(settings):
    settings.SFFWIKI_SITE_URL = "https://wiki.example/"
    c, _ = auth_client(settings)
    with c:
        body = c.get(API + "/me").json()
        assert body["loginUrl"] == "https://wiki.example/index.php?title=Special:UserLogin"
        merged = {**BROWSER, "Origin": "https://wiki.example"}
        assert upload(c, headers=merged).status_code == 201


def test_build_save_stays_anonymous(settings):
    from test_studio_api import build_payload

    c, auth = auth_client(settings)
    with c:
        res = c.post(API + "/builds", json=build_payload(title="anon build"))
        assert res.status_code == 201, res.text
        assert auth.calls == 0


def test_legacy_submission_payload_deserializes(settings):
    from app.models import ModelSubmission

    with TestClient(create_app(settings)) as c:
        sub = upload(c).json()
    new_fields = ("verifiedAuthor", "wikiUserId", "submissionType", "sourceChannel", "renderJobId",
                  "replacedGlbUrl", "wikiPageMissing")
    legacy = {k: v for k, v in sub.items() if k not in new_fields}
    record = ModelSubmission.model_validate(legacy)
    assert record.verifiedAuthor is False and record.wikiUserId is None
    assert record.submissionType == "new" and record.sourceChannel == "web_upload"
    assert record.renderJobId is None and record.replacedGlbUrl is None and record.wikiPageMissing is False


# --- GPT plugin render jobs for members -----------------------------------------------------

RENDER_PAYLOAD = {
    "title": CARD,
    "category": "gpu",
    "shapes": [{"kind": "box", "name": "card", "center": [0, 0, 0], "size": [137, 40, 304]}],
    "wait": False,
}


def render_ready(c, settings, headers, glb=None, **over):
    res = c.post(API + "/render", headers=headers, json={**RENDER_PAYLOAD, **over})
    assert res.status_code == 200, res.text
    body = res.json()
    job_dir = settings.STUDIO_JOBS_DIR / body["job_id"]
    (job_dir / "model.glb").write_bytes(glb or pack(scene()))
    (job_dir / "result.json").write_text(json.dumps({"status": "ready"}))
    return body["job_id"]


def test_member_render_owner_isolation_and_register(settings, invalidations):
    settings.STUDIO_SERVICE_TOKEN = "svc-token"
    other = {**SERVICE, "X-Studio-On-Behalf-Of": "Someone"}
    c, _ = auth_client(settings)
    with c:
        res = c.post(API + "/render", headers=SERVICE, json=RENDER_PAYLOAD)
        assert res.status_code == 200
        body = res.json()
        assert body["existing_model"]["exists"] is True
        assert body["existing_model"]["suggestedSubmissionType"] == "update"
        meta = json.loads((settings.STUDIO_JOBS_DIR / body["job_id"] / "meta.json").read_text())
        assert meta["owner"] == "Member"

        job = render_ready(c, settings, SERVICE)
        polled = c.get(f"{API}/render/{job}", headers=SERVICE)
        assert polled.status_code == 200 and polled.json()["design"]["shapes"][0]["name"] == "card"
        assert c.get(f"{API}/render/{job}", headers=other).status_code == 403
        assert c.post(f"{API}/render/{job}/register", headers=other, json={"publish": False}).status_code == 403
        assert c.get(f"{API}/render/{job}").status_code == 403

        bad = c.post(f"{API}/render/{job}/register", headers=SERVICE,
                     json={"publish": False, "submission_type": "new"})
        assert bad.status_code == 422 and bad.json()["detail"]["code"] == "model_already_exists"

        queued = c.post(f"{API}/render/{job}/register", headers=SERVICE,
                        json={"publish": False, "submission_type": "update", "note": "fan blades"})
        assert queued.status_code == 200, queued.text
        sub = queued.json()
        assert sub["status"] == "pending" and sub["author"] == "Member" and sub["verifiedAuthor"]
        assert sub["sourceChannel"] == "gpt_plugin" and sub["renderJobId"] == job
        assert sub["submissionType"] == "update" and sub["replacedGlbUrl"] == "/models/RTX5090FE.glb"

        own_card(c, "Member")
        job2 = render_ready(c, settings, SERVICE, glb=pack(scene()) + b"\0" * 4)
        invalidations.clear()
        published = c.post(f"{API}/render/{job2}/register", headers=SERVICE, json={"publish": True})
        assert published.status_code == 200, published.text
        assert published.json()["status"] == "approved" and invalidations
        # Published jobs become a read-only reference for anyone improving the model …
        reference = c.get(f"{API}/render/{job2}", headers=other)
        assert reference.status_code == 200 and reference.json()["design"]["title"] == CARD
        # … but only the owner may register them.
        assert c.post(f"{API}/render/{job2}/register", headers=other, json={"publish": False}).status_code == 403


def test_member_render_requires_existing_page_to_publish(settings):
    settings.STUDIO_SERVICE_TOKEN = "svc-token"
    c, _ = auth_client(settings)
    with c:
        job = render_ready(c, settings, SERVICE, title="Unknown GPU")
        res = c.post(f"{API}/render/{job}/register", headers=SERVICE, json={"publish": True})
        assert res.status_code == 422 and res.json()["detail"]["code"] == "wiki_page_required"
        queued = c.post(f"{API}/render/{job}/register", headers=SERVICE, json={"publish": False})
        assert queued.status_code == 200 and queued.json()["wikiPageMissing"] is True


def test_member_render_rate_limit(settings):
    settings.STUDIO_SERVICE_TOKEN = "svc-token"
    settings.STUDIO_RENDER_RATE_LIMIT_PER_MIN = 2
    c, _ = auth_client(settings)
    with c:
        for _ in range(2):
            assert c.post(API + "/render", headers=SERVICE, json=RENDER_PAYLOAD).status_code == 200
        limited = c.post(API + "/render", headers=SERVICE, json=RENDER_PAYLOAD)
        assert limited.status_code == 429 and limited.json()["detail"]["code"] == "render_rate_limited"
        # Admin renders are not throttled.
        assert c.post(API + "/render", headers=ADMIN, json=RENDER_PAYLOAD).status_code == 200


def test_render_requires_a_token(settings):
    c, _ = auth_client(settings)
    with c:
        assert c.post(API + "/render", json=RENDER_PAYLOAD).status_code == 403
        assert c.post(API + "/render", headers=SERVICE, json=RENDER_PAYLOAD).status_code == 403


# --- Non-GLB conversion ---------------------------------------------------------------------

def convert_client(settings, converter, **users):
    auth = FakeWikiAuth(users={"member-session": MEMBER, "queue-session": QUEUE_USER, **users})
    return TestClient(create_app(settings, wiki_auth=auth, wiki_editor=FakeWikiEditor(), converter=converter))


def convert(c, name="part.stl", data=b"solid x", headers=None, **fields):
    return c.post(API + "/convert", headers=browser() if headers is None else headers,
                  data={"category": "cooler", **fields}, files={"file": (name, data, "application/octet-stream")})


def test_convert_endpoint(settings):
    from app.converter import ConversionResult

    calls = []

    def fake(settings_, data, ext, category, interface):
        calls.append((data, ext, category, interface))
        return ConversionResult(b"glTF-converted", {"autoMatePrimary": True})

    with convert_client(settings, fake, blocked=BLOCKED) as c:
        res = convert(c)
        assert res.status_code == 200
        assert res.content == b"glTF-converted" and res.headers["content-type"] == "model/gltf-binary"
        assert res.headers["x-converted-from"] == ".stl" and res.headers["x-auto-mate-primary"] == "true"
        assert calls == [(b"solid x", ".stl", "cooler", "cooler.cpu.v1")]
        # Pending accounts may convert as well (they can submit to the review queue).
        assert convert(c, "a.blend", headers=browser("queue-session")).status_code == 200
        assert convert(c, "a.fbx", category="psu", mountInterface="psu.atx.v1").status_code == 200
        assert calls[-1][2:] == ("psu", "psu.atx.v1")
        assert convert(c, "a.glb").json()["detail"]["code"] == "unsupported_format"
        assert convert(c, "a.exe").status_code == 422
        assert convert(c, headers={k: v for k, v in BROWSER.items() if k != "Cookie"}).status_code == 401
        assert convert(c, headers=browser("blocked")).status_code == 403
        assert convert(c, headers={"Cookie": "sffwiki_session=member-session"}).status_code == 403


@pytest.mark.parametrize("code,status", [("converter_unavailable", 503), ("conversion_failed", 422)])
def test_convert_errors(settings, code, status):
    from app.converter import ConversionFailed, ConverterUnavailable

    def fake(*args):
        raise ConverterUnavailable("down") if code == "converter_unavailable" else ConversionFailed("bad mesh")

    with convert_client(settings, fake) as c:
        res = convert(c)
        assert res.status_code == status and res.json()["detail"]["code"] == code


def test_convert_limits(settings):
    from app.converter import ConversionResult

    settings.STUDIO_MAX_CONVERT_BYTES = 64
    settings.STUDIO_RENDER_RATE_LIMIT_PER_MIN = 2
    with convert_client(settings, lambda *a: ConversionResult(b"glTF")) as c:
        assert convert(c, data=b"x" * 65).status_code == 413
        assert convert(c).status_code == 200
        assert convert(c).status_code == 429


def test_converter_queue_roundtrip(settings, tmp_path):
    """convert_to_glb ↔ process_convert through the shared jobs directory with a stub Blender."""
    import os
    import threading
    import time as _time

    from app import model_jobs
    from app.converter import ConversionFailed, ConverterUnavailable, convert_to_glb

    root = settings.STUDIO_JOBS_DIR
    root.mkdir(parents=True, exist_ok=True)
    with pytest.raises(ConverterUnavailable):
        convert_to_glb(settings, b"solid", ".stl", "cooler", "cooler.cpu.v1")

    stub = tmp_path / "blender"
    args_log = tmp_path / "args.txt"
    stub.write_text(
        "#!/bin/sh\n"
        f"echo \"$@\" > {args_log}\n"
        "while [ \"$1\" != \"--\" ]; do shift; done; shift\n"
        "printf 'glTFstub' > \"$2\"\n"
        "printf '{\"autoMatePrimary\": true}' > \"$(dirname \"$2\")/convert-report.json\"\n"
    )
    os.chmod(stub, 0o755)
    (root / model_jobs.WORKER_HEARTBEAT).touch()
    stop = threading.Event()

    def worker():
        while not stop.is_set():
            for request in (root / model_jobs.CONVERT_QUEUE).glob("*/convert.json"):
                if not (request.parent / "result.json").is_file():
                    model_jobs.process_convert(request.parent, executable=str(stub))
            _time.sleep(0.05)

    thread = threading.Thread(target=worker, daemon=True)
    thread.start()
    try:
        result = convert_to_glb(settings, b"solid", ".stl", "cooler", "cooler.cpu.v1")
        assert result.glb == b"glTFstub" and result.auto_mate_primary
        argv = args_log.read_text()
        assert "--factory-startup" in argv and "--disable-autoexec" in argv and "convert_model.py" in argv
        assert argv.rstrip().endswith("cooler cooler.cpu.v1")
        assert not list((root / model_jobs.CONVERT_QUEUE).iterdir())
        with pytest.raises(ConversionFailed):
            convert_to_glb(settings, b'{"buffers": [{"uri": "/etc/passwd"}]}', ".gltf", "cooler")
    finally:
        stop.set()
        thread.join(2)


def test_wiki_page_creator():
    from app.wiki_auth import DRAFT_SUMMARY, WikiEditFailed, WikiPageCreator, draft_page_text

    conf = StudioSettings(_env_file=None, SFFWIKI_AUTH_API_URL="http://mediawiki/api.php")
    calls = []

    def http(method, url, params, cookies):
        calls.append((method, url, params, cookies))
        if "titles" in params:
            return {"query": {"pages": [{"title": "New Part", "pageid": 1, "ns": 0}]}}
        if params["action"] == "query":
            return {"query": {"tokens": {"csrftoken": "tok+\\"}}}
        return responses.pop(0)

    responses = [{"edit": {"result": "Success", "title": "New Part", "new": True}},
                 {"error": {"code": "articleexists", "info": "exists"}},
                 {"error": {"code": "permissiondenied", "info": "no"}}]
    creator = WikiPageCreator(conf, http)
    cookies = {"sffwiki_session": "abc"}
    assert creator.create_if_missing("New Part", cookies) == "created"
    edit = calls[1][2]
    assert calls[1][0] == "POST" and calls[1][1] == "http://mediawiki/api.php"
    assert edit["createonly"] == "1" and edit["title"] == "New Part" and edit["summary"] == DRAFT_SUMMARY
    assert edit["text"] == draft_page_text("New Part") and edit["token"] == "tok+\\"
    assert "'''New Part'''은(는) SFFWiki 3D Build Studio" in edit["text"] and "== 개요 ==" in edit["text"]
    assert creator.create_if_missing("New Part", cookies) == "exists"  # never overwritten
    with pytest.raises(WikiEditFailed):
        creator.create_if_missing("New Part", cookies)
    with pytest.raises(WikiEditFailed):
        creator.create_if_missing("New Part", {})

    anon = WikiPageCreator(conf, lambda *a: {"query": {"tokens": {"csrftoken": "+\\"}}})
    with pytest.raises(WikiEditFailed) as exc:
        anon.create_if_missing("X", cookies)
    assert exc.value.code == "login_required"

    from app.wiki_auth import mediawiki_headers
    assert mediawiki_headers(conf, "http://mediawiki/api.php") == {
        "User-Agent": "SFFWiki-BuildStudio/1.0", "Host": "sffwiki.org", "X-Forwarded-Proto": "https"}


def test_blocked_service_user_cannot_publish(settings):
    settings.STUDIO_SERVICE_TOKEN = "svc-token"
    c, _ = auth_client(settings, **{"service-member": BLOCKED})
    with c:
        res = upload(c, headers=SERVICE, autoApprove="true")
        assert res.status_code == 403
        assert res.json()["detail"]["code"] == "account_blocked"


def test_oversized_conversion_rejected_before_read(settings, monkeypatch):
    from pathlib import Path
    from app import converter
    from app.model_jobs import WORKER_HEARTBEAT

    settings.STUDIO_MAX_UPLOAD_BYTES = 8
    settings.STUDIO_JOBS_DIR.mkdir(exist_ok=True)
    (settings.STUDIO_JOBS_DIR / WORKER_HEARTBEAT).touch()

    def complete(job, timeout):
        (job / "model.glb").write_bytes(b"glTF" + bytes(5))
        return {"status": "ready"}

    read = Path.read_bytes

    def bounded_read(path):
        assert path.name != "model.glb"
        return read(path)

    monkeypatch.setattr(converter, "wait_for_convert", complete)
    monkeypatch.setattr(Path, "read_bytes", bounded_read)
    with convert_client(settings, converter.convert_to_glb) as c:
        response = convert(c)
        assert response.status_code == 413
        assert response.json()["detail"]["code"] == "converted_glb_too_large"


def test_register_rendered_model_over_lowered_upload_limit_returns_422(settings):
    settings.STUDIO_MAX_UPLOAD_BYTES = 100
    with TestClient(create_app(settings)) as c:
        payload = {
            "title": CARD,
            "category": "gpu",
            "shapes": [{"kind": "box", "name": "card", "center": [0, 0, 0], "size": [137, 40, 304]}],
            "wait": False,
        }
        job = c.post(API + "/render", headers=ADMIN, json=payload).json()
        (settings.STUDIO_JOBS_DIR / job["job_id"] / "model.glb").write_bytes(pack(scene()))
        reg = c.post(f"{API}/render/{job['job_id']}/register", headers=ADMIN, json={"publish": True})
        assert reg.status_code == 422, reg.text
        assert reg.json()["detail"]["code"] == "glb_validation_failed"


def test_case_approval_checks_final_bytes_before_publish(client, monkeypatch):
    from app.adapters import glb_optimizer

    submission = upload(client, "lp-p8", "case").json()
    broken = scene("case")
    broken["nodes"][0]["extras"]["travel"] = [0, 100, 0]
    monkeypatch.setattr(glb_optimizer, "optimize_glb", lambda *_: (pack(broken), None))
    response = client.post(QUEUE + "/" + submission["id"] + "/approve", headers=ADMIN)
    assert response.status_code == 409
    assert "패널" in response.text

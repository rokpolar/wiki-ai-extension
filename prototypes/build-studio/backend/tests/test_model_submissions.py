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
from app.wiki_verifier import WikiPageVerifier, build_wiki_page_url

API = "/api/studio"
QUEUE = API + "/submissions"
ADMIN = {"X-Studio-Admin-Token": "test-token"}
CARD = "NVIDIA GeForce RTX 5090 Founders Edition"
REQUIRED = {
    "case": ["mate_primary", "socket_mobo_itx"],
    "mobo": ["mate_primary", "socket_cooler_cpu", "socket_dimm_1", "socket_gpu_pcie"],
    "aio": ["mate_primary", "port_tube_1", "port_tube_2"],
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
    "psu": "psu.sfx.v1",
    "ram": "dimm.ddr5.v1",
    "fan_top": "fan.120.v1",
    "fan_rear": "fan.120.v1",
}


def scene(category="gpu"):
    bounds = {
        "gpu": ([-0.135, -0.036, -0.0875], [0.002, 0.004, 0.2165]),
        "mobo": ([0.0, 0.0, 0.0], [0.17, 0.03, 0.17]),
        "case": ([-0.085, 0.0, -0.165], [0.085, 0.262, 0.165]),
        "psu": ([-0.0625, -0.03175, 0.0], [0.0625, 0.03175, 0.1]),
        "ram": ([-0.067, 0.0, -0.004], [0.067, 0.044, 0.004]),
        "fan_top": ([-0.06, 0.0, -0.06], [0.06, 0.025, 0.06]),
        "fan_rear": ([-0.06, 0.0, -0.06], [0.06, 0.025, 0.06]),
    }.get(category, ([-0.0475, 0.0, -0.04725], [0.0475, 0.047, 0.04725]))
    bmin, bmax = bounds
    nodes = [{"mesh": 0}]
    for i, n in enumerate(REQUIRED[category]):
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
        nodes.append(dict(name="socket_fan_rear_1", translation=[0, 0.05, 0]))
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
    assert len(rules["categories"]) == 9
    assert rules["categories"]["aio"]["targetPartCategory"] == "cooler"
    assert rules["categories"]["case"]["budgets"]["maxUploadBytes"] == 15728640
    assert rules["categories"]["psu"]["mountInterfaces"] == ["psu.sfx.v1", "psu.atx.v1", "psu.flex_atx.v1"]
    for key, names in REQUIRED.items():
        assert rules["categories"][key]["requiredNodes"] == names
    assert "socket_mobo_itx" in {r["parentNode"] for r in rules["matingRelationships"]}
    assert "socket_psu_atx" in {r["parentNode"] for r in rules["matingRelationships"]}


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


@pytest.mark.parametrize("title", ["", " ", "User:Bob", "파일:예시", "TEMPLATE:abc", "A\nB", "A|B"])
def test_invalid_title(client, title):
    assert client.get(API + "/wiki/verify", params={"title": title}).status_code == 422


def media_client(settings, missing):
    settings.SFFWIKI_MEDIAWIKI_API_URL = "https://sffwiki.org/api.php"
    adapter = SffwikiAdapter(settings)

    def get(url):
        params = parse_qs(urlsplit(url).query)
        if params["action"] == ["opensearch"]:
            assert params["namespace"] == ["0"]
            return ["NVIDIA", [CARD, "NVIDIA New", "NVIDIA New", "File:Other"], [], []]
        assert params["redirects"] == ["1"] and params["formatversion"] == ["2"]
        title = params["titles"][0]
        page = dict(
            ns=1 if title == "nonmain" else 0,
            title=CARD if title == "redirect" else title,
            pageid=12,
            fullurl="https://invalid.example",
        )
        if title in missing:
            page["missing"] = True
        return {"query": {"pages": [page]}}

    return TestClient(
        create_app(settings, adapter=adapter, wiki_verifier=WikiPageVerifier(settings, adapter, get))
    )


def test_mediawiki(settings):
    with media_client(settings, {"Lost Page", CARD}) as c:
        page = c.get(API + "/wiki/verify?title=redirect").json()
        assert page["source"] == "mediawiki" and page["matchedId"] == "rtx-5090-fe"
        assert page["wikiUrl"] == build_wiki_page_url(CARD)
        assert not c.get(API + "/wiki/verify?title=nonmain").json()["exists"]
        missing = c.get(API + "/wiki/verify?title=Lost+Page").json()
        assert missing["createUrl"] == "https://sffwiki.org/index.php/Lost_Page?action=edit"
        assert not missing["exists"]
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
    "category", ["case", "gpu", "mobo", "cooler", "aio", "ram", "psu", "fan_top", "fan_rear"]
)
def test_valid_scene(category):
    result = validate_glb_bytes(pack(scene(category)), category)
    assert result.verdict == "pass" and result.eligibleForSubmission
    assert (
        result.metrics.triangles == result.metrics.meshes == result.metrics.standardMaterialCount == 1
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
    fan = doc["nodes"][-1]
    fan["extras"] = dict(zone="rear", sizes_mm=[92], max_thickness_mm=25, default_dir="exhaust")
    assert levels(validate_glb_bytes(pack(doc), "case"))["fan-sockets"] == "pass"
    fan["extras"]["sizes_mm"] = [100]
    fan["translation"] = [1, 0, 0]
    checks = levels(validate_glb_bytes(pack(doc), "case"))
    assert checks["fan-sockets"] == checks["nodes"] == "warn"
    doc = scene("aio")
    doc["nodes"][3]["translation"] = [0.01, 0, 0]
    assert levels(validate_glb_bytes(pack(doc), "aio"))["nodes"] == "warn"


def test_budgets_dimensions_materials():
    doc = scene()
    for target, severity in [
        ([304, 137], "pass"),
        ([45], "pass"),
        ([55], "warn"),
        ([304, 304], "fail"),
    ]:
        assert levels(validate_glb_bytes(pack(doc), "gpu", target))["db-dims"] == severity
    doc["accessors"].append(dict(count=450003))
    doc["meshes"][0]["primitives"][0]["indices"] = 1
    doc["materials"] = [
        dict(
            doubleSided=True, pbrMetallicRoughness=dict(baseColorFactor=[0, 0, 0, 1], roughnessFactor=0)
        )
    ]
    result = validate_glb_bytes(pack(doc), "gpu")
    assert levels(result)["tris"] == "fail" and levels(result)["materials"] == "warn"
    assert len(result.metrics.materialIssues) == 3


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


def upload(c, title=CARD, category="gpu", data=None, filename="card.glb", **fields):
    return c.post(
        QUEUE,
        data=dict(wikiTitle=title, category=category, **fields),
        files={
            "file": (filename, pack(scene(category)) if data is None else data, "model/gltf-binary")
        },
    )


def test_upload_errors(client):
    for response, code in [
        (upload(client, "missing"), "wiki_page_required"),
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
    for size, expected in [(2 * 1024**2, "warn"), (5 * 1024**2 + 1, "fail")]:
        assert levels(validate_glb_bytes(raw.ljust(size, b"\0"), "gpu"))["size"] == expected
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
    monkeypatch.setattr(r2, "upload", lambda settings, name, data: f"https://models.sffwiki.org/community/{name}")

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


def test_glb_optimizer_tries_node_after_cli_failure(monkeypatch):
    from app import glb_optimizer

    original = pack(dict(scene(), asset={"version": "2.0", "generator": "x" * 500}))
    output = pack(dict(scene(), extensionsUsed=["EXT_meshopt_compression"]))
    monkeypatch.setattr(glb_optimizer.shutil, "which", lambda name: f"/bin/{name}")

    def run(command, **kwargs):
        if command[0] == "/bin/gltfpack":
            raise subprocess.TimeoutExpired(command, kwargs["timeout"])
        assert command[0] == "/bin/node" and Path(command[1]).name == "optimize-glb.mjs"
        assert Path(command[2]).read_bytes() == original
        Path(command[3]).write_bytes(output)

    process = Mock(side_effect=run)
    monkeypatch.setattr(glb_optimizer.subprocess, "run", process)
    result, metadata = glb_optimizer.optimize_glb(original, "gpu")
    assert process.call_count == 2
    assert result == output and metadata.optimized and metadata.method == "node-meshopt"

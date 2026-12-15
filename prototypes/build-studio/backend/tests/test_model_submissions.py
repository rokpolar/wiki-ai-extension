"""Stage 1 integration tests. No external HTTP or shared catalog state."""

import json
import struct
from urllib.parse import parse_qs, urlsplit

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
        assert c.get(API + "/wiki/audit?live=true").json()["missingWikiCount"] == 1
        items = c.get(API + "/wiki/search?q=NVIDIA").json()["items"]
        titles = [i["wikiTitle"] for i in items]
        assert CARD in titles and "NVIDIA New" in titles
        assert titles.index(CARD) < titles.index("NVIDIA New")


def test_filter_fallback(settings):
    def unavailable(url):
        raise OSError("offline")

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
    for api in (settings.SFFWIKI_MEDIAWIKI_API_URL, None):
        settings.SFFWIKI_MEDIAWIKI_API_URL = api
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
    assert client.get(url).json() == sub
    assert client.get(QUEUE + "?q=assembler&category=gpu&status=pending").json()["items"] == [sub]
    assert client.get(QUEUE + "?offset=1").json()["items"] == []
    raw = pack(scene())
    file = client.get(url + "/file")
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
    assert client.get(url + "/file").status_code == 404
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


def test_existing_parametric_part(settings):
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
        approved = c.post(
            f"{API}/submissions/{sub_id}/approve",
            headers={"X-Studio-Admin-Token": settings.STUDIO_ADMIN_TOKEN},
        )
        assert approved.status_code == 200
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


def test_r2_publish_and_direct_registration(settings, monkeypatch, tmp_path):
    from app import r2

    settings.STUDIO_JOBS_DIR = tmp_path / "jobs"
    settings.STUDIO_R2_ACCOUNT = "a" * 32
    settings.STUDIO_R2_BUCKET = "test"
    monkeypatch.setattr(r2, "upload", lambda *args: "https://models.sffwiki.org/test.glb")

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
        redirect = c.get(record["publishedGlbUrl"], follow_redirects=False)
        assert redirect.status_code == 308 and redirect.headers["location"] == "https://models.sffwiki.org/test.glb"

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

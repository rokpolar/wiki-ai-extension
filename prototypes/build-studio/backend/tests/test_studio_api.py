import json

import fakeredis
import pytest
from fastapi.testclient import TestClient

from app.compatibility import DISCLAIMER
from app.config import STUDIO_ROOT, StudioSettings
from app.main import create_app
from app.sffwiki_adapter import TEMPLATE_CATEGORY, SffwikiAdapter, parse_sffwiki_group_payload
from app.storage import (InvalidBuildId, RateLimiter, RedisBuildStore,
                         SqliteBuildStore)

SEL = {"mobo": "rog-b850i", "ram": "trident-z5-rgb", "gpu": "rtx-5090-fe", "psu": "sf1000",
       "cooler": "pa120-mini", "fan_top": "nf-a12x25-brown", "fan_rear": None}


def build_payload(**over):
    p = {"caseId": "lp-p8", "selection": SEL, "studioConfig": {"preset": "white-studio"},
         "airflow": {"top": "exhaust"}, "title": "t"}
    p.update(over)
    return p


def mk_client(tmp_path, **kw):
    settings = StudioSettings(STUDIO_DB_PATH=str(tmp_path / "b.db"), **kw)
    return TestClient(create_app(settings), client=("127.0.0.1", 50000)), settings


@pytest.fixture
def client(tmp_path):
    return mk_client(tmp_path)[0]


@pytest.fixture
def dev_client(seed_with_dev_parts, client):
    return client


def compat(client, case, selection, spine=None):
    body = {"caseId": case, "selection": {**SEL, **selection}}
    if spine is not None:
        body["spineSlotMode"] = spine
    r = client.post("/api/studio/compatibility", json=body)
    assert r.status_code == 200, r.text
    return r.json()


def msgs(data, level=None):
    return [n["message"] for n in data["notices"] if level is None or n["level"] == level]


# ---------- config / health / catalog
def test_relative_db_path_resolves_against_studio_root(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    s = StudioSettings()
    assert s.db_path == STUDIO_ROOT / "backend/data/studio_builds.db"
    assert StudioSettings(STUDIO_DB_PATH="/abs/x.db").db_path.as_posix() == "/abs/x.db"


def test_health(client):
    d = client.get("/api/studio/health").json()
    assert d["status"] == "ok" and d["storageBackend"] == "sqlite" and d["cases"] == 15 and d["parts"] == 41


def test_catalog_full_and_glb_bindings(client):
    d = client.get("/api/studio/catalog").json()
    assert d["source"] == "seed" and len(d["cases"]) == 15
    parts = {p["id"]: p for p in d["parts"]}
    gpu = parts["rtx-5090-fe"]
    assert gpu["modelTier"] == "glb" and gpu["glbUrl"] == "/models/RTX5090FE.glb"
    assert "glbTransform" not in gpu and "radiatorGlbTransform" not in gpu  # datum v2: GLB origin == mate_primary
    assert gpu["mountInterface"] == "pcie.x16.v1"
    assert parts["sf1000"]["specs"]["cableLengthsMm"] == {"atx24": 300, "eps8": 400, "12v2x6": 400, "pcie8": 400}
    assert parts["loki-1000-sfxl"]["specs"]["cableLengthsMm"]["eps8"] == 550
    assert parts["seasonic-focus-gx-1000"]["specs"]["cableLengthsMm"]["atx24"] == 610
    assert not parts["enhance-enp-7660l"]["specs"].get("cableLengthsMm")
    assert parts["seasonic-focus-gx-1000"]["mountInterface"] == "psu.atx.v1"
    assert parts["sf1000"]["mountInterface"] == "psu.sfx.v1" and parts["loki-1000-sfxl"]["mountInterface"] == "psu.sfx.v1"
    assert parts["enhance-enp-7660l"]["mountInterface"] == "psu.flex_atx.v1"
    assert {c["id"]: c["supportedPsuInterfaces"] for c in d["cases"]} == {
        "lp-p8": ["psu.flex_atx.v1", "psu.sfx.v1"], "formd-t1": ["psu.flex_atx.v1", "psu.sfx.v1"],
        "dan-a4-h2o": ["psu.sfx.v1"],
        "fractal-design-terra": ["psu.sfx.v1"],
        "fractal-design-ridge": ["psu.sfx.v1"],
        "jonsplus-z20": ["psu.sfx.v1", "psu.atx.v1"],
        "fractal-design-mood": ["psu.sfx.v1"],
        "fractal-design-meshify-2": ["psu.atx.v1", "psu.sfx.v1"],
        "fractal-design-define-7": ["psu.atx.v1", "psu.sfx.v1"],
        "fractal-design-north": ["psu.atx.v1", "psu.sfx.v1"],
        "mcprue-apollo-s-v5": ["psu.sfx.v1"],
        "hyte-x50": ["psu.atx.v1", "psu.sfx.v1"],
        "fractal-design-north-xl": ["psu.atx.v1", "psu.sfx.v1"],
        "deepcool-ch170": ["psu.sfx.v1", "psu.atx.v1"],
        "ncase-m2-round": ["psu.atx.v1", "psu.sfx.v1"],
    }
    assert {p["id"] for p in d["parts"] if p["modelTier"] == "glb"} == {
        "nh-l12s",
        "is-55-black",
        "axp120-x67",
        "nh-u12a-chromax-black",
        "krakencore240",
        "emtek-rtx-3050-storm-x-nano",
        "msi-rtx-5060-ventus-2x-oc",
        "sapphire-rx-9060-xt-pulse-oc",
        "gainward-rtx-5070-ti-phoenix-s",
        "sapphire-rx-9070-xt-pulse",
        "rog-b850i", "trident-z5-rgb", "trident-z5-royal-silver", "tcreate-expert-black", "tcreate-expert-white",
        "rtx-5090-fe", "rtx-4000-sff-ada", "radeon-pro-w7500", "msi-rtx-5080-inspire-3x-oc",
        "enhance-enp-7660l", "seasonic-focus-gx-750", "seasonic-focus-gx-850", "seasonic-focus-gx-1000",
        "rog-astral-5090", "sf1000", "loki-1000-sfxl",
        "pa120-mini", "axp90-x47-cu", "nh-d12l", "cm-atmos-240", "cm-atmos-240-white",
        "nf-a12x25-brown", "nh-l9a-am5", "axp90-x53-black", "nf-a12x15-slim", "nf-a14x25",
        "phanteks-t30", "proart-4080s", "matx-b850m", "atx-x870e", "tfx-500w",
    }
    royal = parts["trident-z5-royal-silver"]
    assert royal["wikiTitle"] == "G.SKILL Trident Z5 Royal DDR5"
    assert royal["specs"]["heightMm"] == 44 and royal["specs"]["lengthMm"] == 135
    enp = parts["enhance-enp-7660l"]
    assert enp["specs"]["formFactor"] == "Flex ATX"
    assert enp["glbUrl"] == "/models/Enhance-ENP-7660L.glb"
    for watts in (750, 850, 1000):
        gx = parts[f"seasonic-focus-gx-{watts}"]
        assert gx["wikiTitle"] == f"Seasonic FOCUS GX-{watts} (2024)"
        assert gx["glbUrl"] == f"/models/Seasonic-Focus-GX-{watts}.glb"
        assert gx["specs"]["formFactor"] == "ATX" and gx["specs"]["wattage"] == watts
    ada = parts["rtx-4000-sff-ada"]
    assert ada["glbUrl"] == "/models/RTX-4000-SFF-Ada.glb"
    assert ada["wikiTitle"] == "NVIDIA RTX 4000 SFF Ada Generation"
    assert ada["specs"]["tdpW"] == 70 and ada["specs"]["slots"] == 2
    assert parts["cm-atmos-240"]["radiatorGlbUrl"] == "/models/Atmos240-Black-Rad.glb"
    assert parts["cm-atmos-240-white"]["radiatorGlbUrl"] == "/models/Atmos240-White-Rad.glb"
    t1 = next(c for c in d["cases"] if c["id"] == "formd-t1")
    assert [m["spineSlot"] for m in t1["spineModes"]] == [2.0, 2.25, 2.5, 2.75, 3.0, 3.25]


def test_catalog_filters(client):
    g = client.get("/api/studio/catalog", params={"category": "gpu"}).json()
    assert len(g["parts"]) == 11 and {p["category"] for p in g["parts"]} == {"gpu"}
    t1 = client.get("/api/studio/catalog", params={"caseId": "formd-t1"}).json()
    assert [c["id"] for c in t1["cases"]] == ["formd-t1"]
    assert "fan_rear" not in {p["category"] for p in t1["parts"]}
    q = client.get("/api/studio/catalog", params={"q": "NOCTUA", "category": "cooler"}).json()
    assert {p["id"] for p in q["parts"]} == {"nh-l9a-am5", "nh-d12l", "nh-l12s", "nh-u12a-chromax-black"}
    assert client.get("/api/studio/catalog", params={"caseId": "nope"}).status_code == 404


# ---------- adapter
def test_parse_korean_payloads():
    case = parse_sffwiki_group_payload("Case", {"items": [{"title": "X", "fields": {
        "사이즈": "170 × 330 × 262 mm", "부피": "14.7L", "CPU 높이": "137mm",
        "GPU 크기": "310 mm", "PCIe 슬롯": "2.5슬롯"}}]})[0]
    assert case["dimensionsMm"] == [170, 330, 262] and case["volumeL"] == 14.7
    assert case["maxCoolerHeightMm"] == 137 and case["maxGpuLengthMm"] == 310 and case["maxGpuSlots"] == 2.5

    gpu = parse_sffwiki_group_payload("GPU", [{"name": "G", "크기": "304 x 137 x 40 mm", "TDP": "575W",
                                               "권장 파워": "1,000W"}])[0]
    assert gpu["category"] == "gpu" and gpu["specs"] == {
        "lengthMm": 304, "widthMm": 137, "heightMm": 40, "slots": 2.0, "tdpW": 575, "recommendedPsuW": 1000}

    cooler = parse_sffwiki_group_payload("CPU쿨러", [{"title": "C", "높이": "70mm", "냉각 방식": "로우프로파일 공랭"}])[0]
    assert cooler["specs"] == {"heightMm": 70, "coolerStyle": "low-profile"}
    tower = parse_sffwiki_group_payload("CPU쿨러", [{"title": "C", "높이": "135mm", "냉각 방식": "공랭 타워"}])[0]
    assert tower["specs"]["coolerStyle"] == "tower"

    mobo = parse_sffwiki_group_payload("Motherboard", [{"title": "M", "소켓": "AM5", "칩셋": "B850", "사이즈": "Mini-ITX"}])[0]
    assert mobo["socket"] == "AM5" and mobo["chipset"] == "B850" and mobo["specs"]["formFactor"] == "Mini-ITX"

    psu = parse_sffwiki_group_payload("PSU", [{"title": "P", "정격 출력": "1000W", "폼팩터": "SFX-L", "크기": "125mm"}])[0]
    assert psu["specs"] == {"wattage": 1000, "formFactor": "SFX-L", "lengthMm": 125}

    dram = parse_sffwiki_group_payload("DRAM", [{"title": "D", "메모리 규격": "DDR5", "방열판": "있음"}])[0]
    assert dram["memoryStandard"] == "DDR5" and dram["heatsink"] == "있음"

    fans = parse_sffwiki_group_payload("Fan", [{"title": "A", "팬 크기": "92mm"}, {"title": "B", "팬 크기": "120mm"}])
    assert [f["category"] for f in fans] == ["fan_rear", "fan_top"]
    assert parse_sffwiki_group_payload("GPU", "garbage") == []
    assert parse_sffwiki_group_payload("Unknown", [{"title": "x"}]) == []


def _live_adapter(tmp_path, getter, clock=None):
    s = StudioSettings(STUDIO_DB_PATH=str(tmp_path / "x.db"), SFFWIKI_FILTER_API_URL="http://wiki.test")
    return SffwikiAdapter(s, http_get=getter, **({"clock": clock} if clock else {}))


def test_adapter_merges_live_with_seed_and_caches(tmp_path):
    calls = []

    def getter(url):
        calls.append(url)
        if url.endswith("/GPU"):
            return [{"title": "Brand New GPU 9000", "크기": "290mm", "TDP": "250W", "권장 파워": "650W"},
                    {"title": "rtx-5090-fe", "크기": "999mm", "TDP": "575W"}]
        return []

    now = [0.0]
    ad = _live_adapter(tmp_path, getter, clock=lambda: now[0])
    cat = ad.get_catalog()
    assert cat.source == "sffwiki+seed"
    parts = {p.id: p for p in cat.parts}
    assert parts["brand-new-gpu-9000"].modelTier == "parametric" and parts["brand-new-gpu-9000"].specs.lengthMm == 290
    assert parts["rtx-5090-fe"].specs.lengthMm == 304 and parts["rtx-5090-fe"].mountInterface == "pcie.x16.v1"
    n = len(calls)
    assert n == 7 and ad.get_catalog() is cat and len(calls) == n  # cached (Case + 6 part templates)
    now[0] = 301
    ad.get_catalog()
    assert len(calls) == 2 * n  # TTL expired


def test_adapter_falls_back_to_seed(tmp_path):
    def boom(url):
        raise RuntimeError("down")

    cat = _live_adapter(tmp_path, boom).get_catalog()
    assert cat.source == "seed" and len(cat.parts) >= 28
    unconfigured = SffwikiAdapter(StudioSettings(STUDIO_DB_PATH=str(tmp_path / "y.db")))
    assert unconfigured.get_catalog().source == "seed"


# ---------- compatibility
def test_lp_p8_defaults_ok(client):
    d = compat(client, "lp-p8", {})
    assert d["spineSlotMode"] is None and d["effectiveMaxCoolerMm"] == 137 and d["effectiveMaxGpuSlots"] == 2.5
    assert d["disclaimer"] == DISCLAIMER
    assert not msgs(d, "warn")


def test_atx_psu_interface_mismatch_warns_on_sfx_only_cases(client):
    for case in ("lp-p8", "formd-t1", "dan-a4-h2o"):
        w = msgs(compat(client, case, {"psu": "seasonic-focus-gx-1000"}), "warn")
        assert any("psu.atx.v1" in m and "인터페이스" in m for m in w), (case, w)
    assert not any("psu.atx.v1" in m for m in msgs(compat(client, "ncase-m2-round", {"psu": "seasonic-focus-gx-1000"})))
    assert not any("psu.sfx.v1" in m for m in msgs(compat(client, "lp-p8", {"psu": "sf1000"}), "warn"))


def test_m2_round_classic(dev_client):
    cases = dev_client.get("/api/studio/catalog").json()["cases"]
    m2 = next(c for c in cases if c["id"] == "ncase-m2-round")
    assert m2["dimensionsMm"] == [166, 366, 258]
    assert (STUDIO_ROOT / "public" / m2["glbUrl"].lstrip("/")).is_file()
    result = compat(dev_client, m2["id"], {"gpu": "custom-5080-320", "cooler": "nh-d12l"})
    assert result["effectiveMaxCoolerMm"] == 144.8
    assert result["effectiveMaxGpuSlots"] == 4
    assert not any("GPU 길이" in msg for msg in msgs(result, "warn"))


def test_lp_p8_warnings(dev_client):
    d = compat(dev_client, "lp-p8", {"gpu": "custom-5080-320", "cooler": "nh-d12l", "fan_top": "nf-a14x25",
                                 "fan_rear": "dual-nf-a9x25", "psu": "loki-1000-sfxl"})
    w = " | ".join(msgs(d, "warn"))
    for needle in ("GPU 길이 10mm 초과", "GPU 두께", "CPU 쿨러 높이 8mm 초과", "140mm", "S04", "SFX-L", "지원되지 않습니다"):
        assert needle in w, needle


def test_psu_wattage_vs_recommended(dev_client):
    d = compat(dev_client, "lp-p8", {"psu": "sf750-silver"})
    assert any("750W < GPU 권장 1000W" in m for m in msgs(d, "warn"))
    assert any("≥ GPU 권장" in m for m in msgs(compat(dev_client, "lp-p8", {"gpu": "rtx-5080-fe", "psu": "sf850"}), "ok"))


@pytest.mark.parametrize("spine,cooler,slots", [(2.0, 73, 2.0), (2.25, 68, 2.25), (2.5, 63, 2.5),
                                                 (2.75, 58, 2.75), (3.0, 53, 3.0), (3.25, 48, 3.25)])
def test_t1_spine_matrix(dev_client, spine, cooler, slots):
    d = compat(dev_client, "formd-t1", {"cooler": "nh-l9a-am5", "gpu": "rtx-5080-fe", "psu": "sf1000"}, spine)
    assert (d["spineSlotMode"], d["effectiveMaxCoolerMm"], d["effectiveMaxGpuSlots"]) == (spine, cooler, slots)
    assert not msgs(d, "warn")


def test_t1_default_spine_is_3(client):
    d = compat(client, "formd-t1", {"cooler": "nh-l9a-am5"})
    assert d["spineSlotMode"] == 3.0 and d["effectiveMaxCoolerMm"] == 53
    assert compat(client, "formd-t1", {})["spineSlotMode"] == 3.0


def test_t1_suggests_spine_shift_for_tall_cooler(dev_client):
    d = compat(dev_client, "formd-t1", {"cooler": "nh-l12s", "gpu": "rtx-5080-fe", "psu": "sf850"}, 3.0)
    warn = next(m for m in msgs(d, "warn") if "CPU 쿨러" in m)
    assert "17mm 초과" in warn and "2.0슬롯으로 변경" in warn


def test_t1_thick_gpu_suggestion_and_impossible_combo(dev_client):
    d = compat(dev_client, "formd-t1", {"gpu": "custom-5080-320", "cooler": "nh-l9a-am5"}, 2.0)
    assert any("GPU 두께" in m and "3.0슬롯으로 변경" in m for m in msgs(d, "warn"))
    both = compat(dev_client, "formd-t1", {"cooler": "nh-l12s", "gpu": "custom-5080-320"}, 3.0)
    assert any("장착 불가" in m for m in msgs(both, "warn"))


def test_t1_gpu_length_sfxl_and_t30(dev_client):
    d = compat(dev_client, "formd-t1", {"gpu": "rog-astral-5090", "psu": "loki-1000-sfxl", "fan_top": "phanteks-t30",
                                    "fan_rear": "nf-a9x14-black"})
    w = " | ".join(msgs(d, "warn"))
    assert "GPU 길이 32.6mm 초과" in w and "SFX-L" in w and "T30" in w and "지원되지 않습니다" not in w
    assert any("fan_rear" in m for m in msgs(d, "info"))


def test_compat_validation_errors(client):
    assert client.post("/api/studio/compatibility", json={"caseId": "x", "selection": {}}).status_code == 422
    assert client.post("/api/studio/compatibility",
                       json={"caseId": "lp-p8", "spineSlotMode": 4.0, "selection": {}}).status_code == 422
    d = compat(client, "lp-p8", {"gpu": "does-not-exist"})
    assert any("알 수 없는 부품" in m for m in msgs(d, "warn"))
    d = compat(client, "lp-p8", {"gpu": "sf1000"})
    assert any("카테고리" in m for m in msgs(d, "warn"))


# ---------- storage
def _roundtrip(store):
    from app.models import SavedBuildPayload
    p = SavedBuildPayload.model_validate(build_payload(spineSlotMode=None, cameraPose={
        "position": [1, 2, 3], "target": [0, 0, 0]}))
    rec = store.create(p)
    assert len(rec.id) >= 6
    got = store.get(rec.id)
    assert got == rec and got.payload.cameraPose.position == (1, 2, 3)
    assert store.get("missing_id1") is None
    assert store.create(p).id != rec.id
    for bad in ("short", "has space!", "a" * 25, "../etc/passwd", "ab;drop"):
        with pytest.raises(InvalidBuildId):
            store.get(bad)


def test_sqlite_store(tmp_path):
    import sqlite3
    path = tmp_path / "nested" / "s.db"
    store = SqliteBuildStore(path)
    _roundtrip(store)
    assert sqlite3.connect(path).execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    SqliteBuildStore(":memory:")  # constructs lazily


def test_redis_store_fakeredis():
    r = fakeredis.FakeRedis(decode_responses=True)
    store = RedisBuildStore(r)
    _roundtrip(store)
    key = next(iter(r.scan_iter("studio:v1:build:*")))
    assert json.loads(r.get(key))["payload"]["caseId"] == "lp-p8"
    _roundtrip(RedisBuildStore(fakeredis.FakeRedis()))  # bytes client


# ---------- builds API
def test_builds_api_roundtrip(client):
    r = client.post("/api/studio/builds", json=build_payload())
    assert r.status_code == 201
    rec = r.json()
    assert rec["payload"]["schemaVersion"] == 1 and rec["payload"]["partFinishes"] == {}
    assert client.get(f"/api/studio/builds/{rec['id']}").json() == rec
    assert client.get("/api/studio/builds/abcdef123").status_code == 404
    assert client.get("/api/studio/builds/bad!id").status_code == 422
    assert client.get("/api/studio/builds/abc").status_code == 422


def test_builds_validation_422(client):
    assert client.post("/api/studio/builds", json=build_payload(caseId="bogus")).status_code == 422
    assert client.post("/api/studio/builds", content=b"{not json").status_code == 422
    assert client.post("/api/studio/builds", json=build_payload(spineSlotMode=3)).status_code == 201


def test_builds_with_redis_backend():
    s = StudioSettings(STUDIO_STORAGE_BACKEND="redis")
    c = TestClient(create_app(s, store=RedisBuildStore(fakeredis.FakeRedis(decode_responses=True))))
    assert c.get("/api/studio/health").json()["storageBackend"] == "redis"
    rec = c.post("/api/studio/builds", json=build_payload()).json()
    assert c.get(f"/api/studio/builds/{rec['id']}").json() == rec


def test_payload_too_large_413(tmp_path):
    c, s = mk_client(tmp_path, STUDIO_MAX_PAYLOAD_BYTES=512)
    big = build_payload(studioConfig={"blob": "x" * 2000})
    assert c.post("/api/studio/builds", json=big).status_code == 413
    # chunked / no content-length path
    assert c.post("/api/studio/builds", content=iter([json.dumps(big).encode()])).status_code == 413
    assert c.post("/api/studio/builds", json=build_payload()).status_code == 201


def test_rate_limit_429(tmp_path):
    c, _ = mk_client(tmp_path, STUDIO_BUILD_RATE_LIMIT_PER_MIN=3)
    for _ in range(3):
        assert c.post("/api/studio/builds", json=build_payload()).status_code == 201
    r = c.post("/api/studio/builds", json=build_payload())
    assert r.status_code == 429 and int(r.headers["Retry-After"]) >= 1
    assert c.get("/api/studio/health").status_code == 200  # only POST builds is limited


def test_rate_limiter_window():
    t = [0.0]
    rl = RateLimiter(2, clock=lambda: t[0])
    assert rl.check("a") is None and rl.check("a") is None and rl.check("a") is not None
    assert rl.check("b") is None
    t[0] = 61
    assert rl.check("a") is None


def test_parse_sffwiki_v3_filter_format():
    v3_gpu = {
        "template": "GPU",
        "items": [
            {
                "title": "RX 9070 XT Pulse",
                "url": "https://sffwiki.org/wiki/RX_9070_XT_Pulse",
                "display": {"크기": "320 × 128 × 50 mm", "TDP": "304W", "권장 파워": "750W"},
                "num": {},
                "tags": {"칩셋제조사": ["AMD"]},
            }
        ],
    }
    parsed = parse_sffwiki_group_payload("GPU", v3_gpu)
    assert len(parsed) == 1
    assert parsed[0]["wikiUrl"] == "https://sffwiki.org/wiki/RX_9070_XT_Pulse"
    assert parsed[0]["specs"] == {
        "lengthMm": 320.0,
        "widthMm": 128.0,
        "heightMm": 50.0,
        "slots": 2.5,
        "tdpW": 304.0,
        "recommendedPsuW": 750.0,
    }


def test_camera_pose_focal_length_roundtrip(client):
    payload = build_payload(
        caseId="formd-t1",
        spineSlotMode=2.0,
        cameraPose={"position": [-0.7, 0.45, 0.72], "target": [0, 0.11, 0], "focalLengthMm": 85},
    )
    rec = client.post("/api/studio/builds", json=payload).json()
    fetched = client.get(f"/api/studio/builds/{rec['id']}").json()
    assert fetched["payload"]["cameraPose"] == payload["cameraPose"]


def test_gpu_warning_uses_height_when_slots_missing():
    from app.compatibility import evaluate
    from app.models import CaseSpec, CompatibilityRequest, HardwarePartSpec, SpineModeLimits

    case = CaseSpec(
        id="lp-p8",
        name="LP-P8",
        brand="LAOPENG",
        subtitle="",
        layout="direct",
        volumeL=14.7,
        dimensionsMm=[170, 330, 262],
        maxGpuLengthMm=310,
        maxGpuSlots=2.5,
        maxCoolerHeightMm=137,
        supportedPsuFormFactors=["SFX"],
        supportedCategories=["gpu"],
        defaultFinish="obsidian",
        defaultSelection={},
    )
    gpu_no_slots = HardwarePartSpec(
        id="height-only-gpu",
        category="gpu",
        brand="Test",
        name="Height Only GPU",
        subtitle="",
        modelTier="parametric",
        socketId="socket_gpu_pcie",
        specs={"lengthMm": 300, "heightMm": 60},
    )
    t1_case = case.model_copy(update={
        "id": "formd-t1",
        "spineModes": [SpineModeLimits(spineSlot=2.0, maxCoolerHeightMm=73, maxGpuThicknessMm=40, maxGpuSlots=2.0)],
    })
    res = evaluate(
        CompatibilityRequest(caseId="formd-t1", spineSlotMode=2.0, selection={"gpu": "height-only-gpu"}),
        t1_case,
        {"height-only-gpu": gpu_no_slots},
    )
    warns = [n.message for n in res.notices if n.level == "warn"]
    assert any("3.0슬롯" in w for w in warns)
    assert not any("0.0슬롯" in w for w in warns)


# ---------- Phase 3-A: live v3 schema parsing, gallery listing, likes, thumbnails, SQLite migration
def test_parse_live_v3_num_fields_and_filters():
    gpu_payload = {
        "items": [
            {
                "title": "AMD Radeon PRO W6800 (Reference)",
                "page_title": "AMD Radeon PRO W6800",
                "url": "https://sffwiki.org/index.php?title=AMD_Radeon_PRO_W6800",
                "display": {"제조사": "AMD", "크기": "길이 267 mm, 2슬롯", "TDP": "250 W", "권장 파워": "650 W"},
                "num": {"크기.length": 267.0, "@slot_width": 2.0, "TDP": 250, "권장 파워": 650},
            }
        ]
    }
    parsed_gpu = parse_sffwiki_group_payload("GPU", gpu_payload)[0]
    assert parsed_gpu["brand"] == "AMD"
    assert parsed_gpu["title"] == "AMD Radeon PRO W6800"
    assert parsed_gpu["specs"] == {"lengthMm": 267.0, "slots": 2.0, "tdpW": 250.0, "recommendedPsuW": 650.0}

    psu_payload = {
        "items": [
            {
                "title": "ASRock PG-1000PSF",
                "display": {"제조사": "ASRock", "크기": "125 × 100 × 63.5 mm (W×D×H)", "폼팩터": "SFX", "정격 출력": "1000 W"},
                "num": {"정격 출력": 1000, "크기.D": 100.0, "크기.W": 125.0, "크기.H": 63.5},
            }
        ]
    }
    parsed_psu = parse_sffwiki_group_payload("PSU", psu_payload)[0]
    assert parsed_psu["specs"] == {
        "wattage": 1000.0, "formFactor": "SFX", "lengthMm": 100.0, "widthMm": 125.0, "heightMm": 63.5,
    }

    cooler_payload = {
        "items": [
            {"title": "Low Air 55", "display": {"냉각 방식": "공랭", "높이": "55 mm"}, "num": {"높이": 55}},
            {"title": "NZXT Kraken 240", "display": {"냉각 방식": "일체형 수랭"}, "num": {"라디에이터크기": 240}},
            {"title": "ARCTIC Liquid Freezer III 360", "display": {"냉각 방식": "일체형 수랭", "튜브 길이": "450 mm"}, "num": {"라디에이터크기": 360}},
            {"title": "CM Tube CM", "display": {"냉각 방식": "일체형 수랭", "호스 길이": "45 cm"}, "num": {"라디에이터크기": 360}},
            {"title": "Bad Tube Range", "display": {"냉각 방식": "일체형 수랭", "튜브길이": "45 mm"}, "num": {"라디에이터크기": 240}},
        ]
    }
    parsed_coolers = parse_sffwiki_group_payload("CPU쿨러", cooler_payload)
    assert parsed_coolers[0]["specs"]["coolerStyle"] == "low-profile"
    assert parsed_coolers[1]["specs"]["coolerStyle"] == "aio"
    assert parsed_coolers[1]["specs"]["radiatorSizeMm"] == 240.0
    assert "tubeLengthMm" not in parsed_coolers[1]["specs"]
    assert parsed_coolers[2]["specs"]["radiatorSizeMm"] == 360.0
    assert parsed_coolers[2]["specs"]["tubeLengthMm"] == 450.0
    assert parsed_coolers[3]["specs"]["tubeLengthMm"] == 450.0
    assert "tubeLengthMm" not in parsed_coolers[4]["specs"]

    fan_payload = {
        "items": [
            {"title": "ARCTIC P12 Max", "display": {"팬 크기": "120 mm (두께 30 mm)"}, "num": {"팬 크기": 120, "최대풍량": 81.04}},
        ]
    }
    parsed_fan = parse_sffwiki_group_payload("Fan", fan_payload)[0]
    assert parsed_fan["specs"] == {"fanSizeMm": 120.0, "airflowCfm": 81.04, "fanThicknessMm": 30.0}


def test_live_adapter_partial_resilience_and_sff_filtering(tmp_path):
    def getter(url):
        if url.endswith("/GPU"):
            return [{"title": "Live Test GPU", "display": {"제조사": "TestBrand", "크기": "길이 260 mm, 2슬롯"}, "num": {"크기.length": 260, "@slot_width": 2}}]
        if url.endswith("/Motherboard"):
            return [
                {"title": "ATX Big Board", "display": {"사이즈": "ATX"}},
                {"title": "ITX Tiny Board", "display": {"사이즈": "Mini-ITX (170 × 170 mm)", "소켓": "AM5"}},
            ]
        if url.endswith("/PSU"):
            return [
                {"title": "New Flex ATX PSU", "display": {"폼팩터": "Flex ATX", "정격 출력": "500 W"}},
                {"title": "SFF SFX PSU", "display": {"폼팩터": "SFX", "정격 출력": "850 W"}, "num": {"정격 출력": 850, "크기.D": 100}},
            ]
        if "CPU" in url:
            raise RuntimeError("transient error on one template")
        return []

    cat = _live_adapter(tmp_path, getter).get_catalog()
    assert cat.source == "sffwiki+seed"
    ids = {p.id for p in cat.parts}
    assert "live-test-gpu" in ids
    assert "itx-tiny-board" in ids and "atx-big-board" not in ids
    assert "sff-sfx-psu" in ids and "new-flex-atx-psu" not in ids
    live_gpu = next(p for p in cat.parts if p.id == "live-test-gpu")
    assert live_gpu.source == "sffwiki" and live_gpu.brand == "TestBrand"


def test_gallery_list_search_sort_like_and_views(client):
    thumb = "data:image/jpeg;base64,/9j/4AAQSkZJRgABAQAAAQABAAD="
    b1 = client.post("/api/studio/builds", json=build_payload(title="LP-P8 화이트 스튜디오", author="alice", thumbnail=thumb)).json()
    b2 = client.post("/api/studio/builds", json=build_payload(caseId="formd-t1", spineSlotMode=2.5, title="FormD T1 투톤", author="bob", note="저소음 세팅")).json()
    b3 = client.post("/api/studio/builds", json=build_payload(caseId="formd-t1", spineSlotMode=3.0, title="FormD T1 5090 FE", author="carol")).json()

    # Default latest listing
    res = client.get("/api/studio/builds").json()
    assert res["total"] == 3 and [x["id"] for x in res["items"]] == [b3["id"], b2["id"], b1["id"]]
    assert res["items"][2]["thumbnail"] == thumb
    assert res["items"][1]["author"] == "bob" and res["items"][1]["note"] == "저소음 세팅"

    # Case filter
    t1_res = client.get("/api/studio/builds", params={"caseId": "formd-t1"}).json()
    assert t1_res["total"] == 2 and all(x["caseId"] == "formd-t1" for x in t1_res["items"])

    # Search filter
    q_res = client.get("/api/studio/builds", params={"q": "저소음"}).json()
    assert q_res["total"] == 1 and q_res["items"][0]["id"] == b2["id"]

    # Pagination
    p_res = client.get("/api/studio/builds", params={"limit": 1, "offset": 1}).json()
    assert p_res["total"] == 3 and len(p_res["items"]) == 1 and p_res["items"][0]["id"] == b2["id"]

    # Likes & popular sort (deduped per IP!)
    l1 = client.post(f"/api/studio/builds/{b1['id']}/like", headers={"X-Real-IP": "1.2.3.4"})
    assert l1.status_code == 200 and l1.json() == {"id": b1["id"], "likes": 1, "alreadyLiked": False}
    l1_dup = client.post(f"/api/studio/builds/{b1['id']}/like", headers={"X-Real-IP": "1.2.3.4"})
    assert l1_dup.status_code == 200 and l1_dup.json() == {"id": b1["id"], "likes": 1, "alreadyLiked": True}
    l2 = client.post(f"/api/studio/builds/{b1['id']}/like", headers={"X-Real-IP": "5.6.7.8"})
    assert l2.json() == {"id": b1["id"], "likes": 2, "alreadyLiked": False}
    pop = client.get("/api/studio/builds", params={"sort": "popular"}).json()
    assert pop["items"][0]["id"] == b1["id"] and pop["items"][0]["likes"] == 2

    # View counting opt-in
    g1 = client.get(f"/api/studio/builds/{b2['id']}").json()
    assert g1["views"] == 0
    g2 = client.get(f"/api/studio/builds/{b2['id']}", params={"countView": "true"}).json()
    assert g2["views"] == 1

    # Invalid/missing like
    assert client.post("/api/studio/builds/bad!id/like").status_code == 422
    assert client.post("/api/studio/builds/missing_123/like").status_code == 404

    # Health includes savedBuilds & catalogSource
    h = client.get("/api/studio/health").json()
    assert h["savedBuilds"] == 3 and h["catalogSource"] == "seed"


def test_thumbnail_validation_blocks_svg_bad_magic_and_oversized(client):
    assert client.post("/api/studio/builds", json=build_payload(thumbnail="data:image/svg+xml;base64,PHN2Zz48L3N2Zz4=")).status_code == 422
    assert client.post("/api/studio/builds", json=build_payload(thumbnail="javascript:alert(1)")).status_code == 422
    assert client.post("/api/studio/builds", json=build_payload(thumbnail="data:image/webp;base64," + "A" * 40000)).status_code == 422
    # Fake magic bytes rejected
    assert client.post("/api/studio/builds", json=build_payload(thumbnail="data:image/webp;base64,AAAAAAAAAAAAAAAA")).status_code == 422
    assert client.post("/api/studio/builds", json=build_payload(thumbnail="data:image/jpeg;base64,AAAAAAAAAAAAAAAA")).status_code == 422
    # Valid RIFF....WEBP header accepted
    assert client.post("/api/studio/builds", json=build_payload(thumbnail="data:image/webp;base64,UklGRh4AAABXRUJQ")).status_code == 201


def test_zero_value_and_wiki_url_sanitization():
    gpu = parse_sffwiki_group_payload("GPU", {
        "items": [{
            "title": "Passive Zero GPU",
            "url": "https://evil.example/phish",
            "display": {"TDP": "999 W"},
            "num": {"TDP": 0},
        }, {
            "title": "Relative Wiki GPU",
            "url": "/index.php?title=Test_GPU",
            "num": {"크기.length": 200},
        }]
    })
    assert gpu[0]["specs"]["tdpW"] == 0.0
    assert gpu[0]["wikiUrl"] is None
    assert gpu[1]["wikiUrl"] == "https://sffwiki.org/index.php?title=Test_GPU"


def test_sqlite_v1_schema_migration(tmp_path):
    import sqlite3
    db = tmp_path / "legacy.db"
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE studio_builds (id TEXT PRIMARY KEY, created_at TEXT NOT NULL, payload TEXT NOT NULL)")
    conn.execute(
        "INSERT INTO studio_builds VALUES (?, ?, ?)",
        ("legacy_01", "2026-12-13T00:00:00+00:00", json.dumps(build_payload(caseId="formd-t1", title="구버전 빌드"))),
    )
    conn.commit()
    conn.close()

    store = SqliteBuildStore(db)
    items, total = store.list_builds(case_id="formd-t1", q="구버전")
    assert total == 1 and items[0].id == "legacy_01" and items[0].title == "구버전 빌드"
    assert store.like("legacy_01", voter_key="ip1") == (1, False)
    assert store.like("legacy_01", voter_key="ip1") == (1, True)


def test_redis_gallery_and_like():
    r = fakeredis.FakeRedis(decode_responses=True)
    store = RedisBuildStore(r)
    from app.models import SavedBuildPayload
    r1 = store.create(SavedBuildPayload.model_validate(build_payload(title="R1", caseId="lp-p8")))
    r2 = store.create(SavedBuildPayload.model_validate(build_payload(title="R2", caseId="formd-t1")))
    assert store.like(r1.id, voter_key="ip1") == (1, False)
    assert store.like(r1.id, voter_key="ip1") == (1, True)
    assert store.like(r1.id, voter_key="ip2") == (2, False)
    items, total = store.list_builds(sort="popular")
    assert total == 2 and items[0].id == r1.id and items[0].likes == 2
    t1_items, t1_total = store.list_builds(case_id="formd-t1")
    assert t1_total == 1 and t1_items[0].id == r2.id
    assert store.count() == 2


# ---------- Phase 3-B: AIO dual compatibility & live AIO sync
def test_aio_t1_dual_compatibility(dev_client):
    # A 53.15 mm pump clears the 58 mm spine but not the 53 mm spine.
    marginal = compat(dev_client, "formd-t1", {"cooler": "cm-atmos-240", "fan_top": "nf-a12x15-slim"}, 3.0)
    assert any("AIO 펌프 높이 0.15mm 초과" in m for m in msgs(marginal, "warn"))
    ok_res = compat(dev_client, "formd-t1", {"cooler": "cm-atmos-240", "fan_top": "nf-a12x15-slim"}, 2.75)
    assert not msgs(ok_res, "warn"), msgs(ok_res, "warn")
    assert any("240mm 라디에이터" in m for m in msgs(ok_res, "ok"))
    assert any("스택 여유 3.8mm" in m for m in msgs(ok_res, "ok"))

    # Atmos 240 + 25mm fan = 52.2mm > 46mm -> warns slim fan!
    thick_fan = compat(dev_client, "formd-t1", {"cooler": "cm-atmos-240", "fan_top": "nf-a12x25-black"}, 3.0)
    assert any("총 두께 6.2mm 초과" in m and "15mm 슬림 팬" in m for m in msgs(thick_fan, "warn"))

    # Atmos 240 at 3.25 spine (48mm limit) -> pump 53.15mm exceeds by 5.15mm!
    tight_spine = compat(dev_client, "formd-t1", {"cooler": "cm-atmos-240", "fan_top": "nf-a12x15-slim"}, 3.25)
    assert any("AIO 펌프 높이 5.15mm 초과" in m and "2.0슬롯" in m for m in msgs(tight_spine, "warn"))

    # Arctic LF3 240 (rad 38mm + slim 15mm = 53mm > 46mm, pump 68.5mm > 53mm) -> both warnings!
    lf3 = compat(dev_client, "formd-t1", {"cooler": "arctic-lf3-240", "fan_top": "nf-a12x15-slim"}, 3.0)
    warns = " | ".join(msgs(lf3, "warn"))
    assert "AIO 펌프 높이 15.5mm 초과" in warns and "총 두께 7mm 초과" in warns


def test_aio_lp_p8_radiator_support(dev_client):
    # 120mm AIO fits LP-P8 top 120mm bay (27 + 25 = 52mm <= 52mm)
    ok_120 = compat(dev_client, "lp-p8", {"cooler": "ek-nucleus-120", "fan_top": "nf-a12x25-black"})
    assert not msgs(ok_120, "warn"), msgs(ok_120, "warn")

    # 240mm AIO on LP-P8 -> warns unsupported radiator size
    bad_240 = compat(dev_client, "lp-p8", {"cooler": "cm-atmos-240", "fan_top": "nf-a12x25-black"})
    assert any("240mm 라디에이터는 LAOPENG LP-P8에서 미지원" in m for m in msgs(bad_240, "warn"))


def test_live_adapter_unlocks_aio_coolers(tmp_path):
    def getter(url):
        if "CPU" in url:
            return [
                {"title": "NZXT Kraken Elite 240", "display": {"냉각 방식": "일체형 수랭", "높이": "55 mm"}, "num": {"높이": 55}},
            ]
        return []

    cat = _live_adapter(tmp_path, getter).get_catalog()
    aio = next((p for p in cat.parts if p.id == "nzxt-kraken-elite-240"), None)
    assert aio is not None
    assert aio.specs.coolerStyle == "aio" and aio.specs.radiatorSizeMm == 240.0 and aio.specs.heightMm == 55.0


def test_aio_missing_specs_emits_info_not_false_warn():
    from app.compatibility import evaluate
    from app.models import CaseSpec, CompatibilityRequest, HardwarePartSpec

    case = CaseSpec(
        id="lp-p8", name="LP-P8", brand="LAOPENG", subtitle="", layout="direct",
        volumeL=14.7, dimensionsMm=[170, 330, 262], maxGpuLengthMm=310, maxGpuSlots=2.5,
        maxCoolerHeightMm=137, radSupportMm=[120], maxRadiatorStackMm=52,
        supportedPsuFormFactors=["SFX"], supportedCategories=["cooler"],
        defaultFinish="obsidian", defaultSelection={},
    )
    sparse_aio = HardwarePartSpec(
        id="sparse-aio", category="cooler", brand="Test", name="Sparse AIO", subtitle="",
        modelTier="parametric", socketId="socket_cooler_cpu", specs={"coolerStyle": "aio"},
    )
    res = evaluate(
        CompatibilityRequest(caseId="lp-p8", selection={"cooler": "sparse-aio"}),
        case,
        {"sparse-aio": sparse_aio},
    )
    infos = " | ".join(n.message for n in res.notices if n.level == "info")
    warns = [n.message for n in res.notices if n.level == "warn"]
    assert "펌프 높이 스펙 미상" in infos and "라디에이터 규격 스펙 미상" in infos
    assert not warns


# ---------- Step 1: Official Case Finishes, Fixed Parts, Wiki Extractor & wikiTitle ----------

def test_seed_cases_expose_official_finishes_and_t1_mesh_options(client):
    cat = client.get("/api/studio/catalog").json()
    by_id = {c["id"]: c for c in cat["cases"]}

    lp = by_id["lp-p8"]
    assert [f["id"] for f in lp["finishes"]] == ["obsidian", "silver"]
    assert lp["wikiTitle"] == "LAOPENG LP-P8"
    assert lp["defaultLed"]["hex"] == "#ff5a2a"

    t1 = by_id["formd-t1"]
    assert t1["name"] == t1["wikiTitle"] == "Formd T1 v2.1"
    assert t1["defaultFinish"] == "obsidian"
    finishes = {f["id"]: f for f in t1["finishes"]}
    assert len(finishes) == len(t1["finishes"]) == 6
    assert [f["label"] for f in t1["finishes"]] == [
        "Black", "Silver", "Titanium/Black", "Titanium", "TwoTone", "E-White",
    ]
    assert finishes["titanium-match"]["secondaryHex"] == finishes["titanium"]["albedoHex"]
    assert finishes["titanium"]["secondaryHex"] != finishes["titanium-match"]["secondaryHex"]
    assert all(fp["role"] != "side_mesh" for fp in t1["fixedParts"])

    # Dedicated appearance endpoint
    app_res = client.get("/api/studio/cases/formd-t1/appearance")
    assert app_res.status_code == 200
    body = app_res.json()
    assert body["caseId"] == "formd-t1"
    assert body["finishes"] == t1["finishes"]
    assert body["fixedParts"] == t1["fixedParts"]


def test_asset_by_page_lookup_for_cases_and_real_glb_parts(client):
    # Case lookup by wikiTitle and alias
    res_case = client.get("/api/studio/asset-by-page", params={"title": "FormD T1 V2.1"})
    assert res_case.status_code == 200
    c = res_case.json()
    assert c["found"] is True and c["kind"] == "case" and c["id"] == "formd-t1"
    assert c["glbUrl"] == "/models/T1.glb"

    res_alias = client.get("/api/studio/asset-by-page", params={"title": "FormD T1"})
    assert res_alias.json()["found"] is True and res_alias.json()["id"] == "formd-t1"

    # Real GLB part lookup by wikiTitle
    res_part = client.get("/api/studio/asset-by-page", params={"title": "Corsair SF1000 (2024)"})
    assert res_part.status_code == 200
    p = res_part.json()
    assert p["found"] is True and p["kind"] == "part" and p["id"] == "sf1000"
    assert p["glbUrl"] == "/models/SF1000.glb"

    ada = client.get("/api/studio/asset-by-page", params={"title": "NVIDIA RTX 4000 SFF Ada Generation"}).json()
    assert ada["id"] == "rtx-4000-sff-ada" and ada["dimensionsMm"] == [167.64, 68.58, 40]
    assert ada["previewUrl"] == "/previews/RTX-4000-SFF-Ada.webp"
    assert 0 < ada["fileSizeBytes"] <= 1_500_000

    amd = client.get("/api/studio/asset-by-page", params={"title": "AMD Radeon PRO W7500"}).json()
    assert amd["id"] == "radeon-pro-w7500" and amd["dimensionsMm"] == [216, 111.15, 20]
    assert amd["glbUrl"] == "/models/Radeon-PRO-W7500.glb"
    assert amd["previewUrl"] == "/previews/Radeon-PRO-W7500.webp"
    assert 0 < amd["fileSizeBytes"] <= 1_500_000

    msi = client.get("/api/studio/asset-by-page", params={"title": "MSI GeForce RTX5080 16G INSPIRE 3X OC"}).json()
    assert msi["id"] == "msi-rtx-5080-inspire-3x-oc" and msi["dimensionsMm"] == [288, 112, 50]
    assert msi["glbUrl"] == "/models/MSI-RTX-5080-INSPIRE-3X-OC.glb"
    assert msi["previewUrl"] == "/previews/MSI-RTX-5080-INSPIRE-3X-OC.webp"
    assert 0 < msi["fileSizeBytes"] <= 1_500_000

    astral = client.get("/api/studio/asset-by-page", params={"title": "ROG-ASTRAL-RTX5090-O32G-GAMING"}).json()
    assert astral["id"] == "rog-astral-5090" and astral["dimensionsMm"] == [357.6, 149.3, 76]
    assert astral["glbUrl"] == "/models/ROG-Astral-RTX-5090-OC.glb"
    assert astral["previewUrl"] == "/previews/ROG-Astral-RTX-5090-OC.webp"
    assert 0 < astral["fileSizeBytes"] <= 1_500_000

    for title, stem in [
        ("Noctua NH-D12L chromax.black", "NH-D12L-chromax-black"),
        ("Cooler Master MasterLiquid 240 Atmos", "Atmos240-Black-Block"),
        ("Cooler Master MasterLiquid 240 Atmos White", "Atmos240-White-Block"),
    ]:
        asset = client.get("/api/studio/asset-by-page", params={"title": title}).json()
        assert asset["glbUrl"] == f"/models/{stem}.glb"
        assert asset["previewUrl"] == f"/previews/{stem}.webp"
        assert asset["fileSizeBytes"] > 0

    # Non-existent or parametric-only page returns found=False (HTTP 200 for clean Common.js)
    res_miss = client.get("/api/studio/asset-by-page", params={"title": "Nonexistent Part XYZ"})
    assert res_miss.status_code == 200
    assert res_miss.json()["found"] is False


def test_wiki_case_appearance_rule_and_cached_llm_extractor(tmp_path):
    from app.case_appearance import CaseAppearanceExtractor, extract_appearance_rules

    # 1) Rule-based extraction
    rules = extract_appearance_rules(
        case_id="formd-t1",
        wiki_title="FormD T1 V2.1",
        color_text="블랙, 실버, 티타늄, E-화이트, 투톤",
        description_text="모든 색상에서 측면 메쉬 패널은 블랙 고정입니다.",
    )
    assert rules.source == "wiki-rules"
    assert [f.id for f in rules.finishes] == ["two-tone", "e-white", "titanium", "silver", "obsidian"]
    assert any(fp.role == "side_mesh" and fp.hex == "#181b20" for fp in rules.fixedParts)

    # 2) Cached lightweight LLM extraction (invoked once per content hash)
    calls = {"n": 0}

    def fake_llm(_prompt: str) -> str:
        calls["n"] += 1
        return json.dumps({
            "finishes": [
                {"id": "obsidian", "label": "Graphite Black", "swatchHex": "#22252b",
                 "albedoHex": "#262a31", "secondaryHex": "#1c1f25", "railHex": "#343942"},
                {"id": "jade", "label": "Jade", "swatchHex": "#4d675c",
                 "albedoHex": "#506b60", "secondaryHex": "#3c5249", "railHex": "#34463f"},
            ],
            "fixedParts": [
                {"role": "wood_front", "label": "전면 월넛 우드", "hex": "#6f4a2e",
                 "materialMatch": ["SFF_Case_Fixed_Wood"]},
            ],
            "defaultLed": {"zone": "power", "hex": "#ffffff", "mode": "fixed"},
        })

    extractor = CaseAppearanceExtractor(db_path=tmp_path / "app.db", llm_callable=fake_llm)
    p1 = extractor.extract("fractal-terra", "Fractal Terra", "Graphite, Jade", "전면 월넛 우드 고정")
    p2 = extractor.extract("fractal-terra", "Fractal Terra", "Graphite, Jade", "전면 월넛 우드 고정")
    assert calls["n"] == 1  # second call served directly from SQLite cache
    assert p1.source == "wiki-llm" and p2.source == "wiki-llm"
    assert [f.id for f in p2.finishes] == ["obsidian", "jade"]
    assert p2.fixedParts[0].role == "wood_front"


def test_live_wiki_case_and_part_merge_by_wikititle(tmp_path):
    def getter(url: str):
        if url.endswith("/Case"):
            return [
                {
                    "title": "FormD T1 V2.1",
                    "url": "https://sffwiki.org/wiki/FormD_T1_V2.1",
                    "display": {
                        "제조사": "FormD",
                        "색상": "블랙, 실버, 티타늄, 투톤",
                        "특징": "측면 메쉬 패널은 블랙 고정",
                    },
                }
            ]
        if url.endswith("/PSU"):
            return [
                {
                    "title": "Corsair SF1000 (2024)",
                    "url": "https://sffwiki.org/wiki/Corsair_SF1000_(2024)",
                    "display": {"제조사": "Corsair", "폼팩터": "SFX", "정격 출력": "1000W"},
                    "num": {"정격 출력": 1000},
                }
            ]
        return []

    cat = _live_adapter(tmp_path, getter).get_catalog()
    assert cat.source == "sffwiki+seed"

    # Live SF1000 merged into seed GLB part via wikiTitle (no duplicate created)
    sf1000_matches = [p for p in cat.parts if "sf1000" in p.id.lower()]
    assert len(sf1000_matches) == 1
    assert sf1000_matches[0].modelTier == "glb"
    assert sf1000_matches[0].wikiUrl == "https://sffwiki.org/wiki/Corsair_SF1000_(2024)"

    # Live Case colors applied to FormD T1
    t1 = next(c for c in cat.cases if c.id == "formd-t1")
    assert t1.wikiUrl == "https://sffwiki.org/wiki/FormD_T1_V2.1"
    assert t1.appearanceSource == "wiki-rules"
    assert set(f.id for f in t1.finishes) == {"obsidian", "silver", "titanium", "two-tone"}
    assert any(fp.role == "side_mesh" for fp in t1.fixedParts)


def test_asset_by_page_reports_file_size_and_part_studio_url(client):
    res_case = client.get("/api/studio/asset-by-page", params={"title": "FormD T1 V2.1"})
    assert res_case.status_code == 200
    body_case = res_case.json()
    assert body_case["found"] is True
    assert body_case["kind"] == "case"
    assert isinstance(body_case["fileSizeBytes"], int) and body_case["fileSizeBytes"] > 100_000
    assert body_case["embedUrl"] == "/build-studio/?embed=case&case=formd-t1"
    assert body_case["studioUrl"] == "/build-studio/?case=formd-t1"

    res_part = client.get("/api/studio/asset-by-page", params={"title": "NVIDIA GeForce RTX 5090 Founders Edition"})
    assert res_part.status_code == 200
    body_part = res_part.json()
    assert body_part["found"] is True
    assert body_part["kind"] == "part"
    assert isinstance(body_part["fileSizeBytes"], int) and body_part["fileSizeBytes"] > 100_000
    assert body_part["studioUrl"] == f"/build-studio/?part={body_part['id']}"


def test_p0_substring_case_title_does_not_overwrite_seed_finishes(tmp_path):
    """P0-3: Unrelated live Case titles containing seed names must not hijack curated finishes."""
    def getter(url: str):
        if url.endswith("/Case"):
            return [
                {
                    "title": "FormD T1 V2.1 Clone Edition",
                    "url": "https://sffwiki.org/wiki/FormD_T1_V2.1_Clone_Edition",
                    "display": {"제조사": "Other", "색상": "화이트"},
                },
                {
                    "title": "T1",
                    "url": "https://sffwiki.org/wiki/T1",
                    "display": {"제조사": "Other", "색상": "실버"},
                },
            ]
        return []

    cat = _live_adapter(tmp_path, getter).get_catalog()
    t1 = next(c for c in cat.cases if c.id == "formd-t1")
    assert len(t1.finishes) == 6
    assert t1.wikiUrl == "https://sffwiki.org/index.php/Formd_T1_v2.1"


def test_p0_catalog_build_exception_falls_back_and_caches(tmp_path):
    """P0-3: Unexpected exception inside _build() must fall back to seed/last-good instead of 500."""
    adapter = _live_adapter(tmp_path, lambda _url: [])
    calls = {"n": 0}

    def broken_build():
        calls["n"] += 1
        raise RuntimeError("unexpected schema boom")

    adapter._build = broken_build  # type: ignore[method-assign]
    c1 = adapter.get_catalog()
    c2 = adapter.get_catalog()
    assert c1.source == "seed"
    assert len(c1.cases) == 15
    assert calls["n"] == 1  # failure cached for FAILURE_TTL_SEC
    assert c2.source == "seed"


def test_p0_saved_build_rejects_invalid_studio_config(client):
    """P0-4: Public POST /builds must reject unknown presets and zero focalLengthMm."""
    base_payload = {
        "schemaVersion": 1,
        "title": "Bad Preset Test",
        "caseId": "lp-p8",
        "selection": {"mobo": "b850i-strix", "gpu": "rtx-5090-fe"},
        "studioConfig": {"preset": "not-a-real-preset", "exposure": 1.0},
        "airflow": {"top": "exhaust", "rear": "exhaust", "fanRpm": 1200},
    }
    res_preset = client.post("/api/studio/builds", json=base_payload)
    assert res_preset.status_code == 422

    bad_focal = {**base_payload, "studioConfig": {"preset": "white-studio", "focalLengthMm": 0}}
    res_focal = client.post("/api/studio/builds", json=bad_focal)
    assert res_focal.status_code == 422

    # Valid payload with out-of-range numeric is clamped safely and saved
    ok_payload = {
        **base_payload,
        "studioConfig": {"preset": "white-studio", "exposure": 9.9, "focalLengthMm": 50},
    }
    res_ok = client.post("/api/studio/builds", json=ok_payload)
    assert res_ok.status_code == 201
    assert res_ok.json()["payload"]["studioConfig"]["exposure"] == 1.8


def test_llm_appearance_parser_bounds_and_filters_malformed_values():
    from app.case_appearance import KNOWN_FINISH_PRESETS, _parse_llm_json

    profile = _parse_llm_json(json.dumps({
        "finishes": [
            {"id": "obsidian", "metalness": "bad", "roughness": float("nan")},
            *({"id": f"custom-{i}"} for i in range(20)),
        ],
        "fixedParts": [
            {"role": "panel", "materialMatch": ["", "  ", "Valid"]},
            {"role": "trim", "materialMatch": [f"Trim{i}" for i in range(25)]},
            {"role": "feet", "materialMatch": "Invalid"},
            *({"role": f"part-{i}"} for i in range(12)),
        ],
    }), "formd-t1", None)
    assert profile is not None
    assert len(profile.finishes) == 12
    assert len(profile.fixedParts) == 8
    assert profile.finishes[0].metalness == KNOWN_FINISH_PRESETS["obsidian"]["metalness"]
    assert profile.finishes[0].roughness == KNOWN_FINISH_PRESETS["obsidian"]["roughness"]
    assert profile.fixedParts[0].materialMatch == ["Valid"]
    assert profile.fixedParts[1].materialMatch == [f"Trim{i}" for i in range(16)]
    assert profile.fixedParts[2].materialMatch == []
    assert _parse_llm_json('{"finishes": 12, "fixedParts": {"role": "test"}}', "formd-t1", None) is None


def test_gemini_appearance_key_is_sent_only_in_header(tmp_path, monkeypatch):
    import httpx

    from app.case_appearance import CaseAppearanceExtractor

    key = "test-api-key"

    def post(url, *, json, headers, timeout):
        request = httpx.Request("POST", url, json=json, headers=headers)
        assert not request.url.query
        assert key not in str(request.url)
        assert request.headers["x-goog-api-key"] == key
        return httpx.Response(200, request=request, json={
            "candidates": [{"content": {"parts": [{"text": '{"finishes":[{"id":"jade"}]}'}]}}],
        })

    monkeypatch.setattr("app.case_appearance.httpx.post", post)
    extractor = CaseAppearanceExtractor(tmp_path / "app.db", llm_enabled=True, gemini_api_key=key)
    assert extractor.extract("formd-t1", color_text="Jade").source == "wiki-llm"


def test_catalog_appearance_warmup_does_not_block_refresh(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    from app.case_appearance import CaseAppearanceExtractor

    started, release, finished = Event(), Event(), Event()
    calls = []

    def llm(prompt):
        calls.append(prompt)
        started.set()
        assert release.wait(10)
        return '{"finishes":[{"id":"jade"}]}'

    clock = [0]
    settings = StudioSettings(
        STUDIO_DB_PATH=str(tmp_path / "app.db"),
        SFFWIKI_FILTER_API_URL="http://wiki.test",
    )
    adapter = SffwikiAdapter(
        settings, clock=lambda: clock[0], http_get=lambda _: [],
        appearance_extractor=CaseAppearanceExtractor(settings.db_path, llm_callable=llm),
    )
    monkeypatch.setattr(adapter, "_fetch_live", lambda: (
        [], [{"title": "FormD T1 V2.1", "colorText": "블랙, Jade"}], len(TEMPLATE_CATEGORY),
    ))
    warm = adapter._warm_appearances

    def tracked_warm(pending):
        try:
            warm(pending)
        finally:
            finished.set()

    monkeypatch.setattr(adapter, "_warm_appearances", tracked_warm)

    def t1(catalog):
        return next(case for case in catalog.cases if case.id == "formd-t1")

    with ThreadPoolExecutor(max_workers=1) as pool:
        try:
            initial = pool.submit(adapter.get_catalog)
            assert started.wait(5)
            assert t1(initial.result(timeout=5)).appearanceSource == "wiki-rules"

            # A cache miss while Gemini is still running must complete without a second warmup.
            clock[0] += settings.SFFWIKI_CACHE_TTL_SEC + adapter.FAILURE_TTL_SEC + 1
            refreshed = pool.submit(adapter.get_catalog).result(timeout=5)
            assert t1(refreshed).appearanceSource == "wiki-rules"
        finally:
            release.set()
    assert finished.wait(5)
    enriched = t1(adapter.get_catalog())
    assert enriched.appearanceSource == "wiki-llm"
    assert [finish.id for finish in enriched.finishes] == ["jade"]
    assert len(calls) == 1


@pytest.mark.parametrize("peer,trusted", [
    ("203.0.113.10", False),
    ("172.19.0.8", False),
    ("127.0.0.1", True),
    ("172.19.0.1", True),
])
def test_view_limit_respects_only_trusted_proxy_headers(tmp_path, peer, trusted):
    # Reads have their own limit; keep it out of the way of the view limit.
    settings = StudioSettings(STUDIO_DB_PATH=str(tmp_path / "views.db"), STUDIO_READ_RATE_LIMIT_PER_MIN=1000)
    client = TestClient(create_app(settings), client=(peer, 50000))
    build = client.post("/api/studio/builds", json=build_payload())
    assert build.status_code == 201
    path = f"/api/studio/builds/{build.json()['id']}"
    first_ip = {"X-Real-IP": "198.51.100.1"}
    second_ip = {"X-Real-IP": "198.51.100.2"}

    for _ in range(60):
        assert client.get(path, headers=first_ip).json()["views"] == 0
    for count in range(1, 61):
        res = client.get(path, params={"countView": "true"}, headers=first_ip)
        assert res.status_code == 200
        assert res.json()["views"] == count

    limited = client.get(path, params={"countView": "true"}, headers=first_ip)
    assert limited.status_code == 200
    assert limited.json()["views"] == 60
    other = client.get(path, params={"countView": "true"}, headers=second_ip)
    assert other.status_code == 200
    assert other.json()["views"] == (61 if trusted else 60)


def test_asset_by_page_requires_cache_revalidation(tmp_path):
    client, _ = mk_client(tmp_path, SFFWIKI_CACHE_TTL_SEC=123)
    for title, found in [("FormD T1 V2.1", True), ("Unknown case", False)]:
        response = client.get("/api/studio/asset-by-page", params={"title": title})
        assert response.status_code == 200
        assert response.json()["found"] is found
        assert response.headers["Cache-Control"] == ("no-cache" if found else "no-store")


def test_seed_case_defaults_reference_offered_finishes_and_spine_modes():
    from typing import get_args

    from app.config import SEED_PATH
    from app.models import SeedCaseId, CaseSpec

    seed = json.loads(SEED_PATH.read_text(encoding="utf-8"))
    assert sorted(case["id"] for case in seed["cases"]) == sorted(get_args(SeedCaseId))

    for raw_case in seed["cases"]:
        case = CaseSpec.model_validate(raw_case)
        assert case.defaultFinish in {finish.id for finish in case.finishes}, case.id
        if case.spineModes:
            assert case.defaultSpineSlot in {mode.spineSlot for mode in case.spineModes}, case.id


def test_public_studio_response_field_names(client):
    catalog = client.get("/api/studio/catalog")
    assert catalog.status_code == 200
    data = catalog.json()
    assert set(data) == {"source", "cases", "parts"}
    assert data["cases"] and data["parts"]

    case_fields = {
        "specs", "supportedMotherboards", "maxGpuThicknessMm", "conditions", "fanSupport",
        "id", "name", "brand", "subtitle", "layout", "volumeL", "dimensionsMm",
        "maxGpuLengthMm", "maxGpuSlots", "maxCoolerHeightMm", "supportedPsuFormFactors",
        "supportedCategories", "mountInterface", "supportedPsuInterfaces", "defaultFinish", "finishes", "fixedParts", "defaultLed",
        "appearanceSource", "defaultSelection", "spineModes", "defaultSpineSlot",
        "radSupportMm", "maxRadiatorStackMm", "glbUrl", "wikiTitle", "wikiAliases", "wikiUrl", "previewUrl", "isGeneric",
    }
    part_fields = {
        "id", "category", "brand", "name", "subtitle", "modelTier", "source", "socketId",
        "specs", "accentColor", "wikiTitle", "wikiAliases", "wikiUrl", "glbUrl", "mountInterface",
        "radiatorGlbUrl", "defaultLed", "previewUrl", "isGeneric",
        "finishes", "defaultFinish", "fixedParts", "appearanceSource",
    }
    finish_fields = {
        "id", "label", "swatchHex", "albedoHex", "secondaryHex", "railHex", "metalness", "roughness", "isTwoTone",
        "secondaryMetalness", "secondaryRoughness",
    }
    spine_fields = {"spineSlot", "maxCoolerHeightMm", "maxGpuThicknessMm", "maxGpuSlots"}
    for case in data["cases"]:
        assert set(case) == case_fields, case["id"]
        for mode in case["spineModes"] or []:
            assert set(mode) == spine_fields
    for part in data["parts"]:
        assert set(part) == part_fields, part["id"]
        assert all(set(finish) == finish_fields for finish in part["finishes"])
    parts = {part["id"]: part for part in data["parts"]}
    fan = parts["nf-a12x25-brown"]
    assert [finish["id"] for finish in fan["finishes"]] == ["classic-brown", "chromax-black"]
    assert (fan["defaultFinish"], fan["fixedParts"], fan["appearanceSource"]) == ("classic-brown", [], "seed")
    plain = parts["phanteks-t30"]
    assert (plain["finishes"], plain["defaultFinish"], plain["fixedParts"], plain["appearanceSource"]) == (
        [], None, [], None)

    asset = client.get("/api/studio/asset-by-page", params={"title": "FormD T1 V2.1"})
    assert asset.status_code == 200
    assert asset.json()["found"] is True
    assert set(asset.json()) == {
        "found", "kind", "id", "name", "brand", "category", "wikiTitle", "wikiUrl", "glbUrl",
        "radiatorGlbUrl", "fileSizeBytes", "previewUrl", "dimensionsMm", "finishes", "fixedParts",
        "embedUrl", "studioUrl",
    }

    appearance = client.get("/api/studio/cases/formd-t1/appearance")
    assert appearance.status_code == 200
    assert set(appearance.json()) == {
        "caseId", "wikiTitle", "source", "finishes", "fixedParts", "defaultLed", "notes",
    }

    saved = client.post("/api/studio/builds", json=build_payload())
    assert saved.status_code == 201
    retrieved = client.get(f"/api/studio/builds/{saved.json()['id']}")
    assert retrieved.status_code == 200
    for record in (saved.json(), retrieved.json()):
        assert set(record) == {"id", "createdAt", "views", "likes", "payload"}
        assert set(record["payload"]) == {
            "schemaVersion", "title", "author", "note", "thumbnail", "caseId", "spineSlotMode",
            "selection", "partFinishes", "studioConfig", "airflow", "cameraPose",
        }


def test_available_models_lists_seed_glbs_and_wiki_aliases(client):
    from app.sffwiki_adapter import load_seed

    seed = load_seed()
    expected = {item["id"]: item for item in [*seed["cases"], *seed["parts"]] if item.get("glbUrl")}
    response = client.get("/api/studio/available-models")
    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-cache"
    data = response.json()
    assert data["updatedAt"]
    assert data["count"] == len(data["models"]) == len(expected)
    assert {model["id"] for model in data["models"]} == set(expected)
    for model in data["models"]:
        item = expected[model["id"]]
        assert model["source"] == "seed"
        assert model["glbUrl"] == item["glbUrl"]
        assert model["wikiTitle"] == item["wikiTitle"]
        assert model["mountInterface"] == item["mountInterface"]
        assert model["isGeneric"] == item.get("isGeneric", False)
        if model["isGeneric"]:
            assert model["wikiTitle"] is model["normalizedTitle"] is None
            assert model["variants"] == []
            assert model not in data["byWikiTitle"].values()
        else:
            primary = data["byWikiTitle"][model["normalizedTitle"]]
            assert primary == model or model["id"] in primary["variants"]
    assert data["byWikiTitle"]["formdt1"]["id"] == "formd-t1"
    assert data["byWikiTitle"]["corsairsf10002024"]["dimensionsMm"] == [125, 100, 63.5]


def test_resolve_parts_matches_case_part_aliases_and_reports_misses(client):
    case_title = "fOrMdT1 v 2.1"
    part_title = "NvidiaGeForce RTX5090 FoundersEdition"
    response = client.get(
        "/api/studio/resolve-parts",
        params={"titles": f"{case_title}, {part_title}, FormD T1, Missing Product"},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["resolved"][case_title] == {
        "id": "formd-t1", "kind": "case", "category": "case", "wikiTitle": "Formd T1 v2.1",
    }
    assert data["resolved"]["FormD T1"] == data["resolved"][case_title]
    assert data["resolved"][part_title] == {
        "id": "rtx-5090-fe", "kind": "part", "category": "gpu",
        "wikiTitle": "NVIDIA GeForce RTX 5090 Founders Edition",
    }
    assert data["unresolved"] == ["Missing Product"]


def test_mount_options_build_roundtrip(client):
    options = {"psuPosition": "atx-adapter", "psuFlip": True, "gpuMountMode": "vertical",
               "fanTopDirection": "intake", "fanRearDirection": "exhaust", "fanRailOffsetMm": -17,
               "aioHoseOrientationDeg": 270, "coolerOrientationDeg": 90}
    payload = build_payload(caseId="ncase-m2-round", studioConfig={"mountOptions": options})
    record = client.post("/api/studio/builds", json=payload).json()
    saved = client.get(f"/api/studio/builds/{record['id']}").json()
    assert saved["payload"]["studioConfig"]["mountOptions"] == options
    options["aioHoseOrientationDeg"] = 45
    assert client.post("/api/studio/builds", json=payload).status_code == 422


def test_custom_finish_build_roundtrip(client):
    def save(finish):
        return client.post("/api/studio/builds", json=build_payload(studioConfig={"customFinish": finish}))

    finish = {"enabled": True, "primaryHex": "#AABBCC", "secondaryHex": "#112233", "railHex": "#445566",
              "metalness": 0.4, "roughness": 0, "texturePreset": "anodized", "secondaryMetalness": 0.2,
              "secondaryTexturePreset": "satin-gloss"}
    base = {**finish, "primaryHex": "#aabbcc", "roughness": 0.05}
    one_tone = {k: v for k, v in base.items() if k not in ("secondaryMetalness", "secondaryTexturePreset")}
    for sent, expected in [
        ({**finish, "junk": "x"}, one_tone),
        ({**finish, "twoToneEnabled": True}, {**base, "twoToneEnabled": True}),
    ]:
        saved = client.get(f"/api/studio/builds/{save(sent).json()['id']}").json()
        assert saved["payload"]["studioConfig"]["customFinish"] == expected
    assert save(None).status_code in (200, 201)
    for bad in ({"primaryHex": "red"}, {"metalness": "shiny"}, {"texturePreset": "chrome"}, {"enabled": "yes"}):
        assert save({**finish, **bad}).status_code == 422


@pytest.mark.parametrize("case", ["lp-p8", "formd-t1", "dan-a4-h2o", "ncase-m2-round"])
def test_multi_form_factor_compatibility(client, case):
    warnings = msgs(compat(client, case, {"mobo": "matx-b850m", "psu": "tfx-500w"}), "warn")
    assert any("Micro-ATX" in w for w in warnings) == (case != "ncase-m2-round")
    assert any("TFX" in w for w in warnings)
    assert any("ATX 메인보드" in w for w in msgs(compat(client, case, {"mobo": "atx-x870e"}), "warn"))


@pytest.mark.parametrize("case_id,matx,atx,tower,aio", [
    ("fractal-design-terra", False, False, False, False),
    ("fractal-design-ridge", False, False, False, False),
    ("fractal-design-mood", False, False, False, False),
    ("jonsplus-z20", True, True, True, True),
    ("deepcool-ch170", False, True, True, True),
])
def test_expanded_case_limits(client, case_id, matx, atx, tower, aio):
    def fits(**selection):
        return not msgs(compat(client, case_id, {**dict.fromkeys(SEL), **selection}), "warn")

    assert fits(mobo="matx-b850m") == matx
    assert fits(psu="seasonic-focus-gx-750") == atx
    assert fits(cooler="nh-u12a-chromax-black") == tower
    assert fits(cooler="krakencore240") == aio
    assert fits(gpu="emtek-rtx-3050-storm-x-nano", psu="sf1000")
    assert fits(gpu="gainward-rtx-5070-ti-phoenix-s") == (case_id in {"jonsplus-z20", "fractal-design-ridge"})


def test_shared_gpu_clearance(client):
    gpu = "sapphire-rx-9060-xt-pulse-oc"
    for case, parts, expected in [
        ("deepcool-ch170", {"psu": "seasonic-focus-gx-750", "gpu": gpu}, "GPU 길이"),
        ("fractal-design-terra", {"cooler": "nh-l12s", "gpu": "sapphire-rx-9070-xt-pulse"}, "GPU 두께"),
    ]:
        result = compat(client, case, {**dict.fromkeys(SEL), **parts})
        assert any(expected in message for message in msgs(result, "warn"))


def test_mount_options_fan_slots_roundtrip(client):
    fan_slots = {
        "socket_fan_front_1": {"partId": "nf-a12x25-brown", "direction": "intake", "railOffsetMm": 24},
        "socket_fan_top_1": {"partId": None},
        "socket_fan_rear_1": {"direction": "intake", "railOffsetMm": -15},
        "__proto__": {"partId": "evil"},
        "socket_gpu_pcie": {"partId": "rtx-5090-fe"},
        "socket_fan_side_1": {},
    }
    payload = build_payload(studioConfig={"mountOptions": {"fanTopDirection": "intake", "fanSlots": fan_slots}})
    record = client.post("/api/studio/builds", json=payload)
    assert record.status_code == 201
    saved = client.get(f"/api/studio/builds/{record.json()['id']}").json()
    mount = saved["payload"]["studioConfig"]["mountOptions"]
    assert mount["fanTopDirection"] == "intake" and mount["psuPosition"] == "front"
    slots = mount["fanSlots"]
    assert set(slots) == {"socket_fan_front_1", "socket_fan_top_1", "socket_fan_rear_1"}
    assert slots["socket_fan_front_1"] == {"partId": "nf-a12x25-brown", "direction": "intake", "railOffsetMm": 24}
    assert "partId" in slots["socket_fan_top_1"] and slots["socket_fan_top_1"]["partId"] is None
    assert "partId" not in slots["socket_fan_rear_1"]
    assert slots["socket_fan_rear_1"]["direction"] == "intake" and slots["socket_fan_rear_1"]["railOffsetMm"] == -15

    # Only invalid/empty slots → fanSlots omitted entirely (legacy format preserved).
    only_bad = build_payload(studioConfig={"mountOptions": {"fanSlots": {"__proto__": {"partId": "x"}}}})
    rec = client.post("/api/studio/builds", json=only_bad).json()
    assert "fanSlots" not in rec["payload"]["studioConfig"]["mountOptions"]

    # Float offsets round to int; empty partId and out-of-range offsets are rejected.
    rounded = build_payload(studioConfig={"mountOptions": {"fanSlots": {"socket_fan_top_2": {"railOffsetMm": 12.6}}}})
    rec = client.post("/api/studio/builds", json=rounded).json()
    assert rec["payload"]["studioConfig"]["mountOptions"]["fanSlots"] == {"socket_fan_top_2": {"railOffsetMm": 13}}
    for bad in ({"partId": "   "}, {"railOffsetMm": 601}, {"direction": "sideways"}):
        bad_payload = build_payload(studioConfig={"mountOptions": {"fanSlots": {"socket_fan_top_1": bad}}})
        assert client.post("/api/studio/builds", json=bad_payload).status_code == 422


def test_build_cable_density_and_styles(client):
    def save(**config):
        return client.post("/api/studio/builds", json=build_payload(studioConfig=config))

    for density, shown in (("off", False), ("essential", True), ("full", True)):
        res = save(cableDensity=density, showPowerCables=not shown)
        assert res.status_code == 201, res.text
        stored = client.get(f"/api/studio/builds/{res.json()['id']}").json()["payload"]["studioConfig"]
        assert stored == {"cableDensity": density, "showPowerCables": shown}

    assert save(cableStudy=True).json()["payload"]["studioConfig"] == {"cableStudy": True}
    assert save(cableStudy="false").status_code == 422
    for lengths in ({}, {"atx24": 315, "eps8": 480, "12v2x6": 500, "pcie8": 420}):
        res = save(cableStudy=True, cableLengthsMm=lengths)
        assert res.status_code == 201, res.text
        stored = client.get(f"/api/studio/builds/{res.json()['id']}").json()["payload"]["studioConfig"]
        assert stored == {"cableStudy": True, "cableLengthsMm": lengths}
    for invalid in (None, [], {"gpu": 400}, {"eps8": 0}, {"pcie8": "400"}, {"atx24": True},
                    {"12v2x6": 3.1}, {"atx24": -5}, {"atx24": 10001}):
        assert save(cableLengthsMm=invalid).status_code == 422

    # Builds saved by older clients keep only the boolean.
    legacy = save(showPowerCables=False)
    assert legacy.status_code == 201
    assert legacy.json()["payload"]["studioConfig"] == {"showPowerCables": False}

    for style in ("unsleeved-silicon", "silver-plated", "pure-white", "carbon-black"):
        assert save(cableStyle=style).status_code == 201
    for bad in ({"cableDensity": "dense"}, {"cableDensity": 2}, {"cableDensity": None}, {"cableStyle": "rainbow"}):
        assert save(**bad).status_code == 422, bad

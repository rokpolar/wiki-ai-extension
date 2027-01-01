"""Rehearse the public catalog with a local filter-extension and MediaWiki mock."""

from urllib.parse import quote, unquote, urlsplit

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import StudioSettings
from app.main import create_app
from app.sffwiki_adapter import SffwikiAdapter, load_seed
from app.wiki_verifier import WikiPageVerifier
from fixtures_dev_parts import DEV_PARTS

API = "/api/studio"
RAM_TITLE = "TeamGroup T-CREATE EXPERT DDR5"
AIO_TITLE = "Cooler Master MasterLiquid 240 Atmos"
GENERIC_IDS = {"matx-b850m", "atx-x870e", "tfx-500w"}
DOCUMENTS = {
    "Case": (
        "HYTE X50",
        "MCPRUE Apollo S v5",
        "Fractal Design Terra",
        "Fractal Design Ridge",
        "JONSPLUS Z20",
        "Fractal Design Mood",
        "Fractal Design Meshify 2",
        "Fractal Design Define 7",
        "Fractal Design North",
        "Fractal Design North XL",
        "DEEPCOOL CH170 DIGITAL",
        "LAOPENG LP-P8", "Formd T1 v2.1", "NCASE M2 Round", "DAN A4-H2O"),
    "Motherboard": ("ASUS ROG STRIX B850-I GAMING WIFI",),
    "DRAM": ("G.SKILL Trident Z5 RGB DDR5", "G.SKILL Trident Z5 Royal DDR5", RAM_TITLE),
    "GPU": (
        "이엠텍 지포스 RTX 3050 STORM X NANO D6 6GB",
        "MSI 지포스 RTX 5060 벤투스 2X OC D7 8GB",
        "SAPPHIRE 라데온 RX 9060 XT PULSE OC D6 16GB",
        "GAINWARD 지포스 RTX 5070 Ti 피닉스-S D7 16GB",
        "SAPPHIRE 라데온 RX 9070 XT PULSE D6 16GB",
        "NVIDIA GeForce RTX 5090 Founders Edition", "NVIDIA RTX 4000 SFF Ada Generation",
        "AMD Radeon PRO W7500", "MSI GeForce RTX5080 16G INSPIRE 3X OC",
        "ASUS ProArt GeForce RTX 4080 SUPER OC", "ASUS ROG Astral GeForce RTX 5090 32GB GDDR7 OC Edition",
    ),
    "PSU": (
        "Corsair SF1000 (2024)", "Enhance ENP-7660L", "Seasonic FOCUS GX-750 (2024)",
        "Seasonic FOCUS GX-850 (2024)", "Seasonic FOCUS GX-1000 (2024)", "ASUS ROG LOKI SFX-L 1000W Platinum",
    ),
    "CPU쿨러": (
        "Noctua NH-L12S",
        "ID-COOLING IS-55 BLACK",
        "Thermalright AXP120-X67",
        "Noctua NH-U12A chromax.black",
        "NZXT Kraken Core 240 RGB Black",
        "Thermalright Peerless Assassin 120 MINI", "Noctua NH-L9a-AM5 chromax.black",
        "Thermalright AXP90-X47 FULL", "Thermalright AXP90-X53 Black", "Noctua NH-D12L chromax.black",
        AIO_TITLE,
    ),
    "Fan": ("Noctua NF-A12x25 PWM", "Noctua NF-A12x15 PWM chromax.black", "Phanteks T30-120", "Noctua NF-A14x25 G2"),
}


def live_row(title, *, display=None, num=None):
    return {
        "page_title": title,
        "url": f"https://sffwiki.org/index.php?title={quote(title.replace(' ', '_'))}",
        "display": display or {},
        "num": num or {},
    }


@pytest.fixture
def rehearsal(tmp_path):
    groups = {group: [live_row(title) for title in titles] for group, titles in DOCUMENTS.items()}
    groups["DRAM"][-1] = live_row(RAM_TITLE, display={"메모리 규격": "DDR5"})
    groups["CPU쿨러"][-1] = live_row(AIO_TITLE, display={"냉각 방식": "일체형 수랭"}, num={"TDP": 275})
    groups["Motherboard"].append(live_row("Rehearsal Micro-ATX", display={"사이즈": "Micro-ATX"}))
    groups["PSU"].append(live_row("Rehearsal ATX PSU", display={"폼팩터": "ATX"}, num={"정격 출력": 850}))
    requested = set()

    def mock_request(request):
        if request.url.host == "filter.example":
            group = unquote(request.url.path).rsplit("/", 1)[-1]
            requested.add(group)
            return httpx.Response(200, json={"items": groups[group]})
        assert request.url == httpx.URL("https://sffwiki.org/api.php", params=request.url.params)
        assert request.url.params["action"] == "query"
        return httpx.Response(503)

    settings = StudioSettings(
        _env_file=None,
        SFFWIKI_FILTER_API_URL="https://filter.example",
        SFFWIKI_MEDIAWIKI_API_URL="https://sffwiki.org/api.php",
        STUDIO_DB_PATH=str(tmp_path / "rehearsal.db"),
        STUDIO_SUBMISSIONS_DIR=str(tmp_path / "submissions"),
    )
    with httpx.Client(transport=httpx.MockTransport(mock_request)) as upstream:
        def get(url):
            response = upstream.get(url)
            response.raise_for_status()
            return response.json()

        adapter = SffwikiAdapter(settings, http_get=get)
        verifier = WikiPageVerifier(settings, adapter, get)
        with TestClient(create_app(settings, adapter=adapter, wiki_verifier=verifier)) as client:
            yield client, requested


def asset_for(client, title):
    response = client.get(API + "/asset-by-page", params={"title": title})
    assert response.status_code == 200
    return response.json()


def test_public_documents_and_assets(rehearsal):
    client, requested = rehearsal
    titles = {title for group in DOCUMENTS.values() for title in group}
    catalog = client.get(API + "/catalog").json()
    assert catalog["source"] == "sffwiki+seed"
    assert requested == set(DOCUMENTS)
    assert not {part["id"] for part in catalog["parts"]} & {part["id"] for part in DEV_PARTS}

    available = client.get(API + "/available-models").json()
    product_models = [model for model in available["models"] if not model["isGeneric"]]
    generic_models = [model for model in available["models"] if model["isGeneric"]]
    assert available["count"] == 56 and len(product_models) == 53
    assert {model["wikiTitle"] for model in product_models} == titles
    assert {model["id"] for model in generic_models} == GENERIC_IDS
    assert not {model["id"] for model in available["byWikiTitle"].values()} & GENERIC_IDS
    for model in generic_models:
        assert model["wikiTitle"] is model["normalizedTitle"] is None
        assert not asset_for(client, model["id"])["found"]

    resolved = client.get(API + "/resolve-parts", params={"titles": ",".join(sorted(titles))}).json()
    assert not resolved["unresolved"] and len(resolved["resolved"]) == len(titles) == 51
    for title, product in resolved["resolved"].items():
        asset = asset_for(client, title)
        assert asset["found"] and asset["id"] == product["id"]
        assert asset["wikiTitle"] == title and asset["wikiUrl"] == live_row(title)["url"]
        assert asset["glbUrl"] and asset["previewUrl"] and asset["fileSizeBytes"] > 0
    legacy_titles = {
        "FormD T1 V2.1": "formd-t1",
        "NH-L9a-AM5 chromax.black": "nh-l9a-am5",
        "AXP90-X53 Black": "axp90-x53-black",
        "NF-A12x15 PWM chromax.black": "nf-a12x15-slim",
        "T30-120": "phanteks-t30",
        "NF-A14x25 G2": "nf-a14x25",
        "ProArt RTX 4080 SUPER OC": "proart-4080s",
    }
    for alias, part_id in legacy_titles.items():
        assert asset_for(client, alias)["id"] == part_id


@pytest.mark.parametrize(
    "title, primary, variant, spec, value",
    [
        (RAM_TITLE, "tcreate-expert-black", "tcreate-expert-white", "memoryStandard", "DDR5"),
        (AIO_TITLE, "cm-atmos-240", "cm-atmos-240-white", "tdpW", 275),
    ],
)
def test_color_variants(rehearsal, monkeypatch, title, primary, variant, spec, value):
    if title == AIO_TITLE:
        # Rehearse filling a missing spec while keeping the production seed's curated TDP.
        def load_incomplete_seed():
            seed = load_seed()
            for part in seed["parts"]:
                if part.get("wikiTitle") == AIO_TITLE:
                    del part["specs"][spec]
            return seed

        monkeypatch.setattr("app.sffwiki_adapter.load_seed", load_incomplete_seed)
    client, _ = rehearsal
    parts = {part["id"]: part for part in client.get(API + "/catalog").json()["parts"]}
    models = client.get(API + "/available-models").json()
    canonical = next(model for model in models["models"] if model["id"] == primary)
    assert models["byWikiTitle"][canonical["normalizedTitle"]] == canonical
    assert canonical["variants"] == [variant]
    lookups = {title: primary, title + " Black": primary, title + " White": variant}
    resolutions = client.get(API + "/resolve-parts", params={"titles": ",".join(lookups)}).json()
    assert not resolutions["unresolved"]
    for alias, part_id in lookups.items():
        part = parts[part_id]
        assert part["wikiTitle"] == title
        assert part["specs"][spec] == value and part["wikiUrl"] == live_row(title)["url"]
        asset = asset_for(client, alias)
        assert asset["id"] == resolutions["resolved"][alias]["id"] == part_id
        assert asset["wikiTitle"] == resolutions["resolved"][alias]["wikiTitle"] == title
        assert asset["glbUrl"] == part["glbUrl"] and asset["previewUrl"] and asset["fileSizeBytes"] > 0
        assert asset["wikiUrl"] == part["wikiUrl"]
        assert asset_for(client, part_id)["id"] == part_id
        assert urlsplit(asset["embedUrl"]).query == f"embed=part&part={part_id}"
    alias_models = {key: model["id"] for key, model in models["byWikiTitle"].items() if model["wikiTitle"] == title}
    assert canonical["normalizedTitle"] + "white" in alias_models
    assert alias_models[canonical["normalizedTitle"] + "white"] == variant


@pytest.mark.parametrize("case", ["ncase-m2-round", "formd-t1", "lp-p8", "dan-a4-h2o"])
def test_live_form_factor_compatibility(rehearsal, case):
    client, _ = rehearsal
    board, psu = "rehearsal-micro-atx", "rehearsal-atx-psu"
    parts = {part["id"]: part for part in client.get(API + "/catalog").json()["parts"]}
    assert parts[board]["specs"]["formFactor"] == "Micro-ATX"
    assert parts[psu]["specs"]["formFactor"] == "ATX"
    assert all(parts[part_id]["source"] == "sffwiki" for part_id in (board, psu))
    result = client.post(API + "/compatibility", json={"caseId": case, "selection": {"mobo": board, "psu": psu}})
    assert result.status_code == 200
    notices = result.json()["notices"]
    warnings = [notice["message"] for notice in notices if notice["level"] == "warn"]
    supports_atx_psu = case == "ncase-m2-round"
    assert any("Micro-ATX 메인보드 미지원" in message for message in warnings) == (case != "ncase-m2-round")
    assert any("ATX 파워" in message for message in warnings) == (not supports_atx_psu)
    assert any("ATX 파워 장착 가능" in notice["message"] for notice in notices) == supports_atx_psu
    assert not any("알 수 없는 부품 ID" in message for message in warnings)


def test_mediawiki_outage_defers_verification_with_live_catalog(rehearsal):
    client, _ = rehearsal
    assert client.get(API + "/catalog").json()["source"] == "sffwiki+seed"
    response = client.get(API + "/wiki/verify", params={"title": AIO_TITLE})
    assert response.status_code == 200
    page = response.json()
    assert not page["exists"] and page["source"] == "mediawiki"
    assert page["reason"] == "SFFWiki 문서 존재 여부를 확인할 수 없습니다."

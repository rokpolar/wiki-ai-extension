"""Community cases get their compatibility profile from GLB extras and the wiki, never from their title."""
import inspect
import json
from types import SimpleNamespace

import pytest

from app.adapters import case_derivation, sffwiki_adapter
from app.adapters.legacy_case_profiles import _PROFILES
from app.adapters.sffwiki_adapter import SffwikiAdapter, _seed_parts
from app.adapters.sffwiki_parser import _norm, parse_sffwiki_group_payload
from app.domain.compatibility import evaluate as evaluate_compat
from app.domain.glb_validator import validate_glb_bytes
from app.domain.models import CompatibilityRequest, GlbValidationMetrics, ModelSubmission
from test_model_submissions import (  # noqa: F401
    ADMIN, API, QUEUE, FakeWikiAuth, media_client, pack, scene, settings, upload,
)

TITLE = "Zephyr Quill Nine"


def socket(interface=None, **extras):
    return {**({"mountInterface": interface} if interface else {}), **extras}


def case_glb(sockets=None, mate=None):
    """A valid case GLB with these socket extras and additions to ``mate_primary``."""
    doc = scene("case")
    nodes = {node["name"]: node for node in doc["nodes"] if "name" in node}
    nodes["mate_primary"]["extras"].update(mate or {})
    for name, extras in (sockets or {}).items():
        if name not in nodes:
            nodes[name] = {"name": name, "translation": [0, 0.05, 0]}
            doc["scenes"][0]["nodes"].append(len(doc["nodes"]))
            doc["nodes"].append(nodes[name])
        nodes[name]["extras"] = extras
    return pack(doc)


def metrics(sockets=None, mate=None):
    return validate_glb_bytes(case_glb(sockets, mate), "case").metrics


def wiki(**fields):
    fields = {key.replace("_", " "): value for key, value in fields.items()}
    return parse_sffwiki_group_payload("Case", [{"title": TITLE, "fields": fields}])[0]


def derive(sockets=None, mate=None, live=None, title=TITLE, subtitle="SFFWiki Community"):
    sub = SimpleNamespace(wikiTitle=title, validation=SimpleNamespace(metrics=metrics(sockets, mate)))
    common = dict(id="x", name=title, brand="Zephyr", subtitle=subtitle, wikiTitle=title)
    return SffwikiAdapter._community_case(sub, live or {}, common)


# ---------- validator
def test_validator_records_socket_metadata_and_layout():
    side = socket("fan.140.v1", zone="side", sizes_mm=[140, 120.0], compatibleInterfaces=["fan.120.v1", "fan.140.v1"],
                  max_thickness_mm=25, default_dir="intake", rad_support_mm=280, rad_max_stack_mm=55,
                  label="not recorded")
    found = metrics({
        "socket_fan_side_1": side,
        "socket_psu_sfx": socket("psu.flex_atx.v1", exclusiveGroup="psu_main"),
        "socket_rad_side": socket("rad.280.v1", compatibleInterfaces="rad.240.v1, rad.280.v1"),
    }, {"chassisLayout": "Sandwich"})
    assert found.chassisLayout == "sandwich"
    assert found.socketMetadata["socket_fan_side_1"] == {
        "mountInterface": "fan.140.v1", "compatibleInterfaces": ["fan.120.v1", "fan.140.v1"], "zone": "side",
        "sizes_mm": [120, 140], "rad_support_mm": 280, "rad_max_stack_mm": 55, "max_thickness_mm": 25,
        "default_dir": "intake",
    }
    assert found.socketMetadata["socket_psu_sfx"] == {
        "mountInterface": "psu.flex_atx.v1", "exclusiveGroup": "psu_main"}
    assert found.socketMetadata["socket_rad_side"]["compatibleInterfaces"] == ["rad.240.v1", "rad.280.v1"]
    assert found.socketMetadata["socket_gpu_pcie"] == {"mountInterface": "pcie.x16.v1"}
    assert "mate_primary" not in found.socketMetadata
    # A stored record reads back unchanged, without nulls for what a socket did not state.
    assert GlbValidationMetrics.model_validate_json(found.model_dump_json()) == found
    assert "null" not in json.dumps(found.model_dump()["socketMetadata"])


@pytest.mark.parametrize("extras", [
    socket(5, sizes_mm="120", zone=["top"], rad_support_mm=True, max_thickness_mm=-1, default_dir={}),
    socket("<script>", sizes_mm=[121, None, {}], rad_support_mm=[240], rad_max_stack_mm=1e9, exclusiveGroup="a b"),
    socket(compatibleInterfaces=[None, 3, "x" * 200]),
    [], "text", None,
])
def test_validator_drops_values_outside_the_contract(extras):
    assert "socket_fan_top_1" not in metrics({"socket_fan_top_1": extras}).socketMetadata


def test_validator_bounds_what_it_stores():
    many = {f"socket_fan_top_{i}": socket("fan.120.v1", compatibleInterfaces=[f"fan.{n}.v1" for n in range(99)])
            for i in range(200)}
    found = metrics(many).socketMetadata
    assert len(found) == 64
    assert max(len(meta.get("compatibleInterfaces", [])) for meta in found.values()) == 16


@pytest.mark.parametrize("mate, sockets, expected", [
    ({}, {}, None),
    ({"layout": "direct"}, {}, "direct"),
    ({"chassisLayout": "diagonal"}, {}, None),
    ({"chassisLayout": 3, "layout": "sandwich"}, {}, "sandwich"),
    # Shape-based designs cannot write to mate_primary.
    ({}, {"socket_gpu_pcie": socket("pcie.x16.v1", chassisLayout="sandwich")}, "sandwich"),
    ({}, {"socket_gpu_pcie": socket("pcie.x16.v1", chassisLayout="sandwich"),
          "socket_gpu_2": socket("pcie.x16.v1", chassisLayout="direct")}, None),
    ({"chassisLayout": "direct"}, {"socket_gpu_pcie": socket("pcie.x16.v1", chassisLayout="sandwich")}, "direct"),
])
def test_validator_layout(mate, sockets, expected):
    assert metrics(sockets, mate).chassisLayout == expected


def test_only_cases_carry_socket_metadata():
    board = validate_glb_bytes(pack(scene("mobo")), "mobo").metrics
    assert board.socketMetadata == {} and board.chassisLayout is None


def test_metrics_stored_before_this_change_still_load():
    stored = metrics({"socket_fan_top_1": socket("fan.120.v1")}).model_dump(mode="json")
    del stored["socketMetadata"], stored["chassisLayout"]
    old = GlbValidationMetrics.model_validate_json(json.dumps(stored))
    assert old.socketMetadata == {} and old.chassisLayout is None


# ---------- parser
def test_parser_reads_case_compatibility():
    case = wiki(메인보드_호환="Micro-ATX, Mini-ITX", 파워서플라이_호환="ATX, SFX-L, SFX, 외장 전원 어댑터",
                GPU_크기="길이 326 mm, 높이 137 mm, 두께 48~63 mm", 수냉="측면 최대 280 mm, 상단 240/360 mm",
                레이아웃="샌드위치")
    assert case["supportedMotherboards"] == ["Mini-ITX", "Micro-ATX"]
    assert case["supportedPsuFormFactors"] == ["SFX", "SFX-L", "ATX"]
    assert (case["maxGpuLengthMm"], case["maxGpuThicknessMm"]) == (326, 63)
    assert case["radSupportMm"] == [240, 280, 360]
    assert case["layout"] == "sandwich"


def test_parser_omits_what_the_page_does_not_state():
    case = wiki(사이즈="170 × 330 × 262 mm", GPU_크기="310 mm", 메인보드_호환="", 수냉="지원하지 않음")
    assert not {"supportedMotherboards", "supportedPsuFormFactors", "maxGpuThicknessMm", "radSupportMm",
                "layout"} & case.keys()


@pytest.mark.parametrize("text, length, thickness", [
    ("두께 63 mm", None, 63), ("최대 330 × 156 × 60 mm", 330, 60), ("길이 1,000 mm, 두께 48mm ~ 63mm", 1000, 63),
    ("3슬롯 구성 (3슬롯): 길이 332 mm, 두께 60 mm; 4슬롯 구성 (4슬롯): 길이 336 mm, 두께 80 mm", 332, 80),
    ("두께 3슬롯, 길이 300 mm", 300, None), ("최대 324mm / 3슬롯", 324, None),
    ("330", 330, None), ("길이 330, 두께 60", 330, None), ("330, 3슬롯", 330, None), ("3슬롯", None, None),
    ("폭 140 mm, 길이 330 mm", 330, None), ("길이 330, 전원 케이블 여유 20 mm", 330, None),
])
def test_parser_gpu_size(text, length, thickness):
    case = wiki(GPU_크기=text)
    assert (case.get("maxGpuLengthMm"), case.get("maxGpuThicknessMm")) == (length, thickness)


def test_parser_prefers_the_structured_thickness():
    row = {"title": TITLE, "display": {"GPU 크기": "길이 300 mm, 두께 60 mm"}, "num": {"GPU 최대 두께": 58}}
    assert parse_sffwiki_group_payload("Case", [row])[0]["maxGpuThicknessMm"] == 58


@pytest.mark.parametrize("text, height", [
    ("3슬롯 모드 74 mm, 4슬롯 모드 54 mm", 74), ("55~70 mm", 55), ("최대 70/55 mm", 70), ("137", 137),
    ("최대 높이 155", 155), ("2.5슬롯 70", 70),
])
def test_parser_cooler_height_is_a_length_not_a_slot_count(text, height):
    assert wiki(CPU_높이=text)["maxCoolerHeightMm"] == height


@pytest.mark.parametrize("text, boards", [
    ("mini_itx, micro_atx", ["Mini-ITX", "Micro-ATX"]), ("Micro ATX / E-ATX", ["Micro-ATX", "E-ATX"]),
    ("Mini-ITX, Mini-DTX", ["Mini-ITX", "Mini-DTX"]), ("ATX (미지원), Mini-ITX (최대 170 mm)", ["Mini-ITX"]),
])
def test_parser_motherboards(text, boards):
    assert wiki(메인보드_호환=text)["supportedMotherboards"] == boards


@pytest.mark.parametrize("text, factors", [
    ("sfx, sfx_l, flex", ["SFX", "SFX-L", "Flex ATX"]), ("ATX (SFX 브래킷 포함)", ["ATX"]), ("TFX", ["TFX"]),
    ("SFX (ATX 불가)", ["SFX"]), ("ATX (미지원), SFX", ["SFX"]),
])
def test_parser_psus(text, factors):
    assert wiki(파워서플라이_호환=text)["supportedPsuFormFactors"] == factors


@pytest.mark.parametrize("field", ["수냉", "수랭 호환", "라디에이터", "라디에이터_호환"])
def test_parser_radiator_fields(field):
    assert wiki(**{field: "360 mm 미지원, 240 mm (120 mm 팬 2개), 280 × 140 × 27 mm"})["radSupportMm"] == [240]


@pytest.mark.parametrize("fields, layout", [
    ({"설명": "샌드위치 레이아웃 케이스"}, "sandwich"), ({"비고": "Sandwich layout"}, "sandwich"),
    ({"레이아웃": "다이렉트"}, "direct"), ({"설명": "샌드위치 패널 사용"}, None), ({"재질": "샌드위치"}, None),
    ({"특징": "샌드위치 구조가 아닌 일반 배치"}, None), ({"레이아웃": "샌드위치 또는 다이렉트"}, None),
])
def test_parser_layout_only_when_unambiguous(fields, layout):
    assert wiki(**fields).get("layout") == layout


# ---------- adapter
def test_unknown_case_is_derived_completely():
    dual = dict(sizes_mm=[120, 140], rad_support_mm=280)
    case = derive({
        "socket_psu_sfx": socket("psu.sfx.v1"),
        "socket_mobo_matx": socket("mobo.atx_family.v1"),
        "socket_fan_rear_1": socket("fan.92.v1", sizes_mm=[92]),
        "socket_fan_side_1": socket("fan.140.v1", rad_max_stack_mm=55, **dual),
        "socket_fan_side_2": socket("fan.140.v1", rad_max_stack_mm=52, **dual),
        "socket_rad_side": socket("rad.280.v1", compatibleInterfaces=["rad.240.v1", "rad.280.v1"]),
        "socket_rad_top": socket("rad.360.v1", rad_max_stack_mm=50),
    }, {"chassisLayout": "sandwich"}, wiki(
        파워서플라이_호환="SFX, SFX-L", 메인보드_호환="Mini-ITX", GPU_크기="길이 326 mm, 두께 48~63 mm", 부피="18.25 L"))
    assert case.layout == "sandwich"
    assert case.supportedPsuFormFactors == ["SFX", "SFX-L"]
    assert case.supportedPsuInterfaces == ["psu.sfx.v1"]
    assert case.supportedMotherboards == ["Mini-ITX", "Micro-ATX"]
    assert case.fanSupport == {"rear": [92], "side": [[120, 140], [120, 140]]}
    assert case.radSupportMm == [240, 280, 360]
    assert case.maxRadiatorStackMm == 52  # the tightest side slot, which still beats the top
    assert (case.maxGpuLengthMm, case.maxGpuThicknessMm) == (326, 63)
    assert case.subtitle == "Micro-ATX / SFX · SFX-L / 18.25 L"
    assert {"mobo", "psu", "fan_rear"} <= set(case.supportedCategories)


def test_layout_precedence():
    page = wiki(레이아웃="샌드위치")
    assert derive().layout == "direct"
    assert derive(live=page).layout == "sandwich"
    assert derive(mate={"chassisLayout": "direct"}, live=page).layout == "direct"


@pytest.mark.parametrize("sockets, page, expected", [
    # The interface decides, whatever the socket is called.
    ({"socket_psu_sfx": socket("psu.flex_atx.v1")}, "", ["Flex ATX"]),
    ({"socket_psu_sfx": socket("psu.flex_atx.v1")}, "SFX, SFX-L", ["Flex ATX"]),
    ({"socket_psu_main": socket("psu.atx.v1", compatibleInterfaces=["psu.sfx.v1"])}, "", ["SFX", "ATX"]),
    ({"socket_psu_sfx": socket("psu.sfx.v1")}, "", ["SFX"]),
    ({"socket_psu_sfx": socket("psu.sfx.v1")}, "SFX, SFX-L, ATX", ["SFX", "SFX-L"]),
    # Without a stated interface only the name is left.
    ({"socket_psu_sfx": {}}, "SFX-L", ["SFX", "SFX-L"]),
    ({"socket_psu_atx": socket(exclusiveGroup="psu")}, "", ["ATX"]),
    ({}, "SFX", []),
])
def test_psu_form_factors(sockets, page, expected):
    case = derive(sockets, live=wiki(파워서플라이_호환=page))
    assert case.supportedPsuFormFactors == expected
    assert ("psu" in case.supportedCategories) == bool(expected)


@pytest.mark.parametrize("sockets, page, expected", [
    ({}, "", ["Mini-ITX"]),
    ({"socket_mobo_main": socket("mobo.matx.v1")}, "", ["Mini-ITX", "Micro-ATX"]),
    ({"socket_mobo_itx": socket("mobo.atx_family.v1", compatibleInterfaces=["mobo.atx.v1"])}, "", ["Mini-ITX", "ATX"]),
    ({"socket_mobo_matx": {}}, "Mini-DTX", ["Mini-ITX", "Mini-DTX", "Micro-ATX"]),
])
def test_motherboards(sockets, page, expected):
    assert derive(sockets, live=wiki(메인보드_호환=page)).supportedMotherboards == expected


def test_fan_slots_keep_their_order_and_fall_back_one_by_one():
    fans = {f"socket_fan_top_{i}": socket("fan.120.v1") for i in range(1, 11)}
    fans["socket_fan_top_2"] = {}
    fans["socket_fan_top_10"] = socket("fan.120.v1", compatibleInterfaces=["fan.140.v1"])
    assert derive(fans).fanSupport["top"] == [120] * 9 + [[120, 140]]
    assert derive(fans, live={"fanSupport": {"top": [180]}}).fanSupport == {"top": [180]}


def test_fan_support_counts_every_socket_studio_mounts():
    fans = {"socket_fan_front_1": socket("fan.140.v1"), "socket_fan_front_1.001": socket("fan.120.v1"),
            "socket_fan_front_Lower": {}}
    assert derive(fans).fanSupport["front"] == [140, 120, 120]


def test_wiki_radiators_are_added_to_the_sockets():
    assert derive(live={"radSupportMm": [240]}).radSupportMm == [240]
    fans = {"socket_fan_top_1": socket("fan.140.v1", rad_support_mm=280)}
    assert derive(fans, live={"radSupportMm": [240]}).radSupportMm == [240, 280]
    assert derive(fans).maxRadiatorStackMm is None


def test_subtitle_is_generated_only_over_a_placeholder():
    assert derive(subtitle="").subtitle == "Mini-ITX"  # a volume measured on the model is not advertised
    assert derive(subtitle="Hand written").subtitle == "Hand written"
    assert derive(live=wiki(메인보드_호환="Mini-ITX, Mini-DTX", 사이즈="100 × 200 × 300 mm")).subtitle == "Mini-ITX / 6 L"


# ---------- legacy
def test_legacy_profile_applies_only_without_metadata():
    old = SimpleNamespace(dimensionsMm=[99, 219, 184], detectedNodes=["socket_mobo_itx", "socket_psu_sfx"])
    title = "Velkase Velka 3"
    common = dict(id="x", name=title, brand="Velkase", subtitle="Community", wikiTitle=title)
    sub = SimpleNamespace(wikiTitle=title, validation=SimpleNamespace(metrics=old))
    assert SffwikiAdapter._community_case(sub, {}, common).conditions
    sockets = {"socket_psu_sfx": socket("psu.flex_atx.v1")}
    again = derive(sockets, {"chassisLayout": "sandwich"}, title=title)
    assert again.conditions is None and again.maxGpuThicknessMm is None
    fields = {"layout", "supportedPsuFormFactors", "supportedPsuInterfaces", "subtitle"}
    assert again.model_dump(include=fields) == derive(sockets, {"chassisLayout": "sandwich"}).model_dump(include=fields)


def test_legacy_profiles_are_not_shared_between_cases():
    def nr200p():
        old = SimpleNamespace(dimensionsMm=[185, 292, 376], detectedNodes=["socket_mobo_itx", "socket_psu_sfx"])
        title = "Cooler Master MasterBox NR200P"
        sub = SimpleNamespace(wikiTitle=title, validation=SimpleNamespace(metrics=old))
        return SffwikiAdapter._community_case(sub, {}, dict(id="x", name=title, brand="b", subtitle="Community"))
    nr200p().fanSupport["side"][0].append(200)
    assert nr200p().fanSupport["side"] == [[120, 140], [120, 140]]


def test_no_title_checks_outside_the_legacy_table():
    assert _norm(TITLE) not in _PROFILES
    source = inspect.getsource(case_derivation) + inspect.getsource(sffwiki_adapter.SffwikiAdapter._community_case)
    assert not [key for key in _PROFILES if key in source]


# ---------- end to end
def test_published_case_reaches_the_catalog_with_its_profile(settings):  # noqa: F811
    data = case_glb({"socket_psu_sfx": socket("psu.flex_atx.v1"), "socket_fan_rear_1": socket("fan.92.v1")},
                    {"chassisLayout": "sandwich"})
    with media_client(settings, set(), wiki_auth=FakeWikiAuth()) as client:
        pending = upload(client, TITLE, "case", data=data).json()
        assert pending["validation"]["metrics"]["chassisLayout"] == "sandwich"
        approved = client.post(f"{QUEUE}/{pending['id']}/approve", headers=ADMIN).json()
        assert ModelSubmission.model_validate(approved).validation.metrics.socketMetadata["socket_fan_rear_1"] == {
            "mountInterface": "fan.92.v1"}
        case, = [c for c in client.get(API + "/catalog").json()["cases"] if c["wikiTitle"] == TITLE]
    assert (case["layout"], case["supportedPsuFormFactors"], case["fanSupport"]) == (
        "sandwich", ["Flex ATX"], {"rear": [92]})


def test_mixed_socket_declarations_and_invalid_sizes():
    case = derive({"socket_psu_main": socket("psu.atx.v1"), "socket_psu_sfx": {},
                   "socket_fan_top_1": socket("fan.999.v1", rad_max_stack_mm=10**400),
                   "socket_fan_top_2": socket(["fan.140.v1"]),
                   "socket_fan_top_" + "9" * 5000: {}})
    assert case.supportedPsuFormFactors == ["SFX", "ATX"]
    assert case.fanSupport["top"] == [120, 120]
    assert case.maxRadiatorStackMm is None


def test_parser_excludes_non_lengths_and_negated_options():
    case = wiki(GPU_크기="3슬롯, 높이 150 mm, 두께 60 mm", 레이아웃="sandwich 미지원",
                메인보드_호환="Mini-ITX<BR>ATX (장착 불가)")
    assert "maxGpuLengthMm" not in case and "layout" not in case
    assert case["supportedMotherboards"] == ["Mini-ITX"]


# ---------- default_selection
def _compat_warnings(case):
    parts = {p.id: p for p in _seed_parts()}
    res = evaluate_compat(CompatibilityRequest(caseId=case.id, selection=case.defaultSelection), case, parts)
    return [n.message for n in res.notices if n.level == "warn"]


def test_default_selection_for_atx_tower():
    case = derive({
        "socket_mobo_itx": socket("mobo.atx_family.v1", compatibleInterfaces=["mobo.matx.v1", "mobo.atx.v1"]),
        "socket_psu_atx": socket("psu.atx.v1"),
        "socket_fan_top_1": socket("fan.120.v1"),
    }, {"chassisLayout": "direct"}, wiki(
        메인보드_호환="ATX, Micro-ATX, Mini-ITX", 파워서플라이_호환="ATX",
        GPU_크기="길이 420 mm, 두께 80 mm", CPU_높이="180 mm",
    ))
    assert case.defaultSelection == {
        "mobo": "atx-x870e",
        "ram": "trident-z5-rgb",
        "gpu": "rtx-5090-fe",
        "cooler": "nh-u12a-chromax-black",
        "psu": "seasonic-focus-gx-1000",
        "fan_top": "nf-a12x25-brown",
        "fan_rear": None,
    }
    assert _compat_warnings(case) == []


def test_default_selection_respects_mobo_socket_interface():
    # Wiki claims Micro-ATX, but the GLB board socket only accepts mobo.atx_family.v1 -> must pick ITX.
    case = derive({
        "socket_mobo_itx": socket("mobo.atx_family.v1"),
        "socket_psu_sfx": socket("psu.sfx.v1"),
    }, live=wiki(메인보드_호환="Micro-ATX, Mini-ITX", 파워서플라이_호환="SFX, SFX-L",
                 GPU_크기="길이 330 mm", CPU_높이="155 mm"))
    assert case.defaultSelection["mobo"] == "rog-b850i"
    assert case.defaultSelection["psu"] == "sf1000"  # prefers SFX over warning-prone SFX-L
    assert case.defaultSelection["cooler"] == "pa120-mini"
    assert _compat_warnings(case) == []


def test_default_selection_for_ultra_compact_flex_case():
    case = derive({
        "socket_mobo_itx": socket("mobo.atx_family.v1"),
        "socket_psu_sfx": socket("psu.flex_atx.v1"),
    }, {"chassisLayout": "sandwich"}, wiki(
        파워서플라이_호환="Flex ATX", GPU_크기="길이 175 mm, 두께 43 mm", CPU_높이="37 mm",
    ))
    assert case.defaultSelection == {
        "mobo": "rog-b850i",
        "ram": "trident-z5-rgb",
        "gpu": "emtek-rtx-3050-storm-x-nano",
        "cooler": "nh-l9a-am5",
        "psu": "enhance-enp-7660l",
        "fan_top": None,
        "fan_rear": None,
    }
    assert _compat_warnings(case) == []


def test_default_selection_for_tfx_and_top_fan_constraints():
    case_slim = derive({
        "socket_mobo_itx": socket("mobo.atx_family.v1"),
        "socket_psu_tfx": socket("psu.tfx.v1"),
        "socket_fan_top_1": socket("fan.120.v1", max_thickness_mm=15),
    }, live=wiki(GPU_크기="길이 210 mm, 두께 42 mm", CPU_높이="50 mm"))
    assert case_slim.defaultSelection["psu"] == "tfx-500w"
    assert case_slim.defaultSelection["gpu"] == "emtek-rtx-3050-storm-x-nano"  # 300W <= 500W TFX
    assert case_slim.defaultSelection["cooler"] == "axp90-x47-cu"
    assert case_slim.defaultSelection["fan_top"] == "nf-a12x15-slim"
    assert _compat_warnings(case_slim) == []

    case_140 = derive({
        "socket_mobo_itx": socket("mobo.atx_family.v1"),
        "socket_psu_sfx": socket("psu.sfx.v1"),
        "socket_fan_top_1": socket("fan.140.v1"),
    })
    assert case_140.defaultSelection["fan_top"] == "nf-a14x25"

    case_untagged_fan = derive({
        "socket_mobo_itx": socket("mobo.atx_family.v1"),
        "socket_psu_sfx": socket("psu.sfx.v1"),
        "socket_fan_top_1": {},
    })
    assert case_untagged_fan.defaultSelection["fan_top"] is None


def test_default_selection_for_legacy_profiles_has_zero_warnings():
    for title in ("Velkase Velka 3", "Cooler Master MasterBox NR200P", "SSUPD Meshroom S V2",
                  "Fractal Design Era 2", "LIAN LI A3-mATX", "MCPRUE Apollo SE Air"):
        nodes = ["socket_mobo_itx", "socket_psu_sfx"]
        if "A3-mATX" in title:
            nodes.extend(["socket_mobo_matx", "socket_psu_atx"])
        old = SimpleNamespace(dimensionsMm=[170, 260, 340], detectedNodes=nodes)
        sub = SimpleNamespace(wikiTitle=title, validation=SimpleNamespace(metrics=old))
        case = SffwikiAdapter._community_case(sub, {}, dict(id="legacy", name=title, brand="b", subtitle="Community"))
        for slot in ("mobo", "ram", "gpu", "cooler", "psu"):
            assert case.defaultSelection[slot], f"{title} missing default {slot}"
        assert _compat_warnings(case) == [], f"{title} warnings: {_compat_warnings(case)}"


def test_published_case_catalog_gets_compatible_default_selection_and_skips_unlisted(settings):  # noqa: F811
    data = case_glb({
        "socket_mobo_itx": socket("mobo.atx_family.v1"),
        "socket_psu_sfx": socket("psu.sfx.v1"),
        "socket_fan_top_1": socket("fan.120.v1"),
    }, {"chassisLayout": "sandwich"})
    with media_client(settings, set(), wiki_auth=FakeWikiAuth()) as client:
        pending = upload(client, TITLE, "case", data=data).json()
        client.post(f"{QUEUE}/{pending['id']}/approve", headers=ADMIN)
        catalog = client.get(API + "/catalog").json()
        case, = [c for c in catalog["cases"] if c["wikiTitle"] == TITLE]
        assert case["defaultSelection"] == {
            "mobo": "rog-b850i",
            "ram": "trident-z5-rgb",
            "gpu": "rtx-5090-fe",
            "cooler": "axp90-x47-cu",
            "psu": "sf1000",
            "fan_top": "nf-a12x25-brown",
            "fan_rear": None,
        }
        # Unlisting the preferred GPU makes the community case fall back to another modeled GPU.
        del_resp = client.request("DELETE", f"{API}/models/rtx-5090-fe", headers=ADMIN, json={"reason": "test"})
        assert del_resp.status_code == 200
        catalog_after = client.get(API + "/catalog").json()
        case_after, = [c for c in catalog_after["cases"] if c["wikiTitle"] == TITLE]
        assert case_after["defaultSelection"]["gpu"] not in (None, "rtx-5090-fe")


# ---------- cases without curated defaults
def bare(sockets, metadata=None, live=None):
    """A community case from just these socket names, without the ones ``scene("case")`` always has."""
    found = SimpleNamespace(dimensionsMm=[220, 450, 440], detectedNodes=list(sockets),
                            socketMetadata=metadata if metadata is not None else sockets, chassisLayout="direct")
    sub = SimpleNamespace(wikiTitle=TITLE, validation=SimpleNamespace(metrics=found))
    return SffwikiAdapter._community_case(
        sub, live or {}, dict(id="x", name=TITLE, brand="Zephyr", subtitle="", wikiTitle=TITLE))


CORE = ("mobo", "ram", "gpu", "cooler", "psu")


@pytest.mark.parametrize("sockets, mobo, psu", [
    ({"socket_mobo_atx": socket("mobo.atx.v1"), "socket_psu_atx": socket("psu.atx.v1")},
     "atx-x870e", "seasonic-focus-gx-1000"),
    ({"socket_mobo_matx": socket("mobo.matx.v1"), "socket_psu_sfx": socket("psu.sfx.v1")}, "matx-b850m", "sf1000"),
    # The shared datum on its own takes a Mini-ITX board, whatever the socket is called.
    ({"socket_mobo_atx": socket("mobo.atx_family.v1"), "socket_psu_sfx": socket("psu.sfx.v1")}, "rog-b850i", "sf1000"),
])
def test_cases_without_an_itx_socket_assemble(sockets, mobo, psu):
    case = bare(sockets)
    assert {*CORE} <= set(case.supportedCategories)
    assert (case.defaultSelection["mobo"], case.defaultSelection["psu"]) == (mobo, psu)
    assert all(case.defaultSelection[slot] for slot in CORE)
    assert _compat_warnings(case) == []


def test_categories_follow_the_sockets_alone():
    assert bare({"socket_gpu_pcie": {}}).supportedCategories == ["gpu"]
    assert bare({"socket_psu_main": {}}).supportedCategories == ["psu"]
    assert bare({}).supportedCategories == []


def test_socket_interfaces_overrule_the_wiki():
    case = bare({"socket_mobo_main": socket("mobo.matx.v1"), "socket_psu_main": socket("psu.flex_atx.v1")})
    # A profile stating something else, as a curated case does when its model is replaced.
    stated = case.model_copy(update={
        "supportedMotherboards": ["ATX"], "supportedPsuFormFactors": ["ATX"], "supportedPsuInterfaces": ["psu.atx.v1"]})
    picked = case_derivation.default_selection(stated, _seed_parts(), ["socket_mobo_main", "socket_psu_main"], {
        "socket_mobo_main": socket("mobo.matx.v1"), "socket_psu_main": socket("psu.flex_atx.v1")})
    assert (picked["mobo"], picked["psu"]) == ("matx-b850m", "enhance-enp-7660l")


@pytest.mark.parametrize("name, meta, cooler", [
    ("socket_rad_top", socket("rad.240.v1"), "cm-atmos-240"),
    ("socket_fan_top_1", socket("fan.120.v1", rad_support_mm=240), "cm-atmos-240"),
    ("socket_fan_side_1", socket("fan.120.v1", compatibleInterfaces=["rad.240.v1"]), "cm-atmos-240"),
    ("socket_fan_top_1", socket("fan.140.v1", rad_support_mm=280), None),
    ("socket_fan_top_1", socket("fan.120.v1"), None),
])
def test_radiators_are_found_on_radiator_and_fan_sockets(name, meta, cooler):
    parts = [p for p in _seed_parts() if p.category != "cooler" or p.specs.coolerStyle == "aio"]
    sockets = {"socket_mobo_itx": socket("mobo.atx_family.v1"), name: meta}
    case = bare(sockets).model_copy(update={"radSupportMm": [360]})  # the socket knows better
    assert case_derivation.default_selection(case, parts, list(sockets), sockets)["cooler"] == cooler


def test_fill_keeps_curated_parts_and_replaces_only_gaps():
    fill = case_derivation.fill_default_selection
    seeds = SffwikiAdapter._seed_catalog(None).cases
    for case in seeds:
        assert fill(case, _seed_parts()) == case.defaultSelection
        for slot in CORE:
            gone = case.defaultSelection[slot]
            filled = fill(case, [p for p in _seed_parts() if p.id != gone])
            assert {**filled, slot: gone} == case.defaultSelection, (case.id, slot)
            # Some cases have no second part for a slot, but whatever is picked must fit. SFX-L does, tightly.
            warnings = _compat_warnings(case.model_copy(update={"defaultSelection": filled}))
            assert [w for w in warnings if not w.startswith("SFX-L")] == [], (case.id, slot, filled[slot])


def test_seed_case_defaults_are_backfilled_and_revised_ones_too(settings):  # noqa: F811
    data = case_glb({"socket_mobo_itx": socket("mobo.atx_family.v1"), "socket_psu_sfx": socket("psu.sfx.v1")})
    with media_client(settings, set(), wiki_auth=FakeWikiAuth()) as client:
        def seed_case(case_id="fractal-design-terra"):
            return next(c for c in client.get(API + "/catalog").json()["cases"] if c["id"] == case_id)
        before = seed_case()
        pending = upload(client, before["wikiTitle"], "case", data=data).json()
        assert client.post(f"{QUEUE}/{pending['id']}/approve", headers=ADMIN).status_code == 200
        revised = seed_case()
        assert revised["glbUrl"] != before["glbUrl"]
        assert revised["defaultSelection"] == before["defaultSelection"]
        assert client.request("DELETE", f"{API}/models/sf1000", headers=ADMIN, json={"reason": "test"}).status_code == 200
        for case_id in ("fractal-design-terra", "formd-t1"):  # revised, and untouched seed
            filled = seed_case(case_id)["defaultSelection"]
            assert filled["psu"] not in (None, "sf1000")
            assert filled["gpu"] == "rtx-5090-fe"


def seeded(case_id):
    return next(case for case in SffwikiAdapter._seed_catalog(None).cases if case.id == case_id)


def fill_seed(case_id, sockets, metadata=None, **defaults):
    """The defaults of a seed case after a revision whose GLB has these sockets."""
    case = seeded(case_id)
    case = case.model_copy(update={"defaultSelection": {**case.defaultSelection, **defaults}})
    return case.defaultSelection, case_derivation.fill_default_selection(
        case, _seed_parts(), sockets, sockets if metadata is None else metadata)


def interface_of(part_id):
    return next(part.mountInterface for part in _seed_parts() if part.id == part_id)


def test_revised_sockets_replace_only_the_curated_parts_they_rule_out():
    matx_atx = {"socket_mobo_matx": socket("mobo.matx.v1"),
                "socket_psu_atx": socket("psu.atx.v1"),
                "socket_gpu_pcie": socket("pcie.x16.v1")}
    before, after = fill_seed("fractal-design-terra", matx_atx)
    assert (before["mobo"], before["psu"]) == ("rog-b850i", "sf1000")
    assert interface_of(after["mobo"]) == "mobo.matx.v1" and interface_of(after["psu"]) == "psu.atx.v1"
    for slot in ("ram", "gpu", "cooler"):
        assert after[slot] == before[slot], slot

    # An interface among the compatible ones is as good as the main one, and names alone prove nothing.
    both = {"socket_mobo_matx": socket("mobo.matx.v1", compatibleInterfaces=["mobo.itx.v1"]),
            "socket_psu_atx": socket("psu.atx.v1", compatibleInterfaces=["psu.sfx.v1"])}
    before, after = fill_seed("fractal-design-terra", both)
    assert after == before
    before, after = fill_seed("fractal-design-terra", ["socket_mobo_matx", "socket_psu_atx"], {})
    assert after == before


@pytest.mark.parametrize("name, board", [
    ("socket_mobo_itx", "rog-b850i"), ("socket_mobo_matx", "matx-b850m"), ("socket_mobo_atx", "atx-x870e"),
    ("socket_mobo_eatx", "atx-x870e"), ("socket_mobo_main", "rog-b850i"),
])
def test_board_socket_without_an_interface_goes_by_its_name(name, board):
    # Metadata was recorded and has nothing on the board socket. Studio mounts by the name then.
    metadata = {"socket_gpu_pcie": socket("pcie.x16.v1"), "socket_psu_sfx": socket("psu.sfx.v1")}
    before, after = fill_seed("fractal-design-terra", [name, *metadata], metadata)
    assert before["mobo"] == "rog-b850i"
    assert after == {**before, "mobo": board}


def test_revision_without_a_mountable_board_leaves_nothing_floating():
    before, after = fill_seed("fractal-design-terra", {"socket_mobo_eatx": socket("mobo.eatx.v1")})
    assert before["mobo"] and before["ram"] and before["cooler"]
    assert (after["mobo"], after["ram"], after["cooler"]) == (None, None, None)
    assert after["psu"] == before["psu"]


@pytest.mark.parametrize("sockets,kept", [
    ({"socket_rad_top": socket("rad.240.v1")}, True),
    ({"socket_fan_top_1": socket("fan.120.v1", rad_support_mm=240)}, True),
    ({"socket_fan_top_1": socket("fan.120.v1", rad_support_mm=240, rad_max_stack_mm=40)}, False),
    ({"socket_rad_top": socket("rad.360.v1")}, False),
    ({"socket_psu_sfx": socket("psu.sfx.v1")}, False),
])
def test_revision_keeps_a_curated_aio_only_with_room_for_its_radiator(sockets, kept):
    before, after = fill_seed("fractal-design-north", sockets, cooler="cm-atmos-240", fan_top=None)
    assert before["cooler"] == "cm-atmos-240"
    assert (after["cooler"] == "cm-atmos-240") is kept


@pytest.mark.parametrize("sockets,expected", [
    ({"socket_fan_top_1": socket("fan.120.v1")}, "nf-a12x25-brown"),
    # One slot is too flat for it, the other is not.
    ({"socket_fan_top_1": socket("fan.120.v1"),
      "socket_fan_top_2": socket("fan.120.v1", max_thickness_mm=15)}, "nf-a12x25-brown"),
    ({"socket_fan_top_1": socket("fan.140.v1")}, "nf-a14x25"),
    ({"socket_fan_top_1": socket("fan.120.v1", max_thickness_mm=15)}, "nf-a12x15-slim"),
    ({"socket_fan_rear_1": socket("fan.120.v1")}, None),
])
def test_revision_replaces_a_curated_top_fan_that_no_slot_takes(sockets, expected):
    before, after = fill_seed("fractal-design-north", sockets)
    assert before["fan_top"] == "nf-a12x25-brown"
    assert after["fan_top"] == expected


def test_approved_revision_of_a_seed_case_reaches_the_catalog_with_mountable_defaults(settings):  # noqa: F811
    doc = scene("case")
    board = next(node for node in doc["nodes"] if node.get("name") == "socket_mobo_itx")
    board.update(name="socket_mobo_matx", extras=socket("mobo.matx.v1"))
    doc["scenes"][0]["nodes"].append(len(doc["nodes"]))
    doc["nodes"].append({"name": "socket_psu_atx", "translation": [0, 0.05, 0], "extras": socket("psu.atx.v1")})
    with media_client(settings, set(), wiki_auth=FakeWikiAuth()) as client:
        def defaults():
            cases = client.get(API + "/catalog").json()["cases"]
            return next(c for c in cases if c["id"] == "fractal-design-terra")["defaultSelection"]
        before = defaults()
        pending = upload(client, seeded("fractal-design-terra").wikiTitle, "case", data=pack(doc)).json()
        assert client.post(f"{QUEUE}/{pending['id']}/approve", headers=ADMIN).status_code == 200
        after = defaults()
    assert interface_of(before["mobo"]) == "mobo.atx_family.v1" and interface_of(after["mobo"]) == "mobo.matx.v1"
    assert interface_of(before["psu"]) == "psu.sfx.v1" and interface_of(after["psu"]) == "psu.atx.v1"
    assert all(after[slot] == before[slot] for slot in ("ram", "gpu", "cooler"))

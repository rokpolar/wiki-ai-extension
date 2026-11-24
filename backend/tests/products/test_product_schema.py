"""제품 스키마, 결정적 인포박스 생성, 마이그레이션 dry-run, stale 판정."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.integrations.mediawiki.revisions import PageSnapshot
from app.products.infobox import NON_SPEC_PARAMS, research_targets, template_params
from app.products.linking import current_infobox, stale_status
from app.products.match import match_products
from app.products.migration import dry_run, templatedata_proposal
from app.products.record import infobox_hash, normalize_record
from app.products.schema import CATEGORIES, schema_document
from app.products.values import ValueProblem, render, wiki_safe

SRC = {
    "source_id": "s1",
    "url": "https://maker.example/t30",
    "checked_at": "2026-10-03",
    "locator": "Specifications 표",
    "applies_to": {"model": "T30-120", "hardware_revision": None},
    "kind": "official",
}


def _fan(**fields) -> dict:
    return {
        "product_id": "fan:phanteks:t30-120",
        "category": "fan",
        "manufacturer": "Phanteks",
        "model": "T30-120",
        "fields": fields,
        "sources": [SRC],
    }


def test_schema_covers_all_product_categories():
    doc = schema_document()
    assert set(doc["categories"]) == {
        "case",
        "motherboard",
        "modt",
        "cpu_cooler",
        "fan",
        "psu",
        "gpu",
        "cpu",
        "ram",
        "ssd",
        "hdd",
        "accessory",
        "laptop",
        "minipc",
        "monitor",
        "tablet_pc",
    }
    assert not doc["planned"]
    assert doc["value_states"] == ["unknown", "not_applicable"]


def test_exported_list_schema_preserves_nested_values_and_cannot_mutate_live_schema():
    doc = schema_document("case")
    board = doc["categories"]["case"]["fields"]["motherboard_support"]
    assert board["item"]["kind"] == "enum"
    assert "mini_itx" in board["item"]["choices"]
    board["item"]["kind"] = "broken"
    assert CATEGORIES["case"]["fields"]["motherboard_support"]["item"]["kind"] == "enum"
    fan = schema_document("fan")["categories"]["fan"]["fields"]["speed_modes"]
    assert fan["item"]["unit"] == "RPM"


@pytest.mark.parametrize("category", CATEGORIES)
def test_research_checklist_covers_displayed_specs_with_valid_record_paths(category):
    spec = schema_document(category)["categories"][category]
    targets = spec["infobox_research"]["targets"]
    assert {row["param"] for row in targets} == set(template_params(category)) - NON_SPEC_PARAMS
    for row in targets:
        assert row["record_paths"], row
        for path in row["record_paths"]:
            container, field = path.split(".")
            if container == "skus[]":
                assert field in spec["json_schema"]["properties"]["skus"]["items"]["properties"]
            else:
                assert field in spec[container.removesuffix("[]")]


def test_research_targets_include_composite_configuration_and_sku_inputs():
    def paths(category, param):
        return next(
            row["record_paths"] for row in research_targets(category) if row["param"] == param
        )

    assert paths("case", "GPU 크기") == [
        "configurations[].gpu_max_length",
        "configurations[].gpu_max_thickness",
    ]
    assert paths("gpu", "메모리") == ["fields.memory_size", "fields.memory_type"]
    assert paths("ssd", "읽기/쓰기 속도") == [
        "fields.read_speed",
        "fields.write_speed",
        "fields.read_speeds",
        "fields.write_speeds",
        "skus[].read_mbs",
        "skus[].write_mbs",
    ]
    assert paths("ssd", "용량") == ["fields.capacity", "fields.capacity_gb", "skus[].capacity_gb"]
    assert paths("ram", "동작 클럭") == ["fields.speed", "fields.speed_mts", "skus[].speed_mts"]
    # Schema consumers cannot corrupt subsequent research plans.
    plan = schema_document("ram")["categories"]["ram"]["infobox_research"]
    plan["targets"][0]["record_paths"].clear()
    assert research_targets("ram")[0]["record_paths"]


WIKI_ORDER = json.loads(
    (Path(__file__).parents[1] / "fixtures/sffwiki_param_order.json").read_text()
)["categories"]
# Wiki parameters the plugin does not model yet; removed as each follow-up lands.
WIKI_ONLY = {"accessory": {"구매처", "설명3"}}
# Generated metadata ends every infobox, including device templates whose TemplateData lacks it.
METADATA = ("정규화 사양", "문서 상태")
REVISION_LABEL = "버전"


@pytest.mark.parametrize("category", CATEGORIES)
def test_infobox_order_follows_wiki_templatedata(category):
    wiki = WIKI_ORDER[category]
    expected = [p for p in wiki if p not in WIKI_ONLY.get(category, set())]
    # A revision label sits right after the name, whether or not the pinned template has it yet.
    if REVISION_LABEL not in expected:
        expected.insert(expected.index("이름") + 1, REVISION_LABEL)
    expected += [p for p in METADATA if p not in wiki]
    assert template_params(category) == expected
    assert templatedata_proposal(category)["paramOrder"] == expected


@pytest.mark.parametrize("category", CATEGORIES)
def test_every_mapped_field_has_an_infobox_slot(category):
    schema = CATEGORIES[category]
    params = {
        spec["param"]
        for section in ("fields", "configurations")
        for spec in schema.get(section, {}).values()
        if spec.get("param")
    }
    assert params <= set(template_params(category))


def test_fan_speed_modes_keep_mode_and_tolerance():
    record = _fan(
        speed_modes={
            "items": [
                {
                    "value": 3000,
                    "unit": "RPM",
                    "tolerance": "±10%",
                    "condition": "Performance",
                    "source_ids": ["s1"],
                },
                {
                    "value": 2000,
                    "unit": "RPM",
                    "tolerance": "±10%",
                    "condition": "Silent",
                    "source_ids": ["s1"],
                },
            ],
            "source_ids": ["s1"],
        },
        thickness={"value": 30, "unit": "mm", "source_ids": ["s1"]},
    )
    out = normalize_record(record)
    assert out["ok"], out["errors"]
    assert out["infobox_fields"]["팬속도"] == "3000 RPM ±10% (Performance), 2000 RPM ±10% (Silent)"
    assert out["unmapped_facts"] == [
        {"field": "thickness", "rendered": "30 mm", "reason": "틀에 해당 칸이 없음"}
    ]


@pytest.mark.parametrize("explicit_null", [False, True])
def test_product_without_revision_is_valid_and_keeps_model_only_name(explicit_null):
    record = _fan(thickness={"value": 30, "unit": "mm", "source_ids": ["s1"]})
    if explicit_null:
        record["hardware_revision"] = None
    result = normalize_record(record)
    assert result["ok"], result["errors"]
    assert result["infobox_fields"]["이름"] == "Phanteks T30-120"


def test_unknown_not_applicable_false_and_zero_are_distinct():
    bool_spec = CATEGORIES["fan"]["fields"]["rgb"]
    qty = {"kind": "quantity", "unit": "W"}
    assert render(bool_spec, {"state": "unknown"}) is None
    assert render(bool_spec, {"state": "not_applicable"}) == "해당 없음"
    assert render(bool_spec, {"value": False}) == "아니요"
    assert render(qty, {"value": 0, "unit": "W"}) == "0 W"


def test_dates_keep_their_precision():
    spec = {"kind": "date"}
    assert render(spec, {"value": "2024-05"}) == "2024년 5월"
    assert render(spec, {"value": "2024"}) == "2024년"
    with pytest.raises(ValueProblem):
        render(spec, {"value": "May 2024"})


def test_units_and_number_format_are_consistent():
    assert (
        render({"kind": "quantity", "unit": "mm"}, {"value": "306.80", "unit": "mm"}) == "306.8 mm"
    )
    with pytest.raises(ValueProblem):
        render({"kind": "quantity", "unit": "mm"}, {"value": 30.68, "unit": "cm"})


def test_price_and_warranty_keep_region_and_time():
    assert render(
        {"kind": "price"},
        {
            "amount": 1590000,
            "currency": "KRW",
            "region": "KR",
            "as_of": "2024-01",
            "condition": "출시가",
        },
    ) == ("1,590,000 KRW (KR, 2024년 1월, 출시가)")
    with pytest.raises(ValueProblem):
        render({"kind": "price"}, {"amount": 1590000, "currency": "KRW"})
    assert render({"kind": "warranty"}, {"years": 3, "region": "KR"}) == "3년 (KR)"


def test_missing_source_and_unknown_fields_are_reported_not_dropped():
    record = _fan(size={"value": 120, "unit": "mm"})
    record["fields"]["mystery"] = {"value": 1}
    record["shipping_box"] = "x"
    out = normalize_record(record)
    assert {item["code"] for item in out["errors"]} == {"missing_source"}
    assert "fields.mystery" in out["unsupported_fields"]
    assert "shipping_box" in out["unsupported_fields"]


def test_revisions_are_not_merged():
    source = {**SRC, "source_id": "s2", "applies_to": {"model": "T1", "hardware_revision": "V2.0"}}
    record = {
        "product_id": "case:formd:t1:v2.1",
        "category": "case",
        "manufacturer": "FormD",
        "model": "T1",
        "hardware_revision": "V2.1",
        "fields": {"volume": {"value": 9.95, "unit": "L", "source_ids": ["s2"]}},
        "sources": [source],
    }
    codes = {item["code"] for item in normalize_record(record)["errors"]}
    assert "revision_conflict" in codes


def test_case_configurations_pair_cpu_and_gpu_space():
    record = {
        "product_id": "case:formd:t1:v2.1",
        "category": "case",
        "manufacturer": "FormD",
        "model": "T1",
        "hardware_revision": "V2.1",
        "fields": {
            "volume": {"value": 9.95, "unit": "L", "source_ids": ["s1"]},
            "volume_method": {"value": "manufacturer_stated"},
        },
        "configurations": [
            {
                "name": "샌드위치",
                "cpu_cooler_max_height": {"value": 48, "unit": "mm", "source_ids": ["s1"]},
                "gpu_max_length": {"value": 324, "unit": "mm", "source_ids": ["s1"]},
                "gpu_max_thickness": {"value": 60, "unit": "mm", "source_ids": ["s1"]},
            },
            {
                "name": "샌드위치 2.5슬롯",
                "cpu_cooler_max_height": {"value": 37, "unit": "mm", "source_ids": ["s1"]},
            },
        ],
        "sources": [{**SRC, "applies_to": {"model": "T1", "hardware_revision": "V2.1"}}],
    }
    out = normalize_record(record)
    assert out["ok"], out["errors"]
    assert out["infobox_fields"]["CPU 높이"] == "샌드위치: 최대 48 mm; 샌드위치 2.5슬롯: 최대 37 mm"
    assert out["infobox_fields"]["GPU 크기"] == "샌드위치: 길이 324 mm, 두께 60 mm"
    assert out["infobox_fields"]["부피"] == "9.95 L (제조사 표기)"


def test_gpu_board_power_is_not_labelled_chip_tdp():
    record = {
        "product_id": "gpu:zotac:rtx4080s-trinity",
        "category": "gpu",
        "manufacturer": "ZOTAC",
        "model": "RTX 4080 SUPER Trinity",
        "fields": {
            "board_power": {"value": 320, "unit": "W", "source_ids": ["s1"]},
            "length": {"value": 306.8, "unit": "mm", "source_ids": ["s1"]},
            "slot_width": {"value": 2.5, "unit": "슬롯", "source_ids": ["s1"]},
        },
        "sources": [SRC],
    }
    out = normalize_record(record)
    assert out["infobox_fields"]["TDP"] == "보드 전력 320 W"
    assert out["infobox_fields"]["크기"] == "길이 306.8 mm, 2.5슬롯"


EDGE_SRC = {**SRC, "applies_to": {"model": "MPG B650I EDGE WIFI", "hardware_revision": None}}


def test_motherboard_memory_type_is_separate_from_slots_and_capacity():
    record = {
        "product_id": "mb:msi:b650i-edge",
        "category": "motherboard",
        "manufacturer": "MSI",
        "model": "MPG B650I EDGE WIFI",
        "fields": {
            "memory_type": {"value": "DDR5", "source_ids": ["s1"]},
            "memory_slots": {"value": 2, "source_ids": ["s1"]},
            "memory_max_capacity": {"value": 96, "unit": "GB", "source_ids": ["s1"]},
        },
        "sources": [EDGE_SRC],
    }
    out = normalize_record(record)
    assert out["ok"], out["errors"]
    shown = out["infobox_fields"]
    assert (shown["DDR 버전"], shown["메모리 슬롯"], shown["최대 메모리 용량"]) == (
        "DDR5",
        "2 슬롯",
        "96 GB",
    )
    assert not out["unmapped_facts"]


def test_motherboard_board_size_is_its_own_row():
    record = {
        "product_id": "mb:msi:b650i-edge",
        "category": "motherboard",
        "manufacturer": "MSI",
        "model": "MPG B650I EDGE WIFI",
        "fields": {
            "form_factor": {"value": "mini_itx", "source_ids": ["s1"]},
            "dimensions": {"axes": {"W": 170, "D": 170}, "unit": "mm", "source_ids": ["s1"]},
        },
        "sources": [EDGE_SRC],
    }
    shown = normalize_record(record)["infobox_fields"]
    assert (shown["사이즈"], shown["크기"]) == ("Mini-ITX", "170 × 170 mm (W×D)")


def test_cooler_total_height_is_not_heatsink_height():
    record = {
        "product_id": "cooler:thermalright:axp90-x47-full",
        "category": "cpu_cooler",
        "manufacturer": "Thermalright",
        "model": "AXP90-X47 FULL",
        "fields": {
            "total_height": {"value": 47, "unit": "mm", "source_ids": ["s1"]},
            "heatsink_height": {"value": 32, "unit": "mm", "source_ids": ["s1"]},
            "fan_thickness": {"value": 15, "unit": "mm", "source_ids": ["s1"]},
        },
        "sources": [SRC],
    }
    out = normalize_record(record)
    assert out["infobox_fields"]["높이"] == "전체 47 mm"
    assert {item["field"] for item in out["unmapped_facts"]} == {"heatsink_height", "fan_thickness"}


def test_wiki_syntax_in_values_is_escaped():
    assert wiki_safe("A | B {{x}}") == "A {{!}} B <nowiki>{{</nowiki>x<nowiki>}}</nowiki>"
    out = normalize_record(_fan(bearing={"value": "FDB | 유체", "source_ids": ["s1"]}))
    assert out["infobox_fields"]["베어링"] == "FDB {{!}} 유체"
    assert out["normalization_changes"][0]["field"] == "bearing"


def test_ambiguous_aliases_are_flagged():
    out = normalize_record({**_fan(), "aliases": ["통구리"]})
    assert out["warnings"][0]["code"] == "ambiguous_alias"


def test_probable_match_is_not_an_edit_basis():
    pages = [{"page_title": "Phanteks T30", "wikitext": "{{Fan\n|이름=Phanteks T30\n}}"}]
    result = match_products(pages, product_name="Phanteks T30-120 White", manufacturer="Phanteks")
    assert result["exact_match"] is None
    assert all(item["auto_edit_allowed"] is False for item in result["probable_matches"])


# ─── 마이그레이션 dry-run과 stale ───────────────────────────────────────────

LEGACY_CASE = """{{Case
|이름=FormD T1 V2.1
|사진=https://formdt1.com/t1.jpg
|사이즈=225 x 400 x 110 mm
|부피=9.95L
|CPU 높이=48mm (샌드위치), 70mm (일반) 확인 필요
|GPU 크기=최대 324mm / 3슬롯
|비고=작성 메모
}}
== 개요 ==
본문"""


def test_dry_run_classifies_fields_without_writing():
    report = dry_run("FormD T1 V2.1", LEGACY_CASE, 270)
    status = {row["param"]: row["status"] for row in report["params"]}
    assert report["writes"] == "none"
    assert status["사진"] == "not_filename"
    assert status["사이즈"] == "parsed"
    assert status["부피"] == "parsed"
    assert status["CPU 높이"] == "composite"
    assert status["GPU 크기"] == "composite"
    assert status["비고"] == "unknown_param"


def test_templatedata_proposal_keeps_existing_param_names():
    proposal = templatedata_proposal("case")
    existing = {
        "이름",
        "사진",
        "사이즈",
        "부피",
        "재질",
        "출시일",
        "CPU 높이",
        "수냉",
        "GPU 크기",
        "PCIe 슬롯",
        "메인보드 호환",
        "파워서플라이 호환",
    }
    assert set(proposal["params"]) == existing | {"버전", "제조사", "정규화 사양", "문서 상태"}
    assert proposal["apply"] == "manual_approval_required"
    assert "파일명만" in proposal["params"]["사진"]["description"]


def test_manual_infobox_edit_marks_the_record_stale():
    base = "{{Fan\n|이름=Phanteks T30-120\n|베어링=FDB\n}}"
    edited = "{{Fan\n|이름=Phanteks T30-120\n|베어링=FDB (사용자 수정)\n}}"
    stored = {
        "record": _fan(),
        "wiki_title": "Phanteks T30-120",
        "wiki_revision_id": 269,
        "infobox_hash": infobox_hash(current_infobox(base, "Fan")),
    }
    same = stale_status(stored, PageSnapshot("Phanteks T30-120", True, 269, "t", base, "u"))
    body_only = stale_status(
        stored, PageSnapshot("Phanteks T30-120", True, 280, "t", base + "\n본문 추가", "u")
    )
    manual = stale_status(stored, PageSnapshot("Phanteks T30-120", True, 281, "t", edited, "u"))
    assert same["stale"] is False
    assert body_only["stale"] is False
    assert manual == {"stale": True, "reason": "infobox_edited_on_wiki"}


def test_templatedata_examples_match_the_field_unit():
    params = templatedata_proposal("case")["params"]
    assert params["부피"]["example"] == "<숫자> L"
    assert params["PCIe 슬롯"]["example"] == "<숫자> 슬롯"


def test_motherboard_wireless_row_follows_m2_and_splits_revisions():
    from app.products.contract import example_record

    record = example_record("motherboard")
    record["fields"]["m2_slots"] = {"items": [{"value": "PCIe 5.0 x4"}], "source_ids": ["s1"]}
    record["fields"]["wireless"] = {
        "value": "Wi-Fi 7 (Realtek RTL8922AE), Bluetooth 5.4",
        "source_ids": ["s1"],
    }
    single = normalize_record(record)
    assert single["ok"], single["errors"]
    params = list(single["infobox_fields"])
    assert params.index("무선") == params.index("M.2") + 1
    assert single["infobox_fields"]["무선"] == "Wi-Fi 7 (Realtek RTL8922AE), Bluetooth 5.4"

    # Two PCB revisions that differ only in the wireless module: one box each, the module
    # stored per revision and everything else once.
    del record["fields"]["wireless"]
    record["revisions"] = [
        {
            "name": label,
            "hardware_revision": label,
            "fields": {"wireless": {"value": module, "source_ids": ["s1"]}},
            "configurations": [],
        }
        for label, module in (
            ("Rev. 1.0", "Wi-Fi 7 (Realtek RTL8922AE), Bluetooth 5.4"),
            ("Rev. 1.1", "Wi-Fi 7 (MediaTek MT7925), Bluetooth 5.4"),
        )
    ]
    split = normalize_record(record, revision_infoboxes=True)
    assert split["ok"], split["errors"]
    first, second = split["infoboxes"]
    assert (first["버전"], second["버전"]) == ("Rev. 1.0", "Rev. 1.1")
    assert first["무선"].startswith("Wi-Fi 7 (Realtek") and second["무선"].startswith(
        "Wi-Fi 7 (MediaTek"
    )
    assert first["M.2"] == second["M.2"] == "PCIe 5.0 x4"
    stored = split["normalized_record"]
    assert "wireless" not in stored["fields"]
    assert [set(r["fields"]) for r in stored["revisions"]] == [{"wireless"}, {"wireless"}]


def test_modt_record_renders_in_template_order_and_reads_back():
    from app.integrations.mediawiki.revisions import PageSnapshot
    from app.products.contract import example_record
    from app.products.wiki_record import read

    record = example_record("modt")
    s = ["s1"]
    record["fields"].update(
        {
            "processor": {"value": "AMD Ryzen 9 7945HX", "source_ids": s},
            "cores": {"value": 16, "source_ids": s},
            "threads": {"value": 32, "source_ids": s},
            "boost_clock": {"value": 5.4, "unit": "GHz", "source_ids": s},
            "tdp": {"value": 100, "unit": "W", "source_ids": s},
            "integrated_graphics": {"value": "AMD Radeon 610M", "source_ids": s},
            "memory_type": {"value": "DDR5", "source_ids": s},
            "memory_slots": {"value": 2, "unit": "슬롯", "source_ids": s},
            "form_factor": {"value": "mini_itx", "source_ids": s},
            "m2_slots": {"items": [{"value": "PCIe 5.0 x4"}], "source_ids": s},
            "pcie_slots": {"items": [{"value": "PCIe 5.0 x16 1개"}], "source_ids": s},
            "wireless": {"value": "Wi-Fi 6E, Bluetooth 5.3", "source_ids": s},
        }
    )
    result = normalize_record(record)
    assert result["ok"], result["errors"]
    box = result["infobox_fields"]
    assert box["코어/스레드"] == "16 코어 / 32 스레드"
    assert box["사이즈"] == "Mini-ITX"
    # Validation lays the rows out in template order; every row is a template parameter.
    assert set(box) <= set(template_params("modt"))
    text = "{{MoDT\n" + "\n".join(f"|{k}={v}" for k, v in box.items()) + "\n}}"
    back = read(PageSnapshot("Example", True, 1, "t", text, "u"), {"category": "modt"})
    assert back["projection_valid"]
    fields = back["record"]["fields"]
    assert (fields["cores"]["value"], fields["threads"]["value"]) == (16, 32)
    assert fields["processor"]["value"] == "AMD Ryzen 9 7945HX"


def test_cpu_cores_threads_row_is_unchanged_by_sharing_it():
    from app.products.contract import example_record

    result = normalize_record(example_record("cpu"))
    assert result["ok"], result["errors"]
    assert result["infobox_fields"]["코어/스레드"] == "8 코어 / 16 스레드"

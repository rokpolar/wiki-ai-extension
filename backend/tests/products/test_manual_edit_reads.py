"""Manual display edits must not discard unrelated structured data."""

import json
from copy import deepcopy

import pytest

from app.integrations.mediawiki.revisions import PageSnapshot
from app.products.contract import example_record
from app.products.projection import PARAMETER, load_projection
from app.products.record import normalize_record
from app.products.schema import CATEGORIES
from app.products.wiki_record import read


def with_revisions_in_projection(params, revisions):
    """An existing page keeps its revisions in the hidden projection beside one common
    infobox, as pages written before one infobox per revision do.
    """
    data = load_projection(params[PARAMETER])
    data["revisions"] = revisions
    params[PARAMETER] = "<nowiki>" + json.dumps(data, ensure_ascii=False) + "</nowiki>"


V1 = {
    "name": "V1",
    "hardware_revision": "V1",
    "fields": {"pcie_slots": {"value": 2, "unit": "슬롯", "source_ids": ["s1"]}},
    "configurations": [],
}


@pytest.fixture
def case_page():
    record = example_record("case")
    record["product_id"] = "case:example:existing-id"
    record["aliases"] = ["Existing case alias"]
    record["skus"] = [{"sku": "EXAMPLE-1", "source_ids": ["s1"]}]
    record["fields"]["radiator_support"] = {"state": "not_applicable"}
    record["configurations"] = [
        {
            "name": "Default",
            "cpu_cooler_max_height": {"value": 50, "unit": "mm", "source_ids": ["s1"]},
            "gpu_max_length": {"value": 300, "unit": "mm", "source_ids": ["s1"]},
        }
    ]
    result = normalize_record(record)
    assert result["ok"], result["errors"]
    with_revisions_in_projection(result["infobox_fields"], [deepcopy(V1)])
    record["revisions"] = [deepcopy(V1)]
    return record, result["infobox_fields"]


def observe(params, revision=20):
    text = "{{Case\n" + "\n".join(f"|{k}={v}" for k, v in params.items()) + "\n}}"
    return read(
        PageSnapshot("Example Example Model", True, revision, "t", text, "u"), {"category": "case"}
    )


def test_one_numeric_edit_preserves_other_metadata(case_page):
    record, params = case_page
    before = observe(params)
    original = deepcopy(params)
    params["부피"] = "12.34 L"
    result = observe(params, 21)
    assert not result["projection_valid"] and result["projection_reconciled"]
    assert result["wiki_revision_id"] == 21
    assert result["record"]["fields"]["volume"]["value"] == 12.34
    for key in ("configurations", "skus", "revisions", "sources", "product_id", "aliases"):
        assert result["record"][key] == before["record"][key], key
    for key, value in before["record"]["fields"].items():
        if key not in {"volume", "volume_method"}:
            assert result["record"]["fields"][key] == value
    assert result["changed_infobox_fields"] == ["부피"]
    assert params[PARAMETER] == original[PARAMETER]


def test_changed_configuration_is_not_returned_as_old_typed_value(case_page):
    _, params = case_page
    before = observe(params)
    params["CPU 높이"] = "브래킷을 교체한 구성: 사용자가 적은 복합 조건"
    result = observe(params)
    assert result["projection_reconciled"]
    assert result["record"]["skus"] == before["record"]["skus"]
    assert result["record"]["revisions"] == before["record"]["revisions"]
    assert result["record"]["configurations"]
    for config in result["record"]["configurations"]:
        assert "cpu_cooler_max_height" not in config
    assert any(x["raw_value"] == params["CPU 높이"] for x in result["unresolved_fields"])
    for old, new in zip(
        before["record"]["configurations"], result["record"]["configurations"], strict=True
    ):
        if "gpu_max_length" in old:
            assert new["gpu_max_length"] == old["gpu_max_length"]


def test_deleted_value_is_not_resurrected(case_page):
    _, params = case_page
    params.pop("부피")
    result = observe(params)
    assert result["projection_reconciled"]
    assert "volume" not in result["record"]["fields"]
    assert result["record"]["skus"]


def test_explicit_axes_are_read_without_dropping_other_fields(case_page):
    _, params = case_page
    params["사이즈"] = "150 × 250 × 350 mm (W×D×H)"
    result = observe(params)
    assert result["projection_reconciled"]
    assert result["record"]["fields"]["dimensions"]["axes"] == {"W": 150, "D": 250, "H": 350}
    assert result["record"]["skus"]


def test_new_visible_sku_parameter_overrides_old_hidden_skus(case_page):
    _, params = case_page
    params["SKU 사양"] = '[{"sku":"NEW","source_ids":[]}]'
    result = observe(params)
    assert result["projection_reconciled"]
    assert result["record"]["skus"] == [{"sku": "NEW", "source_ids": []}]
    assert result["record"]["revisions"]


def test_multiple_edits_are_reconciled_against_the_original_hash(case_page):
    _, params = case_page
    params["부피"] = "12.34 L"
    params["사이즈"] = "150 × 250 × 350 mm (W×D×H)"
    result = observe(params)
    assert result["projection_reconciled"]
    assert result["record"]["fields"]["volume"]["value"] == 12.34
    assert result["record"]["skus"]


@pytest.mark.parametrize(
    ("category", "param", "value", "removed"),
    [
        ("gpu", "크기", "길이 999 mm", ("length", "height", "thickness", "slot_width")),
        ("gpu", "메모리", "99 GB 새 메모리", ("memory_type", "memory_size")),
        ("cpu", "코어/스레드", "99 코어 / 999 스레드", ("cores", "threads")),
        ("ssd", "읽기/쓰기 속도", "읽기 999 MB/s", ("read_speed", "write_speed")),
    ],
)
def test_composite_edits_remove_stale_component_values(category, param, value, removed):
    normalized = normalize_record(example_record(category))
    assert normalized["ok"], normalized["errors"]
    params = normalized["infobox_fields"]
    params[param] = value
    template = CATEGORIES[category]["template"]
    text = "{{" + template + "\n" + "\n".join(f"|{k}={v}" for k, v in params.items()) + "\n}}"
    result = read(PageSnapshot("Example", True, 21, "t", text, "u"), {"category": category})
    assert result["projection_reconciled"]
    assert not any(key in result["record"]["fields"] for key in removed)
    assert any(x["raw_value"] == value for x in result["unresolved_fields"])


def test_volume_edit_drops_the_old_measurement_method(case_page):
    _, params = case_page
    params["부피"] = "12.34 L"
    result = observe(params)
    assert "volume_method" not in result["record"]["fields"]


@pytest.mark.parametrize("param", ["용량", "SKU 사양"])
def test_ram_edits_preserve_unrelated_sku_values_and_revisions(param):
    record = example_record("ram")
    record["skus"] = [{"sku": "OLD", "capacity_gb": 16, "speed_mts": [6000], "source_ids": ["s1"]}]
    normalized = normalize_record(record)
    assert normalized["ok"], normalized["errors"]
    params = normalized["infobox_fields"]
    with_revisions_in_projection(params, [deepcopy(V1)])
    params[param] = "32 GB" if param == "용량" else '[{"sku":"NEW","capacity_gb":32}]'
    text = "{{DRAM\n" + "\n".join(f"|{k}={v}" for k, v in params.items()) + "\n}}"
    result = read(PageSnapshot("Example", True, 21, "t", text, "u"), {"category": "ram"})
    assert result["projection_reconciled"]
    assert result["record"]["revisions"] == [V1]
    sku = result["record"]["skus"][0]
    if param == "용량":
        assert "capacity_gb" not in sku
        assert sku["speed_mts"] == [6000] and sku["sku"] == "OLD"
    else:
        assert sku == {"sku": "NEW", "capacity_gb": 32}


def test_changed_name_does_not_reuse_another_products_metadata(case_page):
    _, params = case_page
    params["이름"] = "Different product"
    result = observe(params)
    assert not result["projection_reconciled"]
    assert not result["record"].get("product_id")
    assert result["unreconciled_projection"]["skus"]


def test_unrecoverable_format_keeps_raw_projection_separate(case_page):
    _, params = case_page
    params["이름"] = "Different product"
    params["부피"] = "복잡한 조건의 새 값"
    result = observe(params)
    assert not result["projection_reconciled"]
    assert "volume" not in result["record"]["fields"]
    assert result["unreconciled_projection"]["revisions"]
    assert any(x["raw_value"] == params["부피"] for x in result["unresolved_fields"])


def old_bronze_psu_page():
    """A PSU page laid out before 80PLUS had labels: it shows the stored key `bronze`, and
    its projection hashes that text.
    """
    from app.products.projection import display_hash

    record = example_record("psu")
    record["fields"]["efficiency"] = {"value": "bronze", "source_ids": ["s1"]}
    record["fields"]["fan"] = {"value": "92 mm FDB", "source_ids": ["s1"]}
    normalized = normalize_record(record)
    assert normalized["ok"], normalized["errors"]
    params = dict(normalized["infobox_fields"])
    assert params["80PLUS"] == "Bronze"
    params["80PLUS"] = "bronze"
    data = load_projection(params[PARAMETER])
    data["display_hash"] = display_hash({k: params.get(k, "") for k in data["display_fields"]})
    params[PARAMETER] = "<nowiki>" + json.dumps(data, ensure_ascii=False) + "</nowiki>"
    return params


def psu_text(params):
    return "{{PSU\n" + "\n".join(f"|{k}={v}" for k, v in params.items()) + "\n}}"


def test_a_page_showing_the_old_80plus_key_still_reads_and_recovers():
    params = old_bronze_psu_page()
    snapshot = PageSnapshot("Example Example Model", True, 21, "t", psu_text(params), "u")
    unchanged = read(snapshot, {"category": "psu"})
    assert unchanged["projection_valid"]
    # Two other cells edited: the stored record is still recovered, 80PLUS and its source kept.
    params.update({"정격 출력": "850 W", "냉각팬/베어링": "120 mm"})
    snapshot = PageSnapshot("Example Example Model", True, 22, "t", psu_text(params), "u")
    edited = read(snapshot, {"category": "psu"})
    assert edited["record"]["fields"]["efficiency"] == {"value": "bronze", "source_ids": ["s1"]}
    assert not any(u["field"] == "efficiency" for u in edited.get("unresolved_fields", []))


@pytest.mark.parametrize("written", ["bronze", "Bronze", "BRONZE"])
def test_80plus_text_without_a_projection_reads_in_any_case(written):
    text = psu_text({"이름": "Example PSU", "제조사": "Example", "80PLUS": written})
    result = read(PageSnapshot("Example PSU", True, 23, "t", text, "u"), {"category": "psu"})
    assert result["record"]["fields"]["efficiency"]["value"] == "bronze"


def old_case_page_with_psu_keys():
    """A case page laid out before PSU forms had labels: it shows `sfx, sfx_l`, and its
    projection hashes that text.
    """
    from app.products.projection import display_hash

    record = example_record("case")
    record["fields"]["psu_support"] = {
        "items": [{"value": "sfx"}, {"value": "sfx_l"}],
        "source_ids": ["s1"],
    }
    record["fields"]["pcie_slots"] = {"value": 3, "unit": "슬롯", "source_ids": ["s1"]}
    normalized = normalize_record(record)
    assert normalized["ok"], normalized["errors"]
    params = dict(normalized["infobox_fields"])
    assert params["파워서플라이 호환"] == "SFX, SFX-L"
    params["파워서플라이 호환"] = "sfx, sfx_l"
    data = load_projection(params[PARAMETER])
    data["display_hash"] = display_hash({k: params.get(k, "") for k in data["display_fields"]})
    params[PARAMETER] = "<nowiki>" + json.dumps(data, ensure_ascii=False) + "</nowiki>"
    return params


def case_text(params):
    return "{{Case\n" + "\n".join(f"|{k}={v}" for k, v in params.items()) + "\n}}"


def test_a_case_page_showing_psu_keys_still_reads_and_recovers():
    params = old_case_page_with_psu_keys()

    def read_(p, rev):
        snapshot = PageSnapshot("Example Example Model", True, rev, "t", case_text(p), "u")
        return read(snapshot, {"category": "case"})

    assert read_(params, 31)["projection_valid"]
    # Two other cells edited: the stored record is still recovered with its PSU forms.
    edited = read_({**params, "부피": "12 L", "PCIe 슬롯": "2 슬롯"}, 32)
    assert edited["record"]["fields"]["psu_support"] == {
        "items": [{"value": "sfx"}, {"value": "sfx_l"}],
        "source_ids": ["s1"],
    }


def test_a_new_case_record_generates_form_names_and_validates():
    record = example_record("case")
    record["fields"]["psu_support"] = {
        "items": [{"value": v} for v in ("sfx", "atx", "external")],
        "source_ids": ["s1"],
    }
    normalized = normalize_record(record)
    assert normalized["ok"], normalized["errors"]
    assert normalized["infobox_fields"]["파워서플라이 호환"] == "SFX, ATX, 외장 전원 어댑터"
    stored = load_projection(normalized["infobox_fields"][PARAMETER])
    assert stored["fields"]["psu_support"]["items"] == [
        {"value": "sfx"},
        {"value": "atx"},
        {"value": "external"},
    ]
    # The generated page reads back as the record it came from.
    text = case_text(normalized["infobox_fields"])
    result = read(
        PageSnapshot("Example Example Model", True, 33, "t", text, "u"), {"category": "case"}
    )
    assert result["projection_valid"]

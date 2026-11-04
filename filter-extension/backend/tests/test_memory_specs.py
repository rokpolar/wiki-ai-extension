import json

import pytest
from facets import build_field_plan, compute_facets, item_attributes
from memory_specs import number_set, sku_attributes, enrich_fields, read_skus
from overrides_loader import load_override


def test_slash_values_shared_units_and_exact_numeric_membership():
    assert number_set("4800 / 5600 / 6000 MT/s", "MT/s") == [4800, 5600, 6000]
    assert number_set("4,800MT/s / 6,000MT/s", "MT/s") == [4800, 6000]
    assert number_set("16GB / 32GB", "GB") == [16, 32]
    assert number_set("1.25 / 1.35 V", "V") == [1.25, 1.35]
    for text in [
        "6000 MHz",
        "6000-6400 MT/s",
        "6000foo",
        "6000.5 MT/s",
        "0 MT/s",
        "unknown",
    ]:
        assert number_set(text, "MT/s") == []


def test_numeric_options_are_individual_sorted_values_counted_once_per_product():
    override = load_override("DRAM")
    items = [
        {"fields": {"동작 클럭": "4800 / 5600 / 6000 MT/s"}},
        {"fields": {"동작 클럭": "6000 MT/s"}},
    ]
    plan = build_field_plan(None, items, override)
    facet = next(f for f in compute_facets(plan, items) if f["field"] == "동작 클럭")
    assert facet["unit"] == "MT/s"
    assert facet["options"] == [
        {"value": "4800", "count": 1},
        {"value": "5600", "count": 1},
        {"value": "6000", "count": 2},
    ]
    attrs = item_attributes(plan, items[0]["fields"])
    assert attrs["values"]["동작 클럭"] == [4800, 5600, 6000]
    assert "6000" in attrs["tags"]["동작 클럭"]
    assert all(p["field"] != "SKU 사양" for p in plan)


def test_sku_rows_keep_capacity_speed_timing_together():
    fields = {
        "용량": "16 / 32 GB",
        "동작 클럭": "5600 / 6000 MT/s",
        "SKU 사양": json.dumps(
            [
                {
                    "sku": "16-6000",
                    "capacity_gb": 16,
                    "speed_mts": [6000],
                    "timings": "CL30",
                },
                {
                    "sku": "32-5600",
                    "capacity_gb": 32,
                    "speed_mts": [5600],
                    "timings": "CL36",
                },
            ]
        ),
    }
    rows, status = sku_attributes(fields)
    assert status == "explicit"
    assert rows[0]["values"]["용량"] == [16] and rows[0]["tags"]["동작 클럭"] == [
        "6000"
    ]
    assert rows[1]["values"]["용량"] == [32] and rows[1]["tags"]["동작 클럭"] == [
        "5600"
    ]
    assert enrich_fields(fields)["동작 클럭"] == "5600 / 6000 MT/s"


def test_only_single_common_facts_are_inherited_not_independent_lists():
    fields = {
        "용량": "16 / 32 GB",
        "동작 전압": "1.35 V",
        "SKU 사양": json.dumps([{"sku": "partial", "speed_mts": [6000]}]),
    }
    rows, _ = sku_attributes(fields)
    assert "용량" not in rows[0]["values"]
    assert rows[0]["values"]["동작 전압"] == [1.35]


@pytest.mark.parametrize(
    "raw",
    [
        "{}",
        "[]",
        "broken",
        '[{"sku":"bad","speed_mts":[true]}]',
        '[{"sku":"bad","capacity_gb":NaN}]',
        '[{"sku":"bad","capacity_gb":Infinity}]',
    ],
)
def test_invalid_metadata_is_not_used_to_infer_combinations(raw):
    assert read_skus(raw) == ([], "invalid")


def test_legacy_kit_capacity_is_total_not_first_module_size():
    from memory_specs import capacity_scopes

    assert number_set("32GB (16GB×2)", "GB") == [32]
    assert number_set("32 GB (16 GB x 2)", "GB") == [32]
    assert number_set("32GB (8GB×2)", "GB") == []
    assert number_set("32GB (16GB×2) / 64GB (32GB×2)", "GB") == [32, 64]
    assert 16 not in number_set("32GB (16GB×2) / 64GB (32GB×2)", "GB")
    scopes = capacity_scopes("32GB (16GB×2) / 64GB (32GB×2)")
    assert scopes[0] == {"kit_gb": 32, "module_gb": 16, "module_count": 2}
    assert scopes[1]["kit_gb"] == 64 and scopes[1]["module_count"] == 2
    assert capacity_scopes("32GB (8GB×2)") is None


def test_index_keeps_sku_unknowns_and_never_exposes_metadata_as_search_text(
    monkeypatch,
):
    import index_builder as index

    data = json.dumps(
        [
            {"sku": "16-6000", "capacity_gb": 16, "speed_mts": [6000]},
            {"sku": "unknown-capacity", "speed_mts": [5600]},
        ]
    )
    text = "{{DRAM|이름=Family|SKU 사양=" + data + "}}"
    monkeypatch.setattr(
        index,
        "get_template_data",
        lambda _: {"params": {"이름": {}, "용량": {}, "동작 클럭": {}, "SKU 사양": {}}},
    )
    monkeypatch.setattr(index, "get_template_redirect_names", lambda _: set())
    monkeypatch.setattr(index, "_gather_titles", lambda *args: ["Family"])
    monkeypatch.setattr(index, "fetch_wikitext_batch", lambda _: ({"Family": text}, {}))
    result = index.build_group_index("DRAM")
    item = result["items"][0]
    assert item["tags"]["동작 클럭"] == ["5600", "6000"]
    assert item["skus"][0]["values"]["용량"] == [16]
    assert "용량" not in item["skus"][1]["values"]
    assert "SKU 사양" not in item["spec"] and "SKU 사양" not in item["display"]
    assert result["format_version"] == 4
    assert result["sku_fields"] == ["용량", "동작 클럭", "램 타이밍", "동작 전압"]

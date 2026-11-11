"""Observed seed failures: structured diagnostics, numeric integrity and identity recall."""

from copy import deepcopy

import pytest

from app.products.match import match_products
from app.products.record import normalize_record


def case_record():
    return {
        "product_id": "case:silverstone:sg13",
        "category": "case",
        "manufacturer": "SilverStone",
        "model": "SG13",
        "hardware_revision": None,
        "fields": {"volume": {"value": 11.5, "unit": "L", "source_ids": ["s1"]}},
        "sources": [
            {
                "source_id": "s1",
                "url": "https://maker.example/sg13",
                "checked_at": "2026-10-12",
                "locator": "Specifications",
                "applies_to": {"model": "SG13", "hardware_revision": None},
                "kind": "official",
            }
        ],
    }


@pytest.mark.parametrize(
    "bad", [15, [], {}, {"value": "NaN"}, {"value": True}, {"value": 15, "unit": "cm"}]
)
def test_bad_quantity_is_a_diagnostic_not_an_exception(bad):
    record = case_record()
    record["fields"]["volume"] = bad
    out = normalize_record(record)
    assert not out["ok"]
    assert any(e["path"].startswith("$.fields.volume") and e["expected"] for e in out["errors"])


@pytest.mark.parametrize(
    "key,bad", [("sources", ["bad"]), ("fields", []), ("aliases", [1]), ("configurations", ["bad"])]
)
def test_bad_container_is_a_diagnostic(key, bad):
    record = case_record()
    record[key] = bad
    out = normalize_record(record)
    assert not out["ok"]
    assert all("path" in error for error in out["errors"])


def test_category_missing_and_nested_identity_are_explained():
    record = case_record()
    del record["category"]
    record["identity"] = {"category": "case"}
    out = normalize_record(record)
    assert not out["ok"]
    assert any(e["path"] == "$.category" and "identity" in e["message"] for e in out["errors"])


def test_configuration_values_are_checked_before_rendering():
    record = case_record()
    record["configurations"] = [
        {
            "name": "standard",
            "cpu_cooler_max_height": {"value": "bad", "unit": "cm", "source_ids": ["s1"]},
        }
    ]
    out = normalize_record(record)
    assert not out["ok"]
    assert any(e["path"].startswith("$.configurations[0]") for e in out["errors"])


def test_dates_and_boolean_integer_are_rejected():
    record = case_record()
    record["fields"].update(
        release_date={"value": "2026-99-99", "source_ids": ["s1"]},
        pcie_slots={"value": True, "source_ids": ["s1"]},
    )
    assert not normalize_record(record)["ok"]


def test_optional_unknown_facts_are_preserved_without_blocking():
    record = case_record()
    record["fields"]["future_field"] = {"value": 3}
    out = normalize_record(record)
    assert out["ok"]
    assert out["normalized_record"]["fields"]["future_field"] == {"value": 3}
    assert "fields.future_field" in out["unsupported_fields"]


def test_duplicate_source_and_other_model_are_not_silently_accepted():
    record = case_record()
    record["sources"].append(deepcopy(record["sources"][0]))
    assert not normalize_record(record)["ok"]
    record = case_record()
    record["sources"][0]["applies_to"]["model"] = "SG14"
    assert not normalize_record(record)["ok"]


def test_product_subset_is_never_exact():
    result = match_products(
        [{"page_title": "Maker Model Pro", "wikitext": ""}],
        product_name="Model",
        manufacturer="Maker",
    )
    assert result["exact_match"] is None
    assert result["probable_matches"]


@pytest.mark.parametrize(
    "name,maker,title",
    [
        ("A4-H2O", "LIAN LI", "Lian Li A4 H2O"),
        ("Terra", "Fractal Design", "FRACTAL DESIGN TERRA"),
    ],
)
def test_title_match_is_a_candidate_without_permission_to_edit(name, maker, title):
    result = match_products(
        [{"page_title": title, "wikitext": ""}], product_name=name, manufacturer=maker
    )
    assert result["exact_match"]["page_title"] == title
    assert result["exact_match"]["auto_edit_allowed"] is False


def test_calculation_is_sourced_and_not_manufacturer_stated():
    record = case_record()
    record.update(
        product_id="cpu_cooler:thermalright:axp90-x53",
        category="cpu_cooler",
        manufacturer="Thermalright",
        model="AXP90-X53",
    )
    record["sources"][0]["applies_to"]["model"] = "AXP90-X53"
    record["fields"] = {
        "heatsink_height": {"value": 38, "source_ids": ["s1"]},
        "fan_thickness": {"value": 15, "source_ids": ["s1"]},
        "total_height": {
            "value": 53,
            "source_ids": ["s1"],
            "value_origin": "calculated",
            "derivation": {
                "operation": "sum",
                "inputs": ["/fields/heatsink_height", "/fields/fan_thickness"],
            },
        },
    }
    out = normalize_record(record)
    assert out["ok"], out["errors"]
    assert out["normalized_record"]["fields"]["total_height"]["value_origin"] == "calculated"
    record["fields"]["total_height"]["value"] = 55
    assert any(e["code"] == "invalid_derivation" for e in normalize_record(record)["errors"])
    record["fields"]["total_height"]["derivation"]["inputs"][0] = "/fields/total_height"
    assert not normalize_record(record)["ok"]


def test_t1_revision_numbers_and_options_are_not_conflated():
    from app.products.normalize import identity_key

    assert identity_key("T1 V2.1") != identity_key("T1 V21")
    out = match_products(
        [{"page_title": "NCASE T1 V2.5", "wikitext": ""}],
        product_name="T1 V2.1",
        manufacturer="NCASE",
    )
    assert out["exact_match"] is None
    record = case_record()
    record["skus"] = [
        {"sku": "SG13-B", "color": "black", "source_ids": ["s1"]},
        {"sku": "SG13-W", "color": "white", "source_ids": ["s1"]},
    ]
    result = normalize_record(record)
    assert result["ok"] and result["normalized_record"]["hardware_revision"] is None
    assert result["infobox_fields"]["이름"] == "SilverStone SG13"


def test_volume_and_configuration_conditions_survive_infobox_rendering():
    record = case_record()
    record["fields"]["volume"].update(condition="feet included")
    record["fields"]["volume_method"] = {"value": "manufacturer_stated"}
    record["configurations"] = [
        {
            "name": "standard",
            "condition": "SFX PSU",
            "cpu_cooler_max_height": {
                "value": 47,
                "unit": "mm",
                "source_ids": ["s1"],
                "condition": "without side fan",
            },
        }
    ]
    result = normalize_record(record)
    assert result["ok"], result["errors"]
    assert "feet included" in result["infobox_fields"]["부피"]
    assert "SFX PSU" in result["infobox_fields"]["CPU 높이"]
    assert "without side fan" in result["infobox_fields"]["CPU 높이"]


def test_explicit_zero_and_fractional_price_are_not_lost():
    from app.products.values import render

    spec = {"kind": "price"}
    context = {"currency": "USD", "region": "US", "as_of": "2026-10"}
    assert render(spec, {"amount": 129.99, **context}).startswith("129.99 USD")
    assert render(spec, {"amount": 0, **context}).startswith("0 USD")

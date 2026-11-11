import json

import pytest

from app.products.contract import example_record, record_schema
from app.products.linking import revision_document_errors
from app.products.record import normalize_record
from app.products.schema import schema_document


def family_record():
    record = example_record("ram")
    record["fields"] = {
        "capacity_gb": {"items": [16, 32], "source_ids": ["s1"]},
        "speed_mts": {"items": [4800, 5600, 6000], "source_ids": ["s1"]},
    }
    record["skus"] = [
        {
            "sku": "EX-16-6000",
            "capacity_gb": 16,
            "speed_mts": [4800, 6000],
            "timings": "CL30",
            "voltage_v": 1.35,
            "source_ids": ["s1"],
        },
        {
            "sku": "EX-32-5600",
            "capacity_gb": 32,
            "speed_mts": [4800, 5600],
            "timings": "CL36",
            "voltage_v": 1.25,
            "source_ids": ["s1"],
        },
    ]
    return record


def test_numeric_arrays_and_skus_render_without_inventing_combinations():
    result = normalize_record(family_record())
    assert result["ok"], result["errors"]
    assert result["infobox_fields"]["용량"] == "16 / 32 GB"
    assert result["infobox_fields"]["동작 클럭"] == "4800 / 5600 / 6000 MT/s"
    assert result["infobox_fields"]["램 타이밍"] == "CL30 / CL36"
    rows = json.loads(result["infobox_fields"]["SKU 사양"])
    assert rows[0]["capacity_gb"] == 16 and rows[0]["speed_mts"] == [4800, 6000]
    assert rows[1]["capacity_gb"] == 32 and 6000 not in rows[1]["speed_mts"]
    assert normalize_record(result["normalized_record"])["ok"]
    assert result["normalized_record"]["skus"][0]["source_ids"] == ["s1"]


def test_array_only_family_preserves_units_and_does_not_generate_skus():
    record = family_record()
    record["skus"] = []
    result = normalize_record(record)
    assert result["ok"], result["errors"]
    assert result["infobox_fields"]["동작 클럭"] == "4800 / 5600 / 6000 MT/s"
    assert "SKU 사양" not in result["infobox_fields"]
    record["fields"]["speed_mts"]["source_ids"] = []
    assert not normalize_record(record)["ok"]


@pytest.mark.parametrize("bad", [True, -1, 0, "6000", 6000.5, float("inf")])
def test_speed_array_rejects_non_positive_or_non_integer_values(bad):
    record = family_record()
    record["fields"]["speed_mts"]["items"] = [bad]
    assert not normalize_record(record)["ok"]


def test_legacy_single_speed_and_kit_fields_remain_valid():
    record = example_record("ram")
    record["skus"] = []
    record["fields"] = {
        "capacity": {"value": 32, "unit": "GB", "source_ids": ["s1"]},
        "speed": {"value": 6000, "unit": "MT/s", "source_ids": ["s1"]},
    }
    result = normalize_record(record)
    assert result["ok"], result["errors"]
    assert result["infobox_fields"]["용량"] == "32 GB"
    assert result["infobox_fields"]["동작 클럭"] == "6000 MT/s"
    assert "SKU 사양" not in result["infobox_fields"]


def test_sku_sources_and_identity_scope_are_validated():
    record = family_record()
    record["skus"][0]["source_ids"] = []
    assert any(e["code"] == "missing_source" for e in normalize_record(record)["errors"])
    record = family_record()
    record["skus"][0]["source_ids"] = ["missing"]
    assert any(e["code"] == "unknown_source" for e in normalize_record(record)["errors"])
    record = family_record()
    record["sources"][0]["applies_to"]["variant"] = "BLACK"
    record["skus"][0]["variant"] = "WHITE"
    assert any(e["code"] == "revision_conflict" for e in normalize_record(record)["errors"])


def test_sku_data_cannot_inject_template_delimiters_or_be_dropped_from_draft():
    record = family_record()
    record["skus"][0]["sku"] = "A{{bad|x}}<tag>"
    result = normalize_record(record)
    assert result["ok"], result["errors"]
    encoded = result["infobox_fields"]["SKU 사양"]
    assert "{{" not in encoded and "<" not in encoded and "|" not in encoded
    assert json.loads(encoded)[0]["sku"] == record["skus"][0]["sku"]
    assert (
        revision_document_errors("{{DRAM|이름=Example Example Model}}", record, result)[0]["code"]
        == "memory_sku_mismatch"
    )
    text = "{{DRAM|이름=Example Example Model|SKU 사양=" + encoded + "}}"
    assert not revision_document_errors(text, record, result)


def test_ram_contract_exposes_arrays_and_sku_specs_only_for_ram():
    props = record_schema("ram")["properties"]["skus"]["items"]["properties"]
    assert "speed_mts" in props and "capacity_gb" in props
    assert "speed_mts" not in record_schema("gpu")["properties"]["skus"]["items"]["properties"]
    assert "ram_skus" in schema_document("ram")["record_shape"]


def test_nonfinite_sku_quantity_is_an_error_not_an_exception():
    record = family_record()
    record["skus"][0]["capacity_gb"] = float("inf")
    assert not normalize_record(record)["ok"]


def test_linked_draft_cannot_add_sku_claims_absent_from_the_record():
    record = example_record("ram")
    result = normalize_record(record)
    text = '{{DRAM|이름=Example Example Model|SKU 사양=[{"sku":"invented","capacity_gb":32,"speed_mts":[6000]}]}}'
    assert revision_document_errors(text, record, result)[0]["code"] == "memory_sku_mismatch"

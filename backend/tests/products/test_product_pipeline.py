"""Product normalization preserves source provenance and optional structured facts."""

from app.products.contract import example_record, record_schema
from app.products.record import normalize_record
from tests.products.test_record_contract import case_record


def test_successful_alternate_official_read_preserves_failed_fetch_metadata():
    record = case_record()
    record["sources"][0].update(
        read_status="failed",
        alternate_read={
            "method": "browser",
            "tool": "web.run",
            "evidence": "The model-specific official specifications state 11.5 L.",
        },
    )
    result = normalize_record(record)
    assert result["ok"], result
    source = result["normalized_record"]["sources"][0]
    assert source["read_status"] == "client_reported" and source["failed_read_status"] == "failed"
    record["sources"][0].pop("alternate_read")
    assert not normalize_record(record)["ok"]


def test_compact_socket_lists_and_nullable_optional_warranty_region():
    from jsonschema import Draft202012Validator

    record = example_record("cpu_cooler")
    record["fields"]["sockets"] = {"items": ["AM4", "AM5"], "source_ids": ["s1"]}
    record["fields"]["warranty"] = {"years": 6, "region": None, "source_ids": ["s1"]}
    Draft202012Validator(record_schema("cpu_cooler")).validate(record)
    result = normalize_record(record)
    assert result["ok"], result
    assert result["normalized_record"]["fields"]["sockets"]["items"] == [
        {"value": "AM4"},
        {"value": "AM5"},
    ]
    assert result["infobox_fields"]["보증기간"] == "6년"
    record["fields"]["sockets"] = {"state": "unknown"}
    normalized = normalize_record(record)["normalized_record"]
    assert normalized["fields"]["sockets"] == {"state": "unknown"}
    assert normalize_record(normalized)["ok"]

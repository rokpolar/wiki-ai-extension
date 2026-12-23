"""Collection policy: general sources, mechanical disks and scoped uncertainty."""

from copy import deepcopy

import pytest

from app.policy.editorial import policy_document
from app.products.contract import example_record
from app.products.infobox import category_for_template, template_params
from app.products.record import normalize_record
from app.products.schema import SOURCE_KINDS


@pytest.mark.parametrize("kind", SOURCE_KINDS)
def test_sourced_cpu_does_not_require_official_or_sff_evidence(kind):
    record = example_record("cpu")
    record["sources"][0]["kind"] = kind
    if kind == "user_provided":
        record["sources"][0]["evidence"] = "사용자가 제공한 모델과 사양"
        record["sources"][0].pop("url", None)
    result = normalize_record(record)
    assert result["ok"], result["errors"]
    assert result["infobox_fields"]["코어/스레드"] == "8 코어 / 16 스레드"


def test_hdd_has_independent_schema_and_infobox():
    record = example_record("hdd")
    record["sources"][0]["kind"] = "retailer"
    record["fields"]["recording_method"] = {"value": "CMR", "source_ids": ["s1"]}
    result = normalize_record(record)
    assert result["ok"], result["errors"]
    assert category_for_template("HDD") == "hdd"
    assert result["infobox_fields"]["용량"] == "20 TB"
    assert result["infobox_fields"]["회전 속도"] == "7200 RPM"
    assert result["infobox_fields"]["기록 방식"] == "CMR"
    assert "DRAM 여부" not in template_params("hdd")


def conflict_record(field="fields.price", *, severity="optional"):
    record = example_record("cpu")
    record["fields"]["price"] = {
        "amount": 300,
        "currency": "USD",
        "region": "US",
        "as_of": "2026-10-23",
        "source_ids": ["s1"],
    }
    record["sources"].append({**deepcopy(record["sources"][0]), "source_id": "s2"})
    record["source_conflicts"] = [
        {
            "field": field,
            "source_ids": ["s1", "s2"],
            "details": "Same launch price has two values",
            "severity": severity,
            "alternatives": [{"amount": 350, "currency": "USD", "source_ids": ["s2"]}],
        }
    ]
    return record


def test_optional_conflict_preserves_alternatives_without_asserting_price():
    record = conflict_record()
    result = normalize_record(record)
    assert result["ok"], result["errors"]
    assert "출시가격" not in result["infobox_fields"]
    normalized = result["normalized_record"]
    assert "price" not in normalized["fields"]
    assert len(normalized["source_conflicts"][0]["alternatives"]) == 2
    assert any(w["code"] == "optional_spec_conflict" for w in result["warnings"])
    assert "price" in record["fields"]  # Input remains recoverable and unmodified.
    assert normalize_record(normalized)["ok"]


def test_core_conflicts_cannot_be_downgraded_by_optional_metadata():
    result = normalize_record(conflict_record("fields.cores"))
    assert not result["ok"]
    assert any(e["code"] == "official_spec_conflict" for e in result["errors"])


def test_legacy_conflict_is_blocking_until_explicitly_scoped():
    record = conflict_record()
    del record["source_conflicts"][0]["severity"]
    assert not normalize_record(record)["ok"]


def test_unknown_conflict_path_cannot_silently_disappear():
    result = normalize_record(conflict_record("revisions[42].fields.price"))
    assert not result["ok"]


def test_editorial_policy_recommends_photos_and_supports_general_sources():
    rules = {r["id"]: r["text"] for r in policy_document()["rules"]}
    assert "쇼핑몰" in rules["infobox_research"]
    assert "필수가 아니다" in rules["infobox_research"]
    assert "한 장" in rules["photos"]
    assert "게시를 막지" in rules["photos"]
    assert "SFF 적합성, 갤러리 연관성을 요구하지" in rules["infobox_research"]
    assert "collection_publication" not in rules
    assert "web_public_article" not in rules


def test_hdd_extraction_and_shipped_template_use_same_parameters():
    from pathlib import Path

    import mwparserfromhell

    from app.products.template_map import map_product_to_template
    from app.products.templates import is_template_allowed

    mapped = map_product_to_template(
        {
            "manufacturer": "Example",
            "product_name": "Disk 20TB",
            "specs": {
                "capacity": "20000 GB",
                "rotation_speed": "7200 RPM",
                "recording_method": "CMR",
            },
        },
        "HDD",
    )
    assert is_template_allowed("HDD")
    assert mapped["fields"]["기록 방식"] == "CMR"
    assert mapped["fields"]["회전 속도"] == "7200 RPM"
    text = (Path(__file__).resolve().parents[1] / "fixtures/Template_HDD.wikitext").read_text()
    arguments = {str(argument.name) for argument in mwparserfromhell.parse(text).filter_arguments()}
    assert set(template_params("hdd")) <= arguments


def test_editorial_policy_is_db_sheet_with_review_safeguards():
    doc = policy_document()
    rules = {r["id"]: r["text"] for r in doc["rules"]}
    assert "DB 시트형" in rules["structure"]
    assert "정규화 사양" in rules["structure"]
    assert "2~4줄" in rules["structure"]
    assert "허위 후기" in rules["user_reviews"]
    assert "보존" in rules["user_reviews"]
    assert "사용자 후기" in doc["structure"]
    assert {
        "separate_inputs",
        "no_task_text",
        "no_guessing",
        "preserve_on_edit",
        "product_identity",
        "official_spec_conflicts",
    } <= set(rules)

"""Producer-to-consumer fixtures for public comparable facts."""

import json
import sys
from pathlib import Path

import pytest

from facets import build_field_plan, compute_facets, item_attributes
from projection import (
    PARAMETER,
    legacy_dimensions,
    legacy_quantity,
    parse_price,
    public_product_document,
    read_projection,
)

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "backend"))
from app.products.record import normalize_record  # noqa: E402


def record(category, fields=None, configurations=None, **extra):
    return {
        "product_id": category + ":maker:model",
        "category": category,
        "manufacturer": "Maker",
        "model": "Model",
        "fields": fields or {},
        "configurations": configurations or [],
        "sources": [
            {
                "source_id": "s",
                "url": "https://example.org/spec",
                "checked_at": "2026-10-23",
                "locator": "Specs",
                "applies_to": {"model": "Model"},
                "kind": "official",
            }
        ],
        **extra,
    }


def fact(value, unit):
    return {"value": value, "unit": unit, "source_ids": ["s"]}


def normalized(value):
    result = normalize_record(value)
    assert result["ok"], result["errors"]
    return result["infobox_fields"]


def test_case_roundtrip_preserves_two_condition_rows_and_has_no_common_maxima():
    fields = normalized(
        record(
            "case",
            {
                "dimensions": {
                    "axes": {"W": 140, "D": 300, "H": 200},
                    "unit": "mm",
                    "source_ids": ["s"],
                }
            },
            [
                {
                    "name": "3슬롯 GPU 구성",
                    "condition": "3슬롯",
                    "cpu_cooler_max_height": fact(73, "mm"),
                    "gpu_max_length": fact(332, "mm"),
                    "gpu_max_thickness": fact(60, "mm"),
                },
                {
                    "name": "4슬롯 GPU 구성",
                    "condition": "4슬롯",
                    "cpu_cooler_max_height": fact(53, "mm"),
                    "gpu_max_length": fact(336, "mm"),
                    "gpu_max_thickness": fact(80, "mm"),
                },
            ],
        )
    )
    plan = build_field_plan(
        None,
        [{"fields": fields}],
        {
            "fields": {
                "사이즈": {"widget": "dimensions", "unit": "mm"},
                "CPU 높이": {"widget": "range", "unit": "mm"},
                "GPU 크기": {"widget": "range", "unit": "mm"},
            }
        },
    )
    attrs = item_attributes(plan, fields)
    assert attrs["num"]["사이즈.W"] == 140
    assert "CPU 높이" not in attrs["num"] and "GPU 크기" not in attrs["num"]
    assert attrs["values"]["CPU 높이"] == [53, 73]
    assert [
        (row["num"]["CPU 높이"], row["num"]["GPU 크기"])
        for row in attrs["configurations"]
    ] == [(73, 332), (53, 336)]
    assert attrs["configurations"][1]["condition"] == "4슬롯"
    facets = {f["field"]: f for f in compute_facets(plan, [{"fields": fields}])}
    assert (facets["CPU 높이"]["min"], facets["CPU 높이"]["max"]) == (53, 73)


@pytest.mark.parametrize(
    "raw",
    [
        "3슬롯 GPU 구성: 최대 73 mm; 4슬롯 GPU 구성: 최대 53 mm",
        "3.7슬롯",
        "RTX 4060",
        "GPU332/336mm",
    ],
)
def test_ambiguous_legacy_strings_never_become_first_number(raw):
    assert legacy_quantity(raw, "mm") is None
    assert not legacy_dimensions(raw)


def test_gpu_explicit_slots_stay_separate_from_thickness():
    fields = normalized(
        record(
            "gpu",
            {
                "length": fact(306.8, "mm"),
                "height": fact(120, "mm"),
                "thickness": fact(40, "mm"),
                "slot_width": fact(2, "슬롯"),
            },
        )
    )
    attrs = item_attributes(build_field_plan(None, [{"fields": fields}], {}), fields)
    assert attrs["num"]["크기.length"] == 306.8
    assert attrs["num"]["크기.thickness"] == 40
    assert attrs["num"]["@slot_width"] == 2


def test_projection_invalidated_after_human_display_edit_and_safe_nowiki_roundtrip():
    fields = normalized(
        record("fan", {"bearing": {"value": "</nowiki>|{{bad}}", "source_ids": ["s"]}})
    )
    assert "</nowiki>|" not in fields[PARAMETER]
    assert read_projection(fields)["fields"]["bearing"]["value"] == "</nowiki>|{{bad}}"
    fields["베어링"] = "changed"
    assert read_projection(fields) is None


@pytest.mark.parametrize(
    "value", [[], None, 2, {"version": True}, {"version": 1, "category": []}]
)
def test_malformed_projections_are_ignored(value):
    assert read_projection({PARAMETER: json.dumps(value)}) is None


def test_currency_axes_exclude_unknown_and_separate_price_kinds():
    raw = ["449 USD", "599,000원", "0 KRW", "12.50 EUR", "999"]
    items = [{"fields": {"출시가격": value}} for value in raw]
    fields = normalized(
        record(
            "cpu",
            {
                "price": {
                    "amount": 499,
                    "currency": "USD",
                    "region": "US",
                    "as_of": "2026-10",
                    "price_kind": "retail",
                    "source_ids": ["s"],
                }
            },
        )
    )
    items.append({"fields": fields})
    plan = build_field_plan(
        None, items, {"fields": {"출시가격": {"widget": "range", "unit": "원"}}}
    )
    facets = {f["field"]: f for f in compute_facets(plan, items)}
    assert facets["출시가격.USD.launch"]["min"] == 449
    assert facets["출시가격.USD.retail"]["min"] == 499
    assert (
        facets["출시가격.KRW.launch"]["min"],
        facets["출시가격.KRW.launch"]["max"],
    ) == (0, 599000)
    attrs = item_attributes(plan, items[4]["fields"])
    assert attrs["money"]["출시가격"]["currency"] == "UNKNOWN"
    assert not attrs["num"] and attrs["display"]["출시가격"] == "999"
    assert parse_price("12.50 EUR")["amount"] == 12.5
    assert parse_price("USD 449 KRW") is None


def test_manufacturer_and_memory_tags_preserve_details_and_explicit_multi_false():
    fields = {
        "제조사": "인텔",
        "메모리 호환": "ddr5 UDIMM, 2채널, 최대 128 GB, DDR5-7200MHz",
        "인터페이스": "PCIe / USB",
    }
    plan = build_field_plan(
        None,
        [{"fields": fields}],
        {"fields": {key: {"widget": "tags", "multi": False} for key in fields}},
    )
    attrs = item_attributes(plan, fields)
    assert attrs["tags"]["제조사"] == ["Intel"]
    assert attrs["tags"]["메모리 호환"] == ["DDR5"]
    assert attrs["display"]["메모리 호환"] == fields["메모리 호환"]
    assert attrs["tags"]["인터페이스"] == ["PCIe / USB"]


@pytest.mark.parametrize(
    ("title", "text", "status", "expected"),
    [
        ("Real Test Product", "", None, True),
        ("CPU", "{{CPU|문서 상태=시험}}", None, False),
        ("CPU", "", "test", False),
        ("Sffwiki:샌드박스/CPU", "", None, False),
        ("CPU", "<!-- sffwiki:filter-test -->", None, False),
    ],
)
def test_shared_public_document_policy(title, text, status, expected):
    producer = __import__(
        "app.products.projection", fromlist=["public_product_document"]
    )
    assert public_product_document(title, text, status) == expected
    assert producer.public_product_document(title, text, status) == expected


def test_explicit_record_test_status_is_public_metadata():
    fields = normalized(record("cpu", document_status="test"))
    assert fields["문서 상태"] == "test"
    assert read_projection(fields)["document_status"] == "test"
    assert not public_product_document("CPU", status=fields["문서 상태"])


def test_body_examples_do_not_set_the_actual_infobox_status():
    text = "{{CPU|문서 상태=production}}\n<nowiki>{{CPU|문서 상태=test}}</nowiki>\n<!-- |문서 상태=test -->"
    assert public_product_document("Real CPU", text)


def test_a_new_display_spec_invalidates_previously_absent_typed_fact():
    fields = normalized(record("cpu"))
    fields["TDP"] = "65 W"
    assert read_projection(fields) is None


@pytest.mark.parametrize(
    "raw",
    [
        "3슬롯 구성: 길이 332 mm, 두께 80 mm; 4슬롯 구성: 길이 336 mm",
        "길이 332 mm, 두께 80 mm; 길이 336 mm",
        "길이 332 mm (전면 팬 장착), 두께 80 mm (팬 제거)",
        "길이 332 mm\n두께 80 mm",
    ],
)
def test_legacy_named_axes_never_combine_conditional_rows(raw):
    assert legacy_dimensions(raw) == {}
    fields = {"크기": raw}
    plan = build_field_plan(
        None,
        [{"fields": fields}],
        {"fields": {"크기": {"widget": "dimensions", "unit": "mm"}}},
    )
    assert item_attributes(plan, fields)["num"] == {}


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (
            "길이 306.8 mm, 높이 120 mm, 두께 40 mm, 2슬롯",
            {"length": 306.8, "height": 120, "thickness": 40},
        ),
        ("길이 30 cm, 두께 4 cm", {"length": 300, "thickness": 40}),
        ("140 × 300 × 200 mm (w×d×h)", {"W": 140, "D": 300, "H": 200}),
    ],
)
def test_legacy_unconditional_axes_remain_comparable(raw, expected):
    assert legacy_dimensions(raw) == expected


def test_alias_infobox_status_matches_search_publication_and_filter_policy():
    from template_parse import parse_template_fields

    producer = __import__(
        "app.products.projection", fromlist=["public_product_document"]
    )
    text = "{{CaseAlias|문서 상태=test|이름=Fixture}}"
    fields = parse_template_fields(text, {"Case", "CaseAlias"})
    assert not producer.public_product_document("Fixture", text)
    assert not public_product_document("Fixture", text)
    from projection import is_test_document

    assert is_test_document(fields, text)
    # Status words in body examples do not label the real product.
    assert producer.public_product_document(
        "Real Test Product",
        "{{CaseAlias|문서 상태=production}}<nowiki>{{CaseAlias|문서 상태=test}}</nowiki>",
    )


def test_nested_alias_status_uses_the_same_recursive_scope_as_filter_parsing():
    from template_parse import parse_template_fields

    producer = __import__(
        "app.products.projection", fromlist=["public_product_document"]
    )
    text = "{{Wrapper|content={{CaseAlias|문서 상태=test}}}}"
    assert parse_template_fields(text, {"CaseAlias"})["문서 상태"] == "test"
    assert not producer.public_product_document("Fixture", text)
    assert not public_product_document("Fixture", text)


@pytest.mark.parametrize(
    "text",
    [
        "{{CPU|이름=Real Product}}\n== 예시 ==\n{{CPU|문서 상태=test|이름=Example}}",
        "{{CPU|이름=Real Product|설명={{Example|문서 상태=test}}}}",
        "{{CaseAlias|이름=Real Product}}\n{{Example|문서 상태=test}}",
        "{{Notice|문서 상태=test}}\n{{CPU|이름=Real Product}}",
    ],
)
def test_body_and_non_product_templates_do_not_mark_the_product_as_test(text):
    producer = __import__("app.products.projection", fromlist=["public_product_document"])
    assert producer.public_product_document("Real Product", text)
    assert public_product_document("Real Product", text)

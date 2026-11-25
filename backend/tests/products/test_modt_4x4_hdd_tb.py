"""A 4X4 board is a MoDT size; an HDD's capacity is read and shown in TB."""

import pytest

from app.integrations.mediawiki.revisions import PageSnapshot
from app.products.contract import example_record
from app.products.record import normalize_record
from app.products.schema import CATEGORIES
from app.products.values import ValueProblem, canonical_text, parse, render
from app.products.wiki_record import read

HDD = CATEGORIES["hdd"]["fields"]["capacity"]


def test_a_4x4_board_is_a_modt_size_but_not_a_motherboard_size():
    record = example_record("modt")
    record["fields"]["form_factor"] = {"value": "4x4", "source_ids": ["s1"]}
    result = normalize_record(record)
    assert result["ok"], result["errors"]
    assert result["infobox_fields"]["사이즈"] == "4X4"
    assert parse(CATEGORIES["modt"]["fields"]["form_factor"], "4X4") == {"value": "4x4"}
    with pytest.raises(ValueProblem):
        parse(CATEGORIES["motherboard"]["fields"]["form_factor"], "4X4")


@pytest.mark.parametrize(
    "text, stored, shown",
    [
        ("24 TB", 24000, "24 TB"),
        ("1.5 TB", 1500, "1.5 TB"),
        ("2 tb", 2000, "2 TB"),
        ("18000 GB", 18000, "18 TB"),
        ("500 GB", 500, "500 GB"),
        ("0.5 TB", 500, "500 GB"),
        ("1234.5 GB", 1234.5, "1234.5 GB"),
    ],
)
def test_hdd_capacity_is_stored_in_gb_and_shown_in_tb(text, stored, shown):
    fact = parse(HDD, text)
    assert fact == {"value": stored, "unit": "GB"}
    assert render(HDD, fact) == shown == canonical_text(HDD, text)


def test_other_capacities_still_refuse_a_unit_conversion():
    with pytest.raises(ValueProblem):
        parse(CATEGORIES["ssd"]["fields"]["capacity"], "2 TB")


def test_an_hdd_page_written_in_tb_round_trips():
    record = example_record("hdd")
    record["fields"]["capacity"] = {"value": 24000, "unit": "GB", "source_ids": ["s1"]}
    result = normalize_record(record)
    assert result["ok"], result["errors"]
    box = result["infobox_fields"]
    assert box["용량"] == "24 TB"
    text = "{{HDD\n" + "\n".join(f"|{k}={v}" for k, v in box.items()) + "\n}}\n본문."
    back = read(PageSnapshot("X", True, 1, "t", text, "u"), {"category": "hdd"})
    assert back["projection_valid"]
    assert back["record"]["fields"]["capacity"]["value"] == 24000
    # Without a projection the TB row is still read.
    bare = "{{HDD\n|이름=X\n|용량=24 TB\n}}\n본문."
    fields = read(PageSnapshot("X", True, 2, "t", bare, "u"), {"category": "hdd"})["record"][
        "fields"
    ]
    assert fields["capacity"] == {"value": 24000, "unit": "GB"}

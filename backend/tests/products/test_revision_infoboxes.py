"""One model page, several hardware revisions, one complete infobox per revision."""

import json
from copy import deepcopy

from app.core.hashing import spaced_digest
from app.products.contract import example_record
from app.products.projection import PARAMETER, load_projection
from app.products.record import normalize_record
from app.products.revision_boxes import (
    BoxKind,
    BoxProblem,
    common_view,
    label_hardware_revision,
    page_boxes,
    revision_id,
    revision_key,
    revision_views,
    split_common,
)


def box(name="Example Case", label="", maker="Example", extra=""):
    version = f"|버전={label}\n" if label else ""
    return f"{{{{Case\n|이름={name}\n{version}|제조사={maker}\n{extra}}}}}\n"


# ─── the shared rule set ───────────────────────────────────────────────────


def test_page_kinds():
    assert page_boxes("본문만 있다.").kind is BoxKind.NONE
    assert page_boxes(box()).kind is BoxKind.SINGLE
    two = page_boxes(box(label="Rev. A") + box(label="Rev. B"))
    assert two.kind is BoxKind.REVISIONS and [b.label for b in two.boxes] == ["Rev. A", "Rev. B"]
    assert page_boxes(box(label="Rev. A")).kind is BoxKind.REVISIONS


def test_page_problems_name_every_rule_that_fails():
    def problems(text):
        found = page_boxes(text)
        assert found.kind is BoxKind.INVALID
        return set(found.problems)

    assert problems(box() + box(label="Rev. B")) == {BoxProblem.LABEL_REQUIRED}
    assert problems(box(label="Rev. A") + box(label="rev.a")) == {BoxProblem.DUPLICATE}
    assert problems(box(label="Rev. A") + box(name="Other Case", label="Rev. B")) == {
        BoxProblem.UNRELATED
    }
    assert problems(box(label="Rev. A") + box(maker="Other", label="Rev. B")) == {
        BoxProblem.UNRELATED
    }
    assert problems(
        box(label="Rev. A") + box(label="Rev. B", extra="|정규화 사양=<nowiki>{}</nowiki>\n")
    ) == {BoxProblem.PROJECTION_OUTSIDE_FIRST}
    other = "{{PSU\n|이름=Example Case\n|버전=Rev. B\n|제조사=Example\n}}"
    assert problems(box(label="Rev. A") + other) == {BoxProblem.UNRELATED}


def test_only_boxes_of_the_asked_category_count():
    text = box(label="Rev. A") + box(label="Rev. B") + "{{PSU|이름=Unrelated PSU}}"
    assert page_boxes(text, "case").kind is BoxKind.REVISIONS
    assert page_boxes(text).kind is BoxKind.INVALID


def test_a_key_is_common_only_when_every_box_states_it_identically():
    a = {"volume": {"value": 9.9}, "weight": {"value": 1}, "cores": {"value": 4}}
    b = {"volume": {"value": 10.5}, "weight": {"value": 1}}
    common, per_box = split_common([a, b])
    assert common == {"weight": {"value": 1}}
    assert per_box == [
        {"volume": {"value": 9.9}, "cores": {"value": 4}},
        {"volume": {"value": 10.5}},
    ]
    # Configurations split the same way, by (name, condition).
    default = {"name": "기본", "condition": "", "gpu_max_length": {"value": 300}}
    tall = {"name": "기본", "condition": "", "gpu_max_length": {"value": 330}}
    common, per_box = split_common([{("기본", ""): default}, {("기본", ""): tall}])
    assert common == {} and [list(rows) for rows in per_box] == [[("기본", "")], [("기본", "")]]


def test_revision_identity():
    assert revision_key("Rev. A") == revision_key("rev.a") == "reva"
    assert revision_id("case:example:model", "Rev. A") == "case:example:model@reva"
    assert label_hardware_revision("Rev. A") == "A"
    assert label_hardware_revision("V2") == "2"
    assert label_hardware_revision("Reverse") == "Reverse"
    assert label_hardware_revision("초기형") == "초기형"


def test_views_tag_each_fact_with_the_scope_it_holds_for():
    record = {
        "product_id": "case:example:model",
        "fields": {"material": {"value": "Aluminum", "source_ids": ["s0"]}},
        "configurations": [],
        "revisions": [
            {
                "name": "Rev. A",
                "hardware_revision": "A",
                "fields": {"volume": {"value": 9.9, "source_ids": ["s1"]}},
                "configurations": [],
            },
            {
                "name": "Rev. B",
                "hardware_revision": "B",
                "fields": {"volume": {"value": 10.5, "source_ids": ["s2"]}},
                "configurations": [],
            },
        ],
    }
    views = revision_views(record)
    assert [v["revision_id"] for v in views] == ["case:example:model@a", "case:example:model@b"]
    assert views[1]["fields"]["volume"] == {
        "value": 10.5,
        "source_ids": ["s2"],
        "scope": "revision",
    }
    assert views[1]["fields"]["material"]["scope"] == "common"
    assert views[0]["source_ids"] == ["s0", "s1"]
    assert "volume" not in common_view(record)["fields"]
    assert common_view(record)["fields"]["material"]["scope"] == "common"


# ─── the record: common facts once, each revision's facts on its own ───────


def source(source_id, revision=None):
    return {
        "source_id": source_id,
        "url": f"https://example.com/{source_id}",
        "checked_at": "2026-10-12",
        "locator": "Specifications",
        "applies_to": {"model": "Example Model", "hardware_revision": revision},
        "kind": "official",
    }


def slots(count, source_id):
    return {"value": count, "unit": "슬롯", "source_ids": [source_id]}


def two_revisions():
    """A case sold as Rev. A and Rev. B: one volume for both, a PCIe slot count for each."""
    record = example_record("case")
    record["fields"] = {
        "volume": {"value": 9.95, "unit": "L", "source_ids": ["s0"]},
        "volume_method": {"value": "manufacturer_stated"},
    }
    record["sources"] = [source("s0"), source("a", "Rev. A"), source("b", "Rev. B")]
    record["revisions"] = [
        {"name": "Rev. A", "hardware_revision": "Rev. A", "fields": {"pcie_slots": slots(2, "a")}},
        {"name": "Rev. B", "hardware_revision": "Rev. B", "fields": {"pcie_slots": slots(3, "b")}},
    ]
    return record


def codes(result):
    return [(e["code"], e.get("path")) for e in result["errors"]]


def test_a_record_without_revisions_makes_the_box_it_always_made():
    result = normalize_record(example_record("case"))
    assert result["ok"], result["errors"]
    assert result["infoboxes"] == [result["infobox_fields"]]
    assert "버전" not in result["infobox_fields"] and "버전" not in result["missing_fields"]
    assert list(result["infobox_fields"]) == ["이름", "제조사", "부피", "문서 상태", PARAMETER]
    assert result["infobox_hash"] == "4c0bcfb89de9ac23"
    data = load_projection(result["infobox_fields"][PARAMETER])
    assert "infoboxes" not in data
    assert data["display_hash"] == (
        "b2f9d5785f3c73b10adcc6be6ce04d06711750ad1aa3f6bc78777d6bf846ac1d"
    )


def test_two_revisions_share_specs_stored_once_and_each_box_is_complete():
    result = normalize_record(two_revisions())
    assert result["ok"], result["errors"]
    first, second = result["infoboxes"]
    assert result["infobox_fields"] == first
    for box_, label, count in ((first, "Rev. A", "2 슬롯"), (second, "Rev. B", "3 슬롯")):
        assert box_["이름"] == "Example Example Model" and box_["제조사"] == "Example"
        assert box_["버전"] == label and box_["PCIe 슬롯"] == count
        assert box_["부피"] == "9.95 L (제조사 표기)" and box_["문서 상태"] == "production"
    assert list(first)[:3] == ["이름", "버전", "제조사"]
    # Only the first infobox carries the projection.
    assert PARAMETER in first and PARAMETER not in second
    record = result["normalized_record"]
    assert set(record["fields"]) == {"volume", "volume_method"}
    assert [set(r["fields"]) for r in record["revisions"]] == [{"pcie_slots"}, {"pcie_slots"}]
    # The projection binds each infobox to its own display and the top level to the first.
    data = load_projection(first[PARAMETER])
    shown = [{k: v for k, v in item.items() if k != PARAMETER} for item in (first, second)]
    assert data["display_hash"] == spaced_digest(shown[0])
    assert data["infoboxes"] == [
        {
            "hardware_revision": "Rev. A",
            "display_fields": sorted(shown[0]),
            "display_hash": spaced_digest(shown[0]),
        },
        {
            "hardware_revision": "Rev. B",
            "display_fields": sorted(shown[1]),
            "display_hash": spaced_digest(shown[1]),
        },
    ]
    assert set(data["fields"]) == {"volume", "volume_method"}


def test_very_different_revisions_share_nothing():
    record = example_record("case")
    record["fields"] = {}
    record["sources"] = [source("a", "Rev. A"), source("b", "Rev. B")]
    record["revisions"] = [
        {
            "name": "Rev. A",
            "hardware_revision": "Rev. A",
            "fields": {"volume": {"value": 9.9, "unit": "L", "source_ids": ["a"]}},
        },
        {
            "name": "Rev. B",
            "hardware_revision": "Rev. B",
            "fields": {
                "volume": {"value": 15.4, "unit": "L", "source_ids": ["b"]},
                "pcie_slots": slots(4, "b"),
            },
        },
    ]
    result = normalize_record(record)
    assert result["ok"], result["errors"]
    first, second = result["infoboxes"]
    assert first["부피"] == "9.9 L" and second["부피"] == "15.4 L"
    assert "PCIe 슬롯" not in first and second["PCIe 슬롯"] == "4 슬롯"
    assert result["normalized_record"]["fields"] == {}


def test_color_skus_stay_skus_and_never_become_revisions():
    record = example_record("case")
    record["skus"] = [
        {"sku": "EX-BLACK", "color": "Black", "source_ids": ["s1"]},
        {"sku": "EX-WHITE", "color": "White", "source_ids": ["s1"]},
    ]
    result = normalize_record(record)
    assert result["ok"], result["errors"]
    assert len(result["infoboxes"]) == 1 and "버전" not in result["infobox_fields"]
    # A SKU that names a hardware revision the record does not have is refused.
    revised = two_revisions()
    revised["skus"] = [{"sku": "EX-C", "hardware_revision": "Rev. C", "source_ids": ["s0"]}]
    assert ("unknown_sku_revision", "$.skus[0].hardware_revision") in codes(
        normalize_record(revised)
    )
    revised["skus"][0]["hardware_revision"] = "rev.a"
    assert normalize_record(revised)["ok"]


def test_a_source_for_one_revision_backs_only_that_revisions_own_facts():
    wrong = two_revisions()
    wrong["revisions"][1]["fields"]["pcie_slots"]["source_ids"] = ["a"]
    assert ("revision_conflict", "$.revisions[1].fields.pcie_slots") in codes(
        normalize_record(wrong)
    )
    common = two_revisions()
    common["fields"]["volume"]["source_ids"] = ["a"]
    assert ("revision_conflict", "$.fields.volume") in codes(normalize_record(common))


def mutated(mutate):
    record = two_revisions()
    mutate(record)
    return record


def test_ambiguous_revisions_are_refused():
    def problems(mutate):
        return codes(normalize_record(mutated(mutate)))

    def same_name(record):
        record["revisions"][1]["name"] = "rev. a"

    def same_hardware(record):
        record["revisions"][1]["hardware_revision"] = "REV.A"

    def in_common(record):
        record["fields"]["pcie_slots"] = slots(2, "s0")

    def blank(record):
        record["revisions"][1]["hardware_revision"] = "-"

    assert ("duplicate_revision", "$.revisions[1]") in problems(same_name)
    assert ("duplicate_revision", "$.revisions[1]") in problems(same_hardware)
    assert ("revision_field_in_common", "$.revisions[0].fields.pcie_slots") in problems(in_common)
    assert ("bad_value", "$.revisions[1].hardware_revision") in problems(blank)
    # A revision is a hardware revision: it needs one, and has no variant of its own.
    for mutate in (
        lambda r: r["revisions"][0].pop("hardware_revision"),
        lambda r: r["revisions"][0].update(hardware_revision=""),
        lambda r: r["revisions"][0].update(variant="Black"),
    ):
        assert not normalize_record(mutated(mutate))["ok"]


def test_generation_is_deterministic_whatever_order_the_input_is_in():
    record = two_revisions()
    shuffled = deepcopy(record)
    shuffled["fields"] = dict(reversed(list(record["fields"].items())))
    shuffled["sources"] = list(record["sources"])
    once, again = normalize_record(record), normalize_record(deepcopy(record))
    assert json.dumps(once["infoboxes"]) == json.dumps(again["infoboxes"])
    assert once["infoboxes"] == normalize_record(shuffled)["infoboxes"]

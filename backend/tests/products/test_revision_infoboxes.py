"""One model page, several hardware revisions, one complete infobox per revision."""

import json
from contextlib import suppress
from copy import deepcopy
from itertools import count

import mwparserfromhell
import pytest

from app.audit.checks import CHECKS, NotApplicable, NotChecked, inspect
from app.core.hashing import spaced_digest
from app.dataset import dataset
from app.documents import pipeline
from app.integrations.mediawiki.revisions import PageSnapshot
from app.products.contract import example_record
from app.products.linking import page_infobox_hash, revision_document_errors
from app.products.match import score_candidate
from app.products.projection import PARAMETER, load_projection
from app.products.record import infobox_hash, normalize_record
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
from app.products.wiki_record import embedded_product_id, read
from app.wikitext import render_check
from app.wikitext.wikitext import generate_wikitext
from tests.support.draft_publication import PRINCIPAL
from tests.support.web_documents import USER_DATA, _projection, submit, validate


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


def test_every_product_box_on_the_page_counts_whatever_category_is_asked_about():
    text = box(label="Rev. A") + box(label="Rev. B") + "{{PSU|이름=Unrelated PSU}}"
    assert page_boxes(text).kind is BoxKind.INVALID
    assert BoxProblem.UNRELATED in page_boxes(text).problems


def test_an_empty_duplicate_parameter_never_hides_an_earlier_value():
    text = box(extra="|부피=9.95 L\n|부피=\n")
    assert page_boxes(text).first.filled()["부피"] == "9.95 L"
    observed = read(snapshot_of(text), {"category": "case"})
    assert observed["infobox_fields"]["부피"] == "9.95 L"
    assert observed["record"]["fields"]["volume"]["value"] == 9.95
    labeled = box(label="Rev. A", extra="|버전=\n")
    assert page_boxes(labeled).first.label == "Rev. A"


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
    assert revision_key("Rev. A") == revision_key("rev.a") == revision_key("A") == "a"
    assert revision_id("case:example:model", "Rev. A") == "case:example:model@a"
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


def test_a_fact_the_schema_does_not_know_stays_out_of_the_views():
    record = {
        "product_id": "case:example:model",
        "category": "case",
        "fields": {"mystery": {"value": "x", "source_ids": ["b"]}},
        "configurations": [],
        "revisions": [
            {
                "name": "Rev. A",
                "hardware_revision": "A",
                # Unchecked: nothing proves source b, for Rev. B, applies to Rev. A.
                "fields": {"oddity": {"value": "y", "source_ids": ["b"]}},
            }
        ],
    }
    assert "oddity" not in revision_views(record)[0]["fields"]
    assert "mystery" not in revision_views(record)[0]["fields"]
    assert "mystery" not in common_view(record)["fields"]
    assert revision_views(record)[0]["source_ids"] == []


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
        {
            "name": label,
            "hardware_revision": label,
            "fields": {"pcie_slots": slots(count, source_id)},
            "configurations": [],
        }
        for label, count, source_id in (("Rev. A", 2, "a"), ("Rev. B", 3, "b"))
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
    result = normalize_record(two_revisions(), revision_infoboxes=True)
    assert result["ok"], result["errors"]
    first, second = result["infoboxes"]
    assert result["infobox_fields"] == first
    # An older page's one infobox shows only the common facts, as it always did.
    older = normalize_record(two_revisions())["infobox_fields"]
    assert "버전" not in older and "PCIe 슬롯" not in older
    for box_, label, shown in ((first, "Rev. A", "2 슬롯"), (second, "Rev. B", "3 슬롯")):
        assert box_["이름"] == "Example Example Model" and box_["제조사"] == "Example"
        assert box_["버전"] == label and box_["PCIe 슬롯"] == shown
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


def different_revisions():
    """Rev. A and Rev. B with nothing in common: each its own volume, only Rev. B slots."""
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
    return record


def configured_revisions():
    """Each revision's own GPU clearance in the base build, beside a power supply length no
    row shows that every revision shares, and a 해당 없음 every infobox shows.
    """
    record = two_revisions()
    record["fields"]["radiator_support"] = {"state": "not_applicable", "source_ids": ["s0"]}
    length = {"value": 160, "unit": "mm", "source_ids": ["s0"]}
    record["configurations"] = [{"name": "전체", "condition": "", "psu_max_length": length}]
    for revision, gpu, source_id in zip(record["revisions"], (330, 300), ("a", "b"), strict=True):
        revision["configurations"] = [
            {
                "name": "기본",
                "condition": "측판 장착",
                "gpu_max_length": {"value": gpu, "unit": "mm", "source_ids": [source_id]},
            }
        ]
    return record


def cpu_revisions():
    """A CPU sold as Rev. A and Rev. B on one socket, each with its own cores and threads."""
    record = example_record("cpu")
    record["fields"] = {"socket": {"value": "LGA1700", "source_ids": ["s0"]}}
    record["sources"] = [source("s0"), source("a", "Rev. A"), source("b", "Rev. B")]
    record["revisions"] = [
        {
            "name": label,
            "hardware_revision": label,
            "fields": {
                "cores": {"value": cores, "source_ids": [source_id]},
                "threads": {"value": threads, "source_ids": [source_id]},
            },
            "configurations": [],
        }
        for label, cores, threads, source_id in (("Rev. A", 6, 12, "a"), ("Rev. B", 8, 16, "b"))
    ]
    return record


def test_very_different_revisions_share_nothing():
    record = different_revisions()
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
        normalize_record(revised, revision_infoboxes=True)
    )
    revised["skus"][0]["hardware_revision"] = "rev.a"
    assert normalize_record(revised, revision_infoboxes=True)["ok"]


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
        return codes(normalize_record(mutated(mutate), revision_infoboxes=True))

    def same_name(record):
        record["revisions"][1]["name"] = "rev. a"

    def same_hardware(record):
        record["revisions"][1]["hardware_revision"] = "REV.A"

    def in_common(record):
        record["fields"]["pcie_slots"] = slots(2, "s0")

    def blank(record):
        record["revisions"][1]["hardware_revision"] = "-"

    def same_label(record):
        # The page could not tell these infoboxes apart: Rev. A and A are one 버전.
        record["revisions"][1]["name"] = "A"

    assert ("duplicate_revision", "$.revisions[1]") in problems(same_name)
    assert ("duplicate_revision", "$.revisions[1]") in problems(same_hardware)
    assert ("duplicate_revision", "$.revisions[1]") in problems(same_label)
    assert ("revision_field_in_common", "$.revisions[0].fields.pcie_slots") in problems(in_common)
    assert ("bad_value", "$.revisions[1].hardware_revision") in problems(blank)
    # A revision is a hardware revision and has no variant of its own.
    black = mutated(lambda r: r["revisions"][0].update(variant="Black"))
    assert ("bad_value", "$.revisions[0].variant") in codes(
        normalize_record(black, revision_infoboxes=True)
    )
    # An older page with one infobox is held only to the rules it was written under.
    for older in (black, mutated(in_common)):
        assert normalize_record(older)["ok"], normalize_record(older)["errors"]


def test_a_revision_written_without_a_hardware_revision_is_named_by_its_name():
    def nameless(record):
        record["revisions"][0].pop("hardware_revision")
        record["revisions"][1]["hardware_revision"] = None

    result = normalize_record(mutated(nameless))
    assert result["ok"], result["errors"]
    # What the record says is kept as written.
    assert "hardware_revision" not in result["normalized_record"]["revisions"][0]
    assert [box["버전"] for box in result["infoboxes"]] == ["Rev. A", "Rev. B"]
    data = load_projection(result["infoboxes"][0][PARAMETER])
    assert [entry["hardware_revision"] for entry in data["infoboxes"]] == ["Rev. A", "Rev. B"]
    # The source for Rev. A still backs only the revision its name names.
    wrong = mutated(nameless)
    wrong["revisions"][1]["fields"]["pcie_slots"]["source_ids"] = ["a"]
    assert ("revision_conflict", "$.revisions[1].fields.pcie_slots") in codes(
        normalize_record(wrong)
    )


def ram_revisions():
    """A RAM kit with one SKU for every revision and one SKU each revision alone has."""
    record = example_record("ram")
    record["fields"] = {}
    record["revisions"] = [
        {"name": "Rev. A", "hardware_revision": "A", "fields": {}, "configurations": []},
        {"name": "Rev. B", "hardware_revision": "B", "fields": {}, "configurations": []},
    ]

    def sku(name, capacity, revision=None):
        row = {"sku": name, "capacity_gb": capacity, "source_ids": ["s1"]}
        return {**row, "hardware_revision": revision} if revision else row

    record["skus"] = [sku("EX-16", 16), sku("EX-32A", 32, "A"), sku("EX-48B", 48, "rev. b")]
    return record


def test_a_revision_box_lists_only_its_own_and_every_revisions_skus():
    result = normalize_record(ram_revisions())
    assert result["ok"], result["errors"]
    first, second = result["infoboxes"]
    assert [row["sku"] for row in json.loads(first["SKU 사양"])] == ["EX-16", "EX-32A"]
    assert [row["sku"] for row in json.loads(second["SKU 사양"])] == ["EX-16", "EX-48B"]
    assert first["용량"] == "16 / 32 GB" and second["용량"] == "16 / 48 GB"


def test_generation_is_deterministic_whatever_order_the_input_is_in():
    record = two_revisions()
    shuffled = deepcopy(record)
    shuffled["fields"] = dict(reversed(list(record["fields"].items())))
    shuffled["sources"] = list(record["sources"])
    once, again = normalize_record(record), normalize_record(deepcopy(record))
    assert json.dumps(once["infoboxes"]) == json.dumps(again["infoboxes"])
    assert once["infoboxes"] == normalize_record(shuffled)["infoboxes"]
    # Neither does the order of a revision's keys or of its facts.
    reordered = deepcopy(record)
    for revision in reordered["revisions"]:
        revision["fields"]["volume_method"] = {"value": "manufacturer_stated"}
        revision["fields"] = dict(reversed(list(revision["fields"].items())))
        items = list(revision.items())
        revision.clear()
        revision.update(reversed(items))
    for revision in record["revisions"]:
        revision["fields"]["volume_method"] = {"value": "manufacturer_stated"}
    del record["fields"]["volume_method"], reordered["fields"]["volume_method"]
    assert json.dumps(normalize_record(reordered)["infoboxes"]) == json.dumps(
        normalize_record(record)["infoboxes"]
    )
    # Nor the order of the keys inside one fact, of a revision or of the whole model.
    inner = deepcopy(record)
    for fact in (inner["revisions"][0]["fields"]["pcie_slots"], inner["fields"]["volume"]):
        items = list(fact.items())
        fact.clear()
        fact.update(reversed(items))
    assert json.dumps(normalize_record(inner)["infoboxes"]) == json.dumps(
        normalize_record(record)["infoboxes"]
    )


# ─── a page: write, validate, read ─────────────────────────────────────────

CASE = {"category": "case", "manufacturer": "Example", "model": "Example Case"}
TITLE = "Example Example Case"
BODY = "== 개요 ==\n소형 케이스이다.\n== 각주 ==\n<references />"
DOCUMENT = {
    "source_id": "u0",
    "kind": "user_provided",
    "evidence": "사용자가 제공한 모델과 사양",
    "targets": ["document"],
}


def user_source(source_id, *targets, revision=None, model=CASE["model"]):
    found = {
        "source_id": source_id,
        "kind": "user_provided",
        "evidence": f"사용자가 제공한 {source_id} 자료",
        "targets": list(targets),
    }
    if revision:
        found["applies_to"] = {"model": model, "hardware_revision": revision}
    return found


def infobox(label, **rows):
    version = f"|버전={label}\n" if label else ""
    body = "".join(f"|{name}={value}\n" for name, value in rows.items())
    return f"{{{{Case\n|이름={TITLE}\n{version}|제조사=Example\n{body}}}}}\n"


_runs = count()


def check(wiki, text, sources=None, *, title=TITLE, product=CASE, edit_policy="preserve"):
    """Validate a candidate against the page as it stands; each call prepares afresh."""
    prepared = pipeline.prepare(
        PRINCIPAL,
        {},
        title,
        f"run-{next(_runs)}",
        "publish",
        product=product,
        edit_policy=edit_policy,
    )
    return validate(prepared, text, sources=sources)


def projection_of(checked):
    return _projection(checked["wikitext"])


def test_two_revisions_validate_into_one_record_with_common_facts_stored_once(wiki):
    text = (
        infobox("Rev. A", 부피="9.95 L", **{"PCIe 슬롯": "2 슬롯"})
        + infobox("Rev. B", 부피="9.95 L", **{"PCIe 슬롯": "3 슬롯"})
        + BODY
    )
    checked = check(wiki, text)
    assert checked["ready"], checked["errors"] + checked["questions"]
    data = projection_of(checked)
    assert set(data["fields"]) == {"volume"}
    assert [(r["name"], r["hardware_revision"]) for r in data["revisions"]] == [
        ("Rev. A", "A"),
        ("Rev. B", "B"),
    ]
    assert [r["fields"]["pcie_slots"]["value"] for r in data["revisions"]] == [2, 3]
    boxes = page_boxes(checked["wikitext"])
    assert boxes.kind is BoxKind.REVISIONS
    first, second = boxes.boxes
    assert PARAMETER in first.params and PARAMETER not in second.params
    assert [b.params["PCIe 슬롯"] for b in boxes.boxes] == ["2 슬롯", "3 슬롯"]
    assert checked["product_id"] == "case:example:examplecase"


def revision_text():
    return (
        infobox("Rev. A", 부피="9.95 L", **{"PCIe 슬롯": "2 슬롯"})
        + infobox("Rev. B", 부피="9.95 L", **{"PCIe 슬롯": "3 슬롯"})
        + BODY
    )


def codes_of(checked, kind="errors"):
    return [item["code"] for item in checked[kind]]


def test_a_source_target_can_name_one_revisions_infobox(wiki):
    sources = [
        DOCUMENT,
        user_source("a1", "infobox:PCIe 슬롯@Rev. A", revision="Rev. A"),
        user_source("b1", "infobox:PCIe 슬롯@rev.b", revision="Rev. B"),
    ]
    checked = check(wiki, revision_text(), sources)
    assert checked["ready"], checked["errors"] + checked["questions"]
    a, b = projection_of(checked)["revisions"]
    assert a["fields"]["pcie_slots"]["source_ids"] == ["u0", "a1"]
    assert b["fields"]["pcie_slots"]["source_ids"] == ["u0", "b1"]
    # The common volume cites only what covers every revision.
    assert projection_of(checked)["fields"]["volume"]["source_ids"] == ["u0"]


def test_a_source_for_one_revision_cannot_back_another_revision_or_a_common_fact(wiki):
    other = [DOCUMENT, user_source("a1", "infobox:PCIe 슬롯@Rev. B", revision="Rev. A")]
    checked = check(wiki, revision_text(), other)
    assert not checked["ready"] and "revision_conflict" in codes_of(checked, "questions")
    common = [user_source("a1", "infobox:부피", revision="Rev. A"), DOCUMENT]
    checked = check(wiki, revision_text(), common)
    assert not checked["ready"] and "revision_conflict" in codes_of(checked, "questions")


def test_one_revision_alone_keeps_every_fact_on_that_revision(wiki):
    alone = infobox("Rev. A", 부피="9.95 L", **{"PCIe 슬롯": "2 슬롯"}) + BODY
    sources = [DOCUMENT, user_source("a1", "infobox:PCIe 슬롯@Rev. A", revision="Rev. A")]
    checked = check(wiki, alone, sources)
    assert checked["ready"], checked["errors"] + checked["questions"]
    data = projection_of(checked)
    assert data["fields"] == {}
    assert set(data["revisions"][0]["fields"]) == {"volume", "pcie_slots"}
    wiki.pages[TITLE] = snapshot_of(checked["wikitext"])
    observed = read(snapshot_of(checked["wikitext"]), {"category": "case"})
    assert observed["projection_valid"] and observed["record"]["fields"] == {}
    # A second revision added later inherits none of the first one's facts; the edit changes
    # the infoboxes, so it cites every row again.
    grown_text = checked["wikitext"].replace(BODY, infobox("Rev. B") + BODY)
    grown = check(wiki, grown_text, sources)
    assert grown["ready"], grown["errors"] + grown["questions"]
    a, b = projection_of(grown)["revisions"]
    assert projection_of(grown)["fields"] == {} and b["fields"] == {}
    assert a["fields"]["pcie_slots"]["source_ids"] == ["u0", "a1"]


def test_a_fact_citing_one_revisions_source_is_never_common():
    scoped = {"value": 9.95, "source_ids": ["a1"]}
    common, per_box = split_common([{"volume": scoped}, {"volume": scoped}], {"a1"})
    assert common == {} and per_box == [{"volume": scoped}, {"volume": scoped}]


def test_unrelated_products_on_one_page_are_still_a_question(wiki):
    psu = "{{PSU\n|이름=Example PSU\n|버전=Rev. B\n|제조사=Example\n}}\n"
    checked = check(wiki, infobox("Rev. A", 부피="9.95 L") + psu + BODY)
    assert not checked["ready"]
    assert codes_of(checked, "questions") == ["ambiguous_product_infobox"]
    other_name = infobox("Rev. B").replace(TITLE, "Example Other Case")
    checked = check(wiki, infobox("Rev. A") + other_name + BODY)
    assert codes_of(checked, "questions") == ["ambiguous_product_infobox"]


def test_a_page_of_several_infoboxes_must_follow_the_revision_rules(wiki):
    def errors(text):
        checked = check(wiki, text)
        assert not checked["ready"] and not checked["questions"], checked
        return codes_of(checked)

    assert errors(infobox("", 부피="9.95 L") + infobox("Rev. B") + BODY) == [
        "revision_label_required"
    ]
    assert errors(infobox("Rev. A") + infobox("rev.a") + BODY) == ["duplicate_revision"]
    # A Rev. prefix does not make a different revision.
    assert errors(infobox("Rev. A") + infobox("A") + BODY) == ["duplicate_revision"]
    projected = infobox("Rev. B", **{"정규화 사양": "<nowiki>{}</nowiki>"})
    assert errors(infobox("Rev. A") + projected + BODY) == ["projection_outside_first_infobox"]


def test_a_problem_in_one_infobox_is_reported_for_that_revision(wiki):
    text = (
        infobox("Rev. A", 부피="9.95 L", **{"PCIe 슬롯": "2 슬롯"})
        + infobox("Rev. B", 부피="9.95 L", **{"PCIe 슬롯": "많음"})
        + BODY
    )
    checked = check(wiki, text)
    assert not checked["ready"]
    assert [(e["code"], e["field"]) for e in checked["errors"]] == [
        ("unparsed_infobox_value", "PCIe 슬롯@Rev. B")
    ]
    marked = infobox("Rev. B", **{"<!-- 메모 -->부피": "9.95 L"})
    refused = check(wiki, infobox("Rev. A") + marked + BODY)
    assert "infobox_parameter_name_markup" in codes_of(refused)
    # Without a product identity the page still asks for one.
    asked = check(wiki, revision_text(), product=None)
    assert "product_identity_required" in codes_of(asked, "questions")


def test_sku_rows_that_only_some_infobox_shows_belong_to_its_revision(wiki):
    ram = {"category": "ram", "manufacturer": "Example", "model": "Example RAM"}

    def box(label, rows):
        sku = json.dumps(rows, separators=(",", ":"))
        return (
            f"{{{{DRAM\n|이름=Example Example RAM\n|버전={label}\n|제조사=Example\n"
            f"|SKU 사양={sku}\n}}}}\n"
        )

    kit16 = [{"sku": "EX-16", "capacity_gb": 16}]
    kit32 = [{"sku": "EX-32", "capacity_gb": 32}]
    same = check(
        wiki,
        box("Rev. A", kit16) + box("Rev. B", kit16) + BODY,
        title="Example Example RAM",
        product=ram,
    )
    assert same["ready"], same["errors"] + same["questions"]
    assert [s["sku"] for s in projection_of(same)["skus"]] == ["EX-16"]
    assert "hardware_revision" not in projection_of(same)["skus"][0]
    split = check(
        wiki,
        box("Rev. A", kit16) + box("Rev. B", kit32) + BODY,
        title="Example Example RAM",
        product=ram,
    )
    assert split["ready"], split["errors"] + split["questions"]
    assert [(s["sku"], s["hardware_revision"]) for s in projection_of(split)["skus"]] == [
        ("EX-16", "A"),
        ("EX-32", "B"),
    ]


def snapshot_of(text, revision=42, title=TITLE):
    return PageSnapshot(title, True, revision, "t", text, "https://wiki.test/page")


def published(wiki, text=None, sources=None):
    """A validated two-revision page as it stands on the wiki."""
    checked = check(wiki, text or revision_text(), sources)
    assert checked["ready"], checked["errors"] + checked["questions"]
    wiki.pages[TITLE] = snapshot_of(checked["wikitext"])
    return checked["wikitext"]


def test_validating_the_same_page_twice_gives_the_same_bytes(wiki):
    first = check(wiki, revision_text())["wikitext"]
    shuffled = (
        infobox("Rev. A", **{"PCIe 슬롯": "2 슬롯", "부피": "9.95 L"})
        + infobox("Rev. B", **{"PCIe 슬롯": "3 슬롯", "부피": "9.95 L"})
        + BODY
    )
    assert check(wiki, revision_text())["wikitext"] == first
    assert check(wiki, shuffled)["wikitext"] == first


def hidden_config():
    """A configuration no infobox row shows: the longest power supply, for the base build."""
    length = {"value": 160, "unit": "mm", "source_ids": ["u1"]}
    return {"name": "기본", "condition": "", "psu_max_length": length}


def test_an_edit_keeps_the_body_and_each_revisions_hidden_facts(wiki):
    hidden = hidden_config()
    existing = with_projection(
        published(wiki), lambda data: data["revisions"][0]["configurations"].append(hidden)
    )
    wiki.pages[TITLE] = snapshot_of(existing)
    # The edit keeps the embedded projection: the hidden fact survives for its revision only.
    edited = existing.replace("소형 케이스이다.", "작은 케이스이다.")
    kept = check(wiki, edited)
    assert kept["ready"], kept["errors"] + kept["questions"]
    revisions = projection_of(kept)["revisions"]
    assert revisions[0]["configurations"] == [hidden] and revisions[1]["configurations"] == []
    assert "작은 케이스이다." in kept["wikitext"] and "<references />" in kept["wikitext"]
    # An edit that rewrites the infoboxes without the projection still keeps what no row shows.
    rewritten = revision_text().replace("소형 케이스이다.", "작은 케이스이다.")
    again = check(wiki, rewritten)
    assert again["ready"], again["errors"] + again["questions"]
    revisions = projection_of(again)["revisions"]
    assert revisions[0]["configurations"] == [hidden] and revisions[1]["configurations"] == []
    assert projection_of(again)["configurations"] == []


def test_an_edit_may_not_drop_a_revision_unless_it_replaces_the_page(wiki):
    published(wiki)
    only_a = infobox("Rev. A", 부피="9.95 L", **{"PCIe 슬롯": "2 슬롯"}) + BODY
    refused = check(wiki, only_a)
    assert not refused["ready"] and codes_of(refused) == ["revision_infobox_removed"]
    one_box = infobox("", 부피="9.95 L") + BODY
    assert codes_of(check(wiki, one_box)) == ["revision_infobox_removed"]
    removed = check(wiki, only_a, edit_policy="replace")
    assert removed["ready"], removed["errors"] + removed["questions"]


def test_an_edit_keeps_references_categories_and_a_changed_row_only_changes_that_revision(wiki):
    body = BODY.replace("소형 케이스이다.", "소형 케이스이다.<ref>제조사 안내</ref>\n[[분류:Case]]")
    existing = published(wiki, revision_text().replace(BODY, body))
    edited = existing.replace("|PCIe 슬롯=3 슬롯", "|PCIe 슬롯=4 슬롯")
    checked = check(wiki, edited)
    assert checked["ready"], checked["errors"] + checked["questions"]
    a, b = projection_of(checked)["revisions"]
    assert a["fields"]["pcie_slots"]["value"] == 2 and b["fields"]["pcie_slots"]["value"] == 4
    assert projection_of(checked)["fields"]["volume"]["value"] == 9.95
    dropped = check(wiki, edited.replace("<ref>제조사 안내</ref>", ""))
    assert any(e.get("kind") == "ref" for e in dropped["errors"])


def with_projection(text, change):
    """The page with its embedded projection changed by `change`; the display hashes stay."""
    data = _projection(text)
    change(data)
    code = mwparserfromhell.parse(text)
    code.filter_templates(recursive=False)[0].add(
        PARAMETER, "<nowiki>" + json.dumps(data, ensure_ascii=False) + "</nowiki>"
    )
    return str(code)


def scoped_sources():
    """A source for each revision's PCIe row and for each revision's volume."""
    return [
        DOCUMENT,
        user_source("a1", "infobox:PCIe 슬롯@Rev. A", revision="Rev. A"),
        user_source("b1", "infobox:PCIe 슬롯@Rev. B", revision="Rev. B"),
        user_source("va", "infobox:부피@Rev. A", revision="Rev. A"),
        user_source("vb", "infobox:부피@Rev. B", revision="Rev. B"),
    ]


def test_editing_one_infobox_cites_every_row_again(wiki):
    existing = published(wiki, sources=scoped_sources())
    data = _projection(existing)
    assert "volume" not in data["fields"]
    changed = existing.replace("|PCIe 슬롯=3 슬롯", "|PCIe 슬롯=4 슬롯")
    # No row keeps the sources it had: a source for one row names that row.
    unsourced = check(wiki, changed, [user_source("s1", "section:개요")])
    assert sorted(e["field"] for e in unsourced["errors"]) == [
        "infobox:PCIe 슬롯@Rev. A",
        "infobox:PCIe 슬롯@Rev. B",
        "infobox:부피",
    ]
    edited = check(wiki, changed, scoped_sources())
    assert edited["ready"], edited["errors"] + edited["questions"]
    a, b = projection_of(edited)["revisions"]
    assert a["fields"]["volume"]["source_ids"] == ["u0", "va"]
    assert b["fields"]["volume"]["source_ids"] == ["u0", "vb"]
    assert a["fields"]["pcie_slots"]["source_ids"] == ["u0", "a1"]
    assert b["fields"]["pcie_slots"]["value"] == 4
    assert "volume" not in projection_of(edited)["fields"]


def test_a_new_source_for_one_revisions_row_is_kept_on_an_unchanged_page(wiki):
    existing = published(wiki)
    sources = [*USER_DATA, user_source("n1", "infobox:부피@Rev. A", revision="Rev. A")]
    checked = check(wiki, existing, sources)
    assert checked["ready"], checked["errors"] + checked["questions"]
    a, b = projection_of(checked)["revisions"]
    assert "n1" in a["fields"]["volume"]["source_ids"]
    assert "n1" not in b["fields"]["volume"]["source_ids"]
    assert "volume" not in projection_of(checked)["fields"]


def test_hidden_facts_follow_the_hardware_revision_the_wiki_stores(wiki):
    hidden = hidden_config()
    existing = with_projection(
        published(wiki), lambda data: data["revisions"][0]["configurations"].append(hidden)
    )
    wiki.pages[TITLE] = snapshot_of(existing)

    def swap(data):
        # The candidate's own projection binds Rev. A to hardware revision B and Rev. B to A.
        for item in (*data["revisions"], *data["infoboxes"]):
            item["hardware_revision"] = {"A": "B", "B": "A"}[item["hardware_revision"]]
        data["revisions"][0]["configurations"] = []

    # The compared wiki revision, not the candidate's own JSON, says which box is which.
    checked = check(wiki, with_projection(existing, swap))
    assert checked["ready"], checked["errors"] + checked["questions"]
    revisions = {r["hardware_revision"]: r for r in projection_of(checked)["revisions"]}
    assert revisions["A"]["name"] == "Rev. A" and revisions["B"]["name"] == "Rev. B"
    assert revisions["A"]["configurations"] == [hidden]
    assert revisions["B"]["configurations"] == []


def test_a_retained_conflict_stays_with_its_revision_when_the_infoboxes_are_reordered(wiki):
    conflict = {
        "field": "revisions[1].fields.release_date",
        "source_ids": ["u1"],
        "details": "출시일이 자료마다 다름",
        "severity": "optional",
    }
    existing = with_projection(
        published(wiki), lambda data: data.setdefault("source_conflicts", []).append(conflict)
    )
    wiki.pages[TITLE] = snapshot_of(existing)
    reordered = (
        infobox("Rev. B", 부피="9.95 L", **{"PCIe 슬롯": "3 슬롯"})
        + infobox("Rev. A", 부피="9.95 L", **{"PCIe 슬롯": "2 슬롯"})
        + BODY
    )
    checked = check(wiki, reordered)
    assert checked["ready"], checked["errors"] + checked["questions"]
    data = projection_of(checked)
    assert [r["name"] for r in data["revisions"]] == ["Rev. B", "Rev. A"]
    assert [c["field"] for c in data["source_conflicts"]] == ["revisions[0].fields.release_date"]


def test_an_sku_row_must_belong_to_the_revision_of_its_infobox(wiki):
    ram = {"category": "ram", "manufacturer": "Example", "model": "Example RAM"}

    def box(label, rows):
        sku = json.dumps(rows, separators=(",", ":"))
        return (
            f"{{{{DRAM\n|이름=Example Example RAM\n|버전={label}\n|제조사=Example\n"
            f"|SKU 사양={sku}\n}}}}\n"
        )

    stray = [{"sku": "EX-32", "capacity_gb": 32, "hardware_revision": "B"}]
    checked = check(
        wiki,
        box("Rev. A", stray) + box("Rev. B", [{"sku": "EX-16", "capacity_gb": 16}]) + BODY,
        title="Example Example RAM",
        product=ram,
    )
    assert not checked["ready"]
    assert [(e["code"], e["field"]) for e in checked["errors"]] == [
        ("sku_revision_mismatch", "SKU 사양@Rev. A")
    ]


def test_a_hidden_revision_configuration_survives_an_edit_to_another_infobox(wiki):
    length = {"value": 160, "unit": "mm", "source_ids": ["u1"]}
    hidden = {"name": "기본", "condition": "", "psu_max_length": length}
    existing = with_projection(
        published(wiki), lambda data: data["revisions"][0]["configurations"].append(hidden)
    )
    wiki.pages[TITLE] = snapshot_of(existing)
    edited = check(wiki, existing.replace("|PCIe 슬롯=3 슬롯", "|PCIe 슬롯=4 슬롯"))
    assert edited["ready"], edited["errors"] + edited["questions"]
    a, b = projection_of(edited)["revisions"]
    assert a["configurations"] == [hidden] and b["configurations"] == []


def test_a_sources_published_evidence_shows_only_the_infoboxes_it_reaches(wiki):
    only_a = user_source("a1", "infobox:PCIe 슬롯@Rev. A", revision="Rev. A")
    checked = check(wiki, revision_text(), [DOCUMENT, only_a])
    assert checked["ready"], checked["errors"] + checked["questions"]
    evidence = {s["source_id"]: s["evidence"] for s in projection_of(checked)["sources"]}
    assert "PCIe 슬롯@Rev. A: 2 슬롯" in evidence["a1"] and "@Rev. B" not in evidence["a1"]
    assert "@Rev. A" in evidence["u0"] and "@Rev. B" in evidence["u0"]


# ─── reading a page that already exists ────────────────────────────────────


def test_every_infobox_of_an_existing_page_is_read_and_none_is_the_whole_page(wiki):
    existing = published(wiki)
    observed = read(snapshot_of(existing), {"category": "case"})
    assert observed["projection_valid"]
    record = observed["record"]
    assert set(record["fields"]) == {"volume"}
    assert [(r["name"], r["hardware_revision"]) for r in record["revisions"]] == [
        ("Rev. A", "A"),
        ("Rev. B", "B"),
    ]
    assert [r["fields"]["pcie_slots"]["value"] for r in record["revisions"]] == [2, 3]
    assert [i["revision_id"] for i in observed["infoboxes"]] == [
        "case:example:examplecase@a",
        "case:example:examplecase@b",
    ]
    assert all(i["display_valid"] for i in observed["infoboxes"])
    assert [v["fields"]["pcie_slots"]["scope"] for v in observed["revision_views"]] == [
        "revision",
        "revision",
    ]
    assert observed["revision_views"][1]["fields"]["volume"]["scope"] == "common"
    # A page that stores its Product ID gives one ID for every infobox.
    data = _projection(existing)
    data["identity"]["product_id"] = "case:example:legacy-id"
    code = mwparserfromhell.parse(existing)
    code.filter_templates(recursive=False)[0].add(
        PARAMETER, "<nowiki>" + json.dumps(data, ensure_ascii=False) + "</nowiki>"
    )
    assert embedded_product_id(str(code)) == "case:example:legacy-id"
    assert embedded_product_id(existing) is None
    named = read(snapshot_of(str(code)), {"category": "case"})
    assert named["infoboxes"][1]["revision_id"] == "case:example:legacy-id@b"
    # Editing one revision's row invalidates that infobox only and is read from its row.
    edited = existing.replace("|PCIe 슬롯=3 슬롯", "|PCIe 슬롯=4 슬롯")
    observed = read(snapshot_of(edited), {"category": "case"})
    assert not observed["projection_valid"] and observed["projection_reconciled"]
    assert [i["display_valid"] for i in observed["infoboxes"]] == [True, False]
    assert [r["fields"]["pcie_slots"]["value"] for r in observed["record"]["revisions"]] == [2, 4]
    assert observed["changed_infobox_fields"] == ["PCIe 슬롯"]


def test_a_page_without_a_projection_is_read_from_its_rows_per_revision(wiki):
    observed = read(snapshot_of(revision_text()), {"category": "case"})
    assert not observed["projection_valid"]
    record = observed["record"]
    assert record["fields"]["volume"]["value"] == 9.95
    assert [r["hardware_revision"] for r in record["revisions"]] == ["A", "B"]
    assert [r["fields"]["pcie_slots"]["value"] for r in record["revisions"]] == [2, 3]
    assert embedded_product_id(revision_text()) is None


def test_a_revision_page_publishes_and_reads_back_whole(wiki):
    prepared = pipeline.prepare(PRINCIPAL, {}, TITLE, "publish-run", "publish", product=CASE)
    checked = validate(prepared, revision_text())
    assert checked["ready"], checked["errors"] + checked["questions"]
    posted = submit(prepared, checked, revision_text())
    assert posted["published"], posted
    stored = wiki.snapshot(TITLE)
    assert stored.wikitext == checked["wikitext"]
    observed = read(stored, {"category": "case"})
    assert observed["projection_valid"] and len(observed["infoboxes"]) == 2


def test_the_format_migration_fixes_the_infobox_it_names(wiki):
    from app.cli.infobox_format import migration_plan

    text = revision_text().replace(
        "|부피=9.95 L\n|PCIe 슬롯=3 슬롯", "|부피=9.95L\n|PCIe 슬롯=3 슬롯"
    )
    assert text != revision_text()
    (plan,) = migration_plan([{"title": TITLE, "wikitext": text, "revision_id": 1}], {TITLE: 1})
    assert [c["param"] for c in plan["changes"] if c["status"] == "format_only"] == ["부피@Rev. B"]
    boxes = page_boxes(plan["new_wikitext"]).boxes
    assert [b.params["부피"] for b in boxes] == ["9.95 L", "9.95 L"]


def test_get_wiki_page_reads_every_revision_infobox(wiki, monkeypatch):
    from app.mcp_server import context
    from app.mcp_server.tools import wiki_read

    existing = published(wiki)
    monkeypatch.setattr(wiki_read, "get_page_snapshot", lambda title, **kw: wiki.snapshot(title))
    monkeypatch.setattr(
        context, "_session", lambda *a: context.WikiSession(username="alice", wiki_cookies={})
    )
    from tests.support.policy_drafts import _fn

    result = _fn("get_wiki_page")(TITLE, include_product=True)
    assert result["wikitext"] == existing
    product = result["product"]
    assert product["projection_valid"] and len(product["infoboxes"]) == 2
    assert [r["name"] for r in product["record"]["revisions"]] == ["Rev. A", "Rev. B"]


def test_a_visible_row_is_read_from_its_text_even_when_the_hash_matches(wiki):
    def contradict(data):
        data["revisions"][1]["fields"]["pcie_slots"]["value"] = 9

    observed = read(snapshot_of(with_projection(published(wiki), contradict)), {"category": "case"})
    assert not observed["projection_valid"]
    assert [r["fields"]["pcie_slots"]["value"] for r in observed["record"]["revisions"]] == [2, 3]
    assert observed["changed_infobox_fields"] == ["PCIe 슬롯"]


def test_the_top_level_display_hash_must_describe_the_first_infobox(wiki):
    def stale(data):
        data["display_hash"] = "0" * 64

    observed = read(snapshot_of(with_projection(published(wiki), stale)), {"category": "case"})
    assert not observed["projection_valid"]


def unverifiable(text, label):
    """The page with one infobox's `버전` respelled: still the same revision, but a display
    its projection cannot vouch for.
    """
    return text.replace(f"|버전={label}\n", f"|버전={label.upper()}\n", 1)


def test_a_revision_keeps_its_stored_hardware_revision_when_its_infobox_cannot_be_verified(wiki):
    def rename(data):
        data["revisions"][1]["hardware_revision"] = "B2"
        data["infoboxes"][1]["hardware_revision"] = "B2"

    existing = with_projection(published(wiki), rename)
    assert read(snapshot_of(existing), {"category": "case"})["projection_valid"]
    observed = read(snapshot_of(unverifiable(existing, "Rev. B")), {"category": "case"})
    assert [i["display_valid"] for i in observed["infoboxes"]] == [True, False]
    assert observed["infoboxes"][1]["hardware_revision"] == "B2"
    assert observed["record"]["revisions"][1]["hardware_revision"] == "B2"


def test_a_hidden_common_fact_never_becomes_one_revisions_fact(wiki):
    date = {"value": "2026-01-01", "source_ids": ["u1"]}
    existing = with_projection(
        published(wiki), lambda data: data["fields"].update(release_date=date)
    )
    observed = read(snapshot_of(unverifiable(existing, "Rev. B")), {"category": "case"})
    assert all("release_date" not in r["fields"] for r in observed["record"]["revisions"])


def test_configuration_rows_of_an_unprojected_page_are_read_as_validation_reads_them(wiki):
    text = revision_text().replace(
        "|PCIe 슬롯=3 슬롯", "|PCIe 슬롯=3 슬롯\n|GPU 크기=기본: 길이 330 mm"
    )
    observed = read(snapshot_of(text), {"category": "case"})
    a, b = observed["record"]["revisions"]
    assert a["configurations"] == [] and observed["record"]["configurations"] == []
    assert [c["gpu_max_length"]["value"] for c in b["configurations"]] == [330]


def dram_box(label, rows):
    sku = json.dumps(rows, separators=(",", ":"))
    return (
        f"{{{{DRAM\n|이름=Example Example RAM\n|버전={label}\n|제조사=Example\n"
        f"|SKU 사양={sku}\n}}}}\n"
    )


def test_every_infoboxs_sku_rows_are_read(wiki):
    kit16, kit32 = {"sku": "EX-16", "capacity_gb": 16}, {"sku": "EX-32", "capacity_gb": 32}
    text = dram_box("Rev. A", [kit16]) + dram_box("Rev. B", [kit16, kit32]) + BODY
    observed = read(snapshot_of(text), {"category": "ram"})
    assert observed["record"]["skus"] == [
        {**kit16, "source_ids": []},
        {**kit32, "source_ids": [], "hardware_revision": "B"},
    ]


def test_a_ram_revision_page_reads_back_the_skus_it_was_generated_from(wiki):
    record = ram_revisions()
    normalized = normalize_record(record)
    assert normalized["ok"], normalized["errors"]
    text = generate_wikitext("DRAM", normalized["infoboxes"], BODY)
    product = {"category": "ram", "manufacturer": "Example", "model": "Example Model"}
    checked = check(wiki, text, title="Example Example Model", product=product)
    assert checked["ready"], checked["errors"] + checked["questions"]
    skus = projection_of(checked)["skus"]
    assert [(s["sku"], revision_key(s.get("hardware_revision") or "")) for s in skus] == [
        ("EX-16", ""),
        ("EX-32A", "a"),
        ("EX-48B", "b"),
    ]
    observed = read(snapshot_of(checked["wikitext"]), {"category": "ram"})
    assert observed["projection_valid"]
    assert observed["record"]["skus"] == skus


def test_a_page_with_a_broken_revision_layout_reports_why(wiki):
    observed = read(snapshot_of(infobox("Rev. A") + infobox("") + BODY), {"category": "case"})
    assert observed["infobox_problems"] == ["revision_label_required"]
    assert observed["record"]["fields"] == {} and "infoboxes" not in observed


def test_another_products_infobox_on_a_revision_page_is_reported_not_ignored(wiki):
    existing = published(wiki)
    psu = "{{PSU\n|이름=Example PSU\n|제조사=Example\n|정격 출력=750 W\n}}\n"
    text = existing.replace(BODY, psu + BODY)
    observed = read(snapshot_of(text), {"category": "case"})
    assert not observed["projection_valid"]
    assert "unrelated_product_infoboxes" in observed["infobox_problems"]
    normalized = normalize_record(observed_record(existing))
    problems = revision_document_errors(text, normalized["normalized_record"], normalized)
    assert "unrelated_product_infoboxes" in [p["code"] for p in problems]


def observed_record(text):
    """The Record a valid page holds, as read back."""
    observed = read(snapshot_of(text), {"category": "case"})
    assert observed["projection_valid"], observed
    return {**observed["record"], "product_id": "case:example:examplecase"}


# ─── the audit, product matching and the dataset ───────────────────────────


def audited(text, title=TITLE):
    """Every finding of the page checks, as the audit reports them."""
    page = inspect(
        {
            "page_title": title,
            "page_id": 1,
            "revision_id": 7,
            "revision_timestamp": None,
            "wikitext": text,
            "categories": ["분류:Case"],
            "images": [],
            "extlinks": ["https://example.com/source"],
            "incomplete": [],
        }
    )
    found = []
    for run in CHECKS.values():
        with suppress(NotApplicable, NotChecked):
            found += run(page)
    return found


REVISION_CODES = {
    "REVISION_INFOBOX_INVALID",
    "REVISION_INFOBOXES_MISSING",
    "VERSION_SCOPE_UNCLEAR",
    "PROJECTION_INVALID",
    "PROJECTION_MISSING",
    "NAME_MISMATCH",
    "FIELD_SOURCE_DANGLING",
    "SOURCE_MODEL_MISMATCH",
    "INFOBOX_VALUE_NONSTANDARD",
    "INFOBOX_FORMAT_NORMALIZABLE",
}


def test_the_audit_passes_a_valid_revision_page_and_flags_a_broken_one(wiki):
    existing = published(wiki)
    assert not {i["issue_code"] for i in audited(existing)} & REVISION_CODES
    broken = existing.replace("|버전=Rev. B", "|버전=rev.a")
    assert {i["issue_code"] for i in audited(broken)} >= {"REVISION_INFOBOX_INVALID"}


def test_a_spec_counts_as_filled_when_it_is_common_or_stated_for_every_revision(wiki):
    def core_gaps(text):
        return {i["field"] for i in audited(text) if i["issue_code"] == "MISSING_CORE_SPEC"}

    sizes = {"A": "140 × 300 × 200 mm (W×D×H)", "B": "150 × 300 × 200 mm (W×D×H)"}
    both = infobox("Rev. A", 사이즈=sizes["A"]) + infobox("Rev. B", 사이즈=sizes["B"]) + BODY
    only_a = infobox("Rev. A", 사이즈=sizes["A"]) + infobox("Rev. B") + BODY
    assert "사이즈" not in core_gaps(published(wiki, both))
    assert "사이즈" in core_gaps(published(wiki, only_a))


def test_a_spec_one_infobox_no_longer_shows_is_missing_whatever_the_projection_says(wiki):
    size = "140 × 300 × 200 mm (W×D×H)"
    existing = published(
        wiki, infobox("Rev. A", 사이즈=size) + infobox("Rev. B", 사이즈=size) + BODY
    )
    assert "dimensions" in _projection(existing)["fields"]
    gaps = [
        i["field"]
        for i in audited(existing.replace(f"|사이즈={size}\n}}}}", "}}"))
        if i["issue_code"] == "MISSING_CORE_SPEC"
    ]
    assert "사이즈" in gaps


def test_every_infoboxs_photo_is_checked(wiki, monkeypatch):
    from app.audit import run

    text = infobox("Rev. A", 사진="Good.jpg") + infobox("Rev. B", 사진="Missing.jpg") + BODY
    page = inspect(
        {
            "page_title": TITLE,
            "page_id": 1,
            "revision_id": 7,
            "revision_timestamp": None,
            "wikitext": text,
            "categories": [],
            "images": [],
            "extlinks": [],
            "incomplete": [],
        }
    )
    files = {
        "Good.jpg": {"exists": True, "rights_evidence": {"status": "documented"}},
        "Missing.jpg": {"exists": False, "rights_evidence": {"status": "not_checked"}},
    }
    asked = []
    monkeypatch.setattr(
        run, "read_file_pages", lambda names: asked.extend(names) or {n: files[n] for n in names}
    )
    run._attach_files([page])
    assert sorted(asked) == ["Good.jpg", "Missing.jpg"]
    found = CHECKS["images"](page)
    assert [(i["issue_code"], i["field"]) for i in found] == [
        ("IMAGE_FILE_NOT_FOUND", "Missing.jpg")
    ]


def test_one_infobox_with_revisions_in_its_projection_is_flagged_as_the_older_form(wiki):
    legacy = legacy_page(wiki)
    assert {i["issue_code"]: i["severity"] for i in audited(legacy)}[
        "REVISION_INFOBOXES_MISSING"
    ] == "low"
    assert "VERSION_SCOPE_UNCLEAR" not in {i["issue_code"] for i in audited(legacy)}
    revised = legacy_candidate(wiki, legacy)
    assert revised["ready"], revised["errors"] + revised["questions"]
    assert "revision_infoboxes_missing" in codes_of(revised, "warnings")
    assert [r["name"] for r in projection_of(revised)["revisions"]] == ["V1", "V2"]


def test_an_older_page_whose_revisions_have_only_names_still_takes_a_prose_edit(wiki):
    legacy = legacy_page(wiki, hardware=False)
    revised = legacy_candidate(wiki, legacy)
    assert revised["ready"], revised["errors"] + revised["questions"]
    assert projection_of(revised)["revisions"] == _projection(legacy)["revisions"]
    assert "hardware_revision" not in projection_of(revised)["revisions"][0]


def legacy_page(wiki, *, hardware=True):
    """One common infobox, with the revisions kept in its projection beside version sections.
    Without `hardware`, the revisions name no hardware revision, as older records did.
    """
    checked = check(
        wiki,
        infobox("", 부피="9.95 L") + BODY + "\n== V1 ==\n첫 버전이다.\n== V2 ==\n둘째 버전이다.",
    )
    assert checked["ready"], checked["errors"] + checked["questions"]
    data = projection_of(checked)
    data["revisions"] = [
        {
            "name": name,
            **({"hardware_revision": name} if hardware else {}),
            "fields": {"pcie_slots": {"value": slots, "unit": "슬롯", "source_ids": ["u1"]}},
            "configurations": [],
        }
        for name, slots in (("V1", 2), ("V2", 3))
    ]
    code = mwparserfromhell.parse(checked["wikitext"])
    code.filter_templates(recursive=False)[0].add(
        PARAMETER, "<nowiki>" + json.dumps(data, ensure_ascii=False) + "</nowiki>"
    )
    wiki.pages[TITLE] = snapshot_of(str(code))
    return str(code)


def legacy_candidate(wiki, text):
    return check(wiki, text.replace("소형 케이스이다.", "작은 케이스이다."))


def test_the_audit_checks_each_revisions_own_sources(wiki):
    data = _projection(published(wiki))
    data["revisions"][0]["fields"]["pcie_slots"]["source_ids"] = ["missing"]
    code = mwparserfromhell.parse(published(wiki))
    code.filter_templates(recursive=False)[0].add(
        PARAMETER, "<nowiki>" + json.dumps(data, ensure_ascii=False) + "</nowiki>"
    )
    dangling = [i for i in audited(str(code)) if i["issue_code"] == "FIELD_SOURCE_DANGLING"]
    assert [i["field"] for i in dangling] == ["pcie_slots@Rev. A"]


def test_an_edit_to_any_infobox_changes_the_pages_infobox_hash(wiki):
    existing = published(wiki)
    edited = existing.replace("|PCIe 슬롯=3 슬롯", "|PCIe 슬롯=4 슬롯")
    assert page_infobox_hash(edited, "Case") != page_infobox_hash(existing, "Case")
    single = infobox("", 부피="9.95 L") + BODY
    box = page_boxes(single).first.filled()
    assert page_infobox_hash(single, "Case") == infobox_hash(box)


def test_the_render_check_names_the_revision_whose_value_is_missing():
    preview = {"rendered_html": "<p>Rev. A 9.95 L 2 슬롯 Rev. B 9.95 L</p>"}
    boxes = [
        ("Rev. A", {"부피": "9.95 L", "PCIe 슬롯": "2 슬롯"}),
        ("Rev. B", {"부피": "9.95 L", "PCIe 슬롯": "3 슬롯"}),
    ]
    checked = render_check.check_boxes(preview, boxes)
    assert checked["status"] == "warnings"
    assert checked["missing_values"] == ["PCIe 슬롯@Rev. B"]


def test_a_query_naming_a_hardware_revision_matches_the_model_page_and_reports_its_id(wiki):
    page = {"page_title": TITLE, "wikitext": published(wiki)}
    named = score_candidate(
        page, product_name="Example Example Case Rev. B", manufacturer="Example"
    )
    assert named["exact"] and named["title_identity_match"]
    assert not named["body_identity_conflict"]
    assert named["matched_revision"] == {
        "label": "Rev. B",
        "revision_id": "case:example:examplecase@b",
    }
    assert [r["label"] for r in named["revisions"]] == ["Rev. A", "Rev. B"]
    model = score_candidate(page, product_name="Example Example Case", manufacturer="Example")
    assert model["exact"] and model["matched_revision"] is None
    assert len(model["revisions"]) == 2
    missing = score_candidate(
        page, product_name="Example Example Case Rev. C", manufacturer="Example"
    )
    assert missing is None or not missing["exact"]


def linking_codes(text, record):
    normalized = normalize_record(record)
    assert normalized["ok"], normalized["errors"]
    return [
        (p["code"], p["field"])
        for p in revision_document_errors(text, normalized["normalized_record"], normalized)
    ]


def test_a_linked_page_must_show_every_row_of_each_revisions_infobox():
    record = two_revisions()
    del record["fields"]["volume_method"]
    boxes = normalize_record(record)["infoboxes"]
    text = generate_wikitext("Case", boxes, BODY)
    assert linking_codes(text, record) == []
    missing = text.replace("|PCIe 슬롯=3 슬롯\n", "", 1)
    assert linking_codes(missing, record) == [("revision_infobox_mismatch", "PCIe 슬롯")]


def test_one_infobox_for_a_record_with_revisions_may_show_only_common_rows():
    record = two_revisions()
    del record["fields"]["volume_method"]
    for revision in record["revisions"]:
        revision["fields"]["pcie_slots"] = slots(2, "s0")
    common = normalize_record({**record, "revisions": []})["infobox_fields"]
    text = generate_wikitext("Case", [{**common, "PCIe 슬롯": "2 슬롯"}], BODY)
    assert linking_codes(text, record) == [("mixed_revision_infobox", "PCIe 슬롯")]
    assert linking_codes(generate_wikitext("Case", [common], BODY), record) == []


def test_matching_takes_revisions_only_from_a_valid_revision_page(wiki):
    other = infobox("Rev. B").replace(f"|이름={TITLE}", "|이름=Example Other Case")
    page = {"page_title": TITLE, "wikitext": infobox("Rev. A") + other + BODY}
    named = score_candidate(
        page, product_name="Example Example Case Rev. B", manufacturer="Example"
    )
    # Rev. B is another model's revision: it is not this page's.
    assert named is None or (not named["exact"] and "revisions" not in named)


def test_the_dataset_names_the_revision_of_each_revision_fact():
    record = two_revisions()
    record["product_id"] = "case:example:model"
    dataset.capture("alice", record["product_id"], record, "== 개요 ==\n설명.")
    facts = {f["path"]: f for f in dataset.export_rows("alice")["facts"]}
    assert "revision_id" not in facts["fields.volume"]
    assert facts["revisions.0.fields.pcie_slots"]["revision_id"] == "case:example:model@a"
    assert facts["revisions.1.fields.pcie_slots"]["revision_id"] == "case:example:model@b"


# ─── a page without 버전 reads and validates as it always did ───────────────


def legacy_with(wiki, change):
    """The older one-infobox page with its stored revisions changed by `change`."""
    return with_projection(legacy_page(wiki), change)


def test_an_older_revision_with_a_variant_still_takes_a_prose_edit(wiki):
    def variant(data):
        data["revisions"][0]["variant"] = "Black"

    legacy = legacy_with(wiki, variant)
    wiki.pages[TITLE] = snapshot_of(legacy)
    revised = legacy_candidate(wiki, legacy)
    assert revised["ready"], revised["errors"] + revised["questions"]
    assert projection_of(revised)["revisions"][0]["variant"] == "Black"


def test_an_older_revision_may_restate_a_common_fact(wiki):
    def restate(data):
        data["revisions"][0]["fields"]["volume"] = deepcopy(data["fields"]["volume"])

    legacy = legacy_with(wiki, restate)
    wiki.pages[TITLE] = snapshot_of(legacy)
    revised = legacy_candidate(wiki, legacy)
    assert revised["ready"], revised["errors"] + revised["questions"]
    assert "volume" in projection_of(revised)["revisions"][0]["fields"]


def test_a_template_alias_box_reads_as_main_reads_it():
    observed = read(snapshot_of("{{RAM|이름=Foo|용량=16 GB}}"), {"category": "ram"})
    assert observed["record"]["fields"] == {} and observed["infobox_fields"] == {}


def test_a_linked_ram_page_compares_each_infobox_with_its_own_revision():
    record = ram_revisions()
    boxes = [
        {k: v for k, v in box.items() if k != PARAMETER}
        for box in normalize_record(record)["infoboxes"]
    ]
    reordered = generate_wikitext("DRAM", list(reversed(boxes)), BODY)
    assert linking_codes(reordered, record) == []


def test_one_ram_infobox_for_a_record_with_revisions_lists_every_sku():
    record = ram_revisions()
    common = normalize_record({**record, "revisions": []})["infobox_fields"]
    assert [row["sku"] for row in json.loads(common["SKU 사양"])] == ["EX-16", "EX-32A", "EX-48B"]
    assert linking_codes(generate_wikitext("DRAM", [common], BODY), record) == []


def test_a_linked_revision_page_holds_the_record_to_the_revision_rules():
    record = two_revisions()
    del record["fields"]["volume_method"]
    text = generate_wikitext("Case", normalize_record(record)["infoboxes"], BODY)
    record["revisions"][0]["variant"] = "Black"
    assert ("bad_value", "$.revisions[0].variant") in linking_codes(text, record)


# ─── reading: every row any infobox shows is read from its text ─────────────


def observe(text):
    return read(snapshot_of(text), {"category": "case"})


def test_a_cleared_row_takes_its_fact_with_it(wiki):
    existing = published(wiki)
    cleared = existing.replace("|PCIe 슬롯=3 슬롯\n", "")
    observed = observe(cleared)
    assert not observed["projection_valid"]
    assert "pcie_slots" not in observed["record"]["revisions"][1]["fields"]
    assert observed["record"]["revisions"][0]["fields"]["pcie_slots"]["value"] == 2
    gone = existing.replace("|부피=9.95 L\n", "")
    observed = observe(gone)
    assert "volume" not in observed["record"]["fields"]
    assert all("volume" not in r["fields"] for r in observed["record"]["revisions"])


def test_a_row_with_a_reference_or_a_link_reads_back_as_validated(wiki):
    def page(water):
        return (
            infobox("Rev. A", 부피="9.95 L", 수냉=water)
            + infobox("Rev. B", 부피="9.95 L", 수냉="120 mm")
            + BODY
        )

    for water in ('240 mm<ref name="u1">제조사 문서</ref>', "[[240mm 라디에이터|240 mm]]"):
        checked = check(wiki, page(water), [DOCUMENT])
        assert checked["ready"], checked["errors"] + checked["questions"]
        observed = observe(checked["wikitext"])
        assert observed["projection_valid"], observed["unresolved_fields"]
        fact = observed["record"]["revisions"][0]["fields"]["radiator_support"]
        assert fact == {"value": "240 mm", "source_ids": ["u0"]}


def test_a_stored_record_that_breaks_the_revision_rules_is_not_certified(wiki):
    existing = published(wiki, sources=scoped_sources())

    def cite_other(data):
        data["revisions"][0]["fields"]["pcie_slots"]["source_ids"] = ["u0", "b1"]

    def same_hardware(data):
        for item in (data["revisions"][1], data["infoboxes"][1]):
            item["hardware_revision"] = "A"

    for change in (cite_other, same_hardware):
        observed = observe(with_projection(existing, change))
        assert not observed["projection_valid"] and not observed["projection_reconciled"]
        assert len({i["revision_id"] for i in observed["infoboxes"]}) == 2


def test_a_common_fact_citing_one_revisions_source_is_not_read_as_common(wiki):
    alone = infobox("Rev. A", **{"PCIe 슬롯": "2 슬롯"}) + BODY
    sources = [DOCUMENT, user_source("a1", "infobox:PCIe 슬롯@Rev. A", revision="Rev. A")]
    existing = published(wiki, alone, sources)

    def hoist(data):
        data["configurations"].append(
            {
                "name": "기본",
                "condition": "",
                "fields": {
                    "psu_max_length": hidden_config()["psu_max_length"] | {"source_ids": ["a1"]}
                },
            }
        )

    observed = observe(with_projection(existing, hoist))
    assert not observed["projection_valid"]
    assert observed["common_view"]["configurations"] == []


def test_a_projected_fact_that_differs_from_its_row_is_read_from_the_row(wiki):
    existing = published(wiki)

    def drop(data):
        del data["revisions"][1]["fields"]["pcie_slots"]

    observed = observe(with_projection(existing, drop))
    assert not observed["projection_valid"]
    assert observed["record"]["revisions"][1]["fields"]["pcie_slots"]["value"] == 3
    gpu = existing.replace("|PCIe 슬롯=3 슬롯", "|PCIe 슬롯=3 슬롯\n|GPU 크기=기본: 길이 300 mm")
    checked = check(wiki, gpu)
    assert checked["ready"], checked["errors"] + checked["questions"]

    def lengthen(data):
        data["revisions"][1]["configurations"][0]["gpu_max_length"]["value"] = 500

    observed = observe(with_projection(checked["wikitext"], lengthen))
    assert not observed["projection_valid"]
    assert [
        c["gpu_max_length"]["value"]
        for r in observed["record"]["revisions"]
        for c in r["configurations"]
        if "gpu_max_length" in c
    ] == [300]


def test_a_projected_sku_that_differs_from_its_row_is_read_from_the_row(wiki):
    ram = {"category": "ram", "manufacturer": "Example", "model": "Example RAM"}

    def ram_box(label, rows):
        sku = json.dumps(rows, separators=(",", ":"))
        return (
            f"{{{{DRAM\n|이름=Example Example RAM\n|버전={label}\n|제조사=Example\n"
            f"|SKU 사양={sku}\n}}}}\n"
        )

    text = ram_box("Rev. A", [{"sku": "EX-16", "capacity_gb": 16}]) + ram_box(
        "Rev. B", [{"sku": "EX-32", "capacity_gb": 32}]
    )
    checked = check(wiki, text + BODY, title="Example Example RAM", product=ram)
    assert checked["ready"], checked["errors"] + checked["questions"]

    def grow(data):
        data["skus"][1]["capacity_gb"] = 96

    observed = read(snapshot_of(with_projection(checked["wikitext"], grow)), {"category": "ram"})
    assert not observed["projection_valid"]
    assert [s["capacity_gb"] for s in observed["record"]["skus"]] == [16, 32]


def test_an_infobox_with_a_repeated_parameter_is_not_certified(wiki):
    existing = published(wiki)
    repeated = existing.replace("|버전=Rev. B\n", "|버전=Rev. B\n|버전=\n", 1)
    assert not observe(repeated)["projection_valid"]


def test_a_stored_fact_the_schema_does_not_know_is_not_certified(wiki):
    def mystery(data):
        data["revisions"][0]["configurations"].append(
            {"name": "기본", "condition": "", "mystery": {"value": 1, "source_ids": ["u0"]}}
        )

    observed = observe(with_projection(published(wiki), mystery))
    assert not observed["projection_valid"]
    assert all(
        "mystery" not in c["fields"]
        for v in observed["revision_views"]
        for c in v["configurations"]
    )


def test_a_malformed_stored_configuration_is_reported_not_raised(wiki):
    def nameless(data):
        data["revisions"][0]["configurations"].append({"psu_max_length": {"value": 1}})

    observed = observe(with_projection(published(wiki), nameless))
    assert not observed["projection_valid"] and observed["unreconciled_projection"]


def test_an_sku_row_naming_another_revision_is_not_read_into_it():
    def ram_box(label, rows):
        sku = json.dumps(rows, separators=(",", ":"))
        return (
            f"{{{{DRAM\n|이름=Example Example RAM\n|버전={label}\n|제조사=Example\n"
            f"|SKU 사양={sku}\n}}}}\n"
        )

    text = ram_box("Rev. A", [{"sku": "EX-32", "capacity_gb": 32, "hardware_revision": "B"}])
    text += ram_box("Rev. B", [{"sku": "EX-16", "capacity_gb": 16, "hardware_revision": None}])
    observed = read(snapshot_of(text), {"category": "ram"})
    assert [(s["sku"], s["hardware_revision"]) for s in observed["record"]["skus"]] == [
        ("EX-16", "B")
    ]
    assert ("skus", "Rev. A") in {
        (u["field"], u["revision"]) for u in observed["unresolved_fields"]
    }


def test_a_composite_row_of_an_unprojected_page_is_read_as_validation_reads_it():
    def cpu(label, cores):
        return f"{{{{CPU\n|이름=Example Example CPU\n|버전={label}\n|제조사=Example\n|코어/스레드={cores}\n}}}}\n"

    observed = read(
        snapshot_of(cpu("Rev. A", "6 코어 / 12 스레드") + cpu("Rev. B", "8 코어 / 16 스레드")),
        {"category": "cpu"},
    )
    assert observed["unresolved_fields"] == []
    assert [
        (r["fields"]["cores"]["value"], r["fields"]["threads"]["value"])
        for r in observed["record"]["revisions"]
    ] == [(6, 12), (8, 16)]
    # A row it cannot read is reported for the revision whose infobox shows it.
    odd = read(
        snapshot_of(cpu("Rev. A", "6 또는 8 코어") + cpu("Rev. B", "8 코어 / 16 스레드")),
        {"category": "cpu"},
    )
    assert {(u["field"], u["revision"]) for u in odd["unresolved_fields"]} == {
        ("cores", "Rev. A"),
        ("threads", "Rev. A"),
    }


def test_an_unprojected_revision_page_still_names_its_revisions():
    observed = observe(revision_text())
    assert [i["revision_id"] for i in observed["infoboxes"]] == [
        "case:example:examplecase@a",
        "case:example:examplecase@b",
    ]


def test_another_products_infobox_added_on_the_wiki_makes_a_linked_record_stale():
    from app.products.linking import stale_status

    record = example_record("case")
    single = generate_wikitext("Case", [normalize_record(record)["infobox_fields"]], BODY)
    stored = {
        "wiki_title": TITLE,
        "wiki_revision_id": 1,
        "record": record,
        "infobox_hash": page_infobox_hash(single, "Case"),
    }
    psu = "{{PSU\n|이름=Example PSU\n|제조사=Example\n}}\n"
    assert stale_status(stored, snapshot_of(single + "\n", revision=2))["stale"] is False
    assert stale_status(stored, snapshot_of(psu + single, revision=2)) == {
        "stale": True,
        "reason": "infobox_edited_on_wiki",
    }


# ─── validation: an edit that only moves or renames a revision ─────────────


def derived_page(wiki):
    """Rev. A and Rev. B, each with its own size and the volume computed from it."""
    text = (
        infobox("Rev. A", 사이즈="100 × 200 × 300 mm (W×D×H)", 부피="6 L")
        + infobox("Rev. B", 사이즈="100 × 200 × 330 mm (W×D×H)", 부피="6.6 L")
        + BODY
    )
    existing = published(wiki, text)

    def derive(data):
        for index, revision in enumerate(data["revisions"]):
            revision["fields"]["volume"]["value_origin"] = "calculated"
            revision["fields"]["volume"]["derivation"] = {
                "operation": "box_volume",
                "inputs": [f"/revisions/{index}/fields/dimensions"],
            }

    existing = with_projection(existing, derive)
    wiki.pages[TITLE] = snapshot_of(existing)
    assert observe(existing)["projection_valid"], observe(existing)
    return existing


def test_reordering_the_infoboxes_reads_each_row_again(wiki):
    existing = derived_page(wiki)
    first, second = (str(b.node) for b in page_boxes(existing).boxes)
    reordered = infobox_without_projection(second) + infobox_without_projection(first) + BODY
    checked = check(wiki, reordered)
    assert checked["ready"], checked["errors"] + checked["questions"]
    revisions = projection_of(checked)["revisions"]
    assert [r["name"] for r in revisions] == ["Rev. B", "Rev. A"]
    # A row read again states what it shows: how a value was computed is not shown.
    assert all("derivation" not in r["fields"]["volume"] for r in revisions)
    # The page as it stands keeps each derivation pointing at its own revision.
    kept = check(wiki, existing.replace("소형 케이스이다.", "작은 케이스이다."))
    assert kept["ready"], kept["errors"] + kept["questions"]
    revisions = projection_of(kept)["revisions"]
    assert [r["fields"]["volume"]["derivation"]["inputs"] for r in revisions] == [
        ["/revisions/0/fields/dimensions"],
        ["/revisions/1/fields/dimensions"],
    ]


def infobox_without_projection(text):
    code = mwparserfromhell.parse(text)
    node = code.filter_templates(recursive=False)[0]
    if node.has(PARAMETER):
        node.remove(PARAMETER)
    return str(code) + "\n"


def test_renaming_a_revisions_label_in_its_own_projection_is_not_a_removal(wiki):
    existing = published(wiki)

    relabeled = existing.replace("|버전=Rev. A\n", "|버전=Original\n", 1)
    shown = page_boxes(relabeled).first.params

    def rename(data):
        # The candidate renames the label and rebinds the display; hardware A stays.
        data["revisions"][0]["name"] = "Original"
        display = {key: shown.get(key, "") for key in data["display_fields"]}
        data["display_hash"] = data["infoboxes"][0]["display_hash"] = spaced_digest(display)

    renamed = with_projection(relabeled, rename)
    assert observe(renamed)["projection_valid"]
    checked = check(wiki, renamed)
    assert checked["ready"], checked["errors"] + checked["questions"]
    a, b = projection_of(checked)["revisions"]
    assert (a["name"], a["hardware_revision"]) == ("Original", "A")
    assert a["fields"]["pcie_slots"]["value"] == 2


def test_a_conflict_stays_with_its_revision_when_the_candidate_reorders_its_own_projection(wiki):
    conflict = {
        "field": "revisions[1].fields.release_date",
        "source_ids": ["u1"],
        "details": "출시일이 자료마다 다름",
        "severity": "optional",
    }
    existing = with_projection(
        published(wiki), lambda data: data.setdefault("source_conflicts", []).append(conflict)
    )
    wiki.pages[TITLE] = snapshot_of(existing)
    data = _projection(existing)
    data["revisions"].reverse()
    data["infoboxes"].reverse()
    data["display_fields"] = data["infoboxes"][0]["display_fields"]
    data["display_hash"] = data["infoboxes"][0]["display_hash"]
    first, second = (b.node for b in page_boxes(existing).boxes)
    first.remove(PARAMETER)
    second.add(PARAMETER, "<nowiki>" + json.dumps(data, ensure_ascii=False) + "</nowiki>")
    reordered = f"{second}\n{first}\n{BODY}"
    assert observe(reordered)["projection_valid"]
    checked = check(wiki, reordered)
    assert checked["ready"], checked["errors"] + checked["questions"]
    assert [r["name"] for r in projection_of(checked)["revisions"]] == ["Rev. B", "Rev. A"]
    assert [c["field"] for c in projection_of(checked)["source_conflicts"]] == [
        "revisions[0].fields.release_date"
    ]


def test_a_linked_page_must_bind_each_infobox_to_the_records_hardware_revision():
    record = two_revisions()
    del record["fields"]["volume_method"]
    # Sources for every revision, so a swapped binding breaks no source scope.
    for revision in record["revisions"]:
        revision["fields"]["pcie_slots"]["source_ids"] = ["s0"]
    text = generate_wikitext("Case", normalize_record(record)["infoboxes"], BODY)

    def swap(data):
        for item in (*data["revisions"], *data["infoboxes"]):
            item["hardware_revision"] = {"Rev. A": "Rev. B", "Rev. B": "Rev. A"}[
                item["hardware_revision"]
            ]

    swapped = with_projection(text, swap)
    assert linking_codes(swapped, record) == [
        ("revision_hardware_mismatch", "Rev. A"),
        ("revision_hardware_mismatch", "Rev. B"),
    ]


def test_a_label_in_any_script_names_its_own_revision(wiki):
    page = page_boxes(box(label="初期") + box(label="改良"))
    assert page.kind is BoxKind.REVISIONS
    assert len({b.key for b in page.boxes}) == 2 and all(b.key for b in page.boxes)
    assert revision_id("case:example:model", "初期") != revision_id("case:example:model", "改良")
    # A label with nothing to compare by is no label.
    assert BoxProblem.LABEL_REQUIRED in page_boxes(box(label="Rev. A") + box(label="-")).problems
    text = (
        infobox("初期", **{"PCIe 슬롯": "2 슬롯"})
        + infobox("改良", **{"PCIe 슬롯": "3 슬롯"})
        + BODY
    )
    checked = check(wiki, text)
    assert checked["ready"], checked["errors"] + checked["questions"]
    ids = [i["revision_id"] for i in observe(checked["wikitext"])["infoboxes"]]
    assert len(set(ids)) == 2 and not any(i.endswith("@") for i in ids)


def test_a_revision_is_matched_only_under_the_model_its_infoboxes_name(wiki):
    other = revision_text().replace(f"|이름={TITLE}", "|이름=Example Other Case")
    page = {"page_title": TITLE, "wikitext": other}
    named = score_candidate(
        page, product_name="Example Example Case Rev. B", manufacturer="Example"
    )
    assert named is None or (not named["exact"] and named.get("matched_revision") is None)
    model = score_candidate(page, product_name="Example Other Case Rev. B", manufacturer="Example")
    assert model["matched_revision"]["revision_id"] == "case:example:othercase@b"


def test_the_dataset_names_a_revision_written_with_only_its_name():
    record = two_revisions()
    record["product_id"] = "case:example:named"
    for revision in record["revisions"]:
        del revision["hardware_revision"]
    dataset.capture("alice", record["product_id"], record, "== 개요 ==\n설명.")
    facts = {f["path"]: f for f in dataset.export_rows("alice")["facts"]}
    assert facts["revisions.1.fields.pcie_slots"]["revision_id"] == "case:example:named@b"


def test_a_row_of_several_specs_counts_only_for_those_it_states():
    def cpu(label, cores):
        return (
            f"{{{{CPU\n|이름=Example Example CPU\n|버전={label}\n|제조사=Example\n"
            f"|코어/스레드={cores}\n}}}}\n"
        )

    def gaps(b):
        text = cpu("Rev. A", "6 코어 / 12 스레드") + cpu("Rev. B", b) + BODY
        found = audited(text, "Example Example CPU")
        return {i["field"] for i in found if i["issue_code"] == "MISSING_CORE_SPEC"}

    assert "코어/스레드" not in gaps("8 코어 / 16 스레드")
    assert "코어/스레드" in gaps("8 코어")


# ─── validation: what an edit keeps of each unchanged row ─────────────────


def gpu_page(a="기본: 길이 330 mm", b="기본: 길이 300 mm", cpu="기본: 최대 70 mm"):
    return (
        infobox("Rev. A", **{"CPU 높이": cpu, "GPU 크기": a})
        + infobox("Rev. B", **{"CPU 높이": "기본: 최대 70 mm", "GPU 크기": b})
        + BODY
    )


def configuration(checked, index, key):
    revision = projection_of(checked)["revisions"][index]
    return next(c[key] for c in revision["configurations"] if key in c)


def test_an_edit_to_one_configuration_row_cites_the_others_again(wiki):
    sources = [DOCUMENT, user_source("g1", "infobox:GPU 크기@Rev. A", revision="Rev. A")]
    existing = published(wiki, gpu_page(), sources)
    changed = existing.replace("최대 70 mm", "최대 75 mm", 1)
    assert "g1" not in configuration(check(wiki, changed), 0, "gpu_max_length")["source_ids"]
    edited = check(wiki, changed, sources)
    assert edited["ready"], edited["errors"] + edited["questions"]
    assert "g1" in configuration(edited, 0, "gpu_max_length")["source_ids"]
    assert configuration(edited, 0, "cpu_cooler_max_height")["value"] == 75


def test_a_new_source_for_one_revisions_configuration_row_is_kept(wiki):
    existing = published(wiki, gpu_page(b="기본: 길이 330 mm"))
    assert any("gpu_max_length" in c["fields"] for c in _projection(existing)["configurations"])
    sources = [*USER_DATA, user_source("n1", "infobox:GPU 크기@Rev. A", revision="Rev. A")]
    checked = check(wiki, existing, sources)
    assert checked["ready"], checked["errors"] + checked["questions"]
    assert "n1" in configuration(checked, 0, "gpu_max_length")["source_ids"]
    assert all(
        "gpu_max_length" not in c["fields"] for c in projection_of(checked)["configurations"]
    )


def test_an_sku_row_sourced_for_each_revision_stays_with_each_revision(wiki):
    ram = {"category": "ram", "manufacturer": "Example", "model": "Example RAM"}
    kit = json.dumps([{"sku": "EX-16", "capacity_gb": 16}], separators=(",", ":"))

    def ram_box(label):
        return (
            f"{{{{DRAM\n|이름=Example Example RAM\n|버전={label}\n|제조사=Example\n"
            f"|SKU 사양={kit}\n}}}}\n"
        )

    sources = [
        DOCUMENT,
        user_source("ka", "infobox:SKU 사양@Rev. A", revision="Rev. A", model=ram["model"]),
        user_source("kb", "infobox:SKU 사양@Rev. B", revision="Rev. B", model=ram["model"]),
    ]
    title = "Example Example RAM"
    first = check(
        wiki, ram_box("Rev. A") + ram_box("Rev. B") + BODY, sources, title=title, product=ram
    )
    assert first["ready"], first["errors"] + first["questions"]
    wiki.pages[title] = snapshot_of(first["wikitext"], title=title)
    assert read(snapshot_of(first["wikitext"], title=title), {"category": "ram"})[
        "projection_valid"
    ]
    edited = check(wiki, first["wikitext"].replace("소형", "작은"), title=title, product=ram)
    assert edited["ready"], edited["errors"] + edited["questions"]
    assert sorted(
        (s["hardware_revision"], s["source_ids"][-1]) for s in projection_of(edited)["skus"]
    ) == [
        ("A", "ka"),
        ("B", "kb"),
    ]


def test_a_source_for_several_rows_of_one_revision_shows_only_that_revisions_rows(wiki):
    two = user_source("a2", "infobox:부피@Rev. A", "infobox:PCIe 슬롯@Rev. A", revision="Rev. A")
    checked = check(wiki, revision_text(), [DOCUMENT, two])
    assert checked["ready"], checked["errors"] + checked["questions"]
    evidence = {s["source_id"]: s["evidence"] for s in projection_of(checked)["sources"]}
    assert "@Rev. A" in evidence["a2"] and "@Rev. B" not in evidence["a2"]


def test_a_source_that_reached_one_revision_keeps_reaching_only_it(wiki):
    only_a = user_source("a1", "infobox:PCIe 슬롯@Rev. A")
    existing = published(wiki, sources=[DOCUMENT, only_a])
    published_a1 = next(s for s in _projection(existing)["sources"] if s["source_id"] == "a1")
    # Publication never rescopes a source: it applies to what its author said it does.
    assert "hardware_revision" not in published_a1["applies_to"]
    edited = check(wiki, existing.replace("소형 케이스이다.", "작은 케이스이다."))
    assert edited["ready"], edited["errors"] + edited["questions"]
    evidence = {s["source_id"]: s["evidence"] for s in projection_of(edited)["sources"]}
    assert "@Rev. B" not in evidence["a1"]


# ─── one reconciliation: adding, removing or moving an infobox ─────────────


def test_a_revision_added_later_states_only_what_its_infobox_shows(wiki):
    existing = published(wiki)
    grown = existing.replace(BODY, infobox("Rev. C", **{"PCIe 슬롯": "4 슬롯"}) + BODY)
    checked = check(wiki, grown)
    assert checked["ready"], checked["errors"] + checked["questions"]
    data = projection_of(checked)
    assert "volume" not in data["fields"]
    a, b, c = data["revisions"]
    assert a["fields"]["volume"]["value"] == b["fields"]["volume"]["value"] == 9.95
    assert "volume" not in c["fields"] and c["fields"]["pcie_slots"]["value"] == 4
    assert observe(checked["wikitext"])["projection_valid"]


def draft_of(wiki, monkeypatch, text, sources):
    """A private draft of a validated revision page, as the web editor saves it."""
    from app.drafts import saving
    from app.drafts import service as draft_service

    for module in (draft_service, saving):
        monkeypatch.setattr(module, "get_page_snapshot", lambda title, **kw: wiki.snapshot(title))
    prepared = pipeline.prepare(PRINCIPAL, {}, TITLE, "web-draft", "draft", product=CASE)
    checked = validate(prepared, text, sources=sources)
    assert checked["ready"], checked["errors"] + checked["questions"]
    return checked["wikitext"], submit(prepared, checked, text, sources=sources)


def test_a_web_edit_to_one_revision_never_saves_a_stale_projection(wiki, monkeypatch):
    # R4-8: the saved draft carries no projection its rows no longer match.
    from app.drafts import review as draft_review
    from app.storage import draft_rows

    text, saved = draft_of(wiki, monkeypatch, revision_text(), scoped_sources())
    edited = text.replace("|PCIe 슬롯=3 슬롯", "|PCIe 슬롯=4 슬롯")
    child = draft_review.save_edit(
        PRINCIPAL, saved["draft_id"], saved["content_hash"], edited, {}, "pcie"
    )
    stored = draft_rows.get_draft(child["draft_id"], "alice")["wikitext"]
    assert PARAMETER not in page_boxes(stored).first.params
    observed = observe(stored)
    assert not observed["projection_valid"] and not observed["projection_reconciled"]
    assert observed["record"]["revisions"][1]["fields"]["pcie_slots"]["value"] == 4
    # Body-only edits keep the projection the rows still match.
    prose = draft_review.save_edit(
        PRINCIPAL, saved["draft_id"], saved["content_hash"], text.replace("소형", "작은"), {}, "b"
    )
    kept = draft_rows.get_draft(prose["draft_id"], "alice")["wikitext"]
    assert observe(kept)["projection_valid"]


def test_a_web_edit_of_a_published_revision_page_needs_validation_again(wiki):
    from app.policy.validate import validate_draft

    existing = published(wiki, sources=scoped_sources())
    edited = infobox_without_projection(existing.replace("|PCIe 슬롯=3 슬롯", "|PCIe 슬롯=4 슬롯"))
    checked = validate_draft(edited, template_name="Case", mode="edit", base_wikitext=existing)
    assert "revision_projection_required" in [e["code"] for e in checked["errors"]]


def test_a_web_edit_may_not_drop_a_revision_unless_it_replaces_the_page(wiki, monkeypatch):
    from app.drafts import review as draft_review

    existing = published(wiki, sources=scoped_sources())
    text, saved = draft_of(wiki, monkeypatch, existing, scoped_sources())
    second = page_boxes(text).boxes[1].node
    child = draft_review.save_edit(
        PRINCIPAL, saved["draft_id"], saved["content_hash"], text.replace(str(second), ""), {}, "d"
    )
    assert not child["validation"]["ok"]
    assert "revision_infobox_removed" in [e["code"] for e in child["validation"]["errors"]]


def relabeled_page(wiki):
    """Rev. A and a box labeled Refresh that the wiki binds to hardware revision B, each
    volume with its own source.
    """
    text = (
        infobox("Rev. A", 부피="9.95 L", **{"PCIe 슬롯": "2 슬롯"})
        + infobox("Refresh", 부피="9.95 L", **{"PCIe 슬롯": "3 슬롯"})
        + BODY
    )
    sources = [
        DOCUMENT,
        user_source("va", "infobox:부피@Rev. A", revision="Rev. A"),
        user_source("vb", "infobox:부피@Refresh", revision="Refresh"),
    ]
    existing = published(wiki, text, sources)

    def bind_b(data):
        for item in (data["revisions"][1], data["infoboxes"][1]):
            item["hardware_revision"] = "B"
        for source in data["sources"]:
            if source["applies_to"].get("hardware_revision") == "Refresh":
                source["applies_to"]["hardware_revision"] = "B"

    existing = with_projection(existing, bind_b)
    assert observe(existing)["projection_valid"]
    return existing


def test_appending_an_infobox_on_the_wiki_keeps_every_other_infoboxs_binding(wiki):
    existing = relabeled_page(wiki)
    grown = existing.replace(BODY, infobox("Rev. C", 부피="9.95 L") + BODY)
    observed = observe(grown)
    assert [i["revision_id"] for i in observed["infoboxes"]] == [
        "case:example:examplecase@a",
        "case:example:examplecase@b",
        "case:example:examplecase@c",
    ]
    # Every row is read from its text: the same volume in every infobox, citing nothing a row
    # does not cite, is common.
    assert not observed["projection_valid"] and observed["projection_reconciled"]
    assert observed["record"]["fields"]["volume"] == {"value": 9.95, "unit": "L", "source_ids": []}


def test_a_prose_edit_never_widens_a_sources_published_evidence(wiki):
    ab = user_source("ab", "infobox:PCIe 슬롯@Rev. A", "infobox:PCIe 슬롯@Rev. B")
    text = revision_text().replace(BODY, infobox("Rev. C", **{"PCIe 슬롯": "4 슬롯"}) + BODY)
    existing = published(wiki, text, [DOCUMENT, ab])
    edited = check(wiki, existing.replace("소형 케이스이다.", "작은 케이스이다."))
    assert edited["ready"], edited["errors"] + edited["questions"]
    evidence = {s["source_id"]: s["evidence"] for s in projection_of(edited)["sources"]}
    assert "PCIe 슬롯@Rev. A" in evidence["ab"] and "PCIe 슬롯@Rev. B" in evidence["ab"]
    assert "@Rev. C" not in evidence["ab"]
    # A source for the only revision a page had does not reach one added later.
    del wiki.pages[TITLE]
    alone = infobox("Rev. A", **{"PCIe 슬롯": "2 슬롯"}) + BODY
    a1 = user_source("a1", "infobox:PCIe 슬롯@Rev. A", revision="Rev. A")
    existing = published(wiki, alone, [DOCUMENT, a1])
    grown = check(wiki, existing.replace(BODY, infobox("Rev. B", **{"PCIe 슬롯": "2 슬롯"}) + BODY))
    assert grown["ready"], grown["errors"] + grown["questions"]
    evidence = {s["source_id"]: s["evidence"] for s in projection_of(grown)["sources"]}
    assert "@Rev. B" not in evidence["a1"]


def disputed(wiki, water_b):
    text = (
        infobox("Rev. A", 부피="9.95 L", 수냉="240 mm")
        + infobox("Rev. B", 부피="9.95 L", 수냉=water_b)
        + BODY
    )
    prepared = pipeline.prepare(PRINCIPAL, {}, TITLE, f"dispute-{water_b}", "publish", product=CASE)
    conflict = {
        "field": "revisions[1].fields.radiator_support",
        "source_ids": ["u0"],
        "details": "수냉 지원이 자료마다 다름",
        "severity": "optional",
    }
    return validate(prepared, text, sources=[DOCUMENT], conflicts=[conflict])


def test_a_disputed_revision_fact_is_never_common(wiki):
    for water_b in ("240 mm", "120 mm"):
        checked = disputed(wiki, water_b)
        assert checked["ready"], checked["errors"] + checked["questions"]
        data = projection_of(checked)
        assert "radiator_support" not in data["fields"]
        a, b = data["revisions"]
        assert a["fields"]["radiator_support"]["value"] == "240 mm"
        assert "radiator_support" not in b["fields"]
        assert "수냉" not in page_boxes(checked["wikitext"]).boxes[1].params
        observed = observe(checked["wikitext"])
        assert observed["projection_valid"], observed["changed_infobox_fields"]
        assert "radiator_support" not in observed["common_view"]["fields"]


def ram_page(wiki, rows_a, rows_b, sources=None):
    ram = {"category": "ram", "manufacturer": "Example", "model": "Example RAM"}
    title = "Example Example RAM"
    checked = check(
        wiki,
        dram_box("Rev. A", rows_a) + dram_box("Rev. B", rows_b) + BODY,
        sources,
        title=title,
        product=ram,
    )
    assert checked["ready"], checked["errors"] + checked["questions"]
    wiki.pages[title] = snapshot_of(checked["wikitext"], title=title)
    return checked["wikitext"], lambda text, sources=None: check(
        wiki, text, sources, title=title, product=ram
    )


def test_a_cleared_sku_row_takes_its_skus_with_it(wiki):
    kit16, kit32 = {"sku": "EX-16", "capacity_gb": 16}, {"sku": "EX-32", "capacity_gb": 32}
    text, again = ram_page(wiki, [kit16], [kit32])
    cleared = mwparserfromhell.parse(text)
    cleared.filter_templates(recursive=False)[1].remove("SKU 사양")
    checked = again(str(cleared))
    assert checked["ready"], checked["errors"] + checked["questions"]
    assert [(s["sku"], s.get("hardware_revision")) for s in projection_of(checked)["skus"]] == [
        ("EX-16", "A")
    ]


def test_a_new_source_reaches_an_unchanged_sku_row(wiki):
    kit16, kit32 = {"sku": "EX-16", "capacity_gb": 16}, {"sku": "EX-32", "capacity_gb": 32}
    text, again = ram_page(wiki, [kit16], [kit32])
    new = user_source("kb", "infobox:SKU 사양@Rev. B", revision="Rev. B", model="Example RAM")
    checked = again(text, [*USER_DATA, new])
    assert checked["ready"], checked["errors"] + checked["questions"]
    skus = {s["sku"]: s for s in projection_of(checked)["skus"]}
    assert "kb" in skus["EX-32"]["source_ids"] and "kb" not in skus["EX-16"]["source_ids"]
    assert "kb" in {s["source_id"] for s in projection_of(checked)["sources"]}


def three_revisions(wiki):
    """Rev. A, B and C, each with its own size and volume; Rev. B's release date is
    disputed and Rev. C's volume is computed from its own size.
    """
    sizes = (
        "100 × 200 × 300 mm (W×D×H)",
        "100 × 200 × 330 mm (W×D×H)",
        "100 × 200 × 360 mm (W×D×H)",
    )
    text = "".join(
        infobox(label, 사이즈=size, 부피=volume)
        for label, size, volume in zip(
            ("Rev. A", "Rev. B", "Rev. C"), sizes, ("6 L", "6.6 L", "7.2 L"), strict=True
        )
    )
    existing = published(wiki, text + BODY)

    def mark(data):
        data["revisions"][2]["fields"]["volume"]["value_origin"] = "calculated"
        data["revisions"][2]["fields"]["volume"]["derivation"] = {
            "operation": "box_volume",
            "inputs": ["/revisions/2/fields/dimensions"],
        }
        data.setdefault("source_conflicts", []).append(
            {
                "field": "revisions[1].fields.release_date",
                "source_ids": ["u1"],
                "details": "출시일이 자료마다 다름",
                "severity": "optional",
            }
        )

    existing = with_projection(existing, mark)
    assert observe(existing)["projection_valid"], observe(existing)
    wiki.pages[TITLE] = snapshot_of(existing)
    return existing


def test_reordering_infoboxes_on_the_wiki_keeps_each_conflict_with_its_revision(wiki):
    existing = three_revisions(wiki)
    a, b, c = (str(box.node) for box in page_boxes(existing).boxes)
    reordered = existing.replace(b, "\x00").replace(c, b).replace("\x00", c)
    observed = observe(reordered)
    record = observed["record"]
    assert [r["name"] for r in record["revisions"]] == ["Rev. A", "Rev. C", "Rev. B"]
    assert [x["field"] for x in record["source_conflicts"]] == ["revisions[2].fields.release_date"]
    # A moved infobox is read from its rows, which do not show how a value was computed.
    assert "derivation" not in record["revisions"][1]["fields"]["volume"]
    # Validation keeps the conflict with its revision too.
    checked = check(wiki, reordered)
    assert checked["ready"], checked["errors"] + checked["questions"]
    data = projection_of(checked)
    assert [x["field"] for x in data["source_conflicts"]] == ["revisions[2].fields.release_date"]


# ─── what validation writes, reading certifies and linking accepts ──────────


def round_trip_codes(text, record):
    normalized = normalize_record(record, revision_infoboxes=True)
    assert normalized["ok"], normalized["errors"]
    return [
        p["code"]
        for p in revision_document_errors(text, normalized["normalized_record"], normalized)
    ]


def test_a_cited_row_reads_back_with_its_source_and_links_to_its_own_record(wiki):
    for volume in ('9.95L<ref name="u0">자료</ref>', '9.95 L<ref name="u0">자료</ref>'):
        text = (
            infobox("Rev. A", 부피=volume, 수냉='240 mm<ref name="u0">자료</ref>')
            + infobox("Rev. B", 부피="9 L", 수냉="120 mm")
            + BODY
        )
        checked = check(wiki, text, [DOCUMENT])
        assert checked["ready"], checked["errors"] + checked["questions"]
        observed = observe(checked["wikitext"])
        assert observed["projection_valid"], observed["changed_infobox_fields"]
        a = observed["record"]["revisions"][0]["fields"]
        assert a["volume"]["source_ids"] == ["u0"] and a["radiator_support"]["source_ids"] == ["u0"]
        assert round_trip_codes(checked["wikitext"], observed_record(checked["wikitext"])) == []


def test_a_ram_page_of_sku_rows_alone_links_to_its_own_record(wiki):
    kit16, kit32 = {"sku": "EX-16", "capacity_gb": 16}, {"sku": "EX-32", "capacity_gb": 32}
    text, _ = ram_page(wiki, [kit16], [kit32])
    observed = read(snapshot_of(text, title="Example Example RAM"), {"category": "ram"})
    assert observed["projection_valid"]
    record = {**observed["record"], "product_id": "ram:example:exampleram"}
    assert round_trip_codes(text, record) == []


def test_every_validated_row_form_reads_back_certified(wiki):
    states = infobox("Rev. A", **{"PCIe 슬롯": "해당 없음"}) + infobox(
        "Rev. B", **{"PCIe 슬롯": "해당 없음"}
    )
    checked = check(wiki, states + BODY)
    assert checked["ready"], checked["errors"] + checked["questions"]
    assert observe(checked["wikitext"])["projection_valid"]
    tagged = [{"sku": "EX-32", "capacity_gb": 32, "hardware_revision": "B"}]
    text, _ = ram_page(wiki, [{"sku": "EX-16", "capacity_gb": 16}], tagged)
    observed = read(snapshot_of(text, title="Example Example RAM"), {"category": "ram"})
    assert observed["projection_valid"], observed["changed_infobox_fields"]


def test_a_changed_volume_takes_the_volume_method_it_rode_on_with_it(wiki):
    record = two_revisions()
    normalized = normalize_record(record)
    text = generate_wikitext("Case", normalized["infoboxes"], BODY)
    product = {"category": "case", "manufacturer": "Example", "model": "Example Model"}
    title = "Example Example Model"
    first = check(wiki, text, title=title, product=product)
    assert first["ready"], first["errors"] + first["questions"]
    wiki.pages[title] = snapshot_of(first["wikitext"], title=title)
    edited = first["wikitext"].replace("|부피=9.95 L (제조사 표기)", "|부피=10 L", 1)
    checked = check(wiki, edited, title=title, product=product)
    assert checked["ready"], checked["errors"] + checked["questions"]
    data = projection_of(checked)
    a, b = data["revisions"]
    assert a["fields"]["volume"]["value"] == 10 and "volume_method" not in a["fields"]
    assert b["fields"]["volume_method"] == {"value": "manufacturer_stated"}
    assert "volume_method" not in data["fields"]
    assert observe(checked["wikitext"])["projection_valid"]


def test_editing_one_value_of_a_configuration_row_cites_the_row_again(wiki):
    row = "기본: 길이 330 mm, 두께 50 mm"
    sources = [DOCUMENT, user_source("g1", "infobox:GPU 크기@Rev. A", revision="Rev. A")]
    existing = published(wiki, gpu_page(a=row), sources)
    changed = existing.replace("두께 50 mm", "두께 52 mm", 1)
    assert "g1" not in configuration(check(wiki, changed), 0, "gpu_max_length")["source_ids"]
    edited = check(wiki, changed, sources)
    assert edited["ready"], edited["errors"] + edited["questions"]
    assert "g1" in configuration(edited, 0, "gpu_max_length")["source_ids"]
    assert configuration(edited, 0, "gpu_max_thickness")["value"] == 52


# ─── every consumer reads the same page ────────────────────────────────────


def test_names_and_labels_compare_in_every_script(wiki):
    by_name = infobox("Rev. A").replace(f"|이름={TITLE}", "|이름=Example X 初期") + infobox(
        "Rev. B"
    ).replace(f"|이름={TITLE}", "|이름=Example X 改良")
    assert BoxProblem.UNRELATED in page_boxes(by_name).problems
    labels = page_boxes(box(label="1初期") + box(label="1改良"))
    assert labels.kind is BoxKind.REVISIONS
    page = {
        "page_title": TITLE,
        "wikitext": published(
            wiki, infobox("初期", **{"PCIe 슬롯": "2 슬롯"}) + infobox("改良") + BODY
        ),
    }
    named = score_candidate(page, product_name=f"{TITLE} 改良", manufacturer="Example")
    assert named["matched_revision"]["label"] == "改良"


def test_an_infobox_with_a_repeated_parameter_is_refused_by_every_consumer(wiki):
    existing = published(wiki)
    repeated = existing.replace("|버전=Rev. B\n", "|버전=Rev. B\n|버전=\n", 1)
    assert page_boxes(repeated).kind is BoxKind.INVALID
    assert "duplicate_infobox_parameter" in codes_of(check(wiki, repeated))
    record = observed_record(existing)
    assert "duplicate_infobox_parameter" in round_trip_codes(repeated, record)
    named = score_candidate(
        {"page_title": TITLE, "wikitext": repeated},
        product_name=f"{TITLE} Rev. B",
        manufacturer="Example",
    )
    assert named is None or named.get("matched_revision") is None


def test_a_published_revision_page_exports_its_facts_and_sources(wiki):
    prepared = pipeline.prepare(PRINCIPAL, {}, TITLE, "export-run", "publish", product=CASE)
    checked = validate(prepared, revision_text())
    assert checked["ready"], checked["errors"] + checked["questions"]
    assert submit(prepared, checked, revision_text())["published"]
    rows = dataset.export_rows("alice")
    assert len(rows["products"]) == 1 and rows["sources"]
    facts = {f["path"]: f for f in rows["facts"]}
    assert facts["revisions.1.fields.pcie_slots"]["revision_id"] == "case:example:examplecase@b"


def test_the_dataset_names_the_revision_of_a_configuration_fact():
    record = two_revisions()
    record["product_id"] = "case:example:named"
    for revision in record["revisions"]:
        del revision["hardware_revision"]
        revision["configurations"] = [
            {"name": "기본", "condition": "", "gpu_max_length": {"value": 300, "unit": "mm"}}
        ]
    dataset.capture("alice", record["product_id"], record, "== 개요 ==\n설명.")
    facts = {f["path"]: f for f in dataset.export_rows("alice")["facts"]}
    path = "revisions.1.configurations.0.gpu_max_length"
    assert facts[path]["revision_id"] == "case:example:named@b"


def test_the_audit_reads_a_cited_row_as_its_reader_does():
    def cpu(label, cores):
        return (
            f"{{{{CPU\n|이름=Example Example CPU\n|버전={label}\n|제조사=Example\n"
            f"|코어/스레드={cores}\n}}}}\n"
        )

    cited = '6 코어 / 12 스레드<ref name="u0">자료</ref>'
    found = audited(cpu("Rev. A", cited) + cpu("Rev. B", "8 코어 / 16 스레드") + BODY)
    assert "코어/스레드" not in {
        i["field"] for i in found if i["issue_code"] == "MISSING_CORE_SPEC"
    }


def test_the_render_check_looks_for_each_value_in_its_own_infobox():
    preview = {
        "rendered_html": "<table><tr><th>Example Case · Rev. A</th></tr><tr><td>2 슬롯 3 슬롯</td></tr></table>"
        "<table><tr><th>Example Case · Rev. B</th></tr><tr><td>9.95 L</td></tr></table>"
    }
    boxes = [
        ("Rev. A", {"이름": "Example Case", "PCIe 슬롯": "2 슬롯"}),
        ("Rev. B", {"이름": "Example Case", "PCIe 슬롯": "3 슬롯"}),
    ]
    assert render_check.check_boxes(preview, boxes)["missing_values"] == ["PCIe 슬롯@Rev. B"]


def test_the_format_migration_fixes_each_infobox_on_its_own():
    from app.cli.infobox_format import migration_plan

    text = infobox("", 부피="5L") + infobox("", 부피="10L") + BODY
    (plan,) = migration_plan([{"title": TITLE, "wikitext": text, "revision_id": 1}], {TITLE: 1})
    assert [b.params["부피"] for b in page_boxes(plan["new_wikitext"]).boxes] == ["5 L", "10 L"]


def test_a_record_whose_labels_one_page_cannot_tell_apart_is_refused(capsys, tmp_path):
    from app.cli.product_operations import main

    record = two_revisions()
    record["revisions"][1]["name"] = "A"
    path = tmp_path / "record.json"
    path.write_text(json.dumps(record))
    main(["normalize-record", str(path)])
    assert json.loads(capsys.readouterr().out)["ok"] is False


def test_projection_bytes_never_depend_on_the_key_order_of_a_source_or_sku():
    record = ram_revisions()
    reordered = deepcopy(record)
    for item in (*reordered["sources"], *reordered["skus"]):
        items = list(item.items())
        item.clear()
        item.update(reversed(items))
    assert json.dumps(normalize_record(reordered)["infoboxes"]) == json.dumps(
        normalize_record(record)["infoboxes"]
    )
    disputed = two_revisions()
    disputed["source_conflicts"] = [
        {
            "field": "revisions[1].fields.release_date",
            "source_ids": ["s0"],
            "details": "출시일이 자료마다 다름",
            "severity": "optional",
        }
    ]
    flipped = deepcopy(disputed)
    flipped["source_conflicts"] = [
        dict(reversed(list(c.items()))) for c in flipped["source_conflicts"]
    ]
    assert json.dumps(normalize_record(flipped)["infoboxes"]) == json.dumps(
        normalize_record(disputed)["infoboxes"]
    )


def test_an_older_single_infobox_keeps_its_revision_facts_as_written(wiki):
    def bare(data):
        data["revisions"][0]["fields"]["pcie_slots"] = {"value": 2, "source_ids": ["u1"]}

    legacy = with_projection(legacy_page(wiki, hardware=False), bare)
    wiki.pages[TITLE] = snapshot_of(legacy)
    revised = legacy_candidate(wiki, legacy)
    assert revised["ready"], revised["errors"] + revised["questions"]
    assert projection_of(revised)["revisions"][0]["fields"]["pcie_slots"] == {
        "value": 2,
        "source_ids": ["u1"],
    }


# ─── every revision record survives every stage ────────────────────────────


def stated(record):
    """What a record states for each hardware revision, its order and its sources included:
    the facts of every revision and its own, its configurations by scope, its SKUs as a set.
    """
    out = []
    for revision in record["revisions"]:
        key = revision_key(revision.get("hardware_revision") or revision["name"])
        configs = {
            (c["name"], c.get("condition", "")): c
            for c in [*record["configurations"], *revision.get("configurations", [])]
        }
        skus = sorted(
            json.dumps({k: v for k, v in s.items() if k != "hardware_revision"}, sort_keys=True)
            for s in record["skus"]
            if revision_key(s.get("hardware_revision") or key) == key
        )
        out.append(
            (revision["name"], key, {**record["fields"], **revision["fields"]}, configs, skus)
        )
    return out


REVISION_RECORDS = (
    two_revisions,
    ram_revisions,
    different_revisions,
    configured_revisions,
    cpu_revisions,
)


@pytest.mark.parametrize("make", REVISION_RECORDS, ids=lambda make: make.__name__)
def test_every_revision_record_reads_links_and_audits_as_it_was_written(wiki, make):
    record = make()
    normalized = normalize_record(record, revision_infoboxes=True)
    assert normalized["ok"], (make.__name__, normalized["errors"])
    template = normalized["template"]
    product = {key: record[key] for key in ("category", "manufacturer", "model")}
    title = "Example Example Model"
    text = generate_wikitext(template, normalized["infoboxes"], BODY)
    checked = check(wiki, text, title=title, product=product)
    assert checked["ready"], (make.__name__, checked["errors"] + checked["questions"])
    # Each infobox is the one the record generated, the first adding only its projection.
    assert [
        {k: v for k, v in box.params.items() if k != PARAMETER}
        for box in page_boxes(checked["wikitext"]).boxes
    ] == [{k: v for k, v in box.items() if k != PARAMETER} for box in normalized["infoboxes"]]
    observed = read(
        snapshot_of(checked["wikitext"], title=title), {"category": product["category"]}
    )
    assert observed["projection_valid"], (make.__name__, observed["changed_infobox_fields"])
    assert all(box["display_valid"] for box in observed["infoboxes"]), make.__name__
    assert stated(observed["record"]) == stated(normalized["normalized_record"]), make.__name__
    linked = {**observed["record"], "product_id": record["product_id"]}
    assert (
        revision_document_errors(checked["wikitext"], linked, normalize_record(linked)) == []
    ), make.__name__
    issues = {i["issue_code"] for i in audited(checked["wikitext"], title)}
    assert not issues & REVISION_CODES, (make.__name__, issues & REVISION_CODES)

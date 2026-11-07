"""Regression tests for read-only, revision-pinned product infobox inventory."""

import json

import pytest

from app.cli.infobox_inventory import analyze_page, enumerate_product_pages, scan
from app.products.contract import example_record
from app.products.record import normalize_record


class FakeAPI:
    def __init__(self, definitions, pages):
        self.definitions = definitions
        self.pages = pages
        self.calls = []

    def transclusions(self, template):
        return iter(self.definitions.get(template, []))

    def fetch_pages(self, titles):
        self.calls.append(list(titles))
        return {title: self.pages[title] for title in titles if title in self.pages}


def page(title, text, revision=17, page_id=100):
    return {
        "pageid": page_id,
        "title": title,
        "ns": 0,
        "revisions": [{"revid": revision, "slots": {"main": {"content": text}}}],
    }


def entry(title, category="psu", template="PSU", page_id=100):
    return {
        "page_id": page_id,
        "page_title": title,
        "templates": [template],
        "categories": [category],
    }


def test_enumerate_deduplicates_transcluded_pages_and_pins_page_ids():
    api = FakeAPI(
        {
            "PSU": [
                {"pageid": 10, "title": "A"},
                {"pageid": 11, "title": "B"},
            ],
            "Case": [
                {"pageid": 10, "title": "A"},
                {"pageid": 12, "title": "C"},
            ],
        },
        {},
    )
    categories = {"psu": {"template": "PSU"}, "case": {"template": "Case"}}
    result = enumerate_product_pages(api, categories)
    assert [r["page_title"] for r in result] == ["A", "B", "C"]
    assert result[0]["categories"] == ["psu", "case"]
    assert result[0]["page_id"] == 10


def test_legacy_page_is_reported_without_writing():
    result = analyze_page(
        page("Legacy PSU", "{{PSU|이름=Legacy PSU|정격 출력=850W|폼팩터=SFX}}"),
        entry("Legacy PSU"),
    )
    assert result["status"] == "legacy_without_projection"
    assert result["wiki_revision_id"] == 17
    assert not result["projection_valid"]
    assert result["format_only_count"] >= 1
    assert result["agent_ready_candidate"] is False


def test_hash_valid_record_is_counted_as_agent_candidate():
    record = example_record("psu")
    normalized = normalize_record(record)
    assert normalized["ok"], normalized
    text = (
        "{{PSU\n"
        + "\n".join(f"|{name}={value}" for name, value in normalized["infobox_fields"].items())
        + "\n}}"
    )
    result = analyze_page(
        page("Example PSU", text, revision=42),
        entry("Example PSU"),
    )
    assert result["status"] == "valid_projection"
    assert result["projection_valid"]
    assert result["source_count"] > 0
    assert result["agent_ready_candidate"] is True
    assert result["wiki_revision_id"] == 42


def test_manual_edit_marks_embedded_projection_stale():
    record = example_record("psu")
    normalized = normalize_record(record)
    assert normalized["ok"], normalized
    infobox = dict(normalized["infobox_fields"])
    infobox["정격 출력"] = "999 W"
    text = "{{PSU\n" + "\n".join(f"|{k}={v}" for k, v in infobox.items()) + "\n}}"
    result = analyze_page(page("Changed PSU", text), entry("Changed PSU"))
    assert result["status"] == "stale_or_invalid_projection"
    assert not result["projection_valid"]
    assert result["agent_ready_candidate"] is False


def test_test_title_is_review_flag_not_auto_exclusion():
    result = analyze_page(
        page("TestPSU", "{{PSU|이름=TestPSU|정격 출력=850W}}"),
        entry("TestPSU"),
    )
    assert result["review_test_title"] is True
    assert result["document_status"] == "unspecified"


def test_scan_batches_and_reports_no_writes():
    definitions = {
        "PSU": [
            {"pageid": 10, "title": "A"},
            {"pageid": 20, "title": "B"},
        ]
    }
    pages = {
        "A": page("A", "{{PSU|이름=A|정격 출력=750W}}", page_id=10),
        "B": page("B", "{{PSU|이름=B|폼팩터=SFX}}", page_id=20),
    }
    api = FakeAPI(definitions, pages)
    report = scan(api, categories={"psu": {"template": "PSU"}}, batch_size=1)
    assert report["writes"] == "none"
    assert report["total_pages"] == 2
    assert report["counts"] == {"legacy_without_projection": 2}
    assert api.calls == [["A"], ["B"]]
    assert all(row["wiki_revision_id"] == 17 for row in report["rows"])


def test_multiple_product_templates_are_not_migrated_automatically():
    result = analyze_page(
        page("Ambiguous", "{{PSU|이름=A}}{{Case|이름=A}}"),
        {
            "page_id": 1,
            "page_title": "Ambiguous",
            "templates": ["PSU", "Case"],
            "categories": ["psu", "case"],
        },
    )
    assert result["status"] == "multiple_product_templates"
    assert result["wiki_revision_id"] == 17
    assert not result["projection_valid"]


@pytest.mark.parametrize("slots", [{}, {"main": {}}, {"main": {"content": None}}])
def test_omitted_or_hidden_content_is_not_reported_as_missing_projection(slots):
    snapshot = page("Unavailable", "")
    snapshot["revisions"][0]["slots"] = slots
    result = analyze_page(snapshot, entry("Unavailable"))
    assert result["status"] == "missing_wikitext"
    assert result["wiki_revision_id"] == 17
    assert not result.get("agent_ready_candidate", False)


def _normalized_psu_wikitext(*, source_ids=None):
    normalized = normalize_record(example_record("psu"))
    assert normalized["ok"], normalized["errors"]
    params = dict(normalized["infobox_fields"])
    if source_ids is not None:
        payload = json.loads(
            params["정규화 사양"].removeprefix("<nowiki>").removesuffix("</nowiki>")
        )
        payload["fields"]["rated_output"]["source_ids"] = source_ids
        params["정규화 사양"] = "<nowiki>" + json.dumps(payload, ensure_ascii=False) + "</nowiki>"
    return "{{PSU\n" + "\n".join(f"|{key}={value}" for key, value in params.items()) + "\n}}"


def test_source_linked_field_count_never_claims_external_verification():
    report = analyze_page(
        page("Source-linked PSU", _normalized_psu_wikitext()),
        entry("Source-linked PSU"),
    )
    assert report["status"] == "valid_projection"
    assert report["asserted_field_count"] > 0
    assert report["source_linked_field_count"] == report["asserted_field_count"]
    assert report["agent_ready_candidate"] is True
    assert "verified_field_count" not in report


def test_valid_projection_with_dangling_or_malformed_source_refs_is_not_ready():
    for source_ids in (["unlisted"], ["s1", "unlisted"], [["invalid"]], []):
        report = analyze_page(
            page("Unverified PSU", _normalized_psu_wikitext(source_ids=source_ids)),
            entry("Unverified PSU"),
        )
        assert report["status"] == "valid_projection"
        assert report["source_linked_field_count"] < report["asserted_field_count"]
        assert report["agent_ready_candidate"] is False


def test_valid_test_title_is_audited_but_not_marked_agent_ready():
    report = analyze_page(
        page("Test Example PSU", _normalized_psu_wikitext()),
        entry("Test Example PSU"),
    )
    assert report["status"] == "valid_projection"
    assert report["review_test_title"] is True
    assert report["agent_ready_candidate"] is False

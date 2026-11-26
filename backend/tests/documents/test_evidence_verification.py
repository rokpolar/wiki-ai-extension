"""Sources are checked against what the server itself read; nothing here blocks publishing."""

import time

import pytest

from app.documents.evidence import check_source, normalize, verify
from app.integrations.mediawiki.revisions import PageSnapshot
from app.sources import snapshots

URL = "https://www.tomshardware.com/reviews/crucial-t700-ssd-review"
PAGE = {
    "success": True,
    "requested_url": URL,
    "final_url": URL + "/",
    "canonical_url": URL,
    "status": 200,
    "title": "Crucial T700 SSD Review: The Temporary King",
    "text": "The Crucial T700 is available at 1TB, 2TB, and 4TB capacities.",
    "tables": [
        {
            "rows": [
                ["Product", "1TB", "2TB", "4TB"],
                ["Sequential Read", "11,700 MBps", "12,400 MBps", "12,400 MBps"],
                ["Endurance (TBW)", "600TB", "1,200TB", "2,400TB"],
                ["Warranty", "5-Year", "5-Year", "5-Year"],
            ]
        }
    ],
    "truncations": [],
    "checked_at": "2026-11-27T00:00:00Z",
}


def source(**extra):
    return {
        "source_id": "spec",
        "kind": "review",
        "url": URL,
        "evidence": "Specifications: Sequential Read 11,700 / 12,400 MBps; Endurance (TBW) 600TB / 1,200TB / 2,400TB",
        "targets": ["infobox:내구성"],
        "applies_to": {"model": "T700"},
        **extra,
    }


BOXES = [("", {"내구성": "600 / 1200 / 2400 TBW", "출시일": "2023년 5월 30일"})]


@pytest.fixture
def read_page():
    return snapshots.save(dict(PAGE), "fetch_source_url")


def test_a_snapshot_keeps_the_text_the_caller_saw_and_finds_it_by_url(read_page):
    stored = snapshots.get(read_page)
    assert stored["success"] and stored["http_status"] == 200
    assert "Sequential Read | 11,700 MBps" in stored["content"]
    assert "checked_at" not in stored["content"] and stored["content_hash"]
    # Fragment, trailing slash and host case do not matter.
    assert snapshots.latest_for(URL.replace("www.tom", "WWW.TOM") + "/#specs")["snapshot_id"] == (
        read_page
    )
    assert snapshots.describe(stored).keys() >= {"snapshot_id", "fetched_at", "content_hash"}
    assert "content" not in snapshots.describe(stored)


def test_a_quote_on_the_page_with_matching_row_values_is_server_verified(read_page):
    report = check_source(source(), model="T700", boxes=BOXES)
    assert report["level"] == "server_verified", report
    assert report["snapshot_id"] == read_page
    assert report["checks"]["rows"] == {"내구성": True}
    assert report["checks"]["missing_numbers"] == [] and report["checks"]["model_named"]


@pytest.mark.parametrize(
    "change, reason",
    [
        ({"evidence": "Sequential Read 11,900 MBps"}, "evidence_numbers_not_in_source"),
        (
            {"evidence": "Sequential Read 11,700 MBps measured with fresh firmware on PCIe lanes"},
            "evidence_text_not_in_source",
        ),
        ({"evidence": "Endurance (TBW) 600TB"}, "row_values_not_in_evidence"),
        ({"evidence": ""}, "no_evidence"),
    ],
)
def test_a_quote_that_does_not_match_is_unverified_with_its_reason(read_page, change, reason):
    report = check_source(source(**change), model="T700", boxes=BOXES)
    assert report["level"] == "unverified" and reason in report["reasons"]


def test_a_page_that_never_names_the_model_or_revision_is_not_verified(read_page):
    assert "model_not_in_source" in check_source(source(), model="T705", boxes=BOXES)["reasons"]
    scoped = source(applies_to={"model": "T700", "hardware_revision": "Rev. B"})
    assert "revision_not_in_source" in check_source(scoped, model="T700")["reasons"]


def test_an_unreachable_source_is_never_taken_as_read():
    for suffix, status, kind in (("-gone", 404, "not_found"), ("-blocked", 200, "remote_block")):
        snapshots.save(
            {"success": False, "requested_url": URL + suffix, "status": status, "error_type": kind},
            "fetch_source_url",
        )
    gone = check_source(source(url=URL + "-gone"), model="T700")
    assert gone["level"] == "unverified" and "server_read_failed:not_found" in gone["reasons"]
    # A page the server was blocked from stays what the caller reported, never verified.
    blocked = check_source(source(url=URL + "-blocked"), model="T700")
    assert blocked["level"] == "client_reported"
    assert "server_read_blocked:remote_block" in blocked["reasons"]


def test_a_bot_challenge_page_is_a_blocked_fetch_not_an_empty_read(monkeypatch):
    from app.integrations.http import FetchResult
    from app.sources import pages, product

    html = (
        '<html><head><script src="/_Incapsula_Resource?SWJIYLWA=1"></script></head>'
        "<body><iframe></iframe></body></html>"
    )
    challenge = FetchResult(URL, 200, {"content-type": "text/html"}, html.encode())
    monkeypatch.setattr(pages, "fetch", lambda url: challenge)
    monkeypatch.setattr(product, "fetch", lambda url: challenge)
    for result in (pages.fetch_page_text(URL), product.fetch_product_source(URL)):
        assert result["success"] is False and result["error_type"] == "remote_block"


def test_a_capacity_in_gb_is_cited_by_its_tb_value(read_page):
    report = check_source(
        source(evidence="Product 1TB / 2TB / 4TB", targets=["infobox:용량"]),
        model="T700",
        boxes=[("", {"용량": "1000 / 2000 / 4000 GB"})],
    )
    assert report["checks"]["rows"] == {"용량": True}


def test_a_source_the_server_never_read_stays_client_reported():
    report = check_source(source(url="https://example.com/never-fetched"), model="T700")
    assert report["level"] == "client_reported" and report["reasons"] == ["no_server_read"]


def test_a_snapshot_id_must_belong_to_the_cited_url(read_page):
    other = snapshots.save(
        {
            **PAGE,
            "requested_url": "https://example.com/other",
            "final_url": None,
            "canonical_url": None,
        },
        "fetch_source_url",
    )
    report = check_source(source(snapshot_id=other), model="T700", boxes=BOXES)
    # The wrong snapshot is refused; the URL's own snapshot is used instead.
    assert "snapshot_url_mismatch" in report["reasons"] and report["snapshot_id"] == read_page


def test_conflicts_user_material_and_the_summary(read_page):
    user = {"source_id": "u", "kind": "user_provided", "evidence": "x", "targets": ["document"]}
    cited = [source(), source(source_id="other", url="https://example.com/never-fetched"), user]
    result = verify(
        cited,
        model="T700",
        boxes=BOXES,
        conflicts=[{"field": "endurance", "source_ids": ["other"]}],
    )
    assert result["levels"] == {"server_verified": 1, "conflicting": 1, "not_checked": 1}
    assert result["claims"] == "partly_verified" and not result["server_source_verified"]
    # Each web source carries its level into the record; user material does not.
    assert cited[0]["verification"] == {"level": "server_verified", "snapshot_id": read_page}
    assert "verification" not in user
    assert verify([user])["claims"] == "unverified"


def test_normalizing_reads_separators_units_and_marks_the_same_way():
    assert normalize("11,700MBps™ (TBW): 1.4-in") == "11700 mbps tbw 1.4 in"


def test_old_snapshots_are_pruned(monkeypatch, read_page):
    later = time.time() + (snapshots.RETENTION_DAYS + 1) * 86400
    monkeypatch.setattr(snapshots.time, "time", lambda: later)
    snapshots.save({**PAGE, "requested_url": "https://example.com/new"}, "fetch_source_url")
    assert snapshots.get(read_page) is None


def test_a_validated_page_publishes_each_sources_level(read_page, monkeypatch):
    from app.documents import candidates
    from app.products.projection import PARAMETER, load_projection
    from app.wikitext.infobox import infobox_params

    monkeypatch.setattr(candidates, "get_template_data", lambda *a: None)
    text = (
        "{{SSD\n|이름=Crucial T700\n|제조사=Crucial\n|용량=1000 / 2000 / 4000 GB\n"
        "|내구성=600 / 1200 / 2400 TBW\n}}\n본문."
    )
    cite = source(
        evidence="Product 1TB / 2TB / 4TB; Endurance (TBW) 600TB / 1,200TB / 2,400TB",
        targets=["infobox:용량", "infobox:내구성"],
        read_status="observed",
        locator="Specifications",
        checked_at="2026-11-27",
    )
    result = candidates.validate(
        "Crucial T700",
        text,
        PageSnapshot("Crucial T700", True, 8, "t", "본문.", "u"),
        product={"category": "ssd", "manufacturer": "Crucial", "model": "T700"},
        sources=[cite],
    )
    assert not result["errors"], result["errors"]
    assert result["verification"]["claims"] == "server_verified"
    assert result["verification"]["sources"][0]["checks"]["rows"] == {"용량": True, "내구성": True}
    stored = load_projection(infobox_params(result["wikitext"], "SSD")[PARAMETER])
    assert stored["sources"][0]["verification"]["level"] == "server_verified"

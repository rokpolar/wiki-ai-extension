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
    assert normalize("11,700MBps™ (TBW): 1.4-in") == "11700 mb / s tbw 1.4 in"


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


def test_submit_checks_the_same_read_as_validate_after_a_new_fetch(read_page):
    cited = source()
    first = verify([dict(cited)], model="T700", boxes=BOXES)
    assert first["sources"][0]["snapshot_id"] == read_page
    # The URL is fetched again and now reads differently.
    snapshots.save({**PAGE, "tables": [], "text": "Page moved."}, "fetch_source_url")
    assert verify([dict(cited)], model="T700", boxes=BOXES)["claims"] == "unverified"
    pinned = verify([dict(cited)], model="T700", boxes=BOXES, pins={"spec": read_page})
    assert pinned["sources"][0]["snapshot_id"] == read_page
    assert pinned["claims"] == first["claims"] == "server_verified"


M2_URL = "https://example.com/ssd-2tb"
M2_PAGE = {
    "success": True,
    "requested_url": M2_URL,
    "status": 200,
    "text": "Example X9 M.2 NVMe SSD with PCIe 4.0 and USB 2.0 support, sold as a 4TB drive. "
    "최대 읽기 속도 7,450MB/s. Boost clock 5200 MHz. Weight 1200 g. "
    "Sequential read 12.4 GB/s. PCB Rev. A board.",
}


@pytest.fixture
def m2_page():
    return snapshots.save(dict(M2_PAGE), "fetch_source_url")


def m2(evidence, targets, **extra):
    return {
        "source_id": "m2",
        "kind": "official",
        "url": M2_URL,
        "evidence": evidence,
        "targets": targets,
        "applies_to": {"model": "X9"},
        **extra,
    }


@pytest.mark.parametrize(
    "evidence, row",
    [
        ("2 TB", "2000 GB"),  # a 2 that is only M.2 or USB 2.0 on the page
        ("Example X9 M.2 NVMe SSD with PCIe 4.0", "4000 GB"),  # PCIe 4.0 is not 4 TB
    ],
)
def test_a_bare_or_unrelated_number_never_verifies_a_measured_row(m2_page, evidence, row):
    report = check_source(m2(evidence, ["infobox:용량"]), model="X9", boxes=[("", {"용량": row})])
    assert report["level"] == "unverified", report


@pytest.mark.parametrize(
    "row, evidence",
    [
        ("4000GB", "Example X9 M.2 NVMe SSD sold as a 4TB drive"),
        ("5.2 GHz", "Example X9 Boost clock 5200 MHz"),
        ("1.2 kg", "Example X9 drive Weight 1200 g"),
        ("12400 MB/s", "Example X9 Sequential read 12.4 GB/s"),
    ],
)
def test_a_row_is_cited_in_another_unit_by_an_exact_scale(m2_page, row, evidence):
    report = check_source(m2(evidence, ["infobox:x"]), model="X9", boxes=[("", {"x": row})])
    assert report["checks"]["rows"] == {"x": True}, report


def test_a_korean_quote_with_particles_reads_as_the_page(m2_page):
    report = check_source(m2("Example X9 최대 읽기 속도는 7450MB/s", []), model="X9")
    assert report["level"] == "server_verified", report


def test_a_short_revision_label_needs_a_revision_word(m2_page):
    named = check_source(
        m2("Example X9 PCB Rev. A board", [], applies_to={"model": "X9", "hardware_revision": "A"}),
        model="X9",
    )
    assert named["checks"]["revision_named"] is True
    # "a" in "available" or the number 2 elsewhere never names revision A or 2.
    for label in ("B", "2", "1.0"):
        scoped = m2(
            "Example X9 M.2 NVMe SSD", [], applies_to={"model": "X9", "hardware_revision": label}
        )
        assert "revision_not_in_source" in check_source(scoped, model="X9")["reasons"], label


def test_revision_targets_find_their_box_and_unscoped_rows_check_every_box(read_page):
    boxes = [("Rev. A", {"내구성": "600 TBW"}), ("Rev. B", {"내구성": "999 TBW"})]
    scoped = check_source(source(targets=["infobox:내구성@A"]), model="T700", boxes=boxes)
    assert scoped["checks"]["rows"] == {"내구성@Rev. A": True}
    every = check_source(source(), model="T700", boxes=boxes)
    assert every["checks"]["rows"] == {"내구성@Rev. A": True, "내구성@Rev. B": False}
    assert "row_values_not_in_evidence" in every["reasons"]


def test_a_date_row_is_checked(read_page):
    snapshots.save(
        {
            **PAGE,
            "requested_url": URL + "-launch",
            "text": "Crucial T700 launched May 30, 2023 worldwide.",
        },
        "fetch_source_url",
    )
    launch = dict(url=URL + "-launch", targets=["infobox:출시일"])
    ok = check_source(
        source(evidence="Crucial T700 launched May 30, 2023", **launch),
        model="T700",
        boxes=BOXES,
        dates={"출시일"},
    )
    assert ok["checks"]["rows"] == {"출시일": True}, ok
    wrong = check_source(
        source(evidence="Crucial T700 launched worldwide", **launch),
        model="T700",
        boxes=BOXES,
        dates={"출시일"},
    )
    assert wrong["checks"]["rows"] == {"출시일": False}


def test_a_shared_canonical_never_picks_another_pages_snapshot():
    first = snapshots.save(
        {
            **PAGE,
            "requested_url": "https://example.com/sku-2tb",
            "canonical_url": "https://example.com/family",
        },
        "fetch_source_url",
    )
    snapshots.save(
        {
            **PAGE,
            "requested_url": "https://example.com/sku-4tb",
            "canonical_url": "https://example.com/family",
        },
        "fetch_source_url",
    )
    assert snapshots.latest_for("https://example.com/sku-2tb")["snapshot_id"] == first
    assert snapshots.latest_for("https://example.com/family") is None


def test_a_successful_read_wins_over_a_later_failed_one(read_page):
    snapshots.save(
        {"success": False, "requested_url": URL, "status": 200, "error_type": "timeout"},
        "fetch_source_url",
    )
    assert snapshots.latest_for(URL)["snapshot_id"] == read_page


def test_a_signed_url_is_never_kept():
    signed = {
        **PAGE,
        "requested_url": "https://cdn.example.com/a.html?X-Amz-Signature=abc&X-Amz-Expires=60",
    }
    assert snapshots.save(signed, "fetch_source_url") is None


def test_a_real_page_that_loads_a_protection_script_is_not_a_challenge():
    from app.sources.errors import challenge_failure

    page = (
        '<html><head><script src="/_Incapsula_Resource?x=1"></script></head><body>'
        + "Spec table. " * 60
        + "</body></html>"
    )
    assert challenge_failure(URL, 200, page) is None


def test_a_row_without_numbers_is_listed_not_failed(read_page):
    report = check_source(
        source(
            evidence="Endurance (TBW) 600TB / 1,200TB / 2,400TB and LPDDR4 DRAM",
            targets=["infobox:내구성", "infobox:DRAM 여부"],
        ),
        model="T700",
        boxes=[("", {"내구성": "600 / 1200 / 2400 TBW", "DRAM 여부": "예"})],
    )
    assert report["checks"]["rows"] == {"내구성": True}
    assert report["checks"]["rows_not_compared"] == ["DRAM 여부"]


R2_URL = "https://example.com/r2"


def r2(text, evidence, row, value, **extra):
    snapshots.save(
        {"success": True, "requested_url": R2_URL, "status": 200, "text": text}, "fetch_source_url"
    )
    cite = {
        "source_id": "r",
        "kind": "official",
        "url": R2_URL,
        "evidence": evidence,
        "targets": [f"infobox:{row}"],
        "applies_to": {"model": "Z1"},
    }
    return check_source({**cite, **extra}, model="Z1", boxes=[("", {row: value})], dates={"출시일"})


@pytest.mark.parametrize(
    "text, row, value",
    [
        ("Z1 board with Intel I226-V 2.5Gbps LAN", "메모리", "2.5 GB"),
        ("Z1 board with Intel I226-V 2.5Gbps LAN", "속도", "2500 MB/s"),
        ("Z1 drive capacity 600 TB total", "내구성", "600 TBW"),
        ("Z1 drive workload 180 TB/year rated", "용량", "180 TB"),
    ],
)
def test_rates_sizes_and_endurance_are_different_units(text, row, value):
    report = r2(text, text, row, value)
    assert report["checks"]["rows"] == {row: False}, report


def test_endurance_written_as_tb_under_a_tbw_heading_still_counts():
    text = "Z1 Endurance (TBW) 600TB rated"
    assert r2(text, text, "내구성", "600 TBW")["checks"]["rows"] == {"내구성": True}


@pytest.mark.parametrize(
    "evidence, row, value",
    [
        ("Z1 drive sold as a 2 TB drive", "폼팩터", "M.2"),
        ("Z1 drive with 4 TB capacity", "인터페이스", "PCIe 4.0"),
        ("Z1 board with 5 year warranty", "메모리 규격", "DDR5"),
        ("Z1 memory 8 GB / 16 GB kit", "코어/스레드", "8 코어 / 16 스레드"),
    ],
)
def test_a_version_like_number_needs_its_word(evidence, row, value):
    assert r2(evidence, evidence, row, value)["checks"]["rows"] == {row: False}


def test_a_version_like_number_beside_its_word_counts():
    text = "Z1 drive PCIe 4.0 x4 NVMe M.2 2280"
    assert r2(text, text, "인터페이스", "PCIe 4.0 x4")["checks"]["rows"] == {"인터페이스": True}


@pytest.mark.parametrize(
    "evidence, value, ok",
    [
        ("Z1 launched May 30, 2023 worldwide", "2023년 5월 30일", True),
        ("Z1 출시일 2023년 5월 30일 확정", "2023년 5월 30일", True),
        ("Z1 launched 2023-05-30 worldwide", "2023년 5월 30일", True),
        ("Z1 launched May 30, 2023, 1 TB model", "2023년 5월 1일", False),
        ("Z1 launched May 30, 2023, 1 TB model", "2023년 1월 30일", False),
        ("Z1 5 year warranty introduced in 2023", "2023년 5월", False),
    ],
)
def test_a_date_must_be_written_as_a_date(evidence, value, ok):
    assert r2(evidence, evidence, "출시일", value)["checks"]["rows"] == {"출시일": ok}


@pytest.mark.parametrize(
    "text, value", [("Z1 drive M.2 / 4 TB", "2 TB"), ("Z1 drive PCIe 4.0 x4 / 2 TB", "4 TB")]
)
def test_a_slash_never_gives_a_unit_to_a_name(text, value):
    assert r2(text, text, "용량", value)["checks"]["rows"] == {"용량": False}


def test_a_revision_target_naming_no_box_fails(read_page):
    boxes = [("Rev. A", {"내구성": "600 TBW"}), ("Rev. B", {"내구성": "1200 TBW"})]
    report = check_source(source(targets=["infobox:내구성@C"]), model="T700", boxes=boxes)
    assert report["checks"]["rows"] == {"내구성@C": False} and report["level"] == "unverified"


def test_an_english_row_without_numbers_is_compared():
    text = "Z1 drive uses the NVMe protocol"
    assert r2(text, text, "프로토콜", "NVMe")["checks"]["rows"] == {"프로토콜": True}
    assert r2(text, text, "프로토콜", "AHCI")["checks"]["rows"] == {"프로토콜": False}


def test_one_word_beside_a_measured_number_is_enough():
    text = "Z1 Endurance 600 TBW"
    assert "evidence_too_short" not in r2(text, "Endurance 600 TBW", "내구성", "600 TBW")["reasons"]


def test_a_signed_redirect_target_is_never_kept():
    signed = {**PAGE, "final_url": "https://cdn.example.com/spec?X-Amz-Signature=abc"}
    assert snapshots.save(signed, "fetch_source_url") is None


def test_the_newest_success_wins_across_requested_and_redirected_urls():
    snapshots.save(
        {**PAGE, "requested_url": "https://example.com/product", "final_url": None},
        "fetch_source_url",
    )
    redirected = snapshots.save(
        {
            **PAGE,
            "requested_url": "https://ex.am/short",
            "final_url": "https://example.com/product",
        },
        "fetch_source_url",
    )
    assert snapshots.latest_for("https://example.com/product")["snapshot_id"] == redirected


def test_a_bad_caller_snapshot_id_falls_back_to_the_pin(read_page):
    snapshots.save({**PAGE, "text": "changed"}, "fetch_source_url")
    report = check_source(
        source(snapshot_id="missing"), model="T700", boxes=BOXES, pinned=read_page
    )
    assert report["snapshot_id"] == read_page and "snapshot_not_found" in report["reasons"]

"""Each review finding on revision pages, reproduced as its reviewer described it."""

from copy import deepcopy

import pytest

from app.documents import pipeline
from app.products.contract import example_record
from app.products.projection import PARAMETER
from app.products.record import normalize_record
from app.products.revision_boxes import BoxKind, BoxProblem, page_boxes
from app.wikitext import render_check
from tests.products.test_revision_infoboxes import (
    BODY,
    CASE,
    DOCUMENT,
    TITLE,
    check,
    codes_of,
    derived_page,
    draft_of,
    infobox,
    infobox_without_projection,
    legacy_with,
    observe,
    observed_record,
    projection_of,
    published,
    ram_page,
    relabeled_page,
    revision_text,
    round_trip_codes,
    scoped_sources,
    snapshot_of,
    two_revisions,
    user_source,
    with_projection,
)
from tests.support.draft_publication import PRINCIPAL
from tests.support.web_documents import validate

# ─── a page with one infobox behaves as it always did ──────────────────────


def test_an_older_page_may_name_revisions_rev_a_and_a(wiki):
    # R4-13: names that one infobox per revision could not tell apart are distinct here.
    def names(data):
        for revision, (name, hardware) in zip(
            data["revisions"], (("Rev. A", "Original"), ("A", "Refresh")), strict=True
        ):
            revision.update(name=name, hardware_revision=hardware)

    legacy = legacy_with(wiki, names)
    wiki.pages[TITLE] = snapshot_of(legacy)
    revised = check(wiki, legacy.replace("소형 케이스이다.", "작은 케이스이다."))
    assert revised["ready"], revised["errors"] + revised["questions"]
    assert [r["name"] for r in projection_of(revised)["revisions"]] == ["Rev. A", "A"]


def test_a_source_for_rev_a_is_asked_about_on_a_page_for_hardware_revision_a(wiki):
    # R4-13: one infobox compares hardware revisions as identities, so Rev. A is not A.
    title = f"{TITLE} A"
    source = {
        **DOCUMENT,
        "applies_to": {"model": CASE["model"], "hardware_revision": "Rev. A"},
    }
    text = infobox("", 부피="9.95 L").replace(f"|이름={TITLE}", f"|이름={title}") + BODY
    checked = check(wiki, text, [source], title=title, product={**CASE, "hardware_revision": "A"})
    assert codes_of(checked, "questions") == ["revision_conflict"]


# ─── a changed revision page reads every row from its text ─────────────────


def wiki_edit(text):
    """The page as a direct wiki edit leaves it: Rev. B's PCIe slots changed, its projection
    untouched."""
    return text.replace("|PCIe 슬롯=3 슬롯", "|PCIe 슬롯=4 슬롯")


def test_a_prose_edit_after_a_wiki_edit_asks_for_each_rows_source(wiki):
    # R4-1: a page the wiki changed is no page the stored record certifies.
    existing = wiki_edit(published(wiki, sources=scoped_sources()))
    wiki.pages[TITLE] = snapshot_of(existing)
    prose = existing.replace("소형 케이스이다.", "작은 케이스이다.")
    checked = check(wiki, prose, [user_source("p1", "section:개요")])
    assert sorted(e["field"] for e in checked["errors"]) == [
        "infobox:PCIe 슬롯@Rev. A",
        "infobox:PCIe 슬롯@Rev. B",
        "infobox:부피",
    ]
    # Sources for each row make it ready, each revision's volume its own again.
    checked = check(wiki, prose, scoped_sources())
    assert checked["ready"], checked["errors"] + checked["questions"]
    a, b = projection_of(checked)["revisions"]
    assert (a["fields"]["volume"]["source_ids"], b["fields"]["volume"]["source_ids"]) == (
        ["u0", "va"],
        ["u0", "vb"],
    )


def test_a_row_cites_a_stored_source_by_its_named_reference(wiki):
    # R4-2
    existing = published(wiki, sources=scoped_sources())
    cited = existing.replace("|부피=9.95 L", '|부피=11 L<ref name="va"/>', 1).replace(
        "|부피=9.95 L", '|부피=11 L<ref name="vb"/>', 1
    )
    record = observe(cited)["record"]
    assert "volume" not in record["fields"]
    assert [r["fields"]["volume"]["source_ids"] for r in record["revisions"]] == [["va"], ["vb"]]
    # A reference used by name cites what the page defines for it.
    spec = {
        "source_id": "w1",
        "kind": "official",
        "locator": "Specifications 표",
        "url": "https://example.com/spec",
        "read_status": "observed",
        "evidence": "제조사 사양표",
        "targets": ["infobox:부피@Rev. A"],
    }
    existing = published(wiki, sources=[*scoped_sources(), spec])
    defined = existing.replace("|부피=9.95 L", '|부피=11 L<ref name="x"/>', 1) + (
        '\n본문.<ref name="x">[https://example.com/spec 사양]</ref>'
    )
    record = observe(defined)["record"]
    assert record["revisions"][0]["fields"]["volume"]["source_ids"] == ["w1"]


def test_a_condition_removed_from_one_infobox_leaves_that_revision(wiki):
    # R4-3
    text = (
        infobox("Rev. A", 부피="9 L (측판 포함)") + infobox("Rev. B", 부피="9 L (측판 포함)") + BODY
    )
    existing = published(wiki, text, [DOCUMENT])
    at = existing.rindex("9 L (측판 포함)")
    edited = check(
        wiki, existing[:at] + "9 L" + existing[at + len("9 L (측판 포함)") :], [DOCUMENT]
    )
    assert edited["ready"], edited["errors"] + edited["questions"]
    data = projection_of(edited)
    assert "volume" not in data["fields"]
    a, b = data["revisions"]
    assert a["fields"]["volume"]["condition"] == "측판 포함"
    assert "condition" not in b["fields"]["volume"]
    assert observe(edited["wikitext"])["projection_valid"]


def ssd_box(label, speeds):
    return (
        f"{{{{SSD\n|이름=Example Example SSD\n|버전={label}\n|제조사=Example\n"
        f"|읽기/쓰기 속도={speeds}\n}}}}\n"
    )


def test_a_conflict_on_part_of_a_composite_row_is_reported(wiki):
    # R4-4
    ssd = {"category": "ssd", "manufacturer": "Example", "model": "Example SSD"}
    conflict = {
        "field": "revisions[1].fields.read_speed",
        "source_ids": ["u0"],
        "details": "읽기 속도가 자료마다 다름",
        "severity": "optional",
    }
    for b_speeds in ("읽기 5000 MB/s / 쓰기 4000 MB/s", "읽기 4500 MB/s / 쓰기 4000 MB/s"):
        text = ssd_box("Rev. A", "읽기 5000 MB/s / 쓰기 4000 MB/s") + ssd_box("Rev. B", b_speeds)
        prepared = pipeline.prepare(
            PRINCIPAL, {}, "Example Example SSD", f"ssd-{b_speeds}", "publish", product=ssd
        )
        checked = validate(prepared, text + BODY, sources=[DOCUMENT], conflicts=[conflict])
        assert not checked["ready"]
        assert "source_conflict_unsettled" in codes_of(checked)


def test_a_new_revision_infobox_never_borrows_a_source_of_the_one_infobox_it_replaces(wiki):
    # R4-5
    published(wiki, infobox("", 부피="9 L") + BODY, [DOCUMENT, user_source("a", "infobox:부피")])
    grown = infobox("Rev. A", 부피="9 L") + infobox("Rev. B", 부피="9 L") + BODY
    checked = check(wiki, grown, [user_source("p1", "section:개요")])
    assert not checked["ready"]
    assert "infobox:부피" in {e["field"] for e in checked["errors"]}


def test_a_product_infobox_inside_other_markup_is_refused(wiki):
    # R4-6
    wrapped = infobox("Rev. A") + "<div>\n" + infobox("Rev. B") + "</div>\n" + BODY
    assert page_boxes(wrapped).problems == (BoxProblem.NESTED,)
    checked = check(wiki, wrapped)
    assert not checked["ready"] and "product_infobox_nested" in codes_of(checked)
    # One infobox without `버전` reads as it always did.
    assert page_boxes(infobox("") + "<div>{{Case|이름=X}}</div>").kind is BoxKind.SINGLE


def test_resubmitting_a_published_source_is_no_rebinding(wiki):
    # R4-7
    sources = [DOCUMENT, user_source("a1", "infobox:PCIe 슬롯@Rev. A")]
    existing = published(wiki, sources=sources)
    again = check(wiki, existing.replace("소형 케이스이다.", "작은 케이스이다."), sources)
    assert again["ready"], again["errors"] + again["questions"]
    published_a1 = next(s for s in projection_of(again)["sources"] if s["source_id"] == "a1")
    assert published_a1["applies_to"] == {"model": CASE["model"]}


def test_names_compare_in_every_script_and_a_comment_is_no_label(wiki):
    # R4-9
    by_name = (
        infobox("Rev. A").replace(f"|이름={TITLE}", "|이름=Example X 初期")
        + infobox("Rev. B").replace(f"|이름={TITLE}", "|이름=Example X 初期")
        + BODY
    )
    target = {**CASE, "model": "X 改良"}
    checked = check(wiki, by_name, title="Example X 改良", product=target)
    assert "product_identity_conflict" in codes_of(checked, "questions")
    commented = infobox("A") + infobox("A<!-- retail -->") + BODY
    assert page_boxes(commented).problems == (BoxProblem.DUPLICATE,)


def cpu_box(label, cores):
    return (
        f"{{{{CPU\n|이름=Example Example CPU\n|버전={label}\n|제조사=Example\n"
        f"|코어/스레드={cores}\n}}}}\n"
    )


def test_every_composite_row_the_generator_writes_reads_back(wiki):
    # R4-10
    cpu = {"category": "cpu", "manufacturer": "Example", "model": "Example CPU"}
    text = cpu_box("Rev. A", "6 코어") + cpu_box("Rev. B", "8 코어 / 16 스레드") + BODY
    checked = check(wiki, text, [DOCUMENT], title="Example Example CPU", product=cpu)
    assert checked["ready"], checked["errors"] + checked["questions"]
    a, b = projection_of(checked)["revisions"]
    assert a["fields"]["cores"]["value"] == 6 and "threads" not in a["fields"]
    again = check(wiki, checked["wikitext"], [DOCUMENT], title="Example Example CPU", product=cpu)
    assert again["ready"], again["errors"] + again["questions"]


def test_an_sku_row_is_read_as_it_now_stands(wiki):
    # R4-11
    black = {"sku": "EX-16", "capacity_gb": 16, "color": "black"}
    text, recheck = ram_page(wiki, [black], [{"sku": "EX-32", "capacity_gb": 32}], [DOCUMENT])
    white = recheck(text.replace('"black"', '"white"'), [DOCUMENT])
    assert white["ready"], white["errors"] + white["questions"]
    assert [s.get("color") for s in projection_of(white)["skus"] if s["sku"] == "EX-16"] == [
        "white"
    ]
    # A value of the wrong type is a bad value, never an exception.
    odd = recheck(text.replace('"capacity_gb":32', '"capacity_gb":32,"speed_mts":6000'), [DOCUMENT])
    assert not odd["ready"] and "bad_value" in codes_of(odd)


def test_appending_an_infobox_leaves_no_derivation_pointing_at_nothing(wiki):
    # R4-12
    size = "100 × 200 × 300 mm (W×D×H)"
    text = infobox("Rev. A", 사이즈=size, 부피="6 L") + infobox("Rev. B", 사이즈=size, 부피="6 L")
    existing = published(wiki, text + BODY, [DOCUMENT])

    def derive(data):
        data["fields"]["volume"]["value_origin"] = "calculated"
        data["fields"]["volume"]["derivation"] = {
            "operation": "box_volume",
            "inputs": ["/fields/dimensions"],
        }

    existing = with_projection(existing, derive)
    wiki.pages[TITLE] = snapshot_of(existing)
    grown = existing.replace(BODY, infobox("Rev. C", **{"PCIe 슬롯": "4 슬롯"}) + BODY)
    checked = check(wiki, grown, [DOCUMENT])
    assert checked["ready"], checked["errors"] + checked["questions"]
    assert "invalid_derivation" not in codes_of(checked)


# ─── round 3 partials ──────────────────────────────────────────────────────


def test_a_label_naming_a_revision_another_infobox_is_bound_to_is_refused(wiki):
    # R3-3
    existing = relabeled_page(wiki)
    wiki.pages[TITLE] = snapshot_of(existing)
    grown = existing.replace(BODY, infobox("Rev. B", 부피="9.95 L") + BODY)
    checked = check(wiki, grown)
    assert not checked["ready"] and "duplicate_revision" in codes_of(checked)
    ids = [i["revision_id"] for i in observe(grown)["infoboxes"]]
    assert len(set(ids)) == len(ids)


def test_a_source_for_two_revisions_never_backs_a_third(wiki):
    # R3-4
    ab = user_source("ab", "infobox:PCIe 슬롯@Rev. A", "infobox:PCIe 슬롯@Rev. B")
    text = revision_text().replace(BODY, infobox("Rev. C", **{"PCIe 슬롯": "4 슬롯"}) + BODY)
    existing = published(wiki, text, [DOCUMENT, ab])
    both = existing.replace("|PCIe 슬롯=2 슬롯", "|PCIe 슬롯=5 슬롯").replace(
        "|PCIe 슬롯=3 슬롯", "|PCIe 슬롯=6 슬롯"
    )
    for sources in ([DOCUMENT, ab], [DOCUMENT]):
        # Cited again or kept from the page, it never reaches Rev. C's row.
        edited = check(wiki, both, sources)
        assert edited["ready"], edited["errors"] + edited["questions"]
        evidence = {s["source_id"]: s["evidence"] for s in projection_of(edited)["sources"]}
        assert "@Rev. A" in evidence["ab"] and "@Rev. C" not in evidence["ab"]


def test_a_reordered_page_links_to_its_own_record(wiki):
    # R3-7
    existing = derived_page(wiki)
    record = observed_record(existing)
    first, second = (str(box.node) for box in page_boxes(existing).boxes)
    reordered = infobox_without_projection(second) + infobox_without_projection(first) + BODY
    assert round_trip_codes(reordered, record) == []


def test_prose_after_the_last_infobox_is_no_part_of_it():
    # R3-14
    preview = {
        "rendered_html": "<table><tr><th>Example Case · Rev. A</th></tr><tr><td>2 슬롯</td></tr>"
        "</table><table><tr><th>Example Case · Rev. B</th></tr><tr><td>9.95 L</td></tr></table>"
        "<p>B는 3 슬롯이다.</p>"
    }
    boxes = [
        ("Rev. A", {"이름": "Example Case", "PCIe 슬롯": "2 슬롯"}),
        ("Rev. B", {"이름": "Example Case", "PCIe 슬롯": "3 슬롯"}),
    ]
    assert render_check.check_boxes(preview, boxes)["missing_values"] == ["PCIe 슬롯@Rev. B"]


def test_the_format_migration_counts_infoboxes_of_one_category():
    # R3-15
    from app.cli.infobox_format import migration_plan

    cpu = "{{CPU\n|이름=Other CPU\n|제조사=Example\n}}\n"
    text = infobox("Rev. A", 부피="5L") + cpu + infobox("Rev. B", 부피="10L") + BODY
    (plan,) = migration_plan([{"title": TITLE, "wikitext": text, "revision_id": 1}], {TITLE: 1})
    boxes = page_boxes(plan["new_wikitext"]).boxes
    case_boxes = [b for b in boxes if b.category == "case"]
    assert [b.params["부피"] for b in case_boxes] == ["5 L", "10 L"]


def test_the_record_cli_holds_a_revision_record_to_the_revision_rules(capsys, tmp_path):
    # R3-16
    import json

    from app.cli.product_operations import main

    record = two_revisions()
    record["revisions"][0]["fields"]["volume"] = record["fields"]["volume"]
    path = tmp_path / "record.json"
    path.write_text(json.dumps(record))
    main(["normalize-record", str(path)])
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] is False
    assert "revision_field_in_common" in [e["code"] for e in out["errors"]]


# ─── round 5 ───────────────────────────────────────────────────────────────


def test_a_citation_added_to_an_unchanged_page_backs_only_the_row_it_targets(wiki):
    # R5-1: the stored record stays whole; a note for the whole document backs no row.
    existing = published(wiki, sources=scoped_sources())
    stored = projection_of({"wikitext": existing})
    note = {**DOCUMENT, "source_id": "d2", "evidence": "사용자 메모"}
    n1 = user_source("n1", "infobox:부피@Rev. A", revision="Rev. A")
    for sources in ([note, n1], [n1]):
        checked = check(wiki, existing, sources)
        assert checked["ready"], checked["errors"] + checked["questions"]
        data = projection_of(checked)
        expected = deepcopy(stored["revisions"])
        expected[0]["fields"]["volume"]["source_ids"].append("n1")
        assert data["fields"] == stored["fields"]
        assert [r["fields"] for r in data["revisions"]] == [r["fields"] for r in expected]


def test_a_citation_for_one_revision_splits_a_common_fact(wiki):
    # R5-1: only the revision the target names gains the source.
    existing = published(wiki, sources=[DOCUMENT])
    common = projection_of({"wikitext": existing})["fields"]["volume"]
    n1 = user_source("n1", "infobox:부피@Rev. A", revision="Rev. A")
    checked = check(wiki, existing, [{**DOCUMENT, "source_id": "d2"}, n1])
    assert checked["ready"], checked["errors"] + checked["questions"]
    data = projection_of(checked)
    a, b = data["revisions"]
    assert "volume" not in data["fields"]
    assert a["fields"]["volume"] == {**common, "source_ids": [*common["source_ids"], "n1"]}
    assert b["fields"]["volume"] == common


def test_a_reread_row_keeps_how_its_unchanged_value_was_derived(wiki):
    # R5-2: a calculated volume stays calculated when another revision's row changes.
    size = "100 × 200 × 300 mm (W×D×H)"
    text = infobox("Rev. A", 사이즈=size, 부피="6 L", **{"PCIe 슬롯": "2 슬롯"}) + infobox(
        "Rev. B", 사이즈=size, 부피="6 L", **{"PCIe 슬롯": "3 슬롯"}
    )
    existing = published(wiki, text + BODY, [DOCUMENT])

    def derive(data):
        data["fields"]["volume"]["value_origin"] = "calculated"
        data["fields"]["volume"]["derivation"] = {
            "operation": "box_volume",
            "inputs": ["/fields/dimensions"],
        }

    existing = with_projection(existing, derive)
    wiki.pages[TITLE] = snapshot_of(existing)
    edited = check(wiki, existing.replace("|PCIe 슬롯=3 슬롯", "|PCIe 슬롯=4 슬롯"), [DOCUMENT])
    assert edited["ready"], edited["errors"] + edited["questions"]
    volume = projection_of(edited)["fields"]["volume"]
    assert volume["value_origin"] == "calculated"
    assert volume["derivation"] == {"operation": "box_volume", "inputs": ["/fields/dimensions"]}
    # Once one revision's size changes, that revision's volume is no longer derived from it.
    smaller = "100 × 200 × 150 mm (W×D×H)"
    at = existing.rindex(size)
    resized = check(wiki, existing[:at] + smaller + existing[at + len(size) :], [DOCUMENT])
    assert resized["ready"], resized["errors"] + resized["questions"]
    assert "invalid_derivation" not in codes_of(resized)


def test_a_web_edit_of_a_new_revision_page_is_refused_without_its_projection(wiki, monkeypatch):
    # R5-3: as for a published page, the rows changed and validation must rebuild it.
    from app.drafts import review as draft_review

    text, saved = draft_of(wiki, monkeypatch, revision_text(), scoped_sources())
    edited = text.replace("|PCIe 슬롯=3 슬롯", "|PCIe 슬롯=4 슬롯")
    with pytest.raises(ValueError, match="revision_projection_required"):
        draft_review.save_edit(
            PRINCIPAL, saved["draft_id"], saved["content_hash"], edited, {}, "pcie"
        )


def test_a_record_of_an_older_page_makes_the_infobox_it_always_made():
    # R5-4: one infobox without `버전`, read back valid, as on main.
    record = example_record("case")
    record["product_id"] = "case:example:existing-id"
    record["revisions"] = [{"name": "V1", "fields": deepcopy(record["fields"])}]
    result = normalize_record(record)
    assert result["ok"], result["errors"]
    box = result["infobox_fields"]
    assert "버전" not in box and PARAMETER in box
    text = "{{Case\n" + "\n".join(f"|{k}={v}" for k, v in box.items()) + "\n}}"
    title = "Example Example Model"
    assert observe_titled(text, title)["projection_valid"]


def observe_titled(text, title):
    from app.products.wiki_record import read

    return read(snapshot_of(text, title=title), {"category": "case"})


# ─── round 6 ───────────────────────────────────────────────────────────────

SIZE = "100 × 200 × 300 mm (W×D×H)"


def common_derived_page(wiki):
    """Rev. A and Rev. B sharing one size and the volume calculated from it."""
    text = infobox("Rev. A", 사이즈=SIZE, 부피="6 L", **{"PCIe 슬롯": "2 슬롯"}) + infobox(
        "Rev. B", 사이즈=SIZE, 부피="6 L", **{"PCIe 슬롯": "3 슬롯"}
    )
    existing = published(wiki, text + BODY, [DOCUMENT])

    def derive(data):
        data["fields"]["volume"]["value_origin"] = "calculated"
        data["fields"]["volume"]["derivation"] = {
            "operation": "box_volume",
            "inputs": ["/fields/dimensions"],
        }

    existing = with_projection(existing, derive)
    wiki.pages[TITLE] = snapshot_of(existing)
    return existing


def test_citing_an_input_row_backs_each_volume_calculated_from_it(wiki):
    # R6-1: a calculated fact cites its inputs' sources once a citation reaches an input.
    existing = derived_page(wiki)
    for source, cited in (
        (user_source("n2", "infobox:사이즈@Rev. A", revision="Rev. A"), [True, False]),
        (user_source("n3", "infobox:사이즈"), [True, True]),
    ):
        checked = check(wiki, existing, [source])
        assert checked["ready"], checked["errors"] + checked["questions"]
        for revision, expected in zip(projection_of(checked)["revisions"], cited, strict=True):
            volume = revision["fields"]["volume"]
            assert volume["value_origin"] == "calculated"
            assert (source["source_id"] in volume["source_ids"]) is expected


def test_citing_the_input_of_a_common_calculated_volume_keeps_it_calculated(wiki):
    # R6-1: unscoped, the common volume cites the source; for one revision, the volume
    # becomes each revision's own, calculated from that revision's size.
    existing = common_derived_page(wiki)
    every = check(wiki, existing, [user_source("n3", "infobox:사이즈")])
    assert every["ready"], every["errors"] + every["questions"]
    volume = projection_of(every)["fields"]["volume"]
    assert volume["value_origin"] == "calculated" and "n3" in volume["source_ids"]
    one = check(wiki, existing, [user_source("n2", "infobox:사이즈@Rev. A", revision="Rev. A")])
    assert one["ready"], one["errors"] + one["questions"]
    data = projection_of(one)
    assert "volume" not in data["fields"]
    for index, revision in enumerate(data["revisions"]):
        assert revision["fields"]["volume"]["derivation"] == {
            "operation": "box_volume",
            "inputs": [f"/revisions/{index}/fields/dimensions"],
        }
    assert ["n2" in r["fields"]["volume"]["source_ids"] for r in data["revisions"]] == [
        True,
        False,
    ]


def test_a_web_edit_growing_a_new_draft_into_a_revision_page_is_refused(wiki, monkeypatch):
    # R6-2: one infobox gains a `버전` and a second infobox; no projection backs the rows.
    from app.drafts import review as draft_review

    single = infobox("", 부피="9.95 L", **{"PCIe 슬롯": "2 슬롯"}) + BODY
    text, saved = draft_of(wiki, monkeypatch, single, [DOCUMENT])
    grown = text.replace("|PCIe 슬롯=2 슬롯", "|버전=Rev. A\n|PCIe 슬롯=2 슬롯", 1).replace(
        BODY, infobox("Rev. B", 부피="9.95 L", **{"PCIe 슬롯": "3 슬롯"}) + BODY
    )
    with pytest.raises(ValueError, match="revision_projection_required"):
        draft_review.save_edit(
            PRINCIPAL, saved["draft_id"], saved["content_hash"], grown, {}, "grow"
        )


def unmatched(checked):
    return [e["field"] for e in checked["errors"] if e["code"] == "source_target_unmatched"]


def test_a_citation_of_a_revision_no_infobox_shows_is_reported(wiki):
    # R6-3: on an unchanged and on a changed page alike.
    existing = published(wiki, sources=scoped_sources())
    stray = user_source("n1", "infobox:부피@Rev. C", revision="Rev. C")
    assert unmatched(check(wiki, existing, [stray])) == ["infobox:부피@Rev. C"]
    changed = check(wiki, wiki_edit(existing), [*scoped_sources(), stray])
    assert unmatched(changed) == ["infobox:부피@Rev. C"]


def test_a_citation_of_an_sku_row_showing_only_shared_skus_backs_that_revisions_sku(wiki):
    # R6-3: Rev. B's row shows only a SKU both revisions share. As a changed page reads it,
    # the cited SKU becomes each revision's own and only Rev. B's cites the source.
    kit16, kit32 = {"sku": "EX-16", "capacity_gb": 16}, {"sku": "EX-32", "capacity_gb": 32}
    text, again = ram_page(wiki, [kit16, kit32], [kit16], [DOCUMENT])
    stray = user_source("n1", "infobox:SKU 사양@Rev. B", revision="Rev. B", model="Example RAM")
    changed = text.replace('{"sku":"EX-32","capacity_gb":32}', '{"sku":"EX-64","capacity_gb":64}')
    assert changed != text
    for page, sources in ((text, [stray]), (changed, [DOCUMENT, stray])):
        checked = again(page, sources)
        assert checked["ready"], checked["errors"] + checked["questions"]
        cited = {
            (s["sku"], s.get("hardware_revision")): "n1" in s["source_ids"]
            for s in projection_of(checked)["skus"]
        }
        assert cited[("EX-16", "A")] is False and cited[("EX-16", "B")] is True


def test_a_citation_of_a_row_one_infobox_does_not_show_stays_silent(wiki):
    # R6-3: as on main, a page with one infobox ignores a target no row matches.
    text = infobox("", 부피="9.95 L") + BODY
    for target in ("infobox:PCIe 슬롯", "infobox:부피@Rev. C"):
        checked = check(wiki, text, [DOCUMENT, user_source("n1", target)])
        assert checked["ready"], checked["errors"] + checked["questions"]


# ─── PR review ─────────────────────────────────────────────────────────────


def test_a_source_of_another_revision_or_model_never_backs_a_row_on_read(wiki):
    # P1: Rev. B's row cites a Rev. A source, or one of another model, by its name.
    other = {**user_source("m1", "section:개요"), "applies_to": {"model": "Other Case"}}
    existing = with_projection(
        published(wiki, sources=scoped_sources()), lambda data: data["sources"].append(other)
    )
    for name, reason in (("a1", "revision_conflict"), ("m1", "model_conflict")):
        row = f'4 슬롯<ref name="{name}"/>'
        observed = observe(existing.replace("|PCIe 슬롯=3 슬롯", f"|PCIe 슬롯={row}"))
        slots = observed["revision_views"][1]["fields"]["pcie_slots"]
        assert slots["value"] == 4 and name not in slots.get("source_ids", [])
        assert {
            "field": "pcie_slots",
            "raw_value": row,
            "revision": "Rev. B",
            "reason": reason,
        } in observed["unresolved_fields"]


def official(source_id, url, target):
    return {
        "source_id": source_id,
        "kind": "official",
        "url": url,
        "read_status": "observed",
        "evidence": f"{source_id} 사양표",
        "locator": "Specifications 표",
        "targets": [target],
    }


def test_references_of_different_groups_cite_their_own_definitions(wiki):
    # P2: two groups each define a reference named `spec`; each infobox cites its own group's.
    sources = [*scoped_sources(), official("sa", "https://a.test/spec", "infobox:부피@Rev. A")]
    sources.append(official("sb", "https://b.test/spec", "infobox:부피@Rev. B"))
    existing = published(wiki, sources=sources)
    grouped = (
        existing.replace("|부피=9.95 L", '|부피=11 L<ref group="A" name="spec"/>', 1).replace(
            "|부피=9.95 L", '|부피=11 L<ref group="B" name="spec"/>', 1
        )
        + '\n<ref group="A" name="spec">[https://a.test/spec A]</ref>'
        + '<ref group="B" name="spec">[https://b.test/spec B]</ref>'
    )
    record = observe(grouped)["record"]
    assert [r["fields"]["volume"]["source_ids"] for r in record["revisions"]] == [["sa"], ["sb"]]
    # A grouped reference is not the source its name names.
    named = existing.replace("|PCIe 슬롯=2 슬롯", '|PCIe 슬롯=5 슬롯<ref group="A" name="a1"/>')
    slots = observe(named)["record"]["revisions"][0]["fields"]["pcie_slots"]
    assert "a1" not in slots.get("source_ids", [])


def test_search_names_each_revision_as_the_reader_does():
    # P3: the projection is not one the reader trusts, so its old Product ID names nothing.
    from app.products.match import score_candidate

    stale = '<nowiki>{"identity": {"product_id": "case:acme:oldmodel"}}</nowiki>'
    text = "".join(
        f"{{{{Case\n|이름=Acme Model\n|버전={label}\n|제조사=Acme\n|부피=9 L\n{extra}}}}}\n"
        for label, extra in (("Rev. A", f"|{PARAMETER}={stale}\n"), ("Rev. B", ""))
    )
    read_ids = [box["revision_id"] for box in observe(text)["infoboxes"]]
    assert read_ids == ["case:acme:model@a", "case:acme:model@b"]
    scored = score_candidate(
        {"page_title": "Acme Model", "wikitext": text},
        product_name="Acme Model Rev. A",
        manufacturer="Acme",
    )
    assert [r["revision_id"] for r in scored["revisions"]] == read_ids
    assert scored["matched_revision"]["revision_id"] == "case:acme:model@a"


# The header each sffwiki template renders above its `버전`: the category's name, or for HDD
# the product's name.
HEADERS = {
    "case": "케이스",
    "motherboard": "메인보드",
    "cpu_cooler": "CPU쿨러",
    "fan": "팬",
    "psu": "PSU",
    "gpu": "GPU",
    "cpu": "CPU",
    "ram": "DRAM",
    "ssd": "SSD",
    "hdd": None,
    "accessory": "잡템",
    "laptop": "노트북",
    "minipc": "미니PC",
    "monitor": "모니터",
    "tablet_pc": "태블릿PC",
    "modt": "MoDT",
}


def rendered_box(header, label, rows):
    span = f'<br /><span style="font-size: 0.8em;">{label}</span>' if label else ""
    cells = "".join(f"<tr><th>{k}</th><td>{v}</td></tr>" for k, v in rows.items())
    return f'<table class="sffwiki-infobox"><tr><th colspan="2">{header}{span}</th></tr>{cells}</table>'


@pytest.mark.parametrize("category", sorted(HEADERS))
def test_the_render_check_reads_each_templates_revision_header(category):
    # P4: every template shows `버전` after a line break; HDD shows it after the name alone.
    from app.products.schema import CATEGORIES

    assert set(HEADERS) == set(CATEGORIES)
    name = "Demo Product"
    html = ""
    for label, slots in (("Rev. A", "2 슬롯"), ("Rev. B", "3 슬롯")):
        header = HEADERS[category] or name
        rows = (
            {"PCIe 슬롯": slots}
            if HEADERS[category] is None
            else {"이름": name, "PCIe 슬롯": slots}
        )
        html += rendered_box(header, label, rows)
    boxes = [
        ("Rev. A", {"이름": name, "PCIe 슬롯": "2 슬롯"}),
        ("Rev. B", {"이름": name, "PCIe 슬롯": "4 슬롯"}),
    ]
    checked = render_check.check_boxes({"rendered_html": html}, boxes)
    assert checked["missing_values"] == ["PCIe 슬롯@Rev. B"]


def test_the_render_check_reads_a_header_of_the_name_and_revision():
    # P4: the middle-dot form, its name and revision in one header cell.
    html = "".join(
        rendered_box(f"Demo HDD · {label}", "", {"용량": size})
        for label, size in (("Rev. A", "1 TB"), ("Rev. B", "2 TB"))
    )
    boxes = [
        ("Rev. A", {"이름": "Demo HDD", "용량": "1 TB"}),
        ("Rev. B", {"이름": "Demo HDD", "용량": "4 TB"}),
    ]
    checked = render_check.check_boxes({"rendered_html": html}, boxes)
    assert checked["missing_values"] == ["용량@Rev. B"]

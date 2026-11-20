"""The server, not the model, decides how a product infobox is laid out."""

import json

import mwparserfromhell
import pytest

from app.documents import candidates
from app.integrations.mediawiki.revisions import PageSnapshot
from app.products.infobox import template_params
from app.products.projection import infobox_projection, load_projection
from app.products.schema import CATEGORIES
from app.products.values import parse
from app.products.wiki_record import read
from app.wikitext.infobox import find_template, infobox_params
from tests.support.web_documents import (
    CPU,
    PRINCIPAL,
    USER_DATA,
    prepare,
    setup_document_wiki,
    submit,
    validate,
)

BODY = "\n== 개요 ==\n사용자가 제공한 CPU 설명이다.\n== 각주 ==\n<references />"
PARAMS = [
    ("이름", "Intel Core i5-12400"),
    ("제조사", "Intel"),
    ("소켓 규격", "LGA1700"),
    ("코어/스레드", "6코어/12스레드"),
    ("기본클럭", "2.5GHz"),
    ("최대클럭", "4.4 GHz"),
    ("L3캐시", "18 MB"),
    ("TDP", "65 W"),
    ("공정", "Intel 7"),
    ("내장그래픽", ""),
    ("메모리 호환", "DDR4, DDR5"),
    ("출시일", "2022-01"),
    ("출시가격", "192 USD (US, 2022-01)"),
    ("비고", "사용자가 추가한 칸"),
    ("참고", "두 번째 사용자 칸"),
]


def page(params, *, inline=False):
    sep = "" if inline else "\n"
    body = "".join(
        f"{sep}|{name} = {value}" if inline else f"\n| {name}={value} " for name, value in params
    )
    return "{{CPU" + body + sep + "}}" + BODY


@pytest.fixture
def wiki(monkeypatch):
    return setup_document_wiki(monkeypatch)


def written(wiki, text):
    checked = validate(prepare(wiki), text)
    assert checked["ready"], checked["errors"] + checked["questions"]
    return checked


def test_parameter_order_and_spacing_do_not_change_the_infobox(wiki):
    known, extra = PARAMS[:-2], PARAMS[-2:]
    # Unknown parameters keep their relative order; everything else is reshuffled.
    shuffled = [*known[7:][::-1], extra[0], *known[:7][::-1], extra[1]]
    assert (
        written(wiki, page(PARAMS))["wikitext"]
        == written(wiki, page(shuffled, inline=True))["wikitext"]
    )


def test_infobox_follows_the_layout_then_unknown_parameters(wiki):
    box = find_template(written(wiki, page(PARAMS))["wikitext"], "CPU")
    names = [str(p.name) for p in box.params]
    layout = [n for n in template_params("cpu") if n in names]
    assert names == layout + ["비고", "참고"]
    assert "내장그래픽" not in names
    assert str(box).startswith("{{CPU\n|이름=Intel Core i5-12400\n|제조사=Intel\n")


def test_validating_the_returned_text_changes_nothing(wiki):
    once = written(wiki, page(PARAMS))
    twice = written(wiki, once["wikitext"])
    assert twice["wikitext"] == once["wikitext"]
    assert twice["warnings"] == once["warnings"]


def test_values_with_references_keep_their_markup(wiki):
    params = [*PARAMS[:6], ("최대클럭", '4.4GHz<ref name="spec">Intel ARK</ref>'), *PARAMS[6:]]
    params = [p for p in params if p != ("최대클럭", "4.4 GHz")]
    box = find_template(written(wiki, page(params))["wikitext"], "CPU")
    assert str(box.get("최대클럭").value).strip() == '4.4GHz<ref name="spec">Intel ARK</ref>'
    assert mwparserfromhell.parse(str(box)).filter_tags()


def test_the_returned_text_publishes_and_reads_back_as_a_valid_projection(wiki):
    prepared = prepare(wiki)
    checked = written(wiki, page(PARAMS[::-1]))
    result = submit(prepared, checked, text=checked["wikitext"])
    assert result["outcome"] == "published", result
    saved = wiki.pages[prepared["page_title"]]
    assert saved.wikitext == checked["wikitext"]
    observed = read(saved, {"category": "cpu"})
    assert observed["projection_valid"] and not observed["unresolved_fields"]
    assert observed["record"]["fields"]["price"]["as_of"] == "2022-01"


def test_duplicate_parameters_are_reported_and_left_as_written(wiki):
    text = page([*PARAMS, ("TDP", "125 W")])
    checked = validate(prepare(wiki), text)
    assert "duplicate_infobox_parameter" in {e["code"] for e in checked["errors"]}
    assert [str(p.name).strip() for p in find_template(checked["wikitext"], "CPU").params].count(
        "TDP"
    ) == 2


def test_list_values_still_start_on_their_own_line(wiki):
    params = [*PARAMS[:-2], ("비고", "* 첫째\n* 둘째")]
    box = find_template(written(wiki, page(params))["wikitext"], "CPU")
    assert str(box.get("비고").value) == "\n* 첫째\n* 둘째\n"


def with_param(name, value):
    return [(n, value if n == name else v) for n, v in PARAMS]


@pytest.mark.parametrize(
    "price",
    ["1,999 USD (US, 2022년 1월, 출시가)", ".50 USD (US, 2022-01)", "192 USD (US, 2022년 1월)"],
)
def test_price_display_forms_are_accepted(wiki, price):
    written(wiki, page(with_param("출시가격", price)))


@pytest.mark.parametrize(
    "price",
    [
        "1,99 USD (US, 2022-01)",
        "1234,567 USD (US, 2022-01)",
        "192 USD (US)",
        "192 USD (US, 2022-13)",
        ", USD (US, 2022-01)",
    ],
)
def test_malformed_prices_are_rejected(wiki, price):
    checked = validate(prepare(wiki), page(with_param("출시가격", price)))
    assert {(e["code"], e.get("field")) for e in checked["errors"]} >= {
        ("unparsed_infobox_value", "출시가격")
    }


def test_positional_parameters_leave_the_infobox_as_written(wiki):
    text = page(PARAMS[::-1]).replace("{{CPU", "{{CPU|  익명 값  ", 1)
    box = find_template(validate(prepare(wiki), text)["wikitext"], "CPU")
    assert str(box.get("1").value) == "  익명 값  \n"
    names = [str(p.name).strip() for p in box.params]
    assert names[1:] == [n for n, _ in PARAMS[::-1]] + ["정규화 사양"]


def test_the_written_template_name_is_kept(wiki):
    text = page(PARAMS).replace("{{CPU", "{{틀:CPU", 1)
    assert written(wiki, text)["wikitext"].startswith("{{틀:CPU\n|이름=")


def test_a_list_in_a_text_field_survives_and_reads_back(wiki):
    listing = "* Intel 7\n* 10 nm ESF"
    prepared = prepare(wiki)
    checked = written(wiki, page(with_param("공정", listing)))
    box = find_template(checked["wikitext"], "CPU")
    assert str(box.get("공정").value).strip() == listing
    assert written(wiki, checked["wikitext"])["wikitext"] == checked["wikitext"]
    submit(prepared, checked, text=checked["wikitext"])
    assert read(wiki.pages[prepared["page_title"]], {"category": "cpu"})["projection_valid"]


def test_whitespace_inside_a_value_does_not_change_the_projection(wiki):
    spaced = written(wiki, page(with_param("공정", "Intel   7")))["wikitext"]
    assert spaced == written(wiki, page(PARAMS))["wikitext"]


@pytest.mark.parametrize("tdp", ["65", "65 W 이하"])
def test_values_the_parser_cannot_read_are_blocked_and_kept(wiki, tdp):
    checked = validate(prepare(wiki), page(with_param("TDP", tdp)))
    codes = {(e["code"], e.get("field")) for e in checked["errors"]}
    assert ("unparsed_infobox_value", "TDP") in codes
    assert str(find_template(checked["wikitext"], "CPU").get("TDP").value).strip() == tdp


def test_a_decimal_whole_number_reads_as_that_number(wiki):
    box = find_template(written(wiki, page(with_param("TDP", "65.0 W")))["wikitext"], "CPU")
    assert str(box.get("TDP").value).strip() == "65 W"


def test_blocked_text_is_stable_when_validated_again(wiki):
    params = with_param("출시가격", "192 USD")
    params = [(n, "3GHz" if n == "기본클럭" else v) for n, v in params]
    first = validate(prepare(wiki), page(params))
    second = validate(prepare(wiki), first["wikitext"])
    assert not first["ready"]
    assert second["wikitext"] == first["wikitext"]
    assert second["candidate_hash"] == first["candidate_hash"]


def test_projection_bytes_do_not_depend_on_fact_order():
    fields = {
        "socket": {"value": "LGA1700", "source_ids": ["u1"]},
        "rated_tdp": {"value": 65, "unit": "W", "source_ids": ["u1"]},
    }
    reversed_fields = dict(reversed(list(fields.items())))
    display = {"이름": "Intel Core i5-12400"}
    assert infobox_projection("cpu", fields, [], display) == infobox_projection(
        "cpu", reversed_fields, [], display
    )


@pytest.mark.parametrize(
    "extra",
    [("TDP<!-- legacy -->", "125 W"), ("정규화 사양<!-- legacy -->", "<nowiki>{}</nowiki>")],
)
def test_a_parameter_name_with_a_comment_is_refused_and_left_as_written(wiki, extra):
    text = page([*PARAMS, extra])
    checked = validate(prepare(wiki), text)
    assert "infobox_parameter_name_markup" in {e["code"] for e in checked["errors"]}
    assert checked["wikitext"] == text.strip()


def test_spacing_inside_a_condition_does_not_change_the_page(wiki):
    loose = written(wiki, page(with_param("TDP", "65 W (boost   mode)")))
    tight = written(wiki, page(with_param("TDP", "65 W (boost mode)")))
    assert loose["wikitext"] == tight["wikitext"]


def test_large_integers_keep_every_digit():
    assert parse({"kind": "integer"}, "9007199254740993") == {"value": 9007199254740993}


def test_a_refused_infobox_gets_no_photo_and_loses_no_value(wiki):
    text = page([*PARAMS, ("사진<!-- old -->", "Old.jpg")])
    title = prepare(wiki)["page_title"]
    checked = candidates.validate(
        title,
        text,
        wiki.snapshot(title),
        product=CPU,
        sources=USER_DATA,
        image_selection={"filename": "New.jpg"},
    )
    assert "infobox_parameter_name_markup" in {e["code"] for e in checked["errors"]}
    assert checked["wikitext"] == text.strip()


OPTIONAL_TDP = dict(field="TDP", source_ids=["u1"], details="선택 사양이 상충", severity="optional")


def test_an_optional_conflict_survives_revalidation_unchanged(wiki):
    once = validate(prepare(wiki), page(PARAMS), conflicts=[OPTIONAL_TDP])
    again = validate(prepare(wiki), once["wikitext"], conflicts=[OPTIONAL_TDP])
    assert once["ready"] and again["ready"], once["errors"] + again["errors"]
    assert (again["wikitext"], again["candidate_hash"]) == (
        once["wikitext"],
        once["candidate_hash"],
    )


def test_identity_key_order_does_not_change_the_page(wiki):
    reversed_cpu = dict(reversed(list(CPU.items())))
    same = validate(prepare(wiki, product=reversed_cpu, run="reversed"), page(PARAMS))
    assert same["wikitext"] == written(wiki, page(PARAMS))["wikitext"]


TERRA = dict(category="case", manufacturer="Fractal Design", model="Terra")
TERRA_TEXT = (
    "{{Case\n|이름=Fractal Design Terra\n|제조사=Fractal Design"
    "\n|GPU 크기=B: 길이 300 mm; A: 길이 320 mm"
    "\n|CPU 높이=A: 최대 70 mm; B: 최대 80 mm\n}}" + BODY
)


def cpu_heights(wikitext):
    projection = load_projection(infobox_params(wikitext, "Case")["정규화 사양"])
    return {
        c["name"]: c["fields"].get("cpu_cooler_max_height", {}).get("value")
        for c in projection["configurations"]
    }


def write_terra(wiki):
    """First configuration as written (B) has a disputed CPU height."""
    first_listed = dict(
        field="configurations[0].cpu_cooler_max_height",
        source_ids=["u1"],
        details="선택 사양이 상충",
        severity="optional",
    )
    prepared = prepare(wiki, title="Fractal Design Terra", product=TERRA)
    checked = validate(prepared, TERRA_TEXT, conflicts=[first_listed])
    assert checked["ready"], checked["errors"] + checked["questions"]
    return prepared, checked


def test_indexed_configuration_conflicts_follow_the_written_order(wiki):
    assert cpu_heights(write_terra(wiki)[1]["wikitext"]) == {"B": None, "A": 70}


def test_a_later_edit_keeps_the_disputed_configuration(wiki):
    prepared, checked = write_terra(wiki)
    title = prepared["page_title"]
    wiki.pages[title] = PageSnapshot(title, True, 101, "t", checked["wikitext"], "u", 42, 0)
    edited = checked["wikitext"].replace("길이 300 mm", "길이 305 mm")
    later = validate(prepare(wiki, title="Fractal Design Terra", product=TERRA, run="edit"), edited)
    assert later["ready"], later["errors"] + later["questions"]
    assert cpu_heights(later["wikitext"]) == {"B": None, "A": 70}


def test_a_layout_that_would_join_comment_markers_is_not_applied(wiki):
    params = [("비고", "end -->"), *with_param("공정", "Intel 7 <!-- draft")[:-2]]
    checked = written(wiki, page(params))
    names = [str(p.name).strip() for p in find_template(checked["wikitext"], "CPU").params]
    assert names == [n for n, _ in params] + ["정규화 사양"]


def test_configuration_parameters_keep_their_written_order(wiki):
    names = [
        str(p.name).strip() for p in find_template(write_terra(wiki)[1]["wikitext"], "Case").params
    ]
    assert names.index("GPU 크기") < names.index("CPU 높이")
    assert names[:2] == ["이름", "제조사"] and names[-1] == "정규화 사양"


def test_revalidating_with_the_original_conflict_keeps_the_same_configuration_disputed(wiki):
    prepared, checked = write_terra(wiki)
    first_listed = dict(
        field="configurations[0].cpu_cooler_max_height",
        source_ids=["u1"],
        details="선택 사양이 상충",
        severity="optional",
    )
    again = validate(prepared, checked["wikitext"], conflicts=[first_listed])
    assert again["ready"], again["errors"] + again["questions"]
    assert cpu_heights(again["wikitext"]) == {"B": None, "A": 70}


def test_a_name_starting_with_a_hash_survives_revalidation(wiki):
    once = written(wiki, page([*PARAMS, ("# of ports", "4")]))
    assert "\n|# of ports=4\n" in once["wikitext"]
    assert written(wiki, once["wikitext"])["wikitext"] == once["wikitext"]


def test_motherboard_memory_and_size_rows_are_typed_and_laid_out(wiki):
    edge = dict(category="motherboard", manufacturer="MSI", model="MPG B650I EDGE WIFI")
    text = (
        "{{Motherboard\n|크기=170 × 170 mm (W×D)\n|최대 메모리 용량=96GB\n|이름=MSI MPG B650I EDGE WIFI"
        "\n|메모리 슬롯=2 슬롯\n|DDR 버전=DDR5\n|사이즈=Mini-ITX\n}}" + BODY
    )
    prepared = prepare(wiki, title="MSI MPG B650I EDGE WIFI", product=edge)
    once = validate(prepared, text)
    assert once["ready"], once["errors"] + once["questions"]
    box = find_template(once["wikitext"], "Motherboard")
    names = [str(p.name).strip() for p in box.params]
    assert names == [
        "이름",
        "DDR 버전",
        "메모리 슬롯",
        "최대 메모리 용량",
        "사이즈",
        "크기",
        "정규화 사양",
    ]
    assert str(box.get("최대 메모리 용량").value).strip() == "96 GB"
    fields = load_projection(str(box.get("정규화 사양").value))["fields"]
    assert fields["memory_slots"]["value"] == 2
    assert fields["memory_max_capacity"]["value"] == 96
    assert fields["dimensions"]["axes"] == {"W": 170, "D": 170}
    assert validate(prepared, once["wikitext"])["wikitext"] == once["wikitext"]


EDGE = dict(category="motherboard", manufacturer="MSI", model="MPG B650I EDGE WIFI")
EDGE_TITLE = "MSI MPG B650I EDGE WIFI"


def board_page(display, fields, extra=""):
    """A saved page whose verified projection holds `fields` and shows `display`."""
    source = {
        "source_id": "u1",
        "kind": "user_provided",
        "checked_at": "2026-11-18",
        "applies_to": {"model": EDGE["model"]},
        "locator": "사용자 제공 자료",
        "evidence": "사용자가 제공한 사양",
    }
    projection = infobox_projection(
        "motherboard", fields, [], display, sources=[source], identity=EDGE
    )
    rows = "".join(f"\n|{k}={v}" for k, v in display.items())
    return "{{Motherboard" + rows + extra + "\n|정규화 사양=" + projection + "\n}}" + BODY


def board_fields(wiki, saved, candidate):
    wiki.pages[EDGE_TITLE] = PageSnapshot(EDGE_TITLE, True, 101, "t", saved, "u", 42, 0)
    checked = validate(prepare(wiki, title=EDGE_TITLE, product=EDGE, run="board"), candidate)
    assert checked["ready"], checked["errors"] + checked["questions"]
    box = find_template(checked["wikitext"], "Motherboard")
    return load_projection(str(box.get("정규화 사양").value))["fields"]


DDR5 = {"memory_type": {"value": "DDR5", "source_ids": ["u1"]}}
SLOTS = {"memory_slots": {"value": 2, "unit": "슬롯", "source_ids": ["u1"]}}


def test_an_unrelated_edit_keeps_a_fact_that_had_no_row(wiki):
    saved = board_page({"이름": EDGE_TITLE, "DDR 버전": "DDR5"}, {**DDR5, **SLOTS})
    fields = board_fields(wiki, saved, saved.replace("|DDR 버전=DDR5", "|DDR 버전=DDR5\n|소켓=AM5"))
    assert fields["memory_slots"]["value"] == 2
    assert fields["socket"]["value"] == "AM5"


def test_deleting_a_shown_row_still_removes_its_fact(wiki):
    shown = {"이름": EDGE_TITLE, "DDR 버전": "DDR5", "메모리 슬롯": "2 슬롯"}
    saved = board_page(shown, {**DDR5, **SLOTS})
    fields = board_fields(wiki, saved, saved.replace("\n|메모리 슬롯=2 슬롯", ""))
    assert "memory_slots" not in fields


def test_a_board_size_with_a_condition_reads_back(wiki):
    text = (
        "{{Motherboard\n|이름=" + EDGE_TITLE + "\n|DDR 버전=DDR5"
        "\n|크기=170 × 170 mm (W×D) (PCB only)\n}}" + BODY
    )
    prepared = prepare(wiki, title=EDGE_TITLE, product=EDGE, run="size")
    once = validate(prepared, text)
    assert once["ready"], once["errors"] + once["questions"]
    box = find_template(once["wikitext"], "Motherboard")
    size = load_projection(str(box.get("정규화 사양").value))["fields"]["dimensions"]
    assert (size["axes"], size["condition"]) == ({"W": 170, "D": 170}, "PCB only")
    assert validate(prepared, once["wikitext"])["wikitext"] == once["wikitext"]


def test_clearing_a_shown_row_removes_its_fact_even_when_layout_is_skipped(wiki):
    saved = written(wiki, page(PARAMS))["wikitext"]
    title = prepare(wiki)["page_title"]
    wiki.pages[title] = PageSnapshot(title, True, 101, "t", saved, "u", 42, 0)
    candidate = saved.replace("|소켓 규격=LGA1700", "|소켓 규격=").replace("{{CPU", "{{CPU|익명", 1)
    checked = validate(prepare(wiki, run="clear"), candidate)
    assert checked["ready"], checked["errors"] + checked["questions"]
    box = find_template(checked["wikitext"], "CPU")
    assert "socket" not in load_projection(str(box.get("정규화 사양").value))["fields"]


def test_a_note_after_the_axes_does_not_skip_the_sfx_axis_check(wiki):
    psu = dict(category="psu", manufacturer="Maker", model="SFX 600")
    for size in ("100 × 63 × 125 mm (W×D×H)", "100 × 63 × 125 mm (W×D×H) (enclosure)"):
        text = (
            "{{PSU\n|이름=Maker SFX 600\n|제조사=Maker\n|폼팩터=SFX\n|크기=" + size + "\n}}" + BODY
        )
        checked = validate(prepare(wiki, title="Maker SFX 600", product=psu, run=size), text)
        assert "dimension_axis_invalid" in {e["code"] for e in checked["errors"]}, size


def test_a_reference_after_the_size_does_not_skip_the_sfx_axis_check(wiki):
    psu = dict(category="psu", manufacturer="Maker", model="SFX 650")
    size = "100 × 63 × 125 mm (W×D×H) (enclosure)<ref>Maker manual</ref>"
    text = "{{PSU\n|이름=Maker SFX 650\n|제조사=Maker\n|폼팩터=SFX\n|크기=" + size + "\n}}" + BODY
    checked = validate(prepare(wiki, title="Maker SFX 650", product=psu, run="ref"), text)
    assert "dimension_axis_invalid" in {e["code"] for e in checked["errors"]}


def test_the_wiki_reader_keeps_a_board_size_condition():
    spec = CATEGORIES["motherboard"]["fields"]["dimensions"]
    parsed = parse(spec, "170 × 170 mm (W×D) (PCB only)")
    assert (parsed["axes"], parsed["condition"]) == ({"W": 170, "D": 170}, "PCB only")


def test_a_nested_reference_in_a_size_is_read_without_error():
    from app.products.dimensions import axis_problem

    size = "100 × 63 × 125 mm (W×D×H)<ref>Manual<ref name=x/></ref>"
    assert axis_problem("psu", {"크기": size, "폼팩터": "SFX"})["kind"] == "fixed_axis"


def _with(name, value):
    return [(n, value if n == name else v) for n, v in PARAMS]


def test_list_items_are_stored_whole_and_an_ambiguous_comma_is_refused(wiki):
    checked = written(wiki, page(_with("메모리 호환", "DDR5-5200, DDR4-3200")))
    box = infobox_params(checked["wikitext"], "CPU")
    items = load_projection(box["정규화 사양"])["fields"]["memory_support"]["items"]
    assert [item["value"] for item in items] == ["DDR5-5200", "DDR4-3200"]

    refused = validate(prepare(wiki), page(_with("메모리 호환", "DDR5 최대 5,200 MT/s")))
    assert not refused["ready"]
    assert ("unparsed_infobox_value", "메모리 호환") in {
        (e["code"], e.get("field")) for e in refused["errors"]
    }


def test_a_template_inside_a_typed_list_value_is_refused(wiki):
    value = "DDR5 최대 {{nowrap|5200 MT/s}}"
    refused = validate(prepare(wiki), page(_with("메모리 호환", value)))
    assert ("unparsed_infobox_value", "메모리 호환") in {
        (e["code"], e.get("field")) for e in refused["errors"]
    }


def _items(wiki, name, value, field):
    checked = written(wiki, page(_with(name, value)))
    box = infobox_params(checked["wikitext"], "CPU")
    return [item["value"] for item in load_projection(box["정규화 사양"])["fields"][field]["items"]]


def test_list_items_split_only_outside_parentheses_and_links(wiki):
    assert _items(wiki, "메모리 호환", "DDR5 (UDIMM, ECC), DDR4", "memory_support") == [
        "DDR5 (UDIMM, ECC)",
        "DDR4",
    ]
    assert _items(wiki, "메모리 호환", "[[DDR5|DDR5, ECC]], DDR4", "memory_support") == [
        "DDR5, ECC",
        "DDR4",
    ]
    assert _items(wiki, "메모리 호환", "DDR4{{!}}DDR5", "memory_support") == ["DDR4|DDR5"]
    cited = "DDR5<ref>{{cite web|url=https://example.com|title=사양}}</ref>, DDR4"
    assert _items(wiki, "메모리 호환", cited, "memory_support") == ["DDR5", "DDR4"]


def test_a_template_inside_a_composite_value_is_refused(wiki):
    refused = validate(prepare(wiki), page(_with("코어/스레드", "6코어/{{nowrap|12스레드}}")))
    assert not refused["ready"]
    assert "코어/스레드" in {e.get("field") for e in refused["errors"]}


def test_a_web_edit_cannot_change_the_generated_projection(wiki, monkeypatch):
    from app.drafts import review as draft_review
    from app.drafts import saving
    from app.drafts import service as draft_service

    for module in (draft_service, saving):
        monkeypatch.setattr(module, "get_page_snapshot", lambda title, **kw: wiki.snapshot(title))
    prepared = prepare(wiki, mode="draft", run="draft")
    checked = validate(prepared, page(PARAMS))
    assert checked["ready"], checked["errors"]
    saved = submit(prepared, checked, checked["wikitext"])
    projection = infobox_params(checked["wikitext"], "CPU")["정규화 사양"]
    edited = checked["wikitext"].replace(projection, projection.replace("DDR4", "DDR3"))
    assert edited != checked["wikitext"]
    hidden = checked["wikitext"].replace(
        "|메모리 호환=", "|메모리 호환<!-- -->=DDR3\n|메모리 호환="
    )
    cases = ((edited, "generated_parameter_edited"), (hidden, "infobox_parameter_name_markup"))
    for text, code in cases:
        with pytest.raises(ValueError, match=code):
            draft_review.save_edit(
                PRINCIPAL, saved["draft_id"], saved["content_hash"], text, {}, code
            )


def _codes_for(result, field):
    return {e["code"] for e in result["errors"] if e.get("field") == field}


def test_stated_items_are_read_from_the_row_not_the_embedded_projection(wiki):
    checked = written(wiki, page(PARAMS))
    projection = infobox_params(checked["wikitext"], "CPU")["정규화 사양"]
    data = load_projection(projection)
    data["fields"]["memory_support"]["items"] = [{"value": "DDR4, DDR5"}]
    forged = checked["wikitext"].replace(
        projection, "<nowiki>" + json.dumps(data, ensure_ascii=False) + "</nowiki>"
    )
    again = written(wiki, forged)
    box = infobox_params(again["wikitext"], "CPU")
    items = load_projection(box["정규화 사양"])["fields"]["memory_support"]["items"]
    assert [item["value"] for item in items] == ["DDR4", "DDR5"]


@pytest.mark.parametrize(
    "value",
    [
        "DDR5 (UDIMM, DDR4",
        "DDR5 UDIMM), DDR4",
        "DDR5 (UDIMM], DDR4",
        "DDR5<br>DDR4",
        "* DDR5\n* DDR4",
    ],
)
def test_list_values_whose_boundaries_are_unclear_are_refused(wiki, value):
    refused = validate(prepare(wiki), page(_with("메모리 호환", value)))
    assert "unparsed_infobox_value" in _codes_for(refused, "메모리 호환")


def test_full_width_parentheses_protect_their_commas(wiki):
    assert _items(wiki, "메모리 호환", "DDR5 （UDIMM, ECC）, DDR4", "memory_support") == [
        "DDR5 （UDIMM, ECC）",
        "DDR4",
    ]


def test_a_template_after_a_complete_composite_value_is_refused(wiki):
    refused = validate(prepare(wiki), page(_with("코어/스레드", "6코어/12스레드{{참고}}")))
    assert not refused["ready"] and _codes_for(refused, "코어/스레드")


def test_a_citation_cannot_add_a_configuration_or_drop_a_qualifier(wiki):
    prepared = prepare(wiki, title="Fractal Design Terra", product=TERRA)
    cited = TERRA_TEXT.replace("B: 최대 80 mm", "B: 최대 80 mm<ref>Manual; C: 최대 90 mm</ref>")
    checked = validate(prepared, cited)
    assert checked["ready"], checked["errors"] + checked["questions"]
    assert set(cpu_heights(checked["wikitext"])) == {"A", "B"}
    qualified = TERRA_TEXT.replace("A: 최대 70 mm", "A: 최대 70 mm (측판 제거 시)")
    refused = validate(prepared, qualified)
    assert "composite_value_unresolved" in _codes_for(refused, "CPU 높이")


def test_web_edits_keep_one_readable_infobox_and_drop_a_stale_projection(wiki, monkeypatch):
    from app.drafts import review as draft_review
    from app.drafts import saving
    from app.drafts import service as draft_service
    from app.storage import draft_rows

    for module in (draft_service, saving):
        monkeypatch.setattr(module, "get_page_snapshot", lambda title, **kw: wiki.snapshot(title))
    prepared = prepare(wiki, mode="draft", run="stale")
    checked = validate(prepared, page(PARAMS))
    saved = submit(prepared, checked, checked["wikitext"])
    text = checked["wikitext"]
    box = find_template(text, "CPU")
    for edited, code in (
        (text.replace("|TDP=", "|TDP=95 W\n|TDP="), "duplicate_infobox_parameter"),
        (text + "\n" + str(box), "multiple_product_infoboxes"),
    ):
        with pytest.raises(ValueError, match=code):
            draft_review.save_edit(
                PRINCIPAL, saved["draft_id"], saved["content_hash"], edited, {}, code
            )
    changed = text.replace("|TDP=65 W", "|TDP=95 W")
    assert changed != text
    child = draft_review.save_edit(
        PRINCIPAL, saved["draft_id"], saved["content_hash"], changed, {}, "tdp"
    )
    stored = draft_rows.get_draft(child["draft_id"], "alice")["wikitext"]
    assert "|TDP=95 W" in stored and "정규화 사양" not in stored


def test_a_stored_fact_for_a_shown_row_must_come_from_that_row(wiki):
    product = dict(category="ram", manufacturer="G.Skill", model="Flare X5 32GB")
    text = "{{DRAM\n|이름=G.Skill Flare X5 32GB\n|제조사=G.Skill\n|용량=32 GB\n}}" + BODY
    prepared = prepare(wiki, title="G.Skill Flare X5 32GB", product=product, run="ram")
    checked = validate(prepared, text)
    assert checked["ready"], checked["errors"] + checked["questions"]
    projection = infobox_params(checked["wikitext"], "DRAM")["정규화 사양"]
    data = load_projection(projection)
    data["fields"]["capacity"] = {"value": 64, "unit": "GB", "source_ids": ["u1"]}
    forged = checked["wikitext"].replace(
        projection, "<nowiki>" + json.dumps(data, ensure_ascii=False) + "</nowiki>"
    )
    again = validate(prepared, forged)
    assert again["ready"], again["errors"] + again["questions"]
    fields = load_projection(infobox_params(again["wikitext"], "DRAM")["정규화 사양"])["fields"]
    assert "capacity" not in fields or fields["capacity"].get("value") == 32

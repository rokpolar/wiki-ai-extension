"""The server, not the model, decides how a product infobox is laid out."""

import mwparserfromhell
import pytest

from app.products.infobox import template_params
from app.products.wiki_record import read
from app.wikitext.infobox import find_template
from tests.support.web_documents import CPU, prepare, setup_document_wiki, submit, validate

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

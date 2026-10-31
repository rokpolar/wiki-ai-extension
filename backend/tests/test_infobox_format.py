"""Shared infobox display format. Local fixtures only; no production wiki writes."""

import mwparserfromhell
import pytest

from app.cli.infobox_format import report_wikitext
from app.products.format_contract import CARGO_DEFERRED, rewrite_normalizable
from app.products.infobox import rendered_infobox, template_params
from app.products.migration import templatedata_proposal
from app.products.schema import CATEGORIES
from app.products.values import ValueProblem, canonical_text, parse, render

ROOT = __import__("pathlib").Path(__file__).resolve().parents[2]


def test_every_template_parameter_has_one_format_contract():
    assert len(CATEGORIES) == 15
    doc = (ROOT / "docs/infobox-format-standard.md").read_text(encoding="utf-8")
    for category, schema in CATEGORIES.items():
        proposal = templatedata_proposal(category)
        params = template_params(category)
        assert proposal["format"] == "block"
        assert proposal["paramOrder"] == params
        assert set(proposal["params"]) == set(params)
        assert schema["template"] in doc
        for name in params:
            field = proposal["params"][name]
            assert field["type"] != "number"
            assert name in doc
        if "회전 속도" in proposal["params"]:
            assert proposal["params"]["회전 속도"]["type"] == "line"


def test_spacing_and_dates_round_trip_without_unit_conversion():
    clock = CATEGORIES["cpu"]["fields"]["base_clock"]
    assert canonical_text(clock, "3.2GHz (P코어)") == "3.2 GHz (P코어)"
    assert canonical_text(clock, canonical_text(clock, "3.2GHz (P코어)")) == "3.2 GHz (P코어)"
    speed = CATEGORIES["ram"]["fields"]["speed_mts"]
    with pytest.raises(ValueProblem):
        parse(speed, "6000 MHz")
    battery = CATEGORIES["tablet_pc"]["fields"]["battery"]
    assert parse(battery, "8000 mAh")["value"] == "8000 mAh"
    size = CATEGORIES["case"]["fields"]["dimensions"]
    shown = canonical_text(size, "135×335×220 mm (W×D×H)")
    assert shown == "135 × 335 × 220 mm (W×D×H)"
    assert parse(size, shown)["axes"] == {"W": 135, "D": 335, "H": 220}


def test_price_bool_and_missing_states_stay_distinct():
    price = CATEGORIES["cpu"]["fields"]["price"]
    text = "1,590,000 KRW (KR, 2024년 5월, 출시가)"
    assert canonical_text(price, text) == text
    parsed = parse(price, text)
    assert parsed["as_of"] == "2024-05" and parsed["condition"] == "출시가"
    fan = CATEGORIES["fan"]["fields"]["rgb"]
    assert parse(fan, "0") == {"value": False}
    assert render(fan, {"value": False}) == "아니요"
    assert parse(fan, "해당 없음") == {"state": "not_applicable"}
    assert render(CATEGORIES["fan"]["fields"]["size"], {"value": 0, "unit": "mm"}) == "0 mm"


def test_candidate_rewrite_keeps_composite_text_and_file_names():
    code = mwparserfromhell.parse(
        "{{CPU|기본클럭=3.2GHz|코어/스레드=6 코어 / 12 스레드|사진=Processor-photo.jpg}}"
    )
    node = code.filter_templates()[0]
    changes = rewrite_normalizable(node, "cpu")
    assert {row["param"] for row in changes} == {"기본클럭"}
    assert str(node.get("기본클럭").value) == "3.2 GHz"
    assert "6 코어 / 12 스레드" in str(node)
    assert str(node.get("사진").value) == "Processor-photo.jpg"


def test_dry_run_reports_format_changes_and_does_not_write():
    report = report_wikitext("Example", "{{PSU|이름=Example|정격 출력=850W|폼팩터=SFX}}\n", 10)
    assert report["writes"] == "none"
    assert report["apply"] == "approval_required"
    rated = next(row for row in report["changes"] if row["param"] == "정격 출력")
    assert rated == {
        "param": "정격 출력",
        "before": "850W",
        "after": "850 W",
        "status": "format_only",
    }
    again = report_wikitext("Example", "{{PSU|이름=Example|정격 출력=850 W|폼팩터=SFX}}\n", 11)
    assert (
        next(row for row in again["changes"] if row["param"] == "정격 출력")["status"]
        == "already_standard"
    )


def test_cpu_keeps_spaced_core_counts_and_only_tdp():
    shown = rendered_infobox("cpu", {"cores": "6 코어", "threads": "12 스레드", "rated_tdp": "125 W"})
    assert shown["코어/스레드"] == "6 코어 / 12 스레드"
    assert shown["TDP"] == "125 W"
    names = template_params("cpu")
    assert "TDP" in names
    assert "PBP" not in names and "MTP" not in names
    assert not any(spec.get("param") in {"PBP", "MTP"} for spec in CATEGORIES["cpu"]["fields"].values())


def test_new_device_templates_are_not_added_to_cargo_automatically():
    assert sorted(CARGO_DEFERRED) == ["laptop", "minipc", "monitor", "tablet_pc"]

"""Shared infobox display format. Local fixtures only; no production wiki writes."""

import json

import mwparserfromhell
import pytest

from app.cli.infobox_format import RevisionConflict, apply_approved, migration_plan
from app.products.format_contract import CARGO_DEFERRED, canonical_param, rewrite_normalizable
from app.products.format_report import report_wikitext
from app.products.infobox import rendered_infobox, template_params
from app.products.migration import templatedata_proposal
from app.products.schema import CATEGORIES
from app.products.values import ValueProblem, canonical_text, parse, render

ROOT = __import__("pathlib").Path(__file__).resolve().parents[3]


def test_every_template_parameter_has_one_format_contract():
    assert len(CATEGORIES) == 16
    doc = (ROOT / "docs/infoboxes.md").read_text(encoding="utf-8")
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
    shown = rendered_infobox(
        "cpu", {"cores": "6 코어", "threads": "12 스레드", "rated_tdp": "125 W"}
    )
    assert shown["코어/스레드"] == "6 코어 / 12 스레드"
    assert shown["TDP"] == "125 W"
    names = template_params("cpu")
    assert "TDP" in names
    assert "PBP" not in names and "MTP" not in names
    assert not any(
        spec.get("param") in {"PBP", "MTP"} for spec in CATEGORIES["cpu"]["fields"].values()
    )


def test_new_device_templates_are_not_added_to_cargo_automatically():
    assert sorted(CARGO_DEFERRED) == ["laptop", "minipc", "monitor", "tablet_pc"]


def test_composite_fields_round_trip_without_merging_values():
    assert canonical_param("cpu", "코어/스레드", "6코어 / 12스레드") == "6 코어 / 12 스레드"
    assert canonical_param("cpu", "코어/스레드", "6 / 12") == "6 코어 / 12 스레드"
    with pytest.raises(ValueProblem):
        canonical_param("cpu", "코어/스레드", "12 코어 / 6 스레드")
    assert canonical_param("gpu", "메모리", "16GB GDDR6X") == "16 GB GDDR6X"
    with pytest.raises(ValueProblem):
        canonical_param("gpu", "메모리", "8 GB / 16 GB GDDR6X")
    assert (
        canonical_param("gpu", "크기", "높이 140mm, 길이 310 mm, 두께 60 mm, 3 슬롯")
        == "길이 310 mm, 높이 140 mm, 두께 60 mm, 3슬롯"
    )
    assert (
        canonical_param("ssd", "읽기/쓰기 속도", "읽기 7450MB/s / 쓰기 6900MB/s")
        == "읽기 7450 MB/s / 쓰기 6900 MB/s"
    )
    case = "기본 (측판 장착): 최대 70mm; 수냉 (상단): 최대 55 mm"
    assert "측판 장착" in canonical_param("case", "CPU 높이", case)
    assert "55 mm" in canonical_param("case", "CPU 높이", case)
    with pytest.raises(ValueProblem):
        canonical_param("case", "CPU 높이", "최대 70/55 mm")
    assert canonical_param("ram", "용량", "32/16 GB") == "16 / 32 GB"
    with pytest.raises(ValueProblem):
        canonical_param("ram", "동작 클럭", "6000 MHz")
    assert canonical_param("cpu", "TDP", "125W") == "125 W"
    assert (
        canonical_param("cpu", "TDP", "125 W (프로세서 기본 전력)") == "125 W (프로세서 기본 전력)"
    )
    with pytest.raises(ValueProblem):
        canonical_param("cpu", "TDP", "65/125 W")
    with pytest.raises(ValueProblem):
        canonical_param("fan", "팬속도", "800–2000 RPM")
    sku = '[{"sku":"A","capacity_gb":16,"speed_mts":[6000]},{"sku":"B","capacity_gb":32,"speed_mts":[5600]}]'
    assert json.loads(canonical_param("ram", "SKU 사양", sku))[0]["speed_mts"] == [6000]
    code = mwparserfromhell.parse(
        "{{CPU|코어/스레드=6코어 / 12스레드|기본클럭=3.2 GHz<ref>사용자</ref>}}"
    )
    assert (
        rewrite_normalizable(code.filter_templates()[0], "cpu")[0]["after"] == "6 코어 / 12 스레드"
    )
    assert "<ref>" in str(code)


def test_approved_migration_stops_when_the_revision_changes_and_does_not_repeat():
    pages = [
        {"title": "Example", "revision_id": 10, "wikitext": "{{PSU|이름=Example|정격 출력=850W}}\n"}
    ]
    live = {"Example": 10}
    plan = migration_plan(pages, live)
    assert plan[0]["status"] == "ready" and plan[0]["editable"]
    stored = {}

    def writer(title, text, base):
        assert base == live[title]
        stored[title] = text
        return base + 1

    applied = apply_approved(plan, live, {"Example"}, writer)
    assert applied[0]["new_revision_id"] == 11
    assert "850 W" in stored["Example"]
    second = migration_plan(
        [{"title": "Example", "revision_id": 11, "wikitext": stored["Example"]}],
        {"Example": 11},
    )
    assert second[0]["status"] == "no_format_change"
    conflict = migration_plan(pages, {"Example": 99})
    assert conflict[0]["status"] == "revision_conflict" and conflict[0]["new_wikitext"] is None
    with pytest.raises(RevisionConflict):
        apply_approved(conflict, {"Example": 99}, {"Example"}, writer)


def test_a_dash_in_a_name_is_not_a_measured_range():
    assert canonical_param("cpu", "메모리 호환", "DDR5-5200") == "DDR5-5200"
    assert canonical_param("case", "메인보드 호환", "Mini-ITX, Mini-DTX") == "Mini-ITX, Mini-DTX"
    connectors = "ATX 24핀 ×1, 12V-2x6(12+4핀) ×1"
    assert canonical_param("psu", "커넥터", connectors) == connectors
    with pytest.raises(ValueProblem):
        canonical_param("fan", "팬속도", "600-2000 RPM")


def test_a_list_comma_that_could_group_thousands_is_left_as_written():
    connectors = "ATX 24핀 ×1, 12V-2x6 (1,000 W 모델) ×1"
    node = mwparserfromhell.parse("{{PSU|커넥터=" + connectors + "}}").filter_templates()[0]
    assert rewrite_normalizable(node, "psu") == []
    assert str(node.get("커넥터").value) == connectors
    for ambiguous in ("600,800 RPM", "120,140 RPM", "2,5 RPM"):
        with pytest.raises(ValueProblem):
            canonical_param("fan", "팬속도", ambiguous)
    assert canonical_param("fan", "팬속도", "600 RPM, 800 RPM") == "600 RPM, 800 RPM"


def test_a_dash_in_a_note_is_not_a_range():
    assert canonical_param("fan", "팬속도", "1000 RPM (low-noise)") == "1000 RPM (low-noise)"


def test_a_range_inside_a_condition_is_not_a_measured_range():
    assert canonical_param("fan", "팬속도", "1000 RPM (20-40%)") == "1000 RPM (20-40%)"


def test_psu_certification_shows_its_name_and_reads_any_case():
    spec = CATEGORIES["psu"]["fields"]["efficiency"]
    assert render(spec, {"value": "platinum"}) == "Platinum"
    for written in ("Bronze", "bronze", "BRONZE"):
        assert parse(spec, written) == {"value": "bronze"}
        assert canonical_param("psu", "80PLUS", written) == "Bronze"


PSU_FORMS = [
    (["sfx", "sfx_l"], "SFX, SFX-L"),
    (["atx"], "ATX"),
    (["flex"], "Flex ATX"),
    (["sfx", "atx"], "SFX, ATX"),
    (["external"], "외장 전원 어댑터"),
]


@pytest.mark.parametrize("stored, shown", PSU_FORMS)
def test_case_psu_support_shows_form_names(stored, shown):
    spec = CATEGORIES["case"]["fields"]["psu_support"]
    fact = {"items": [{"value": value} for value in stored]}
    assert render(spec, fact) == shown
    # Read back from what it shows, from the stored keys, and in any case.
    for written in (shown, ", ".join(stored), shown.upper()):
        assert parse(spec, written) == fact
    assert canonical_param("case", "파워서플라이 호환", ", ".join(stored)) == shown


def test_psu_form_labels_are_one_table_for_cases_and_psus():
    from app.products.schema import PSU_FORM_LABELS

    psu = CATEGORIES["psu"]["fields"]["form_factor"]
    case = CATEGORIES["case"]["fields"]["psu_support"]["item"]
    for spec in (psu, case):
        assert spec["labels"] == {c: PSU_FORM_LABELS[c] for c in spec["choices"]}
    assert render(psu, {"value": "tfx"}) == "TFX"
    # Other enum lists keep their own labels.
    board = CATEGORIES["case"]["fields"]["motherboard_support"]
    assert render(board, {"items": [{"value": "mini_itx"}]}) == "Mini-ITX"

"""Only content-verified curated product fixtures receive public-index markers."""

from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path

import mwparserfromhell
import pytest

ROOT = Path(__file__).resolve().parents[2]
SPEC = importlib.util.spec_from_file_location(
    "review_migration", ROOT / "tools/plan_review_wiki_migration.py"
)
plan = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(plan)

ADDITIONAL = {
    "테스트 메인보드": "메인보드",
    "TestGPU": "GPU",
    "TestMotherboard": "메인보드",
    "TestPSU": "PSU",
    "TestCPU쿨러": "CPU쿨러",
    "TestSSD": "SSD",
    "TestFan": "팬",
    "TestMonitor": "모니터",
    "TestLaptop": "노트북",
    "TestMiniPC": "미니PC",
    "TestTabletPC": "태블릿PC",
    "Test잡템": "잡템",
}


def page(title, text, pageid=12, revid=17):
    return {
        "title": title,
        "ns": 0,
        "pageid": pageid,
        "revisions": [{"revid": revid, "slots": {"main": {"content": text}}}],
    }


def fixture(title, template):
    proof = (
        "이 문서는 [[틀:Motherboard]] 틀의 동작을 확인하기 위해 만든 테스트 문서이다."
        if title == "테스트 메인보드"
        else f"''{title}'' — [[틀:{template}]] 테스트용 예시 문서입니다."
    )
    return f"{{{{{template}\n|이름=Example\n|사진=Fixture.jpg\n|설명=원문 보존\n}}}}\n== 개요 ==\n{proof}\n<ref>https://example.invalid/fixture</ref>[[분류:테스트]]"


def test_only_twelve_curated_product_examples_are_marked_with_revision_receipts():
    pages = {
        title: page(title, fixture(title, template), index, index + 100)
        for index, (title, template) in enumerate(ADDITIONAL.items(), 1)
    }
    excluded = {
        "김테스트(SF작가)": "{{인물정보|이름=김테스트}} 테스트용 예시 문서",
        "CsrfTestPage10": "hello",
        "후기 틀 테스트": "{{후기|CPU=TestCPU}} 테스트용 예시 문서",
        "Real Test Product": fixture("Real Test Product", "GPU"),
    }
    pages.update({title: page(title, text) for title, text in excluded.items()})
    result = plan.build(pages, fixtures_only=True)
    assert {change["title"] for change in result["changes"]} == set(ADDITIONAL)
    for change in result["changes"]:
        original = pages[change["title"]]
        assert change["operation_kind"] == "fixture_state"
        assert change["page_id"] == original["pageid"]
        assert change["base_revision_id"] == original["revisions"][0]["revid"]
        assert change["before_sha256"] == plan.digest(change["before"])
        assert change["after_sha256"] == plan.digest(change["after"])
        assert "<ref>https://example.invalid/fixture</ref>[[분류:테스트]]" in change["after"]
        before = mwparserfromhell.parse(change["before"])
        after = mwparserfromhell.parse(change["after"])
        new_box = after.filter_templates(recursive=False)[0]
        assert str(new_box.get("문서 상태").value).strip() == "test"
        new_box.remove("문서 상태")
        # Status insertion is the only change inside the actual product infobox.
        assert {str(p.name).strip(): str(p.value).strip() for p in new_box.params} == {
            str(p.name).strip(): str(p.value).strip()
            for p in before.filter_templates(recursive=False)[0].params
        }
        assert str(new_box.name).strip() == ADDITIONAL[change["title"]]


@pytest.mark.parametrize("title", list(ADDITIONAL) + list(plan.INITIAL_FIXTURES))
def test_existing_marker_is_a_byte_preserving_noop(title):
    template = ADDITIONAL.get(title, next(iter(plan.FIXTURE_TEMPLATES[title])))
    original = plan.FIXTURE_MARKER + "\n" + fixture(title, template) + "\n\n"
    assert plan.build({title: page(title, original)}, fixtures_only=True)["changes"] == []


@pytest.mark.parametrize(
    "body",
    ["제품 테스트 결과입니다.", "<!-- 테스트용 예시 문서 -->", "{{GPU|설명=테스트용 예시 문서}}"],
)
def test_curated_title_without_explicit_body_proof_is_rejected(body):
    text = "{{GPU|이름=Real GPU}}\n" + body
    with pytest.raises(ValueError, match="Fixture intent|one top product"):
        plan.build({"TestGPU": page("TestGPU", text)}, fixtures_only=True)


@pytest.mark.parametrize("template", ["인물정보", "후기", "SSD"])
def test_curated_title_cannot_mark_an_unrelated_or_wrong_product_template(template):
    with pytest.raises(ValueError, match="one top product"):
        plan.build({"TestGPU": page("TestGPU", fixture("TestGPU", template))}, fixtures_only=True)


def test_nested_example_is_not_the_actual_top_product_infobox():
    text = "{{Wrapper|content=" + fixture("TestGPU", "GPU") + "}}"
    with pytest.raises(ValueError, match="one top product"):
        plan.build({"TestGPU": page("TestGPU", text)}, fixtures_only=True)


def test_generated_fixture_changes_are_idempotent():
    pages = {"TestFan": page("TestFan", fixture("TestFan", "팬"))}
    change = plan.build(pages, fixtures_only=True)["changes"][0]
    assert (
        plan.build({"TestFan": page("TestFan", change["after"])}, fixtures_only=True)["changes"]
        == []
    )


def test_fixture_only_never_reads_or_replaces_templates_or_policies():
    pages = {"틀:HDD": {"title": "틀:HDD"}, "대문": {"title": "대문"}}
    assert plan.build(pages, fixtures_only=True)["changes"] == []


def test_php_executor_curated_fixture_allowlist_matches_planner():
    php = (ROOT / "tools/apply_review_wiki_migration.php").read_text()
    declaration = re.search(r"\$fixtures\s*=\s*\[(.*?)\];", php, re.S)[1]
    assert set(re.findall(r"'([^']+)'", declaration)) == set(plan.FIXTURE_TEMPLATES)


def test_cli_fixtures_only_option_uses_saved_snapshots(tmp_path, monkeypatch):
    snapshot = tmp_path / "snapshot.json"
    snapshot.write_text(
        json.dumps(
            {"pages": {"query": {"pages": [page("TestSSD", fixture("TestSSD", "SSD"))]}}},
            ensure_ascii=False,
        )
    )
    output = tmp_path / "plan.json"
    monkeypatch.setattr(
        "sys.argv",
        [
            "plan_review_wiki_migration.py",
            str(snapshot),
            "--fixtures-only",
            "--output",
            str(output),
        ],
    )
    plan.main()
    assert [change["title"] for change in json.loads(output.read_text())["changes"]] == ["TestSSD"]


def test_default_plan_keeps_initial_nineteen_changes_and_does_not_expand_fixture_scope(
    tmp_path, monkeypatch
):
    resources = tmp_path / "sffwiki/pages"
    resources.mkdir(parents=True)
    for filename in (
        "Template_HDD.wikitext",
        "Main_Page.wikitext",
        "About.wikitext",
        "Privacy_Policy.wikitext",
        "Disclaimers.wikitext",
    ):
        (resources / filename).write_text("Approved resource " + filename)
    monkeypatch.setattr(plan, "ROOT", tmp_path)
    existing_templates = (
        "CPU",
        "CPU쿨러",
        "Case",
        "DRAM",
        "Fan",
        "GPU",
        "Motherboard",
        "PSU",
        "SSD",
        "잡템",
    )
    template_text = '<includeonly>Preserve rendering</includeonly><templatedata>{"description":"Preserve description","params":{"existing":{"type":"string"}}}</templatedata>'
    pages = {"틀:" + name: page("틀:" + name, template_text) for name in existing_templates}
    pages["틀:HDD"] = {"title": "틀:HDD", "missing": True}
    pages.update(
        {
            title: page(title, fixture(title, next(iter(plan.FIXTURE_TEMPLATES[title]))))
            for title in plan.INITIAL_FIXTURES
        }
    )
    pages.update(
        {
            title: page(title, "Old policy")
            for title in ("대문", "Sffwiki:소개", "Sffwiki:개인정보처리방침", "Sffwiki:면책 조항")
        }
    )
    pages["TestGPU"] = page("TestGPU", fixture("TestGPU", "GPU"))
    result = plan.build(pages)
    assert len(result["changes"]) == 19
    assert {
        change["title"]
        for change in result["changes"]
        if change["operation_kind"] == "fixture_state"
    } == set(plan.INITIAL_FIXTURES)
    for change in result["changes"]:
        if change["title"] == "틀:CPU":
            assert "<includeonly>Preserve rendering</includeonly>" in change["after"]
            data = json.loads(
                re.search(r"<templatedata>(.*?)</templatedata>", change["after"], re.S)[1]
            )
            assert data["description"] == "Preserve description"
            assert data["params"]["existing"] == {"type": "string"}
            assert set(data["params"]) == {"existing", "정규화 사양", "문서 상태"}


def test_curated_fixture_in_another_namespace_is_rejected():
    source = page("TestGPU", fixture("TestGPU", "GPU"))
    source["ns"] = 2
    with pytest.raises(ValueError, match="main-namespace fixture"):
        plan.build({"TestGPU": source}, fixtures_only=True)

"""Audit behaviour against an isolated MediaWiki transport; the wiki and DB stay untouched."""

import hashlib
import json
import zlib
from pathlib import Path

import pytest
from mcp.server import MCPServer

import app.mcp_server.tools as _deps_mcp_server_tools
from app.audit import report
from app.audit.links import check_urls
from app.audit.run import audit
from app.cli import audit_wiki_pages as cli
from app.core.config import settings
from app.documents import candidates
from app.integrations.http import FetchError, FetchResult
from app.integrations.mediawiki import fileinfo, pages
from app.integrations.mediawiki.errors import WikiUnavailableError
from app.products.dimensions import axis_problem, parse_display
from app.products.projection import PARAMETER, infobox_projection
from app.products.schema import CATEGORIES
from tests.mcp_server.test_plugin import _stub_tool_auth
from tests.support.tool_dependencies import patch_tool_dependency

BODY = "== 개요 ==\n" + "이 제품은 소형 케이스에 맞는 전원 장치로 별도의 설명을 갖춘다. " * 30


def psu_text(title="Acme SF750", extra="", **params):
    fields = {
        "이름": title,
        "제조사": "Acme",
        "정격 출력": "750 W",
        "폼팩터": "SFX",
        "크기": "125 × 100 × 63.5 mm (W×D×H)",
        "사진": "Good.jpg",
        **params,
    }
    box = "".join(f"|{k}={v}\n" for k, v in fields.items() if v is not None)
    return "{{PSU\n" + box + "}}\n" + BODY + extra


class Api:
    """Serves `pages` keyed by title; `spill` moves categories into a continued response."""

    def __init__(self, wiki_pages, *, spill=False, broken=False):
        self.pages, self.spill, self.broken = wiki_pages, spill, broken
        self.calls = []

    def __call__(self, **kwargs):
        return self

    def get(self, **params):
        self.calls.append(params)
        return {
            "query": {
                "allpages": [{"title": title} for title in sorted(self.pages) if ":" not in title]
            }
        }

    def post(self, **params):
        self.calls.append(params)
        if self.broken:
            raise WikiUnavailableError("down")
        titles = params["titles"].split("|")
        if titles[0].startswith("File:"):
            return {"query": {"pages": [self._file(t) for t in titles]}}
        spilled = self.spill and "clcontinue" not in params
        rows = [self._page(t, not spilled) for t in titles]
        payload = {"query": {"pages": rows}}
        if spilled:
            payload["continue"] = {"clcontinue": "x", "continue": "||"}
        return payload

    def _file(self, title):
        name = title.split(":", 1)[1]
        page = self.pages.get(title)
        if page is None:
            return {"title": title, "missing": True}
        return {
            "title": title,
            "imageinfo": [{"size": 10, "mime": "image/jpeg", "sha1": "abc"}],
            "revisions": [{"slots": {"main": {"content": page}}}],
            "name": name,
        }

    def _page(self, title, categories=True):
        page = self.pages.get(title)
        if page is None:
            return {"title": title, "missing": True}
        row = {
            "title": title,
            "pageid": zlib.crc32(title.encode()) % 10000,
            "revisions": [
                {
                    "revid": 7,
                    "timestamp": "2026-11-05T00:00:00Z",
                    "user": "Bot",
                    "slots": {"main": {"content": page["text"]}},
                }
            ],
            "extlinks": [{"url": url} for url in page.get("links", ["https://acme.test/a"])],
        }
        if categories:
            row["categories"] = [{"title": c} for c in page.get("categories", ["분류:PSU"])]
        return row


@pytest.fixture
def site(monkeypatch):
    def install(wiki_pages, **options):
        api = Api(wiki_pages, **options)
        monkeypatch.setattr(pages, "WikiApi", api)
        monkeypatch.setattr(fileinfo, "WikiApi", api)
        return api

    return install


DOCUMENTED = "== 파일 정보 ==\n* 원본 출처: https://a.test\n* 라이선스: CC BY 4.0\n* 저작자: Kim"
GOOD_FILE = {"File:Good.jpg": DOCUMENTED}


def codes(issues, title=None):
    return {i["issue_code"] for i in issues if title in (None, i["page_title"])}


def row(rows, title):
    return next(r for r in rows if r["page_title"] == title)


def test_missing_core_field_and_manufacturer_are_reported(site):
    site(
        {
            **GOOD_FILE,
            "Acme SF750": {
                "text": psu_text(**{"정격 출력": None, "제조사": ""}),
            },
        }
    )
    _rows, issues = audit(["Acme SF750"])
    found = {(i["issue_code"], i["field"]) for i in issues}
    assert ("MISSING_CORE_SPEC", "정격 출력") in found
    assert ("MISSING_MANUFACTURER", "제조사") in found
    item = next(i for i in issues if i["issue_code"] == "MISSING_CORE_SPEC")
    assert {"page_title", "page_id", "revision_id", "severity", "evidence"} <= item.keys()
    assert item["recommended_action"]


def spec_page(*, source_ids=("s1",), applies="SF750", revisions=(), skus=(), number=None):
    params = {"이름": "Acme SF750", "제조사": "Acme", "정격 출력": "750 W", "폼팩터": "SFX"}
    projection = infobox_projection(
        "psu",
        {
            "rated_output": {"value": 750, "unit": "W", "source_ids": list(source_ids)},
            "form_factor": {"value": "sfx", "source_ids": ["s1"]},
        },
        [],
        params,
        sources=[
            {
                "source_id": "s1",
                "kind": "official",
                "url": "https://acme.test/a",
                "locator": "본문 근거",
                "applies_to": {"model": applies},
            }
        ],
        skus=list(skus),
        revisions=list(revisions),
        identity={
            "category": "psu",
            "manufacturer": "Acme",
            "model": "SF750",
            "model_number": number,
        },
    )
    return psu_text(**{PARAMETER: projection, "크기": None})


def test_dangling_source_and_other_model_source_are_reported(site):
    site(
        {
            **GOOD_FILE,
            "Acme SF750": {"text": spec_page(source_ids=("s9",), applies="SF850")},
        }
    )
    _rows, issues = audit(["Acme SF750"])
    assert {
        "FIELD_SOURCE_DANGLING",
        "SOURCE_MODEL_MISMATCH",
        "SOURCE_LOCATOR_PLACEHOLDER",
    } <= codes(issues)


def test_page_without_any_source_is_reported(site):
    site({**GOOD_FILE, "Acme SF750": {"text": psu_text(), "links": []}})
    _rows, issues = audit(["Acme SF750"])
    assert "SOURCE_MISSING" in codes(issues)


def test_broken_projection_differs_from_missing_projection(site):
    site(
        {
            **GOOD_FILE,
            "Broken": {"text": psu_text("Broken", **{PARAMETER: "<nowiki>{not json</nowiki>"})},
            "Plain": {"text": psu_text("Plain")},
        }
    )
    _rows, issues = audit(["Broken", "Plain"])
    assert "PROJECTION_INVALID" in codes(issues, "Broken")
    assert "PROJECTION_MISSING" in codes(issues, "Plain")


def test_unread_batch_is_not_checked_rather_than_passed(site):
    site({"Acme SF750": {"text": psu_text()}}, broken=True)
    rows, issues = audit(["Acme SF750"])
    assert issues == []
    assert rows[0]["status"] == "not_checked"
    assert rows[0]["checks"]["infobox"] == {
        "status": "not_checked",
        "reason": "WikiUnavailableError",
    }


def test_unfinished_category_read_is_not_checked(site, monkeypatch):
    site({**GOOD_FILE, "Acme SF750": {"text": psu_text()}}, spill=True)
    monkeypatch.setattr(pages, "_AUDIT_MAX_ROUNDS", 1)
    rows, issues = audit(["Acme SF750"])
    assert row(rows, "Acme SF750")["checks"]["structure"] == {
        "status": "not_checked",
        "reason": "incomplete_read:categories",
    }
    assert "CATEGORY_MISSING" not in codes(issues)


def test_continued_lists_are_merged(site):
    site({**GOOD_FILE, "Acme SF750": {"text": psu_text()}}, spill=True)
    rows, issues = audit(["Acme SF750"])
    assert row(rows, "Acme SF750")["checks"]["structure"]["status"] == "ok"
    assert "CATEGORY_MISSING" not in codes(issues)


def test_failed_check_is_isolated_and_recorded(site, monkeypatch):
    from app.audit import checks

    site({**GOOD_FILE, "Acme SF750": {"text": psu_text()}})

    def explode(_page):
        raise RuntimeError("boom")

    monkeypatch.setitem(checks.CHECKS, "body", explode)
    rows, _issues = audit(["Acme SF750"])
    current = row(rows, "Acme SF750")
    assert current["checks"]["body"]["reason"] == "check_failed:RuntimeError"
    assert current["checks"]["infobox"]["status"] != "not_checked"


def test_missing_page_is_not_a_pass(site):
    site({})
    rows, _issues = audit(["Nobody"])
    assert rows[0]["checks"]["identity"]["reason"] == "page_missing"


def test_version_words_without_revisions_are_reported(site):
    site(
        {
            **GOOD_FILE,
            "Acme SF750": {
                "text": psu_text(extra="\nV1과 V2는 크기가 다르고 초기형은 팬이 다르다.")
            },
            "Acme V2": {"text": psu_text("Acme V2", extra="\nV2는 이 제품 자체다.")},
        }
    )
    _rows, issues = audit(["Acme SF750", "Acme V2"])
    assert "VERSION_SCOPE_UNCLEAR" in codes(issues, "Acme SF750")
    assert "VERSION_SCOPE_UNCLEAR" not in codes(issues, "Acme V2")


def test_sku_of_another_model_is_reported(site):
    text = spec_page(number="CP-1", skus=[{"sku": "OTHER-9", "source_ids": ["s1"]}])
    site({**GOOD_FILE, "Acme SF750": {"text": text}})
    _rows, issues = audit(["Acme SF750"])
    assert "SKU_IDENTITY_MISMATCH" in codes(issues)


@pytest.mark.parametrize(
    ("text", "axes"),
    [
        ("125 × 100 × 63.5 mm (W×D×H)", {"W": 125, "D": 100, "H": 63.5}),
        ("100 × 63 × 125 mm", {"W": 100, "D": 63, "H": 125}),
        ("246 (H) x 166 (W) x 340 mm(D)", {"H": 246, "W": 166, "D": 340}),
        ("180 * 123 * 39.8mm", {"W": 180, "D": 123, "H": 39.8}),
    ],
)
def test_dimension_display_is_read(text, axes):
    assert parse_display(text)["axes"] == axes


def test_composite_dimension_is_not_guessed():
    assert parse_display("Vertical 374 × 395.4 × 110 mm, Horizontal 360 × 115 × 375 mm") is None
    assert axis_problem("case", {"크기": "Vertical 374 × 395 × 110 mm"}) is None


@pytest.mark.parametrize(
    ("value", "kind"),
    [
        ("125 × 100 × 63.5 mm (W×D×H)", None),
        ("125 × 130 × 63.5 mm (W×D×H)", None),
        ("100 × 63 × 125 mm", "fixed_axis"),
        ("100 × 125 × 63.5 mm (W×D×H)", "fixed_axis"),
    ],
)
def test_sfx_axes(value, kind):
    problem = axis_problem("psu", {"크기": value, "폼팩터": "SFX"})
    assert (problem or {}).get("kind") == kind


def test_axis_problem_is_reported_only_for_fixed_form_factors(site):
    site(
        {
            **GOOD_FILE,
            "Acme SF750": {"text": psu_text(**{"크기": "100 × 63 × 125 mm"})},
            "Acme ATX": {"text": psu_text("Acme ATX", 폼팩터="ATX", 크기="100 × 63 × 125 mm")},
        }
    )
    _rows, issues = audit(["Acme SF750", "Acme ATX"])
    assert "DIMENSION_AXIS_INVALID" in codes(issues, "Acme SF750")
    assert "DIMENSION_AXIS_INVALID" not in codes(issues, "Acme ATX")


def test_marked_test_page_is_excluded_and_unmarked_one_is_only_flagged(site):
    site(
        {
            "TestPSU": {
                "text": "<!-- sffwiki:filter-test -->\n" + psu_text("TestPSU"),
            },
            "폼검증 테스트케이스": {"text": "내용", "categories": []},
            "TestLab Pro": {"text": psu_text("TestLab Pro")},
        }
    )
    rows, issues = audit(["TestPSU", "폼검증 테스트케이스", "TestLab Pro"])
    assert row(rows, "TestPSU")["status"] == "excluded"
    assert codes(issues, "TestPSU") == {"TEST_PAGE"}
    assert "UNMARKED_TEST_PAGE" in codes(issues, "폼검증 테스트케이스")
    assert row(rows, "폼검증 테스트케이스")["page_kind"] == "general"
    assert row(rows, "TestLab Pro")["page_kind"] == "product"


def test_wrapped_infobox_is_not_checked(site):
    site({"Wrapped": {"text": "{{Box|내용={{PSU|이름=Wrapped}}}}"}})
    rows, _issues = audit(["Wrapped"])
    assert row(rows, "Wrapped")["status"] == "not_checked"
    assert row(rows, "Wrapped")["checks"]["infobox"]["reason"] == "infobox_not_top_level"


def test_rerun_gives_the_same_findings(site):
    site(
        {
            **GOOD_FILE,
            "Acme SF750": {"text": psu_text(**{"제조사": ""})},
            "Acme SF850": {"text": psu_text("Acme SF850")},
        }
    )
    first, second = audit(), audit()
    assert report.findings_hash(*first) == report.findings_hash(*second)


def test_compare_lists_new_and_resolved_by_stable_identity(site):
    site({**GOOD_FILE, "Acme SF750": {"text": psu_text(**{"제조사": ""})}})
    before = report.build(*audit(), scope={})
    site({**GOOD_FILE, "Acme SF750": {"text": psu_text(**{"크기": "100 × 63 × 125 mm"})}})
    after = report.build(*audit(), scope={})
    diff = report.compare(after, before)
    assert "DIMENSION_AXIS_INVALID" in {i["issue_code"] for i in diff["new"]}
    assert [i["issue_code"] for i in diff["resolved"]] == ["MISSING_MANUFACTURER"]
    assert diff["unchanged"] > 0


def test_cross_page_checks(site):
    wiki_pages = {
        **GOOD_FILE,
        **{
            f"Acme SF{n}": {
                "text": "{{PSU|이름=Acme SF"
                + str(n)
                + "|제조사=Acme|사진=Good.jpg}}\n== 개요 ==\nAcme SF"
                + str(n)
                + "은 "
                + "Acme의 파워서플라이로 소형 시스템에 쓰는 제품이다. " * 3,
            }
            for n in range(5)
        },
        "Acme SF-0": {"text": psu_text("Acme SF-0")},
    }
    site(wiki_pages)
    _rows, issues = audit([t for t in wiki_pages if t.startswith("Acme")])
    assert "BODY_REPEATED_SKELETON" in codes(issues, "Acme SF1")
    assert "DUPLICATE_PAGE" in codes(issues, "Acme SF0")
    assert "DUPLICATE_PAGE" in codes(issues, "Acme SF-0")


def test_language_mix_and_note_are_reported(site):
    text = psu_text(extra="\n표면은 모래blast 처리된 铝合金 재질이다.\n추가 조사 필요 항목이다.")
    site({**GOOD_FILE, "Acme SF750": {"text": text}})
    _rows, issues = audit(["Acme SF750"])
    assert {"BODY_LANGUAGE_MIX", "INTERNAL_NOTE_EXPOSED"} <= codes(issues)


def test_empty_body_and_thin_body_are_different(site):
    site(
        {
            **GOOD_FILE,
            "Empty": {"text": "{{PSU|이름=Empty|제조사=Acme}}"},
            "Thin": {
                "text": "{{PSU|이름=Thin|제조사=Acme}}\n" + "짧지만 내용이 있는 본문입니다. " * 5
            },
        }
    )
    _rows, issues = audit(["Empty", "Thin"])
    assert "BODY_EMPTY" in codes(issues, "Empty")
    thin = next(i for i in issues if i["issue_code"] == "BODY_THIN")
    assert thin["severity"] == "info"


def test_category_problems_are_reported(site):
    site(
        {
            **GOOD_FILE,
            "Alias": {"text": psu_text("Alias"), "categories": ["분류:PSU", "분류:파워서플라이"]},
            "Other": {"text": psu_text("Other"), "categories": ["분류:CPU"]},
        }
    )
    _rows, issues = audit(["Alias", "Other"])
    assert "CATEGORY_ALIAS_DUPLICATE" in codes(issues, "Alias")
    assert {"CATEGORY_MISSING", "CATEGORY_TEMPLATE_MISMATCH"} <= codes(issues, "Other")


def test_thin_rights_record_is_missing_evidence_not_a_denial(site):
    site(
        {
            "File:Good.jpg": "",
            "Acme SF750": {"text": psu_text()},
        }
    )
    rows, issues = audit(["Acme SF750"])
    item = next(i for i in issues if i["issue_code"] == "IMAGE_RIGHTS_EVIDENCE_INSUFFICIENT")
    evidence = json.loads(item["evidence"])
    assert evidence["upload_permission"] == "not_determined"
    assert "권리가 없다는 판정은 아니다" in item["recommended_action"]
    assert row(rows, "Acme SF750")["checks"]["image_model"]["reason"] == "needs_visual_review"


def test_missing_file_and_unread_file_are_different(site, monkeypatch):
    site({"Acme SF750": {"text": psu_text()}})
    _rows, issues = audit(["Acme SF750"])
    assert "IMAGE_FILE_NOT_FOUND" in codes(issues)

    from app.audit import run

    def down(_names):
        raise WikiUnavailableError("down")

    monkeypatch.setattr(run, "read_file_pages", down)
    rows, issues = audit(["Acme SF750"])
    assert "IMAGE_FILE_NOT_FOUND" not in codes(issues)
    assert row(rows, "Acme SF750")["checks"]["images"]["reason"] == "file_read_failed"


def test_documented_file_passes_the_rights_check(site):
    site({**GOOD_FILE, "Acme SF750": {"text": psu_text()}})
    rows, _issues = audit(["Acme SF750"])
    assert row(rows, "Acme SF750")["checks"]["images"]["status"] == "ok"


def test_category_scope_and_paging(site):
    site(
        {
            **GOOD_FILE,
            "A": {"text": psu_text("A")},
            "B": {"text": psu_text("B")},
            "C": {"text": "{{CPU|이름=C}}\n" + BODY, "categories": ["분류:CPU"]},
        }
    )
    rows, _issues = audit(category="psu", offset=1, limit=1)
    assert [r["page_title"] for r in rows] == ["B"]
    with pytest.raises(ValueError, match="invalid_category"):
        audit(category="nope")


def test_psu_research_lists_only_what_the_page_lacks(site):
    site({**GOOD_FILE, "Acme SF750": {"text": psu_text(**{"크기": None})}})
    rows, _issues = audit(["Acme SF750"])
    research = row(rows, "Acme SF750")["research"]
    assert "크기" in research["missing_fields"]
    assert "정격 출력" not in research["missing_fields"]
    assert "ATX 규격" in research["body_topics"]


def fetch_result(status):
    return FetchResult(url="u", status=status)


def test_only_404_and_410_count_as_dead_links():
    answers = {
        "https://a.test/gone": fetch_result(404),
        "https://a.test/removed": fetch_result(410),
        "https://a.test/blocked": fetch_result(403),
        "https://a.test/ok": fetch_result(200),
    }

    def fetcher(url, **_kwargs):
        if url.endswith("timeout"):
            raise FetchError("FETCH_TIMEOUT", "slow")
        return answers[url]

    result = check_urls(
        [*answers, "https://b.test/timeout"], fetcher=fetcher, sleep=lambda _s: None
    )
    assert result["https://a.test/gone"]["status"] == "dead"
    assert result["https://a.test/removed"]["status"] == "dead"
    assert result["https://a.test/blocked"]["status"] == "not_checked"
    assert result["https://a.test/ok"]["status"] == "ok"
    assert result["https://b.test/timeout"]["reason"] == "FETCH_TIMEOUT"


def test_link_results_reach_the_page(site, monkeypatch):
    from app.audit import run

    site({**GOOD_FILE, "Acme SF750": {"text": psu_text()}})
    monkeypatch.setattr(
        run, "check_urls", lambda urls: {u: {"status": "dead", "http": 404} for u in urls}
    )
    rows, issues = audit(["Acme SF750"], check_sources=True)
    assert "SOURCE_UNREACHABLE" in codes(issues)
    assert row(rows, "Acme SF750")["checks"]["source_links"]["status"] == "issue"

    monkeypatch.setattr(
        run, "check_urls", lambda urls: {u: {"status": "not_checked", "http": 403} for u in urls}
    )
    rows, issues = audit(["Acme SF750"], check_sources=True)
    assert "SOURCE_UNREACHABLE" not in codes(issues)
    assert row(rows, "Acme SF750")["checks"]["source_links"]["status"] == "not_checked"


def test_report_keeps_versions_and_writes_nothing(site, tmp_path, capsys):
    site({**GOOD_FILE, "Acme SF750": {"text": psu_text(**{"제조사": ""})}})
    first = tmp_path / "first.json"
    cli.main(["--title", "Acme SF750", "--output", str(first)])
    saved = json.loads(first.read_text())
    assert saved["writes"] == "none"
    assert saved["versions"]["product_schema"]
    assert saved["issues"][0]["revision_id"] == 7
    assert not Path(settings.PLUGIN_DB_PATH).exists()
    markdown = tmp_path / "second.md"
    cli.main(
        [
            "--title",
            "Acme SF750",
            "--compare-to",
            str(first),
            "--markdown",
            str(markdown),
        ]
    )
    text = markdown.read_text()
    assert "이전 감사와 비교" in text and "MISSING_MANUFACTURER" in text
    assert capsys.readouterr().out
    with pytest.raises(SystemExit):
        cli.main(["--title", "Acme SF750", "--output", str(first)])


def test_mcp_tool_is_read_only_and_bounded(site, monkeypatch):
    _stub_tool_auth(monkeypatch)
    site({**GOOD_FILE, "Acme SF750": {"text": psu_text()}})
    mcp = MCPServer("audit")
    _deps_mcp_server_tools.register_tools(mcp)
    tool = mcp._tool_manager._tools["audit_wiki_pages"]
    assert tool.annotations.read_only_hint is True
    result = tool.fn(titles=["Acme SF750"])
    assert result["summary"]["scanned"] == 1
    assert not Path(settings.PLUGIN_DB_PATH).exists()
    with pytest.raises(ValueError):
        tool.fn(titles=[f"T{n}" for n in range(51)])


def test_check_wiki_file_adds_rights_evidence_without_changing_verification(site, monkeypatch):
    _stub_tool_auth(monkeypatch)
    site(GOOD_FILE)
    patch_tool_dependency(
        monkeypatch, "verify_wiki_file", lambda name: {"status": "verified", "filename": name}
    )
    mcp = MCPServer("file")
    _deps_mcp_server_tools.register_tools(mcp)
    check = mcp._tool_manager._tools["check_wiki_file"].fn
    assert check("Good.jpg")["rights_evidence"]["status"] == "documented"
    site(GOOD_FILE, broken=True)
    result = check("Good.jpg")
    assert result["status"] == "verified"
    assert result["rights_evidence"] == {"status": "not_checked"}


def test_rights_evidence_needs_source_and_license():
    assert fileinfo.rights_evidence(DOCUMENTED)["status"] == "documented"
    assert fileinfo.rights_evidence("* 원본 출처: https://a.test")["status"] == "insufficient"
    assert fileinfo.rights_evidence("* 라이선스:\n* 원본 출처:\n")["status"] == "insufficient"
    assert fileinfo.rights_evidence(None)["upload_permission"] == "not_determined"


PSU = dict(category="psu", manufacturer="Acme", model="SF750")
SOURCES = [
    dict(
        source_id="u1",
        kind="user_provided",
        evidence="사용자가 제공한 모델·사양",
        targets=["document"],
    )
]


def validate_psu(snapshot, size):
    text = psu_text(사진="", 크기=size)
    return candidates.validate("Acme SF750", text, snapshot, product=PSU, sources=SOURCES)


def snapshot(text=""):
    from app.integrations.mediawiki.revisions import PageSnapshot

    return PageSnapshot("Acme SF750", bool(text), 5 if text else None, None, text, "", 1, 0)


def test_changed_sfx_axes_block_but_an_old_value_only_warns(monkeypatch):
    monkeypatch.setattr(
        candidates,
        "get_template_data",
        lambda *_a: {"params": {"사진": {"type": "wiki-file-name"}}},
    )
    new = validate_psu(snapshot(), "100 × 63 × 125 mm")
    assert "dimension_axis_invalid" in {e["code"] for e in new["errors"]}
    old = snapshot(psu_text(사진="", 크기="100 × 63 × 125 mm"))
    kept = validate_psu(old, "100 × 63 × 125 mm")
    assert "dimension_axis_invalid" not in {e["code"] for e in kept["errors"]}
    assert "dimension_axis_invalid" in {w["code"] for w in kept["warnings"]}
    good = validate_psu(snapshot(), "125 × 100 × 63.5 mm (W×D×H)")
    assert "dimension_axis_invalid" not in {e["code"] for e in good["errors"] + good["warnings"]}


def test_all_expected_categories_are_real_schema_keys():
    from app.audit.catalog import EXPECTED_CATEGORY

    assert set(EXPECTED_CATEGORY) <= set(CATEGORIES)


def test_issue_fingerprint_ignores_revision():
    from app.audit.run import fingerprint

    assert fingerprint(1, "A", "b") == hashlib.sha256(b"1|A|b").hexdigest()[:16]

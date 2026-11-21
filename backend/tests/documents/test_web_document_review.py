"""Regressions found while reviewing Cursor's Web publication implementation."""

import json

import pytest

import app.storage.db as db
from app.documents import candidates
from app.products import rows
from app.documents import store as ledger
from app.products.projection import PARAMETER
from tests.support.draft_publication import PRINCIPAL
from tests.support.web_documents import BODY, USER_DATA, prepare, submit, validate


@pytest.fixture
def wiki(document_wiki):
    return document_wiki


def test_general_article_source_conflict_requires_question_before_write(wiki):
    prepared = prepare(wiki, title="조립 안내", product=None)
    conflicts = [
        {
            "field": "section:안내",
            "source_ids": ["u1"],
            "details": "제공된 두 절차의 적용 조건이 서로 다름",
            "severity": "core",
        }
    ]
    checked = validate(prepared, BODY, conflicts=conflicts)
    assert checked["outcome"] == "needs_user_input"
    assert checked["questions"][0]["source_ids"] == ["u1"]
    assert submit(prepared, checked, BODY, conflicts=conflicts)["outcome"] == "needs_user_input"
    assert wiki.writes == []
    from app.documents.pipeline import read_submission

    held = read_submission(PRINCIPAL, prepared["preparation_id"], "s1")
    assert "NEW key" in held["next_action"]
    revised = BODY + "\n서로 다른 구성의 절차를 구분한다."
    assert submit(prepared, validate(prepared, revised), revised, key="answered")["published"]
    assert len(wiki.writes) == 1


def test_pressure_unit_digit_is_not_an_extra_value():
    assert rows.parse_fact("7.37 mmH2O", {"kind": "quantity", "unit": "mmH2O"}) == {
        "value": 7.37,
        "unit": "mmH2O",
    }


def test_each_fan_mode_keeps_its_own_condition():
    result = rows.parse_fact(
        "3000 RPM (Advanced), 2000 RPM (Performance), 1200 RPM (Hybrid)",
        {"kind": "list", "item": {"kind": "quantity", "unit": "RPM"}},
    )
    assert [(v["value"], v.get("condition")) for v in result["items"]] == [
        (3000, "Advanced"),
        (2000, "Performance"),
        (1200, "Hybrid"),
    ]
    assert "condition" not in result


def test_late_failure_cannot_overwrite_a_retried_attempt(wiki):
    prepared = prepare(wiki)
    checked = validate(prepared)
    row = ledger.register(prepared, "k", {"input": "x"})
    attempt = ledger.claim(prepared, row, checked, PRINCIPAL)
    row.update(state="publishing", attempt_json=json.dumps(attempt))
    with db.connect() as conn:
        conn.execute(
            "UPDATE document_submissions SET updated_at=0 WHERE submission_id=?",
            (row["submission_id"],),
        )
    resumed = ledger.retry(prepared, row)
    assert resumed and resumed != attempt
    result = ledger.finish(row, {"outcome": "permission_denied", "published": False}, "failed")
    assert result["outcome"] == "publishing"
    current = ledger.submission(prepared["preparation_id"], "k")
    assert current["state"] == "publishing"
    assert json.loads(current["attempt_json"]) == resumed
    with db.connect() as conn:
        assert (
            conn.execute("SELECT subject_id FROM publication_targets").fetchone()[0]
            == row["submission_id"]
        )


def test_public_projection_omits_private_research_evidence(wiki):
    from app.products.linking import current_infobox

    prepared = prepare(wiki)
    private_marker = "PRIVATE_RESEARCH_NOTE_NEVER_REQUESTED_AS_ARTICLE_TEXT"
    sources = [dict(USER_DATA[0], evidence=private_marker)]
    checked = validate(prepared, sources=sources)
    assert checked["ready"], checked
    assert private_marker not in checked["wikitext"]
    projection = current_infobox(checked["wikitext"], "CPU")[PARAMETER]
    assert "user_provided" in projection
    posted = submit(prepared, checked, sources=sources)
    assert posted["published"] and private_marker not in wiki.writes[0]["text"]
    row = ledger.submission(prepared["preparation_id"], "s1")
    assert private_marker in row["payload_json"]  # Kept only in the private audit record.


def test_ref_source_ids_require_exact_names():
    import mwparserfromhell

    fragment = mwparserfromhell.parse('<ref name="u10">Unrelated quotation</ref>')
    assert rows.cited(fragment, [{"source_id": "u1", "evidence": "Not quoted"}]) == []


def test_resume_after_midnight_keeps_the_validated_candidate_hash(wiki, monkeypatch):
    prepared = prepare(wiki)
    checked = validate(prepared)
    monkeypatch.setattr(candidates, "utc_date", lambda: "2030-01-01")
    assert submit(prepared, checked)["published"]


def test_web_preflight_advertises_publication_and_contract():
    from app.core.versions import WEB_DOCUMENT_CONTRACT_VERSION
    from app.documents.pipeline import REQUIRED_TOOLS
    from app.mcp_server.diagnostics import capability_preflight

    result = capability_preflight(
        {"tool_contract_hash": "hash"},
        PRINCIPAL.profile(),
        client_tools=REQUIRED_TOOLS,
        scopes=["wiki:write"],
        mode="publish",
        execution_path="web",
    )
    assert result["ready"] and result["visibility"] == "public"
    assert result["contract_version"] == WEB_DOCUMENT_CONTRACT_VERSION


def test_case_parameters_merge_only_within_the_same_configuration(wiki):
    identity = dict(category="case", manufacturer="Example", model="SFF")
    text = (
        "{{Case|이름=Example SFF|제조사=Example"
        "|CPU 높이=기본 (측판 장착): 최대 70 mm; 기본 (측판 없음): 최대 80 mm"
        "|GPU 크기=기본 (측판 장착): 길이 300 mm, 두께 40 mm}}\n" + BODY
    )
    checked = validate(prepare(wiki, title="Example SFF", product=identity), text)
    assert checked["ready"], checked
    from tests.support.web_documents import _projection

    scopes = {
        (c["name"], c["condition"]): c["fields"]
        for c in _projection(checked["wikitext"])["configurations"]
    }
    assert scopes[("기본", "측판 장착")]["cpu_cooler_max_height"]["value"] == 70
    assert scopes[("기본", "측판 장착")]["gpu_max_length"]["value"] == 300
    assert scopes[("기본", "측판 없음")]["cpu_cooler_max_height"]["value"] == 80


def test_body_edit_retains_existing_version_facts(wiki):
    """A page written before one infobox per revision keeps its revisions in the hidden
    projection beside one common infobox and a section per version.
    """
    import mwparserfromhell

    from app.integrations.mediawiki.revisions import PageSnapshot
    from app.products.record import normalize_record
    from tests.support.web_documents import CPU, _projection

    record = dict(
        CPU,
        product_id="cpu:intel:corei512400",
        fields={"socket": {"value": "LGA1700", "source_ids": ["old"]}},
        sources=[
            dict(
                source_id="old",
                kind="official",
                url="https://maker.test/spec",
                locator="specs",
                checked_at="2026-10-28",
                applies_to={"model": CPU["model"]},
            )
        ],
    )
    normalized = normalize_record(record)
    assert normalized["ok"], normalized
    infobox = "{{CPU" + "".join(f"|{k}={v}" for k, v in normalized["infobox_fields"].items()) + "}}"
    legacy = mwparserfromhell.parse(infobox)
    data = _projection(infobox)
    data["revisions"] = [
        {
            "name": name,
            "hardware_revision": name,
            "fields": {"cores": {"value": cores, "source_ids": ["old"]}},
            "configurations": [],
        }
        for name, cores in (("V1", 6), ("V2", 8))
    ]
    legacy.filter_templates(recursive=False)[0].add(
        PARAMETER, "<nowiki>" + json.dumps(data, ensure_ascii=False) + "</nowiki>"
    )
    original = str(legacy) + "\n" + BODY + "\n== V1 ==\n6코어이다.\n== V2 ==\n8코어이다."
    wiki.pages["Intel Core i5-12400"] = PageSnapshot(
        "Intel Core i5-12400", True, 42, "t", original, "https://wiki.test/page"
    )
    candidate = original.replace("사용자가 정한 절차를 따른다.", "정정한 절차를 따른다.")
    checked = validate(prepare(wiki), candidate)
    assert checked["ready"], checked
    versions = _projection(checked["wikitext"])["revisions"]
    assert [(v["name"], v["fields"]["cores"]["value"]) for v in versions] == [("V1", 6), ("V2", 8)]

    import mwparserfromhell

    proposed = _projection(original)
    proposed["revisions"][1]["fields"]["cores"] = {"value": 10, "source_ids": ["u1"]}
    changed = mwparserfromhell.parse(original.replace("8코어이다.", "10코어이다."))
    node = changed.filter_templates(recursive=False)[0]
    node.add(PARAMETER, "<nowiki>" + json.dumps(proposed, ensure_ascii=False) + "</nowiki>")
    revised = validate(prepare(wiki), str(changed))
    assert revised["ready"], revised
    assert _projection(revised["wikitext"])["revisions"][1]["fields"]["cores"]["value"] == 10

    proposed["revisions"] = []
    node.add(PARAMETER, "<nowiki>" + json.dumps(proposed, ensure_ascii=False) + "</nowiki>")
    invalid = validate(prepare(wiki), str(changed))
    assert not invalid["ready"]
    assert "version_facts_removed" in {error["code"] for error in invalid["errors"]}

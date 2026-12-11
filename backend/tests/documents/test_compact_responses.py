"""Compact prepare/validate responses and the run report's per-document validation."""

import json
from dataclasses import replace

from app.documents import candidates as document_candidates
from app.documents import pipeline as document_pipeline
from app.documents.compact import compact_preparation, compact_validation
from app.products.contract import example_record
from app.products.record import normalize_record
from app.wikitext.wikitext import generate_wikitext
from tests.product_helpers import configure
from tests.support.draft_publication import PRINCIPAL


def _setup(monkeypatch, category="psu", run_key="compact-run"):
    wiki = configure(monkeypatch)
    record = example_record(category)
    normalized = normalize_record(record)
    monkeypatch.setattr(
        document_candidates,
        "get_template_data",
        lambda *args: {"params": {name: {} for name in normalized["infobox_fields"]}},
    )
    text = generate_wikitext(
        normalized["template"],
        normalized["infobox_fields"],
        "== 상세 ==\n사용자가 제공한 제품 설명이다.",
    )
    title = record["manufacturer"] + " " + record["model"]
    wiki.page = replace(wiki.page, page_title=title)
    prepared = document_pipeline.prepare(
        PRINCIPAL,
        {},
        title,
        run_key,
        "draft",
        product={key: record[key] for key in ("category", "manufacturer", "model")},
    )
    return title, text, prepared


def _validate(title, text, prepared, **extra):
    return document_pipeline.validate(
        PRINCIPAL,
        {},
        title,
        text,
        preparation_id=prepared["preparation_id"],
        sources=[
            {
                "source_id": "user-fixture",
                "kind": "user_provided",
                "evidence": text,
                "targets": ["document"],
            }
        ],
        **extra,
    )


def size(value):
    return len(json.dumps(value, ensure_ascii=False, default=str))


def test_a_compact_preparation_keeps_what_writing_needs_and_drops_the_reference(monkeypatch):
    _title, _text, prepared = _setup(monkeypatch)
    compact = compact_preparation(prepared)
    assert "policy" not in compact and compact["policy_version"]
    schema = compact["schema"]
    assert schema["category"] == "psu" and schema["product_schema_version"]
    assert schema["infobox_research"]["targets"] and schema["fields"]
    assert "json_schema" not in schema and "example" not in schema
    # Everything the next steps need is unchanged.
    for key in ("preparation_id", "base_revision_id", "existing_wikitext", "image_acquisition"):
        assert compact[key] == prepared[key]
    assert size(compact) < size(prepared) / 4


def test_a_compact_validation_drops_only_the_preview_html_and_diff(monkeypatch):
    title, text, prepared = _setup(monkeypatch)
    full = _validate(title, text, prepared)
    full["preview"] = {"rendered_html": "<div>" * 3000, "diff_html": "<td>" * 3000, "ok": 1}
    full["diff"] = "--- a\n+++ b\n-old\n+new\n+more"
    compact = compact_validation(full)
    assert compact["preview"] == {"ok": 1}
    assert compact["diff_summary"] == {"added": 2, "removed": 1} and "diff" not in compact
    for key in ("ready", "wikitext", "candidate_hash", "errors", "questions", "coverage"):
        assert compact[key] == full[key]
    assert compact["compact"] is True


def test_the_run_report_carries_each_documents_latest_validation(monkeypatch):
    title, text, prepared = _setup(monkeypatch, run_key="report-run")
    before = document_pipeline.run_status(PRINCIPAL, "report-run")
    assert before["documents"][0]["last_validation"] is None
    assert before["documents"][0]["missing"] is None
    result = _validate(title, text, prepared)
    after = document_pipeline.run_status(PRINCIPAL, "report-run")["documents"][0]
    checked = after["last_validation"]
    assert checked["ready"] is result["ready"] is True
    assert checked["candidate_hash"] == result["candidate_hash"]
    assert checked["errors"] == [] and checked["checked_at"]
    assert after["missing"] == result["coverage"]
    # The run keeps the summary, never the article text, and the preparation is untouched.
    stored = document_pipeline.ledger.latest_validation(prepared["preparation_id"])
    assert text not in json.dumps(stored, ensure_ascii=False)
    assert "last_validation" not in document_pipeline.ledger.preparation(
        PRINCIPAL, prepared["preparation_id"]
    )


def test_a_failed_validation_is_reported_with_its_errors(monkeypatch):
    title, text, prepared = _setup(monkeypatch, run_key="failed-run")
    _validate(title, text.replace("|정격 출력=", "|정격 출력=많음 "), prepared)
    checked = document_pipeline.run_status(PRINCIPAL, "failed-run")["documents"][0][
        "last_validation"
    ]
    assert checked["ready"] is False
    assert checked["errors"] and all(e["code"] for e in checked["errors"])


def test_the_schema_tool_can_leave_out_the_record_json_schema(monkeypatch):
    from tests.support.legacy_mcp import mcp
    from tests.support.mcp_tools import tool_definition
    from tests.support.plugin import _stub_tool_auth

    _stub_tool_auth(monkeypatch)
    tool = tool_definition(mcp, "get_product_schema").fn
    full, small = tool("case"), tool("case", include_json_schema=False)
    assert "json_schema" in full["categories"]["case"]
    assert "json_schema" not in small["categories"]["case"]
    assert (
        small["categories"]["case"]["infobox_research"]
        == full["categories"]["case"]["infobox_research"]
    )
    assert size(small) < size(full) / 4

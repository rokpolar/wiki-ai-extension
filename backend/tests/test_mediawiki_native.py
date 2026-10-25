"""Native public drafts and extraction retain revision and evidence boundaries."""

import io

import pytest

from app.integrations.mediawiki import native
from app.integrations.mediawiki.revisions import PageSnapshot
from app.plugin import draft_management, product_pipeline, store, wiki_drafts
from app.plugin.submission_receipts import lookup
from app.products.contract import example_record
from app.products.record import normalize_record
from app.products.schema import CATEGORIES
from app.products.wiki_record import read
from app.sources import engines, extraction, tasks
from app.sources.specifications import extract_specifications
from tests.test_policy_drafts import _fn
from tests.test_product_pipeline import configure, submit


def environment(monkeypatch):
    wiki = configure(monkeypatch)
    pages = {}

    def snapshot(title, **kwargs):
        return (
            pages.get(
                title, PageSnapshot(title, False, None, None, "", "https://wiki.test/" + title)
            )
            if title.startswith("초안:")
            else wiki.snapshot(title, **kwargs)
        )

    def create(title, text, **kwargs):
        assert title not in pages
        pages[title] = PageSnapshot(title, True, 100, "t", text, "https://wiki.test/" + title, 50)
        return pages[title]

    monkeypatch.setattr(product_pipeline, "get_page_snapshot", snapshot)
    monkeypatch.setattr(wiki_drafts, "get_page_snapshot", snapshot)
    monkeypatch.setattr(wiki_drafts, "create_page", create)
    monkeypatch.setattr(native, "require_draft_namespace", lambda cookies: None)
    monkeypatch.setattr(
        wiki_drafts,
        "native_preview",
        lambda *a: {
            "preview_backend": "mediawiki",
            "rendered_html": "<p>preview</p>",
            "diff_html": "<table></table>",
        },
    )
    return wiki, pages


def prepare_native(mode="draft", run="native-run"):
    return _fn("prepare_product")(
        "case", "SilverStone", "SG13", run, publication_intent=mode, draft_backend="mediawiki"
    )


def test_new_public_draft_keeps_legacy_records_private_and_retry_idempotent(monkeypatch):
    wiki, pages = environment(monkeypatch)
    prepared = prepare_native()
    result = submit(prepared)
    assert result["outcome"] == "draft_reported", result
    assert result["native_draft"]["revision_id"] == 100
    assert result["receipt"]["visibility"] == "public"
    assert result["preview"]["preview_backend"] == "mediawiki"
    assert len(pages) == 1 and wiki.saved == []
    assert submit(prepared)["already"]
    assert submit(prepared)["native_draft"] == result["native_draft"]
    with store.connect() as conn:
        assert conn.execute("SELECT count(*) FROM wiki_draft_writes").fetchone()[0] == 1


def test_publish_uses_confirmed_shared_revision_and_keeps_source(monkeypatch):
    wiki, pages = environment(monkeypatch)
    result = submit(prepare_native("publish"), mode="publish")
    assert result["published"] and result["revision_id"] > 0, result
    assert len(wiki.saved) == 1 and len(pages) == 1
    assert wiki.saved[0] == pages["초안:SilverStone SG13"].wikitext


@pytest.mark.parametrize("mode", ["draft", "publish"])
def test_existing_native_target_without_full_text_does_not_create_public_draft(monkeypatch, mode):
    from tests.test_product_pipeline import BODY

    wiki, pages = environment(monkeypatch)
    original = "{{Case|이름=SilverStone SG13}}\n" + BODY + "\n기존 편집자 문장이다."
    wiki.page = PageSnapshot("SilverStone SG13", True, 5, "t", original, "u")
    prepared = prepare_native(mode)
    assert prepared["page_mode"] == "edit"
    result = submit(prepared, mode, body_wikitext=BODY)
    assert result["error_code"] == "existing_product_requires_full_wikitext", result
    assert not pages and not wiki.saved and wiki.page.wikitext == original
    assert store.get_product_record(prepared["product_id"], "alice") is None


def test_manual_shared_edit_blocks_publication(monkeypatch):
    _, pages = environment(monkeypatch)
    p = prepare_native()
    result = submit(p)
    draft = store.get_draft(result["draft_id"], "alice")
    title = "초안:SilverStone SG13"
    pages[title] = PageSnapshot(title, True, 101, "t", pages[title].wikitext + "manual", "u")
    with pytest.raises(ValueError, match="native_draft_revision_conflict"):
        wiki_drafts.assert_current(draft, {})


def test_run_cannot_switch_backend_or_publication_mode(monkeypatch):
    environment(monkeypatch)
    assert prepare_native()["prepared"]
    changed = _fn("prepare_product")(
        "case", "SilverStone", "SG13", "native-run", publication_intent="draft"
    )
    assert not changed["prepared"] and changed["error_code"] == "immutable_execution_contract"
    assert prepare_native("publish")["error_code"] == "collection_intent_conflict"


def test_read_capability_only_exposes_its_own_submission(monkeypatch):
    environment(monkeypatch)
    prepared = prepare_native()
    result = submit(prepared)
    response = lookup(prepared["preparation_id"], "submission", prepared["receipt_token"])
    assert response["receipt"] == result["receipt"]
    assert "preview" not in response and "wikitext" not in response
    with pytest.raises(ValueError, match="not_found"):
        lookup(prepared["preparation_id"], "submission", "incorrect")


def test_revalidation_pins_collaborative_body_edit_without_wiki_write(monkeypatch):
    from tests.test_draft_publication import PRINCIPAL

    _, pages = environment(monkeypatch)
    result = submit(prepare_native())
    old = store.get_draft(result["draft_id"], "alice")
    title = "초안:SilverStone SG13"
    pages[title] = PageSnapshot(
        title, True, 101, "t", old["wikitext"] + "\n공동 편집한 본문", "u", 50
    )
    child = draft_management.revalidate(
        PRINCIPAL, old["draft_id"], old["content_hash"], {}, template_data_loader=lambda name: None
    )
    stored = store.get_draft(child["draft_id"], "alice")
    assert stored["refs"]["native_draft"]["revision_id"] == 101
    assert stored["wikitext"].endswith("공동 편집한 본문")
    assert store.get_draft(old["draft_id"], "alice")["content_hash"] == old["content_hash"]


def test_public_flow_does_not_migrate_a_private_checkpoint(monkeypatch):
    from tests.test_product_pipeline import prepare

    environment(monkeypatch)
    private = submit(prepare())
    prepared = prepare_native(run="separate-native")
    result = submit(prepared, record=None, body_wikitext="", draft_id=private["draft_id"])
    assert result["error_code"] == "legacy_draft_public_migration_forbidden", result
    assert not store.get_draft(private["draft_id"], "alice")["refs"].get("native_draft")


def test_uncertain_native_response_recovers_marker_without_second_write(monkeypatch):
    _, pages = environment(monkeypatch)
    prepared = prepare_native()
    original = wiki_drafts.create_page
    writes = []

    def lost(title, text, **kwargs):
        writes.append(title)
        original(title, text, **kwargs)
        raise TimeoutError("lost response")

    monkeypatch.setattr(wiki_drafts, "create_page", lost)
    with pytest.raises(TimeoutError, match="lost response"):
        submit(prepared)
    monkeypatch.setattr(
        wiki_drafts,
        "find_published_revision",
        lambda draft, attempt, **kw: pages[draft["page_title"]],
    )
    result = submit(prepared)
    assert result["outcome"] == "draft_reported", result
    assert len(writes) == 1


@pytest.mark.parametrize("category", list(CATEGORIES))
def test_all_categories_roundtrip_current_wiki_facts(category):
    record = example_record(category)
    normalized = normalize_record(record)
    assert normalized["ok"], normalized
    text = (
        "{{"
        + normalized["template"]
        + "\n"
        + "\n".join("|" + k + "=" + v for k, v in normalized["infobox_fields"].items())
        + "\n}}"
    )
    snapshot = PageSnapshot("Product", True, 20, "t", text, "u")
    result = read(
        snapshot, {k: record[k] for k in ("product_id", "category", "manufacturer", "model")}
    )
    assert result["projection_valid"]
    assert result["record"]["fields"] == {
        k: v
        for k, v in normalized["normalized_record"]["fields"].items()
        if isinstance(v, dict) and not v.get("state")
    }
    assert result["record"]["sources"] == record["sources"]


def test_manual_infobox_edit_invalidates_old_projection():
    record = example_record("case")
    normalized = normalize_record(record)
    fields = normalized["infobox_fields"]
    fields["부피"] = "12.34 L"
    text = "{{Case|" + "|".join(k + "=" + v for k, v in fields.items()) + "}}"
    result = read(PageSnapshot("Case", True, 21, "t", text, "u"), {"category": "case"})
    assert not result["projection_valid"]
    assert result["record"]["fields"]["volume"]["value"] == 12.34


def test_span_model_columns_definitions_and_json_ld_remain_distinct():
    html = """<h2>Specifications</h2><table><tr><th rowspan="2">Feature</th><th colspan="2">Models</th></tr>
    <tr><th>A</th><th>B</th></tr><tr><th>Height</th><td>53 mm</td><td>67 mm</td></tr></table>
    <dl><dt>Weight</dt><dd>400 g</dd></dl><script type="application/ld+json">{"@type":"Product","name":"A","additionalProperty":[{"name":"Socket","value":"AM5"}]}</script>"""
    result = extract_specifications(html, "https://maker.example/spec")
    heights = [v for v in result["spec_candidates"] if v["raw_label"] == "Height"]
    assert [v["raw_value"] for v in heights] == ["53 mm", "67 mm"]
    assert all(v["requires_review"] for v in heights)
    assert {t["kind"] for t in result["spec_tables"]} == {
        "html_table",
        "definition_list",
        "json_ld",
    }


def test_fast_html_fetch_uses_common_definition_and_microdata_extractor():
    from app.sources.readable import extract_readable

    result = extract_readable(
        '<dl><dt>Height</dt><dd>53.75 mm</dd></dl><div itemscope itemtype="https://schema.org/Product"><div itemprop="additionalProperty" itemscope itemtype="https://schema.org/PropertyValue"><span itemprop="name">Weight</span><span itemprop="value">400 g</span></div></div>',
        "https://maker.example/p",
    )
    assert any(
        c["raw_value"] == "53.75 mm" and c["raw_units"] == ["mm"] for c in result["spec_candidates"]
    )
    assert any(c["raw_value"] == "400 g" for c in result["spec_candidates"])


def test_json_ld_units_and_literal_source_property_are_preserved():
    import json

    prop = {"name": "Height", "value": 53.75, "unitText": "mm", "description": "with fan"}
    html = (
        '<script type="application/ld+json">'
        + json.dumps({"@type": "Product", "name": "Model A", "additionalProperty": [prop]})
        + "</script>"
    )
    item = extract_specifications(html, "https://maker.example/p")["spec_candidates"][0]
    assert item["raw_value"] == "53.75 mm" and item["raw_property"] == prop
    assert item["table_title"] == "Model A"


def test_separate_configuration_tables_never_combine_unique_dimensions():
    from app.sources.product import extract_generic

    html = "<h1>Case</h1><h2>Configuration A</h2><table><tr><th>Height</th><td>53 mm</td></tr><tr><th>Width</th><td>100 mm</td></tr></table><h2>Configuration B</h2><table><tr><th>Height</th><td>67 mm</td></tr><tr><th>Length</th><td>200 mm</td></tr></table>"
    result = extract_specifications(html, "https://maker.example/p")
    assert all(c["requires_review"] and c["scope_conflict"] for c in result["spec_candidates"])
    generic = extract_generic(html, "https://maker.example/p")
    assert not generic["specs"].get("length")
    assert "Height / Configuration A" in generic["extra_specs"]
    assert "Height / Configuration B" in generic["extra_specs"]


def test_native_revalidation_rejects_uncompared_fact_edit(monkeypatch):
    from tests.test_draft_publication import PRINCIPAL

    _, pages = environment(monkeypatch)
    result = submit(prepare_native())
    old = store.get_draft(result["draft_id"], "alice")
    text = old["wikitext"].replace("|이름=", "|부피=99 L\n|이름=")
    title = "초안:SilverStone SG13"
    pages[title] = PageSnapshot(title, True, 101, "t", text, "u", 50)
    with pytest.raises(ValueError, match="record_comparison_required"):
        draft_management.revalidate(PRINCIPAL, old["draft_id"], old["content_hash"], {})


def test_extraction_job_ownership_and_no_replay(monkeypatch):
    sent = []
    monkeypatch.setattr(tasks.extract_source, "apply_async", lambda **kw: sent.append(kw))
    first = extraction.start("alice", "https://maker.example/p", idempotency_key="one")
    assert extraction.start("alice", "https://maker.example/p", idempotency_key="one") == first
    assert len(sent) == 1
    with pytest.raises(ValueError, match="not_found"):
        extraction.get("bob", first["job_id"])
    monkeypatch.setattr(
        tasks, "extract", lambda **kw: {"next_page": 11, "claim_verification": "unverified"}
    )
    tasks.extract_source.run(first["job_id"])
    assert extraction.get("alice", first["job_id"])["status"] == "partial"
    tasks.extract_source.run(first["job_id"])
    assert len(sent) == 1


def test_a_new_unkeyed_extraction_does_not_reuse_an_old_snapshot(monkeypatch):
    monkeypatch.setattr(tasks.extract_source, "apply_async", lambda **kw: None)
    first = extraction.start("alice", "https://maker.example/p")
    second = extraction.start("alice", "https://maker.example/p")
    assert first["job_id"] != second["job_id"]


def test_real_pdf_table_retains_page_and_numbers():
    canvas = pytest.importorskip("reportlab.pdfgen.canvas")
    pytest.importorskip("pdfplumber")
    output = io.BytesIO()
    pdf = canvas.Canvas(output)
    for y, label, value in [
        (740, "Feature", "Value"),
        (710, "Height", "53 mm"),
        (680, "Thickness", "15 mm"),
    ]:
        pdf.drawString(70, y, label)
        pdf.drawString(260, y, value)
    for x in (60, 250, 400):
        pdf.line(x, 660, x, 760)
    for y in (660, 695, 725, 760):
        pdf.line(60, y, 400, y)
    pdf.save()
    result = engines.pdf_evidence(output.getvalue(), "https://maker.example/manual.pdf", 1)
    assert result["page_count"] == 1 and result["next_page"] is None
    assert any(v.get("raw_value") == "53 mm" for v in result["spec_candidates"])
    assert all(v["locator"]["page"] == 1 for v in result["spec_candidates"])

"""0.12.0 audit regressions. Local storage and fixed HTML; no external writes."""

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, unquote, urlsplit

import pytest

from app.collection import work
from app.integrations.mediawiki import revisions
from app.integrations.mediawiki.urls import edit_url, page_url
from app.plugin import publication_history, sources, store, tools, workflow
from app.plugin.submission_receipts import lookup
from app.products.template_map import map_product_to_template
from app.sources import product
from app.sources.readable import extract_readable
from app.sources.specifications import candidate_metadata, extract_specifications
from tests.test_mediawiki_native import environment, prepare_native
from tests.test_plugin import _stub_tool_auth
from tests.test_policy_drafts import _fn
from tests.test_product_pipeline import submit


def test_publication_and_receipt_survive_draft_and_delivery_cleanup(monkeypatch):
    wiki, _ = environment(monkeypatch)
    prepared = prepare_native("publish")
    result = submit(prepared, "publish")
    assert result["published"], result
    with store.connect() as conn:
        for table in (
            "drafts",
            "draft_products",
            "draft_versions",
            "draft_completions",
            "product_preparations",
            "product_submissions",
        ):
            conn.execute(f"DELETE FROM {table}")
    context = work.context("alice", prepared["item_id"], prepared["run_id"])
    assert context["draft"] is None
    assert context["publication"]["revision_id"] == result["revision_id"]
    status = workflow.status("alice", prepared["product_id"])
    assert status["state"] == "published", status
    assert status["publications"][0]["published_revision_id"] == result["revision_id"]
    assert "save_wiki_draft" not in status["next_actions"]
    recovered = _fn("get_product_submission")(prepared["preparation_id"], "submission")
    assert recovered["receipt"] == result["receipt"]
    assert (
        lookup(prepared["preparation_id"], "submission", prepared["receipt_token"])["receipt"]
        == result["receipt"]
    )
    with pytest.raises(ValueError, match="receipt_not_found"):
        lookup(prepared["preparation_id"], "submission", "wrong-token")
    with store.connect() as conn:
        assert (
            publication_history.receipt_for(
                conn,
                prepared["preparation_id"],
                "submission",
                owner="bob",
                account_id=prepared["account_id"],
            )
            is None
        )
    assert len(wiki.saved) == 1


def test_legacy_confirmed_binding_backfill_does_not_hide_a_new_record_edit(monkeypatch):
    environment(monkeypatch)
    prepared = prepare_native("publish")
    result = submit(prepared, "publish")
    with store.connect() as conn:
        conn.execute("DELETE FROM publication_products")
        conn.execute("DELETE FROM drafts")
        conn.execute("DELETE FROM draft_products")
        publication_history.initialize(conn)
    assert workflow.status("alice", prepared["product_id"])["state"] == "published"
    with store.connect() as conn:
        row = conn.execute("SELECT * FROM product_records").fetchone()
        record = json.loads(row["record_json"])
        record["fields"]["volume"] = {"value": 12, "unit": "L", "source_ids": ["s1"]}
        conn.execute("UPDATE product_records SET record_json=?", (json.dumps(record),))
    status = workflow.status("alice", prepared["product_id"])
    assert status["state"] == "record_saved"
    assert status["publications"][0]["revision_id"] == result["revision_id"]
    assert workflow.status("bob", prepared["product_id"])["state"] == "not_started"


def test_private_backend_publication_receipt_survives_preparation_cleanup(monkeypatch):
    from tests.test_product_pipeline import configure, prepare

    configure(monkeypatch)
    prepared = prepare()
    result = submit(prepared, "publish")
    assert _fn("get_product_submission")(prepared["preparation_id"], "submission") == result
    with store.connect() as conn:
        conn.execute("DELETE FROM product_preparations")
        conn.execute("DELETE FROM product_submissions")
    assert (
        _fn("get_product_submission")(prepared["preparation_id"], "submission")["receipt"]
        == result["receipt"]
    )
    with pytest.raises(ValueError, match="receipt_not_found"):
        lookup(prepared["preparation_id"], "submission", "arbitrary-token")


@pytest.mark.parametrize(
    "title", ["Phanteks T30-120", "한글 제목 (제품)", "분류:팬", "틀:Fan", "양식:SFFWiki Fan"]
)
def test_view_edit_and_revision_urls_preserve_titles(monkeypatch, title):
    view = page_url(title)
    assert unquote(urlsplit(view).path.rsplit("index.php/", 1)[1]).replace("_", " ") == title
    assert parse_qs(urlsplit(edit_url(title)).query) == {"action": ["edit"]}
    official_url = "https://wiki.test/wiki/" + title.replace(" ", "_")

    class Api:
        def __init__(self, **kwargs):
            pass

        def get(self, **kwargs):
            assert kwargs["prop"] == "revisions|info" and kwargs["inprop"] == "url"
            return {
                "query": {
                    "pages": [
                        {
                            "pageid": 153,
                            "title": title,
                            "fullurl": official_url,
                            "revisions": [{"revid": 279, "slots": {"main": {"content": "body"}}}],
                        }
                    ]
                }
            }

    monkeypatch.setattr(revisions, "WikiApi", Api)
    snapshot = revisions.get_page_snapshot(title, revision_id=279)
    assert snapshot.url == official_url + "?oldid=279"


@pytest.mark.parametrize(
    "value,unit",
    [
        ("120 mm", "mm"),
        ("4.92 W", "W"),
        ("3000 RPM", "RPM"),
        ("100.9 CFM", "CFM"),
        ("39.7 dBA", "dBA"),
        ("39.7 dB(A)", "dB(A)"),
        ("7.37 mm H₂O", "mm H₂O"),
        ("7.37 mmH2O", "mmH2O"),
        ("171.4 m³/h", "m³/h"),
    ],
)
def test_literal_units_are_not_split_or_converted(value, unit):
    assert candidate_metadata("spec", value)["raw_units"] == [unit]


def test_readable_excludes_comments_and_non_body_nodes():
    result = extract_readable(
        "<main>VISIBLE<!--HIDDEN_COMMENT_MARKER--><template>HIDDEN</template><script>SECRET</script><style>CSS</style></main>",
        "https://maker.example/p",
    )
    assert result["text"] == "VISIBLE"


@pytest.mark.parametrize("actual,success", [("대문", False), ("Phanteks_T30-120", True)])
def test_wiki_transport_success_requires_matching_article_target(monkeypatch, actual, success):
    fetched = SimpleNamespace(
        status=200,
        url="https://sffwiki.org/index.php/" + actual,
        text="<title>Wiki</title><main>body</main>",
        headers={},
    )
    monkeypatch.setattr(sources, "fetch", lambda url: fetched)
    monkeypatch.setattr(product, "fetch", lambda url: fetched)
    for result in (
        sources.fetch_page_text("https://sffwiki.org/index.php?title=Phanteks_T30-120"),
        product.fetch_product_source("https://sffwiki.org/index.php?title=Phanteks_T30-120"),
    ):
        assert result["status"] == 200
        assert result["success"] is success
        if not success:
            assert result["content_target_status"] == "mismatch"
            assert "target_title_mismatch" in result["warnings"]


def test_actual_manufacturer_dom_keeps_units_and_mode_columns():
    html = (Path(__file__).parent / "fixtures/sources/phanteks_t30_specs.html").read_text()
    extracted = extract_specifications(html, "https://phanteks.com/product/t30-120/")
    candidates = extracted["spec_candidates"]
    expected = {
        ("Max. Speed", "RPM"): ["3000 ± 150", "2000 ± 100", "1200 ± 75"],
        ("Max. Airflow", "CFM"): ["100.9", "67.0", "40.3"],
        ("Max. Static Pressure", "mm H2O"): ["7.37", "3.30", "1.27"],
        ("Max. Sound Level", "dBA"): ["39.7", "27.3", "9.8"],
    }
    for (label, unit), values in expected.items():
        group = [c for c in candidates if c["raw_label"] == label and c["raw_unit_cell"] == unit]
        assert [c["raw_value"] for c in group] == values, (label, group)
        assert [c["scope"] for c in group] == [
            {"kind": "mode", "name": mode} for mode in ("Advanced", "Performance", "Hybrid")
        ]
        assert all(
            c["requires_review"] and c["raw_units"] == [unit] and c["locator"]["url"] for c in group
        )
        assert all(any(s["category"] == "fan" for s in c["field_suggestions"]) for c in group)
    mapped = map_product_to_template(
        product.extract_generic(html, "https://phanteks.com/product/t30-120/"), "Fan"
    )
    assert any("Advanced" in fact["name"] for fact in mapped["facts"])
    assert mapped["spec_candidates"]


def test_empty_specs_are_partial_and_identity_warnings_survive_fetch(monkeypatch):
    html = '<h1>Product</h1><h2>Specifications</h2><div>Unknown layout</div><script type="application/ld+json">[{"@type":"Product","name":"A"},{"@type":"Product","name":"B"}]</script>'
    monkeypatch.setattr(
        product, "fetch", lambda url: SimpleNamespace(text=html, status=200, url=url, headers={})
    )
    fetched = product.fetch_product_source("https://maker.example/p")
    assert fetched["success"] is True and fetched["extraction_status"] == "partial"
    assert "no_structured_specs" in fetched["warnings"]
    assert any("Multiple JSON-LD" in warning for warning in fetched["warnings"])
    mapped = map_product_to_template(fetched, "Fan")
    assert mapped["extraction_status"] == "partial" and mapped["next_actions"]
    assert any("이름" in warning for warning in mapped["warnings"])


def test_capability_inventory_and_actual_probes_have_no_saves(monkeypatch):
    _stub_tool_auth(monkeypatch)
    principal = tools._draft_principal(tools._session())
    monkeypatch.setattr(tools, "_profile_identity", lambda session: principal.profile())
    profile = _fn("get_profile")(
        client_tools=["prepare_product", "submit_product", "get_product_submission"],
        mode="draft",
        draft_backend="mediawiki",
    )
    assert profile["preflight"]["ready"] is True
    assert profile["preflight"]["callability_verified"] is False
    expected = {"mode": "draft", "draft_backend": "mediawiki", "capability_probe": True}
    responses = [
        _fn("prepare_product")(
            "",
            "",
            "",
            "",
            publication_intent="draft",
            draft_backend="mediawiki",
            capability_probe=True,
        ),
        asyncio.run(
            _fn("submit_product")("", "draft", "", draft_backend="mediawiki", capability_probe=True)
        ),
        _fn("get_product_submission")("", "", **expected),
    ]
    for response in responses:
        assert response["outcome"] == "ready" and response["mutated"] is False
        assert response["tool_contract_hash"] == profile["tool_contract_hash"]
        assert response["account_id"] == profile["account_id"]
    with store.connect() as conn:
        for table in ("drafts", "work_items", "product_records", "product_preparations"):
            assert conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0] == 0
    mismatch = _fn("get_profile")(
        client_tools=["get_profile"],
        expected_tool_contract_hash="stale",
        mode="draft",
        draft_backend="mediawiki",
    )
    assert "tool_definition_mismatch" in mismatch["preflight"]["error_codes"]
    access = tools.get_access_token()
    access.scopes = ["wiki:read"]
    denied = _fn("get_profile")(
        client_tools=profile["preflight"]["required_tools"], mode="draft", draft_backend="mediawiki"
    )
    assert "insufficient_scope" in denied["preflight"]["error_codes"]
    assert (
        _fn("prepare_product")("", "", "", "", publication_intent="draft", capability_probe=True)[
            "error_code"
        ]
        == "insufficient_scope"
    )

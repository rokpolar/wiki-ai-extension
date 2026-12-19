"""Changed MCP boundaries: optional reads, shared image candidates and operator queries."""

import asyncio
import json

import pytest

from app.cli.product_operations import main as operator_main
from app.images import acquisition, candidates, candidates_store
from app.images.authority import record_review
from app.images.jobs import selection_for_hash
from app.images.management import list_jobs
from app.integrations.mediawiki.revisions import PageSnapshot
from app.storage.db import connect
from app.storage.schema import initialize_group
from tests.support.image_upload_e2e import ADMIN, HTML, SOURCE, P
from tests.support.legacy_mcp import mcp
from tests.support.mcp_tools import tool_definition, tool_registry
from tests.support.plugin import _stub_tool_auth
from tests.support.record_contract import case_record


def fn(name):
    return tool_definition(mcp, name).fn


def test_public_inventory_has_no_retired_or_operator_tools():
    from tests.ops.test_retired_tool_references import RETIRED_TOOLS

    assert len(tool_registry(mcp)) == 32
    assert "upload_user_image" in tool_registry(mcp)
    assert not RETIRED_TOOLS & tool_registry(mcp).keys()
    photo = tool_definition(mcp, "set_representative_image").parameters
    assert set(photo["properties"]) == {
        "page_title",
        "base_revision_id",
        "filename",
        "template_name",
    }
    assert (
        "upload"
        not in tool_definition(mcp, "acquire_representative_image").parameters["properties"]
    )


def test_product_source_mapping_keeps_original_facts_and_fetches_once(monkeypatch):
    from app.mcp_server.tools import sources

    _stub_tool_auth(monkeypatch)
    calls = []
    raw = {
        "success": True,
        "product_name": "U750",
        "specs": {"rated_output": "750 W"},
        "extra_specs": {"unmapped": "retained"},
    }

    def fetch(url, **kwargs):
        calls.append((url, kwargs))
        return raw

    monkeypatch.setattr(sources, "load_product_source", fetch)
    result = fn("fetch_product_source")("https://maker.test/product", template_name="PSU")
    assert len(calls) == 1
    assert result["specs"] == raw["specs"]
    assert result["extra_specs"] == raw["extra_specs"]
    assert result["template_mapping"]["fields"]["정격 출력"] == "750 W"
    assert "template_mapping" not in raw


@pytest.mark.parametrize("category,broken", [("", False), ("invalid", False), ("case", True)])
def test_optional_product_read_keeps_current_wikitext(monkeypatch, category, broken):
    from app.mcp_server.tools import wiki_read

    _stub_tool_auth(monkeypatch)
    snapshot = PageSnapshot("Case", True, 17, "t", "{{Case|이름=Case|부피=11.5 L}}\n본문", "u")
    monkeypatch.setattr(wiki_read, "get_page_snapshot", lambda *a, **kw: snapshot)
    if broken:
        monkeypatch.setattr(wiki_read, "read", lambda *a: {}["invalid"])
    result = fn("get_wiki_page")("Case", include_product=True, category=category)
    assert result["wikitext"] == snapshot.wikitext and result["revision_id"] == 17
    if category == "invalid" or broken:
        assert result["product_error"] and "product" not in result
    else:
        assert result["product"]["record"]["fields"]["volume"]["value"] == 11.5


@pytest.mark.parametrize("licensed", [True, False])
def test_discovered_candidate_uses_common_upload_and_updates_document_selection(pipeline, licensed):
    p = pipeline
    if not licensed:
        p.original["html"] = HTML[: HTML.index("<a href=")] + "</article>"
    result = acquisition.acquire(
        p.jid,
        [{"url": SOURCE, "kind": "official_page"}],
        fetcher=lambda url: {"url": url, "status": 200, "text": p.original["html"]},
        identity={"model": "U-750", "model_number": "U-750"},
        image_fetcher=candidates.fetch_external_image,
    )
    candidate = result["candidates"][0]
    assert p.wiki.upload_count == 0
    cid = candidate["candidate_id"]
    stored = candidates_store.get_image_candidate(cid, P.username)
    assert stored["acquisition_job_id"] == p.jid and stored["sha256"] == candidate["sha256"]
    if not licensed:
        assert stored["rights_status"] != "verified"
        p.original["html"] = HTML
        evidence = {
            key: p.row[key]
            for key in (
                "rights_holder",
                "reuse_basis",
                "reuse_basis_type",
                "license_name",
                "license_url",
                "attribution_text",
            )
        }
        supplemented = asyncio.run(
            fn("register_external_image")(candidate_id=cid, rights_evidence=evidence)
        )
        assert supplemented["rights_status"] == "verified"
        detail = asyncio.run(fn("get_image_job")(p.jid))
        assert (
            next(c for c in detail["candidates"] if c["candidate_id"] == cid)["rights_status"]
            == "verified"
        )
    record_review(ADMIN, P, cid, decision="approved", reason="Fixture image and grant inspected")

    def acquire_during_upload():
        with pytest.raises(ValueError, match="image_upload_already_running"):
            acquisition.acquire(
                p.jid,
                [{"url": SOURCE, "kind": "official_page"}],
                fetcher=lambda url: {"url": url, "status": 200, "text": HTML},
                identity={"model": "U-750", "model_number": "U-750"},
                image_fetcher=candidates.fetch_external_image,
            )

    p.wiki.after_upload = acquire_during_upload
    uploaded = asyncio.run(fn("upload_image_candidate")(cid, "Maker U-750"))
    assert uploaded["status"] == "verified", uploaded
    assert selection_for_hash(p.jid)["filename"] == uploaded["filename"]
    assert asyncio.run(fn("upload_image_candidate")(cid, "Maker U-750"))["status"] == "verified"
    assert p.wiki.upload_count == 1


def test_supplement_updates_same_candidate_without_trusting_verdicts(pipeline):
    cid = pipeline.row["candidate_id"]
    result = asyncio.run(
        fn("register_external_image")(
            candidate_id=cid, rights_evidence={"attribution_text": "Photo by Maker"}
        )
    )
    assert result["candidate_id"] == cid and result["rights_status"] == "verified"
    with pytest.raises(ValueError):
        asyncio.run(
            fn("register_external_image")(
                candidate_id=cid, rights_evidence={"rights_status": "verified"}
            )
        )
    candidates_store.update_image_candidate(cid, account_id="other-account")
    with pytest.raises(PermissionError):
        asyncio.run(fn("register_external_image")(candidate_id=cid, rights_evidence={}))


def test_discovery_keeps_original_hash_when_source_bytes_change(pipeline):
    from tests.image_samples import png

    p = pipeline

    def acquire():
        return acquisition.acquire(
            p.jid,
            [{"url": SOURCE, "kind": "official_page"}],
            fetcher=lambda url: {"url": url, "status": 200, "text": HTML},
            identity={"model": "U-750", "model_number": "U-750"},
            image_fetcher=candidates.fetch_external_image,
        )

    first = acquire()["selected"]
    p.original["content"] = png(641, 480)
    acquire()
    stored = candidates_store.get_image_candidate(first["candidate_id"], P.username)
    assert stored["sha256"] == first["sha256"] and stored["status"] == "failed"
    result = asyncio.run(
        fn("register_external_image")(candidate_id=stored["candidate_id"], rights_evidence={})
    )
    assert result["error_code"] == "invalid_image"
    assert p.wiki.upload_count == 0


def test_old_acquisition_upload_intent_recovers_without_duplicate_write(pipeline):
    p = pipeline
    assert p.upload()["status"] == "verified"
    with connect() as conn:
        conn.execute("DELETE FROM image_upload_receipts")
        selected = json.loads(
            conn.execute(
                "SELECT selected_json FROM image_jobs WHERE job_id=?", (p.jid,)
            ).fetchone()[0]
        )
        selected["upload_intent"] = {**p.row, "page_title": "Maker U-750"}
        conn.execute(
            "UPDATE image_jobs SET selected_json=?, upload_status='pending' WHERE job_id=?",
            (json.dumps(selected), p.jid),
        )
    assert p.upload()["status"] == "verified"
    assert p.wiki.upload_count == 1


def test_backfill_view_merges_legacy_before_filtering_and_pagination(pipeline):
    with connect() as conn:
        initialize_group(conn, "dataset")
        for product, owner in [("legacy", P.username), ("foreign", "bob")]:
            conn.execute(
                "INSERT INTO photo_backfill VALUES (?,?,?,?,?,?,?,?)",
                (owner, product, "s", "pending", "missing", "{}", 0, 0),
            )
    first = list_jobs(P, view="backfill", limit=1)
    second = list_jobs(P, view="backfill", limit=1, offset=1)
    assert first["total"] == second["total"] == 2
    assert first["items"][0]["product_id"] == "legacy"
    assert first["items"][0]["migration_review"] is True
    assert second["items"][0]["job_id"] == pipeline.jid
    filtered = list_jobs(P, view="backfill", filters={"manufacturer": "not-found"})
    assert filtered["total"] == 0


@pytest.mark.parametrize("command", ["normalize-record", "inspect-infobox"])
def test_operator_commands_remain_available_without_mcp(command, tmp_path, capsys):
    data = (
        case_record()
        if command == "normalize-record"
        else {"page_title": "Case", "revision_id": 8, "wikitext": "{{Case|부피=11.5 L}}"}
    )
    path = tmp_path / "input.json"
    path.write_text(json.dumps(data))
    assert operator_main([command, str(path)]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["ok"] if command == "normalize-record" else result["writes"] == "none"

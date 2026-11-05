"""Tool overlap regressions on isolated records, drafts and Work ledgers."""

import asyncio
import hashlib
import json
from pathlib import Path

import pytest
from mcp.server import MCPServer
from mcp.server.elicitation import AcceptedElicitation
from mcp.shared.exceptions import NoBackChannelError

from app.collection import queue
from app.core.config import settings
from app.plugin import photo_flow, publication, store, tools
from app.products.record import normalize_record
from app.products.template_map import map_product_to_template
from tests.publication_helpers import record_publication
from tests.test_draft_listing import copy_draft
from tests.test_draft_publication import prepared
from tests.test_policy_drafts import _Ctx, _fn
from tests.test_record_contract import case_record


def _work_publication(
    monkeypatch, *, owner="alice", product_key="wiki:SilverStone SG13", linked=False
):
    _, base = prepared(monkeypatch)
    draft = copy_draft(
        base,
        title="SilverStone SG13",
        owner=owner,
        text=base["wikitext"].replace("FormD T1 V2.1", "SilverStone SG13"),
    )
    if linked:
        record = case_record()
        record["model_number"] = "SG13-B"
        record = normalize_record(record)["normalized_record"]
        saved = store.save_product_record(
            owner,
            record,
            wiki_title=None,
            wiki_revision_id=None,
            infobox_hash=None,
        )
        with store.connect() as conn:
            conn.execute(
                "INSERT INTO draft_products VALUES (?,?,?,?)",
                (draft["draft_id"], owner, record["product_id"], saved["record_hash"]),
            )
    record_publication(draft, 11, "fixture")
    item = queue.enqueue(product_key)
    queue.lease("alice")
    for state in ("eligible", "sourced", "drafted", "validated"):
        queue.transition(item["item_id"], "alice", state)
    return item, draft


@pytest.mark.parametrize(
    "product_key,linked",
    [("wiki:SilverStone_SG13", False), ("case:silverstone:sg13", True), ("sku:SG13-B", True)],
)
def test_work_accepts_only_matching_owned_confirmed_publication(monkeypatch, product_key, linked):
    item, draft = _work_publication(monkeypatch, product_key=product_key, linked=linked)
    result = queue.transition(item["item_id"], "alice", "published", draft_id=draft["draft_id"])
    assert result["state"] == "published"


@pytest.mark.parametrize(
    "owner,key,linked",
    [
        ("bob", "wiki:SilverStone SG13", False),
        ("alice", "wiki:Other product", False),
        ("alice", "case:other:model", True),
        ("alice", "sku:OTHER-123", True),
        ("alice", "sku:SG13-B", False),
        ("alice", "ambiguous:폼디", True),
    ],
)
def test_work_rejects_unrelated_or_ambiguous_publication(monkeypatch, owner, key, linked):
    item, draft = _work_publication(monkeypatch, owner=owner, product_key=key, linked=linked)
    with pytest.raises(queue.QueueError):
        queue.transition(item["item_id"], "alice", "published", draft_id=draft["draft_id"])
    assert queue.list_items()[0]["state"] == "validated"


@pytest.mark.parametrize(
    "change",
    [
        "UPDATE publications SET revision_id=NULL",
        "UPDATE publications SET revision_id=0",
        "UPDATE publications SET content_hash='wrong'",
        "UPDATE publications SET owner='bob'",
        "UPDATE publications SET page_title='Other product'",
        "UPDATE drafts SET status='validated'",
        "UPDATE drafts SET published_revision_id=12",
        "UPDATE drafts SET wikitext='untracked change'",
    ],
)
def test_work_rejects_inconsistent_publication_ledger(monkeypatch, change):
    item, draft = _work_publication(monkeypatch)
    with store.connect() as conn:
        conn.execute(change)
    with pytest.raises(queue.QueueError):
        queue.transition(item["item_id"], "alice", "published", draft_id=draft["draft_id"])


def test_work_cannot_attach_another_users_draft_before_publication(monkeypatch):
    _, draft = _work_publication(monkeypatch, owner="bob")
    item = queue.enqueue("wiki:SilverStone SG13 pending")
    queue.lease("alice")
    with pytest.raises(queue.QueueError):
        queue.transition(item["item_id"], "alice", "eligible", draft_id=draft["draft_id"])


@pytest.mark.parametrize("owner", ["alice", "bob"])
def test_actual_work_tool_enforces_ownership_at_the_adapter_boundary(monkeypatch, owner):
    item, draft = _work_publication(monkeypatch, owner=owner)
    result = _fn("work_update_item")(item["item_id"], "published", draft_id=draft["draft_id"])
    if owner == "alice":
        assert result["state"] == "published"
    else:
        assert result["updated"] is False
        assert queue.list_items()[0]["state"] == "validated"


@pytest.mark.parametrize("error", [NoBackChannelError("elicitation/create"), TimeoutError()])
def test_publish_grant_creation_handles_an_unavailable_host(monkeypatch, error):
    prepared(monkeypatch)
    result = asyncio.run(_fn("create_publish_preapproval")(1, 1, ctx=_Ctx(error=error)))
    assert result["created"] is False
    with store.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM upload_preapprovals").fetchone()[0] == 0


def test_explicit_rejection_cannot_fall_back_to_a_publish_grant(monkeypatch):
    _, draft = prepared(monkeypatch)
    monkeypatch.setattr(settings, "WORK_MODE", "publish")
    store.create_preapproval(
        "alice", scope={"sources": ["publish:new"], "namespaces": [0]}, max_files=1, ttl_sec=3600
    )
    ctx = _Ctx(AcceptedElicitation(data=publication.PublishConsent(decision="cancel")))
    result = asyncio.run(
        _fn("publish_wiki_draft")(draft["draft_id"], draft["content_hash"], ctx=ctx)
    )
    assert result["outcome"] == "user_rejected" and not result["published"]
    with store.connect() as conn:
        assert conn.execute("SELECT used_files FROM upload_preapprovals").fetchone()[0] == 0


def test_old_upload_grants_and_publication_grants_stay_revocable(monkeypatch):
    prepared(monkeypatch)
    upload = store.create_preapproval(
        "alice", scope={"sources": ["attachment"], "namespaces": [0]}, max_files=1, ttl_sec=3600
    )
    publish = store.create_preapproval(
        "alice", scope={"sources": ["publish:new"], "namespaces": [0]}, max_files=1, ttl_sec=3600
    )
    with store.connect() as conn:
        assert (
            conn.execute(
                "SELECT COUNT(*) FROM upload_preapprovals WHERE revoked_at IS NULL"
            ).fetchone()[0]
            == 2
        )
    assert _fn("revoke_upload_preapproval")(publish["approval_id"])["revoked"]
    assert _fn("revoke_upload_preapproval")(upload["approval_id"])["revoked"]


def test_single_document_default_and_direct_compatibility_are_not_conflicting():
    from app.plugin.main import INSTRUCTIONS

    assert "Web conversational article writing" in INSTRUCTIONS
    assert "Frozen batch/Work/Codex/Firefox automation path" in INSTRUCTIONS
    assert "Compatibility direct writes:" in INSTRUCTIONS
    assert "Sharing a source alone authorizes neither publication nor draft storage" in INSTRUCTIONS
    assert "that subject and edit it; create one only when none exists" not in INSTRUCTIONS


def test_work_with_an_old_invalid_draft_can_still_be_blocked(monkeypatch):
    item, draft = _work_publication(monkeypatch, owner="bob")
    with store.connect() as conn:
        conn.execute(
            "UPDATE work_items SET draft_id=? WHERE item_id=?", (draft["draft_id"], item["item_id"])
        )
    result = queue.transition(
        item["item_id"], "alice", "blocked", blocked_reason="ambiguous_product"
    )
    assert result["state"] == "blocked"


def test_sku_completion_uses_the_published_record_snapshot(monkeypatch):
    item, draft = _work_publication(monkeypatch, product_key="sku:SG13-B", linked=True)
    with store.connect() as conn:
        row = conn.execute("SELECT record_json FROM product_records").fetchone()
        record = json.loads(row["record_json"])
        record["model_number"] = "LATER-SKU"
        conn.execute("UPDATE product_records SET record_json=?", (json.dumps(record),))
    assert (
        queue.transition(item["item_id"], "alice", "published", draft_id=draft["draft_id"])["state"]
        == "published"
    )


def test_shared_wiki_input_checks_are_used_by_both_write_paths():
    from app.plugin import saving
    from app.services import wiki_inputs

    assert tools._required_title is saving._required_title is wiki_inputs.required_title
    assert tools._allowed_template is saving._allowed_template is wiki_inputs.allowed_template


def test_only_one_active_publication_approval_and_readiness_implementation():
    from app.plugin import drafts, publication

    assert not hasattr(photo_flow, "ask_publish_approval")
    assert not hasattr(photo_flow, "PublishConsent")
    assert not hasattr(drafts, "check_publishable")
    assert publication.PublishConsent.model_fields["decision"]


@pytest.mark.parametrize(
    "category,field,value,param",
    [
        ("case", "volume", "11.5 L", "부피"),
        ("motherboard", "chipset", "B650", "칩셋"),
        ("cpu_cooler", "total_height", "53 mm", "높이"),
        ("fan", "speed_modes", "1800 RPM", "팬속도"),
        ("psu", "rated_output", "750 W", "정격 출력"),
        ("gpu", "recommended_psu", "750W", "권장 파워"),
    ],
)
def test_source_mapping_uses_central_category_parameters(category, field, value, param):
    from app.products.schema import CATEGORIES

    source = {
        "success": True,
        "product_name": "Exact model",
        "manufacturer": "Maker",
        "specs": {field: value},
    }
    result = map_product_to_template(source, CATEGORIES[category]["template"])
    assert value in result["fields"][param]
    assert "record_hash" not in result  # extraction never fabricates a verified Product Record


def test_live_tool_inputs_annotations_and_file_metadata_remain_compatible():
    mcp = MCPServer("stable-input-contracts")
    tools.register_tools(mcp)
    actual = {}
    for name, tool in mcp._tool_manager._tools.items():
        payload = {
            "parameters": tool.parameters,
            "annotations": tool.annotations.model_dump() if tool.annotations else None,
            "meta": tool.meta,
        }
        actual[name] = hashlib.sha256(
            json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()
        ).hexdigest()
    expected = json.loads((Path(__file__).parent / "fixtures/mcp_input_contracts.json").read_text())
    assert actual == expected


def test_raw_gpu_power_never_invents_measurement_basis_and_keeps_extra_dimensions():
    result = map_product_to_template(
        {
            "success": True,
            "specs": {"power": "320W"},
            "extra_specs": {"height": "140mm", "memory_size": "16GB"},
        },
        "GPU",
    )
    assert result["fields"]["TDP"] == "320W"
    assert result["fields"]["크기"] == "높이 140mm"
    assert result["fields"]["메모리"] == "16GB"


def test_known_unavailable_gpu_fields_do_not_gain_value_prefixes():
    from app.products.infobox import rendered_infobox

    result = rendered_infobox(
        "gpu", {"board_power": "해당 없음", "length": "해당 없음", "memory_type": "해당 없음"}
    )
    assert result["TDP"] == "해당 없음"
    assert "크기" not in result and "메모리" not in result


def test_record_and_source_mapping_follow_the_same_parameter_definition(monkeypatch):
    from app.products.schema import CATEGORIES

    monkeypatch.setitem(
        CATEGORIES["gpu"]["fields"]["recommended_psu"], "param", "Test shared parameter"
    )
    record = case_record()
    record.update(
        category="gpu",
        product_id="gpu:silverstone:sg13",
        fields={"recommended_psu": {"value": 750, "unit": "W", "source_ids": ["s1"]}},
    )
    normalized = normalize_record(record)
    mapped = map_product_to_template(
        {"success": True, "specs": {"recommended_psu": "750 W"}}, "GPU"
    )
    assert normalized["ok"]
    assert (
        normalized["infobox_fields"]["Test shared parameter"]
        == mapped["fields"]["Test shared parameter"]
        == "750 W"
    )


def test_batch_page_check_keeps_going_and_stays_bounded(monkeypatch):
    prepared(monkeypatch)
    found = dict(
        match_status="no_match",
        search_complete=True,
        exact_match=None,
        probable_matches=[{"page_title": f"T{n}"} for n in range(5)],
    )

    def find(**query):
        if query["product_name"] == "broken":
            raise ValueError("lookup_failed")
        return found

    monkeypatch.setattr(tools, "find_product_pages", find)
    result = _fn("find_matching_product_pages")(
        [{"product_name": "A"}, {"product_name": "broken"}, {"manufacturer": " "}]
    )["items"]
    assert result[0]["probable_titles"] == ["T0", "T1", "T2"]
    assert result[1] == dict(
        product_name="broken",
        manufacturer="",
        model_number="",
        success=False,
        error_code="ValueError",
    )
    assert result[2]["error_code"] == "product_identity_required"
    with pytest.raises(ValueError):
        _fn("find_matching_product_pages")([{"product_name": "A"}] * 21)

"""Tool overlap regressions on isolated records, drafts and Work ledgers."""

import asyncio

import pytest
from mcp.server.elicitation import AcceptedElicitation

import app.mcp_server.tools.images as _deps_mcp_server_tools_images
import app.mcp_server.tools.wiki_read as _deps_mcp_server_tools_wiki_read
from app.drafts import publish as publication
from app.images import flow as photo_flow
from app.products.record import normalize_record
from app.products.template_map import map_product_to_template
from tests import contract_snapshots
from tests.publication_helpers import publish_draft
from tests.support.draft_publication import prepared
from tests.support.policy_drafts import _Ctx, _fn
from tests.support.record_contract import case_record
from tests.support.tool_dependencies import patch_tool_dependency


def test_explicit_rejection_stops_the_publication_engine(monkeypatch):
    _, draft = prepared(monkeypatch)
    ctx = _Ctx(AcceptedElicitation(data=publication.PublishConsent(decision="cancel")))
    result = asyncio.run(publish_draft(draft["draft_id"], draft["content_hash"], ctx=ctx))
    assert result["outcome"] == "user_rejected" and not result["published"]


def test_single_document_default_and_direct_compatibility_are_not_conflicting():
    from app.mcp_server.main import INSTRUCTIONS

    assert "Web conversational article writing" in INSTRUCTIONS
    assert "Frozen batch/Work/Codex/Firefox automation path" not in INSTRUCTIONS
    assert "Private draft review:" in INSTRUCTIONS
    assert "Direct page operations:" in INSTRUCTIONS
    assert "document_workflow_required" in INSTRUCTIONS
    assert "Sharing a source alone authorizes neither publication nor draft storage" in INSTRUCTIONS
    assert "that subject and edit it; create one only when none exists" not in INSTRUCTIONS


def test_shared_wiki_input_checks_are_used_by_both_write_paths():
    from app.drafts import saving
    from app.products import wiki_inputs

    assert (
        _deps_mcp_server_tools_images._required_title
        is saving._required_title
        is wiki_inputs.required_title
    )
    assert (
        _deps_mcp_server_tools_wiki_read._allowed_template
        is saving._allowed_template
        is wiki_inputs.allowed_template
    )


def test_only_one_active_publication_approval_and_readiness_implementation():
    from app.drafts import publish as publication
    from app.drafts import service as drafts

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
    expected = contract_snapshots.stored("mcp_input_contracts.json")
    assert contract_snapshots.compute("mcp_input_contracts.json") == expected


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

    patch_tool_dependency(monkeypatch, "find_product_pages", find)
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

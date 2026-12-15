"""The served V2 MCP surface: registered tools, their annotations, and each tool's
boundary behaviour through the registered functions.
"""

import asyncio

import pytest

from app.core.versions import SERVER_VERSION
from app.integrations.mediawiki.revisions import PageSnapshot
from app.mcp_server.instructions import INSTRUCTIONS
from app.mcp_server.main import mcp
from app.mcp_server.tools import V2_TOOLS, utility, wiki_pages
from tests import contract_snapshots
from tests.support.mcp_tools import tool_definition, tool_registry
from tests.support.plugin import _stub_tool_auth
from tests.support.tool_dependencies import patch_tool_dependency
from tests.support.v2_wiki import ACCESSORY_TEMPLATEDATA, CASE_TEMPLATEDATA, install


def call(name, **kwargs):
    return asyncio.run(tool_definition(mcp, name).fn(**kwargs))


def test_exact_v2_tools_are_served():
    from tests.ops.test_retired_tool_references import RETIRED_TOOLS

    served = set(tool_registry(mcp))
    assert len(V2_TOOLS) == 13 and served == set(V2_TOOLS)
    assert not RETIRED_TOOLS & served
    for legacy in (
        "prepare_document",
        "submit_document",
        "upload_user_image",
        "get_connected_profile",
    ):
        assert legacy not in served


@pytest.mark.parametrize(
    "name,read_only,destructive,open_world",
    [
        ("search_wiki", True, None, False),
        ("get_wiki_page", True, None, False),
        ("get_wiki_template", True, None, False),
        ("get_profile", True, None, False),
        ("fetch_source_url", True, None, True),
        ("find_page_images", True, None, True),
        ("save_wiki_page", False, True, True),
        ("submit_review", False, False, True),
        ("move_wiki_page", False, True, False),
        ("delete_wiki_page", False, True, False),
        ("upload_wiki_image", False, False, True),
    ],
)
def test_annotations(name, read_only, destructive, open_world):
    annotations = tool_definition(mcp, name).annotations
    assert annotations.read_only_hint is read_only
    assert annotations.open_world_hint is open_world
    if destructive is not None:
        assert annotations.destructive_hint is destructive


def test_parameters_and_file_params():
    props = {name: set(tool_definition(mcp, name).parameters["properties"]) for name in V2_TOOLS}
    assert props["save_wiki_page"] == {
        "page_title",
        "wikitext",
        "summary",
        "base_revision_id",
        "section_title",
        "append_section",
        "photo_filename",
        "gallery_filenames",
        "allow_section_delete",
        "dry_run",
    }
    assert props["upload_wiki_image"] == {
        "page_title",
        "image_url",
        "image_urls",
        "source_page_url",
        "extract_from_source_page",
        "photo",
        "description",
    }
    assert props["submit_review"] == {
        "product_title",
        "review_text",
        "setup",
        "photos",
        "photo_urls",
        "source_url",
        "extract_source_photos",
        "dry_run",
    }
    assert props["get_wiki_page"] == {"page_title"} and props["get_profile"] == set()
    assert props["find_page_images"] == {"urls", "product_name", "limit"}
    assert props["fetch_source_url"] == {"url", "max_chars"}
    assert tool_definition(mcp, "upload_wiki_image").meta == {"openai/fileParams": ["photo"]}
    assert tool_definition(mcp, "submit_review").meta == {"openai/fileParams": ["photos"]}
    for name in ("move_wiki_page", "delete_wiki_page"):
        assert tool_definition(mcp, name).parameters["properties"]["dry_run"]["default"] is True


def test_contract_snapshots_cover_exactly_the_v2_tools():
    for filename in contract_snapshots.SNAPSHOTS:
        assert contract_snapshots.compute(filename) == contract_snapshots.stored(filename)
        assert set(contract_snapshots.stored(filename)) == set(V2_TOOLS)


def test_instructions_are_short_and_name_only_served_tools():
    assert len(INSTRUCTIONS.splitlines()) <= 40
    assert "save_wiki_page" in INSTRUCTIONS and "get_profile" not in INSTRUCTIONS
    assert SERVER_VERSION == "2.2.0"


# Reads.


def test_search_wiki_plain_query_lists_titles(monkeypatch):
    _stub_tool_auth(monkeypatch)
    seen = []
    monkeypatch.setattr(
        wiki_pages, "list_page_titles", lambda q, n: seen.append((q, n)) or ["Fractal Design Terra"]
    )
    monkeypatch.setattr(wiki_pages, "product_catalog", lambda: pytest.fail("no catalog read"))
    assert call("search_wiki", query=" Terra ", limit=500) == {"pages": ["Fractal Design Terra"]}
    assert seen == [("Terra", 50)]


def test_search_wiki_stats_only_counts_categories(monkeypatch):
    _stub_tool_auth(monkeypatch)
    monkeypatch.setattr(wiki_pages, "product_catalog", lambda: ([], 1_765_000_000.0))
    monkeypatch.setattr(wiki_pages, "list_page_titles", lambda *a: pytest.fail("no title search"))
    result = call("search_wiki", stats_only=True, recent_days=365)
    assert result["recent_days"] == 90
    assert {row["category"] for row in result["categories"]} >= {"case", "psu"}


def test_search_wiki_filters_use_the_product_catalog(monkeypatch):
    _stub_tool_auth(monkeypatch)
    calls = []

    def search(pages, **kwargs):
        calls.append(kwargs)
        return {"results": [{"title": "SilverStone SG13"}], "total": 1, "next_cursor": None}

    monkeypatch.setattr(wiki_pages, "product_catalog", lambda: ([], 0.0))
    monkeypatch.setattr(wiki_pages, "catalog_search", search)
    result = call("search_wiki", category="case", manufacturer="SilverStone")
    assert result["pages"] == ["SilverStone SG13"] and result["total"] == 1
    assert calls[0]["category"] == "case" and calls[0]["sort"] == "title"


def test_get_wiki_page_leaves_out_hidden_fields(monkeypatch):
    _stub_tool_auth(monkeypatch)
    text = "{{Case\n|이름=X\n|부피=1 L\n|정규화 사양=<nowiki>{}</nowiki>\n}}\n== 개요 ==\n본문\n"
    patch_tool_dependency(
        monkeypatch,
        "get_page_snapshot",
        lambda title, **kw: PageSnapshot(title, True, 9, "t", text, "u", 3, 0),
    )
    result = call("get_wiki_page", page_title="X")
    assert result["revision_id"] == 9 and result["page_id"] == 3
    assert result["wikitext"] == "{{Case\n|이름=X\n|부피=1 L\n}}\n== 개요 ==\n본문\n"
    assert result["hidden_params_omitted"] == ["정규화 사양"]
    assert result["sections"][0]["heading"] == "개요" and not result["has_photo"]


def test_get_wiki_page_reports_an_unreadable_revision(monkeypatch):
    from app.integrations.mediawiki.errors import WikiApiError

    _stub_tool_auth(monkeypatch)

    def unreadable(title, **kw):
        raise WikiApiError("읽지 못함", code="incomplete_revision", transient=True)

    patch_tool_dependency(monkeypatch, "get_page_snapshot", unreadable)
    result = call("get_wiki_page", page_title="X")
    assert result["error_code"] == "incomplete_revision" and result["transient"]


def test_get_wiki_template_lists_product_infoboxes(monkeypatch):
    _stub_tool_auth(monkeypatch)
    monkeypatch.setattr(
        wiki_pages,
        "get_templates_data",
        lambda names: {"Case": CASE_TEMPLATEDATA, "잡템": ACCESSORY_TEMPLATEDATA},
    )
    rows = {row["category"]: row for row in call("get_wiki_template")["templates"]}
    assert len(rows) == 16
    assert rows["case"] == {"category": "case", "template_name": "Case", "has_photo_param": True}
    assert rows["accessory"]["has_photo_param"] is False
    # Without TemplateData the template is assumed to use 사진.
    assert rows["psu"]["has_photo_param"] is True


def test_get_wiki_template_detail_hides_generated_fields(monkeypatch):
    _stub_tool_auth(monkeypatch)
    data = {"Case": CASE_TEMPLATEDATA, "잡템": ACCESSORY_TEMPLATEDATA}
    monkeypatch.setattr(wiki_pages, "get_template_data", lambda name: data.get(name))
    case = call("get_wiki_template", template_name="틀:Case")
    assert case["template_name"] == "Case" and case["photo_param"] == "사진"
    assert "정규화 사양" not in case["params"] and "정규화 사양" not in case["param_order"]
    assert case["params"]["이름"] == {"label": "이름", "required": True}
    accessory = call("get_wiki_template", template_name="잡템")
    assert accessory["photo_param"] is None and "섬네일" in accessory["photo_note"]


# Support tools.


def test_get_profile_reports_account_and_contract(monkeypatch):
    _stub_tool_auth(monkeypatch, groups=["*", "user", "editor"])
    result = call("get_profile")
    assert result["username"] == "alice"
    assert result["groups"] == ["*", "user", "editor"]
    assert result["can_write"] is True and result["is_admin"] is False
    assert result["server_version"] == "2.2.0"
    assert result["tools"] == sorted(V2_TOOLS)
    assert len(result["tool_contract_hash"]) == 64


def test_fetch_source_url_reads_without_snapshots(monkeypatch):
    _stub_tool_auth(monkeypatch)
    calls = []
    monkeypatch.setattr(
        utility, "fetch_page_text", lambda url, n: calls.append((url, n)) or {"success": True}
    )
    assert call("fetch_source_url", url="https://maker.test/p") == {"success": True}
    call("fetch_source_url", url="https://maker.test/p", max_chars=10)
    assert calls == [("https://maker.test/p", 12000), ("https://maker.test/p", 1000)]


# Writes through the tools.


def test_save_wiki_page_tool_saves_as_the_connected_account(monkeypatch):
    _stub_tool_auth(monkeypatch)
    wiki = install(monkeypatch)
    text = "{{Case\n|이름=SilverStone SG13\n|제조사=SilverStone\n}}\n== 개요 ==\n작다.\n"
    result = call("save_wiki_page", page_title="SilverStone SG13", wikitext=text)
    assert result["saved"] and result["published"]
    assert wiki.edits()[0]["assertuser"] == "alice"
    saved = wiki.text("SilverStone SG13")
    assert "|이름=SilverStone SG13\n|제조사=SilverStone\n|정규화 사양=<nowiki>" in saved
    assert "== 개요 ==\n작다.\n" in saved


def test_write_tools_need_the_write_scope(monkeypatch):
    _stub_tool_auth(monkeypatch)
    wiki = install(monkeypatch)
    from app.mcp_server import context

    context.get_access_token().scopes[:] = ["wiki:read"]
    saved = call("save_wiki_page", page_title="SilverStone SG13", wikitext="본문")
    assert saved["saved"] is False and saved["error_code"] == "permission_denied"
    uploaded = call("upload_wiki_image", page_title="X", image_url="https://a.test/x.jpg")
    assert uploaded["status"] == "failed" and uploaded["error_code"] == "permission_denied"
    assert not wiki.posts


def test_find_page_images_tool_runs_the_media_search(monkeypatch):
    from app.wiki import media

    _stub_tool_auth(monkeypatch)
    monkeypatch.setattr(
        media,
        "find_page_images",
        lambda urls, **kw: {"candidates": [], "failures": [], "partial": False, "args": [urls, kw]},
    )
    result = call("find_page_images", urls=["https://a.test/p"], product_name="X")
    assert result["args"] == [["https://a.test/p"], {"product_name": "X", "limit": 5}]


def test_studio_minimal_tools(monkeypatch):
    import json

    from app.mcp_server.tools import studio

    session = studio.context.WikiSession(username="member", wiki_cookies={})
    monkeypatch.setattr(studio.context, "_write_session", lambda: session)
    monkeypatch.setenv("STUDIO_ADMIN_TOKEN", "test")

    blocks = call(
        "generate_3d_model",
        page_title="RTX 5090",
        category="gpu",
        shapes=[{"kind": "box", "name": "body", "center": [0, 0, 0], "size": [100, 40, 200]}],
    )
    assert json.loads(blocks[0].text) == {"error": "admin_required"}

    assert call("register_3d_model", page_title="RTX 5090", category="gpu", job_id="a" * 24, publish=True) == {
        "error": "admin_required"
    }

    session.is_admin = True

    def fake_request(path, method="GET", **kwargs):
        if path == "/render":
            assert method == "POST" and kwargs["headers"]["X-Studio-Admin-Token"] == "test"
            return {"job_id": "a" * 24, "status": "ready", "preview": "UklGRg=="}
        assert path == f"/render/{'a' * 24}/register" and kwargs["json"]["publish"] is True
        return {"id": "sub12345", "status": "approved", "previewThumbnail": "omit"}

    monkeypatch.setattr(studio, "request", fake_request)
    blocks = call(
        "generate_3d_model",
        page_title="RTX 5090",
        category="gpu",
        shapes=[{"kind": "box", "name": "body", "center": [0, 0, 0], "size": [100, 40, 200]}],
    )
    assert json.loads(blocks[0].text)["status"] == "ready"
    assert blocks[1].type == "image" and blocks[1].mime_type == "image/webp"

    reg = call("register_3d_model", page_title="RTX 5090", category="gpu", job_id="a" * 24, publish=True)
    assert reg == {"id": "sub12345", "status": "approved"}

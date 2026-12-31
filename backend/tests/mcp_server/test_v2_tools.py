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
    assert len(V2_TOOLS) == 17 and served == set(V2_TOOLS)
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
        ("get_3d_model_info", True, None, False),
        ("create_model_upload_session", False, False, False),
        ("delete_3d_model", False, True, False),
        ("set_case_finishes", False, True, False),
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
    assert props["get_3d_model_info"] == {"title", "category"}
    assert props["create_model_upload_session"] == {"title", "category"}
    assert tool_definition(mcp, "upload_wiki_image").meta == {"openai/fileParams": ["photo"]}
    assert tool_definition(mcp, "submit_review").meta == {"openai/fileParams": ["photos"]}
    assert props["delete_3d_model"] == {"page_title", "slot", "reason", "part_id", "dry_run"}
    for name in ("move_wiki_page", "delete_wiki_page", "delete_3d_model"):
        assert tool_definition(mcp, name).parameters["properties"]["dry_run"]["default"] is True


def test_contract_snapshots_cover_exactly_the_v2_tools():
    for filename in contract_snapshots.SNAPSHOTS:
        assert contract_snapshots.compute(filename) == contract_snapshots.stored(filename)
        assert set(contract_snapshots.stored(filename)) == set(V2_TOOLS)


def test_instructions_are_short_and_name_only_served_tools():
    assert len(INSTRUCTIONS.splitlines()) <= 40
    assert "save_wiki_page" in INSTRUCTIONS and "get_profile" not in INSTRUCTIONS
    assert SERVER_VERSION == "2.3.0"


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
    assert result["server_version"] == "2.3.0"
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


def _studio_session(monkeypatch, studio, **kw):
    session = studio.context.WikiSession(
        username=kw.pop("username", "member"), wiki_cookies={"s": "1"}, **kw
    )
    monkeypatch.setattr(studio.context, "_write_session", lambda: session)
    for name in ("STUDIO_ADMIN_TOKEN", "STUDIO_SERVICE_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    return session


SHAPES = [{"kind": "box", "name": "body", "center": [0, 0, 0], "size": [100, 40, 200]}]


def test_studio_minimal_tools(monkeypatch):
    import json

    from app.mcp_server.tools import studio

    session = _studio_session(monkeypatch, studio, groups=["user"])
    monkeypatch.setenv("STUDIO_ADMIN_TOKEN", "test")

    # Members need the internal service token; the admin token alone is not enough.
    blocks = call("generate_3d_model", page_title="RTX 5090", category="gpu", shapes=SHAPES)
    assert json.loads(blocks[0].text) == {"error": "studio_service_unconfigured"}

    session.is_admin = True

    def fake_request(path, method="GET", **kwargs):
        if path == "/render":
            assert method == "POST" and kwargs["headers"]["X-Studio-Admin-Token"] == "test"
            assert kwargs["headers"]["X-Studio-On-Behalf-Of"] == "member"
            assert kwargs["json"]["mount_interface"] == "pcie.x16.v1"
            return {
                "job_id": "a" * 24,
                "status": "ready",
                "preview": "UklGRg==",
                "inspection_sheet": "UklGRhAA",
                "metrics": {"dimensions_mm": [100.0, 40.0, 200.0], "triangle_count": 1200},
                "validation": {"verdict": "pass", "eligible": True, "issues": []},
            }
        if path == "/wiki/verify":
            return {"exists": True, "source": "mediawiki", "wikiTitle": "RTX 5090"}
        assert path == f"/render/{'a' * 24}/register" and kwargs["json"]["publish"] is True
        return {"id": "sub12345", "status": "approved", "previewThumbnail": "omit"}

    monkeypatch.setattr(studio, "request", fake_request)
    blocks = call(
        "generate_3d_model",
        page_title="RTX 5090",
        category="gpu",
        shapes=SHAPES,
        mount_interface="pcie.x16.v1",
    )
    payload = json.loads(blocks[0].text)
    assert payload["status"] == "ready"
    assert "preview" not in payload and "inspection_sheet" not in payload
    assert payload["metrics"]["dimensions_mm"] == [100.0, 40.0, 200.0]
    assert payload["validation"]["verdict"] == "pass"
    assert blocks[1].type == "image" and blocks[1].mime_type == "image/webp"
    assert blocks[1].data == "UklGRhAA"

    reg = call(
        "register_3d_model", page_title="RTX 5090", category="gpu", job_id="a" * 24, publish=True
    )
    assert reg == {"id": "sub12345", "status": "approved"}


def test_studio_member_generate_and_register_job(monkeypatch):
    import json

    from app.mcp_server.tools import studio

    _studio_session(monkeypatch, studio, username="홍길동", groups=["user"])
    monkeypatch.setenv("STUDIO_SERVICE_TOKEN", "svc")
    encoded = "%ED%99%8D%EA%B8%B8%EB%8F%99"
    sent = []

    def fake_request(path, method="GET", **kwargs):
        sent.append((path, kwargs))
        assert kwargs["headers"] == {
            "X-Studio-Service-Token": "svc",
            "X-Studio-On-Behalf-Of": encoded,
        }
        if path == "/render":
            return {"job_id": "b" * 24, "status": "ready", "existing_model": {"exists": True}}
        if path == "/wiki/verify":
            return {"exists": True, "source": "mediawiki", "wikiTitle": "RTX 5090"}
        return {"id": "sub1", "status": "pending" if not kwargs["json"]["publish"] else "approved"}

    monkeypatch.setattr(studio, "request", fake_request)
    blocks = call("generate_3d_model", page_title="RTX 5090", category="gpu", shapes=SHAPES)
    assert json.loads(blocks[0].text)["existing_model"] == {"exists": True}
    assert sent[-1][1]["json"]["publish"] is False

    reg = call(
        "register_3d_model",
        page_title="RTX 5090",
        category="gpu",
        job_id="b" * 24,
        submission_type="update",
    )
    assert reg == {"id": "sub1", "status": "pending"}
    assert sent[-1][0] == f"/render/{'b' * 24}/register"
    assert sent[-1][1]["json"] == {
        "page_title": "RTX 5090",
        "category": "gpu",
        "publish": False,
        "license": "CC-BY-4.0",
        "submission_type": "update",
    }
    # Approved members may publish immediately (page existence checked first).
    reg = call(
        "register_3d_model", page_title="RTX 5090", category="gpu", job_id="b" * 24, publish=True
    )
    assert reg["status"] == "approved"
    assert [path for path, _ in sent[-2:]] == ["/wiki/verify", f"/render/{'b' * 24}/register"]
    assert call("register_3d_model", page_title="RTX 5090", category="gpu", job_id="bad id") == {
        "error": "invalid_job_id"
    }


def test_studio_rejects_pending_even_if_oauth_gate_is_bypassed(monkeypatch):
    import json

    from app.mcp_server.tools import studio

    _studio_session(monkeypatch, studio, groups=["user", "pending"])
    monkeypatch.setenv("STUDIO_SERVICE_TOKEN", "svc")
    sent = []
    monkeypatch.setattr(
        studio, "request", lambda path, method="GET", **kw: sent.append(path) or {"id": "x"}
    )

    blocks = call(
        "generate_3d_model", page_title="RTX 5090", category="gpu", shapes=SHAPES, publish=True
    )
    assert json.loads(blocks[0].text)["error"] == "approval_pending"
    reg = call(
        "register_3d_model", page_title="RTX 5090", category="gpu", job_id="c" * 24, publish=True
    )
    assert reg["error"] == "approval_pending" and sent == []
    assert (
        call("register_3d_model", page_title="RTX 5090", category="gpu", job_id="c" * 24)["error"]
        == "approval_pending"
    )


def test_studio_publish_creates_missing_wiki_page(monkeypatch):
    from app.integrations.mediawiki import WikiApiError
    from app.mcp_server.tools import studio

    session = _studio_session(monkeypatch, studio, groups=["user"])
    monkeypatch.setenv("STUDIO_SERVICE_TOKEN", "svc")
    edits = []

    class FakeApi:
        def __init__(self, cookies=None, **kw):
            assert cookies == session.wiki_cookies

        def token(self, kind):
            assert kind == "csrf"
            return "tok"

        def post(self, **params):
            edits.append(params)
            if params["title"] == "Existing":
                raise WikiApiError("exists", code="articleexists")
            return {"edit": {"result": "Success"}}

    monkeypatch.setattr(studio, "WikiApi", FakeApi)
    pages = {
        "New Part": {
            "exists": False,
            "source": "mediawiki",
            "wikiTitle": "New Part",
            "reason": "모델을 제출하려면 먼저 SFFWiki 문서를 작성해야 합니다.",
        },
        "Existing": {"exists": False, "source": "mediawiki", "wikiTitle": "Existing"},
        "Down": {
            "exists": False,
            "source": "mediawiki",
            "wikiTitle": "Down",
            "reason": "SFFWiki 문서 존재 여부를 확인할 수 없습니다.",
        },
    }

    def fake_request(path, method="GET", **kwargs):
        if path == "/wiki/verify":
            title = kwargs["params"]["title"]
            return {**pages[title], "exists": any(edit["title"] == title for edit in edits)}
        if not any(edit["title"] == kwargs["json"]["page_title"] for edit in edits):
            return {"status": 422, "detail": {"code": "wiki_page_required"}}
        return {"id": "sub", "status": "approved"}

    monkeypatch.setattr(studio, "request", fake_request)
    assert (
        call(
            "register_3d_model",
            page_title="New Part",
            category="cooler",
            job_id="d" * 24,
            publish=True,
        )["status"]
        == "approved"
    )
    edit = edits[-1]
    assert edit["action"] == "edit" and edit["createonly"] == 1 and edit["token"] == "tok"
    assert edit["summary"] == "Build Studio 3D 모델 업로드 시 문서 자동 생성"
    assert edit["text"].startswith(
        "'''New Part'''은(는) SFFWiki 3D Build Studio에 3D 모델이 등록된 제품 문서입니다."
    )
    # articleexists → never overwritten, registration continues.
    assert (
        call(
            "register_3d_model",
            page_title="Existing",
            category="cooler",
            job_id="d" * 24,
            publish=True,
        )["status"]
        == "approved"
    )
    assert call(
        "register_3d_model", page_title="Down", category="cooler", job_id="d" * 24, publish=True
    ) == {"error": "wiki_unavailable"}
    # Queue submissions never create pages.
    count = len(edits)
    call("register_3d_model", page_title="New Part", category="cooler", job_id="d" * 24)
    assert len(edits) == count


def test_studio_register_upload_headers(monkeypatch):
    from types import SimpleNamespace

    from app.mcp_server.tools import studio

    session = _studio_session(monkeypatch, studio, username="홍길동", groups=["user"])
    monkeypatch.setattr(
        studio,
        "fetch",
        lambda url, **kw: SimpleNamespace(
            status=200,
            content=b"glTF" + (2).to_bytes(4, "little") + (20).to_bytes(4, "little") + bytes(8),
        ),
    )
    sent = []

    def fake_request(path, method="GET", **kwargs):
        if path == "/wiki/verify":
            return {"exists": True, "source": "mediawiki"}
        assert path == "/submissions" and method == "POST"
        assert kwargs["data"]["author"] == "홍길동"
        sent.append((kwargs["headers"], kwargs["data"]))
        return {"id": "sub12345", "status": "pending", "previewThumbnail": "omit"}

    monkeypatch.setattr(studio, "request", fake_request)
    model = studio.context.ChatGPTFile(download_url="https://files.test/m.glb", file_id="f1")
    encoded = "%ED%99%8D%EA%B8%B8%EB%8F%99"

    assert call("register_3d_model", page_title="RTX 5090", category="gpu", model=model) == {
        "error": "studio_service_unconfigured"
    }

    monkeypatch.setenv("STUDIO_SERVICE_TOKEN", "svc")
    assert call(
        "register_3d_model",
        page_title="RTX 5090",
        category="gpu",
        model=model,
        submission_type="update",
        license="CC0-1.0",
    ) == {"id": "sub12345", "status": "pending"}
    headers, data = sent.pop()
    assert headers == {"X-Studio-Service-Token": "svc", "X-Studio-On-Behalf-Of": encoded}
    assert data["autoApprove"] == "false" and data["sourceChannel"] == "gpt_plugin"
    assert data["submissionType"] == "update" and data["license"] == "CC0-1.0"

    # Approved members may publish an uploaded GLB immediately through the service token.
    call("register_3d_model", page_title="RTX 5090", category="gpu", model=model, publish=True)
    headers, data = sent.pop()
    assert headers["X-Studio-Service-Token"] == "svc" and data["autoApprove"] == "true"
    assert "submissionType" not in data
    assert call(
        "register_3d_model",
        page_title="RTX 5090",
        category="gpu",
        model=model,
        submission_type="replace",
    ) == {"error": "invalid_submission_type"}

    # Admins with the admin token use it (validation bypass stays admin-only on the server).
    session.is_admin = True
    monkeypatch.setenv("STUDIO_ADMIN_TOKEN", "adm")
    for publish in (False, True):
        call(
            "register_3d_model", page_title="RTX 5090", category="gpu", model=model, publish=publish
        )
        headers, data = sent.pop()
        assert headers == {"X-Studio-Admin-Token": "adm", "X-Studio-On-Behalf-Of": encoded}
        assert data["autoApprove"] == str(publish).lower()


def test_mcp_publish_requires_live_verification(monkeypatch):
    from app.mcp_server.tools import studio

    session = _studio_session(monkeypatch, studio, groups=["user"])
    monkeypatch.setenv("STUDIO_SERVICE_TOKEN", "svc")
    for page in ({"error": "studio_unavailable"}, {"source": "seed", "exists": True}):

        def request(path, *, _page=page, **kwargs):
            assert path == "/wiki/verify"
            return _page

        monkeypatch.setattr(studio, "request", request)
        assert studio._register(session, "Part", "gpu", None, None, "a" * 24, True) == {
            "error": "wiki_unavailable"
        }
        assert studio._render(session, "File__talk:Part", "gpu", [], True) == {
            "error": "invalid_page_title"
        }


def test_generate_3d_model_accepts_null_optional_shape_fields():
    tool = tool_definition(mcp, "generate_3d_model")
    parsed = tool.fn_metadata.arg_model.model_validate(
        {
            "page_title": "RTX 5090",
            "category": "gpu",
            "shapes": [
                {
                    "kind": "box",
                    "name": "body",
                    "center": [0, 0, 0],
                    "size": [100, 40, 200],
                    "tube_mm": None,
                    "top_ratio": None,
                    "profile": None,
                    "target": None,
                    "metallic": None,
                    "roughness": None,
                    "opacity": None,
                    "emissive_strength": None,
                    "sections": None,
                    "perf_pattern": None,
                    "perf_pitch_mm": None,
                    "perf_open_ratio": None,
                }
            ],
        }
    )
    assert parsed.shapes[0]["tube_mm"] is None
    assert parsed.shapes[0]["target"] is None
    assert parsed.shapes[0]["perf_pattern"] is None and parsed.chassis_layout is None


def test_generate_3d_model_forwards_loft_perforation_and_chassis_layout(monkeypatch):
    from app.mcp_server.tools import studio

    session = _studio_session(monkeypatch, studio, groups=["user"])
    session.is_admin = True
    monkeypatch.setenv("STUDIO_ADMIN_TOKEN", "test")
    sent = []

    def fake_request(path, method="GET", **kwargs):
        sent.append((path, kwargs["json"]))
        return {"job_id": "a" * 24, "status": "queued"}

    monkeypatch.setattr(studio, "request", fake_request)

    def panel(part, role, travel):
        return {
            "part": part,
            "label": role,
            "panelRole": role,
            "travelSpace": "gltf",
            "travel": travel,
        }

    square = [[-5, -80], [5, -80], [5, 80], [-5, 80]]
    shapes = [
        {
            "kind": "loft",
            "name": "left",
            "center": [-70, 0, 0],
            "sections": [{"y_mm": 0, "profile": square}, {"y_mm": 120.5, "profile": square}],
            "extras": panel(1, "left", [-140, 0, 0]),
        },
        {
            "kind": "box",
            "name": "right",
            "center": [70, 60, 0],
            "size": [1, 120, 160],
            "material": "SFF_Perf_Mesh",
            "perf_pattern": "hex",
            "perf_pitch_mm": 5,
            "perf_open_ratio": 0.6,
            "extras": panel(2, "right", [140, 0, 0]),
        },
        {
            "kind": "marker",
            "name": "socket_gpu_riser",
            "center": [0, 60, 0],
            "extras": {"mountInterface": "pcie.x16.v1"},
        },
    ]
    tool = tool_definition(mcp, "generate_3d_model")
    arguments = {"page_title": "Case", "category": "case", "shapes": shapes}
    for layout in ("sandwich", None):
        parsed = tool.fn_metadata.arg_model.model_validate({**arguments, "chassis_layout": layout})
        call(
            "generate_3d_model",
            page_title=parsed.page_title,
            category=parsed.category,
            shapes=parsed.shapes,
            chassis_layout=parsed.chassis_layout,
        )
    assert [path for path, _ in sent] == ["/render", "/render"]
    assert sent[0][1]["shapes"] == shapes and sent[0][1]["chassis_layout"] == "sandwich"
    assert "chassis_layout" not in sent[1][1]

    for change in (
        {"chassis_layout": "diagonal"},
        {"shapes": [{**shapes[1], "perf_pattern": "x"}]},
    ):
        with pytest.raises(ValueError):
            tool.fn_metadata.arg_model.model_validate({**arguments, **change})


def test_new_shape_options_are_documented():
    description = tool_definition(mcp, "generate_3d_model").description
    for term in ("chassis_layout", "loft", "perf_pattern", "perf_pitch_mm", "perf_open_ratio"):
        assert term in description and term in INSTRUCTIONS


def test_craftsmanship_and_visual_fit_guidance_are_documented():
    upload_desc = tool_definition(mcp, "create_model_upload_session").description
    gen_desc = tool_definition(mcp, "generate_3d_model").description
    for term in (
        "requiredReferenceViews",
        "visualFitCheck",
        "canonicalReferenceParts",
        "interiorSilhouettes",
        "cadImportHygiene",
        "excludeFromBodyBounds",
    ):
        assert term in upload_desc
    for term in (
        "requiredReferenceViews",
        "visualFitCheck",
        "canonicalReferenceParts",
        "cadImportHygiene",
        "excludeFromBodyBounds",
    ):
        assert term in INSTRUCTIONS
    for term in ("shadow gaps", "border", "excludeFromBodyBounds", "brass standoffs"):
        assert term in gen_desc
    assert "requiredReferenceViews" in tool_definition(mcp, "get_3d_model_info").description
    assert "craftsmanshipRules" in tool_definition(mcp, "get_3d_model_info").description


MODEL_DETAIL = {
    "id": "rtx-5090-fe",
    "name": "RTX 5090 FE",
    "category": "gpu",
    "wikiTitle": "RTX 5090",
    "wikiUrl": "https://sffwiki.org/index.php/RTX_5090",
    "glbUrl": "/api/studio/assets/community/a.glb",
    "previewUrl": "https://cdn.test/a.webp",
    "dimensionsMm": [304.0, 137.0, 40.0],
    "mountInterface": "pcie.x16.v1",
    "requiredNodes": ["mate_primary"],
    "source": "community",
    "owner": "alice",
    "activeRevision": 7,
    "revisionCount": 7,
}


def _fake_model_api(monkeypatch, studio, **overrides):
    responses = {
        "/asset-by-page": {"found": True, "id": "rtx-5090-fe"},
        "/models/rtx-5090-fe": MODEL_DETAIL,
        "/models/rtx-5090-fe/revisions": {
            "revisions": [
                {
                    "revision": n,
                    "active": n == 7,
                    "author": "alice",
                    "createdAt": "t",
                    "sha256": "x",
                }
                for n in range(1, 8)
            ]
        },
        "/spec-rules": {
            "coordinateSystem": {"upAxis": "+Y", "frontAxis": "+Z", "windowSideAxis": "-X"},
            "matingRelationships": [
                {"parentCategory": "case", "childCategory": "gpu", "parentNode": "socket_gpu_pcie"},
                {"parentCategory": "mobo", "childCategory": "ram", "parentNode": "socket_dimm_1"},
            ],
            "categories": {
                "gpu": {
                    "label": "그래픽카드",
                    "originCheck": {"type": "datumBounds", "checks": []},
                    "requiredNodes": ["mate_primary"],
                    "budgets": {"maxTris": 150000},
                },
                "case": {
                    "label": "케이스",
                    "originSummary": "발바닥 접지면 중심 (minY = 0)",
                    "originCheck": {
                        "type": "datumBounds",
                        "checks": [{"axis": "y", "bound": "min", "rangeMm": [-1, 1]}],
                    },
                    "requiredNodes": ["mate_primary", "socket_mobo_itx"],
                },
            },
            "modelingRules": {
                "coordinateNotes": {"rotationOrder": "glTF Euler XYZ degrees"},
                "standardSocketPoses": {
                    "case": {
                        "socket_mobo_itx": {"standard_left_window": {"rotationDeg": [0, -90, 90]}},
                    }
                },
                "referenceDimensionsMm": {"moboFormFactors": {"Mini-ITX": [170, 170]}},
                "requiredReferenceViews": {
                    "sufficiencyPolicy": "Collect all required angles BEFORE modeling.",
                    "categories": {
                        "gpu": ["fan/shroud face", "backplate"],
                        "case": ["front", "rear", "open-panel interior"],
                    },
                },
                "craftsmanshipRules": {
                    "geometryFirst": "Model structural relief as genuine 3D geometry.",
                    "uvAndOrientation": "Keep labels upright in +Y-up glTF view.",
                },
                "visualFitCheck": {
                    "appliesTo": ["case", "mobo"],
                    "purpose": "Visually confirm 6-DoF sockets with real Build Studio part GLBs.",
                    "procedure": ["1. Fetch live part GLBs", "2. Snap onto sockets"],
                    "canonicalReferenceParts": {"mobo_itx": "ASUS ROG STRIX B850-I GAMING WIFI"},
                },
                "noManualFallbackRules": {
                    "evidenceHierarchy": ["1. Official manual", "2. Photos"],
                    "categories": {
                        "gpu": {"origin": "PCIe goldfinger at (0,0,0)"},
                        "case": {"directLayout": "Derive socket_gpu_pcie from socket_mobo_itx"},
                    },
                },
            },
        },
        **overrides,
    }
    sent = []

    def fake_request(path, method="GET", **kwargs):
        assert method == "GET" and "headers" not in kwargs  # public reads carry no credentials
        sent.append((path, kwargs.get("params")))
        return responses[path]

    monkeypatch.setattr(studio, "request", fake_request)
    return sent


def test_get_3d_model_info(monkeypatch):
    from app.mcp_server.tools import studio

    _stub_tool_auth(monkeypatch)
    monkeypatch.delenv("STUDIO_API_URL", raising=False)
    monkeypatch.delenv("STUDIO_PUBLIC_API_URL", raising=False)
    sent = _fake_model_api(monkeypatch, studio)
    info = call("get_3d_model_info", title="RTX 5090")
    assert sent[0] == ("/asset-by-page", {"title": "RTX 5090"})
    assert info["found"] is True and info["title"] == "RTX 5090"
    assert (
        info["glbUrl"] == "https://sffwiki.org/build-studio/api/studio/assets/community/a.glb"
        and info["previewUrl"] == "https://cdn.test/a.webp"
    )
    for key in set(MODEL_DETAIL) - {"glbUrl"}:
        assert info[key] == MODEL_DETAIL[key]
    assert [rev["revision"] for rev in info["recentRevisions"]] == [7, 6, 5, 4, 3]
    assert "sha256" not in info["recentRevisions"][0]
    assert info["specRules"] == {
        "label": "그래픽카드",
        "originCheck": {"type": "datumBounds", "checks": []},
        "requiredNodes": ["mate_primary"],
        "budgets": {"maxTris": 150000},
    }
    assert info["modelingRules"] == {
        "coordinateSystem": {"upAxis": "+Y", "frontAxis": "+Z", "windowSideAxis": "-X"},
        "coordinateNotes": {"rotationOrder": "glTF Euler XYZ degrees"},
        "requiredReferenceViews": {
            "sufficiencyPolicy": "Collect all required angles BEFORE modeling.",
            "views": ["fan/shroud face", "backplate"],
        },
        "craftsmanshipRules": {
            "geometryFirst": "Model structural relief as genuine 3D geometry.",
            "uvAndOrientation": "Keep labels upright in +Y-up glTF view.",
        },
        "noManualFallbackRules": {
            "evidenceHierarchy": ["1. Official manual", "2. Photos"],
            "categoryRules": {"origin": "PCIe goldfinger at (0,0,0)"},
        },
        "matingRelationships": [
            {"parentCategory": "case", "childCategory": "gpu", "parentNode": "socket_gpu_pcie"}
        ],
    }
    assert "visualFitCheck" not in info["modelingRules"]


def test_get_3d_model_info_returns_modeling_rules_for_new_product(monkeypatch):
    from app.mcp_server.tools import studio

    _stub_tool_auth(monkeypatch)
    sent = _fake_model_api(monkeypatch, studio, **{"/asset-by-page": {"found": False}})
    info = call("get_3d_model_info", title="New Case", category="case")
    assert sent == [("/asset-by-page", {"title": "New Case"}), ("/spec-rules", None)]
    assert info["found"] is False and info["title"] == "New Case" and info["category"] == "case"
    assert info["specRules"]["requiredNodes"] == ["mate_primary", "socket_mobo_itx"]
    assert info["specRules"]["originCheck"]["checks"][0]["axis"] == "y"
    assert info["modelingRules"]["standardSocketPoses"]["socket_mobo_itx"][
        "standard_left_window"
    ] == {"rotationDeg": [0, -90, 90]}
    assert info["modelingRules"]["referenceDimensionsMm"] == {
        "moboFormFactors": {"Mini-ITX": [170, 170]}
    }
    assert info["modelingRules"]["requiredReferenceViews"]["views"] == [
        "front",
        "rear",
        "open-panel interior",
    ]
    assert info["modelingRules"]["craftsmanshipRules"]["geometryFirst"]
    assert info["modelingRules"]["visualFitCheck"] == {
        "purpose": "Visually confirm 6-DoF sockets with real Build Studio part GLBs.",
        "procedure": ["1. Fetch live part GLBs", "2. Snap onto sockets"],
        "canonicalReferenceParts": {"mobo_itx": "ASUS ROG STRIX B850-I GAMING WIFI"},
    }
    assert info["modelingRules"]["noManualFallbackRules"]["categoryRules"] == {
        "directLayout": "Derive socket_gpu_pcie from socket_mobo_itx"
    }
    assert len(info["modelingRules"]["matingRelationships"]) == 1

    # Rules degrade to None if /spec-rules is unavailable.
    _fake_model_api(
        monkeypatch,
        studio,
        **{"/asset-by-page": {"found": False}, "/spec-rules": {"error": "studio_unavailable"}},
    )
    degraded = call("get_3d_model_info", title="New Case", category="case")
    assert degraded == {
        "found": False,
        "title": "New Case",
        "category": "case",
        "specRules": None,
        "modelingRules": None,
    }


AIO_DETAIL = {
    **MODEL_DETAIL,
    "category": "aio",
    "mountInterface": "cooler.cpu.v1",
    "requiredNodes": ["mate_primary", "port_tube_1", "port_tube_2"],
    "radiatorGlbUrl": "/api/studio/assets/community/r.glb",
    "radiatorActiveRevision": 2,
    "radiatorRevisionCount": 3,
}
RADIATOR_RULES = {
    "categories": {
        "aio": {"label": "AIO 워터블록"},
        "aio_rad": {
            "label": "AIO 라디에이터",
            "mountInterface": "rad.240.v1",
            "requiredNodes": ["mate_primary", "port_rad_1", "port_rad_2"],
        },
    }
}


def test_get_3d_model_info_of_an_aio(monkeypatch):
    from app.mcp_server.tools import studio

    _stub_tool_auth(monkeypatch)
    monkeypatch.delenv("STUDIO_API_URL", raising=False)
    monkeypatch.delenv("STUDIO_PUBLIC_API_URL", raising=False)
    api = {"/models/rtx-5090-fe": AIO_DETAIL, "/spec-rules": RADIATOR_RULES}
    radiator = {
        "radiatorGlbUrl": "https://sffwiki.org/build-studio/api/studio/assets/community/r.glb",
        "radiatorActiveRevision": 2,
        "radiatorRevisionCount": 3,
    }
    sent = _fake_model_api(monkeypatch, studio, **api)
    info = call("get_3d_model_info", title="AIO")
    assert info["category"] == "aio" and info["mountInterface"] == "cooler.cpu.v1"
    assert info["specRules"]["label"] == "AIO 워터블록" and radiator.items() <= info.items()
    assert sent[2] == ("/models/rtx-5090-fe/revisions", None)

    sent = _fake_model_api(monkeypatch, studio, **api)
    info = call("get_3d_model_info", title="AIO", category="aio_rad")
    assert info["category"] == "aio_rad" and info["mountInterface"] == "rad.240.v1"
    assert info["requiredNodes"] == ["mate_primary", "port_rad_1", "port_rad_2"]
    assert info["specRules"]["label"] == "AIO 라디에이터" and radiator.items() <= info.items()
    assert sent[2] == ("/models/rtx-5090-fe/revisions", {"slot": "radiator"})


@pytest.mark.parametrize("category", ["aio", "aio_rad"])
def test_get_3d_model_info_of_a_radiator_without_waterblock(monkeypatch, category):
    from app.mcp_server.tools import studio

    _stub_tool_auth(monkeypatch)
    api = {
        "/asset-by-page": {"found": False},
        "/wiki/verify": {"hasExistingModel": True, "matchedId": "rtx-5090-fe"},
        "/models/rtx-5090-fe": {**AIO_DETAIL, "glbUrl": None, "activeRevision": None},
        "/spec-rules": RADIATOR_RULES,
    }
    sent = _fake_model_api(monkeypatch, studio, **api)
    info = call("get_3d_model_info", title="AIO", category=category)
    assert sent[1] == ("/wiki/verify", {"title": "AIO", "category": "aio_rad"})
    assert info["found"] is True and info["glbUrl"] is None and info["radiatorGlbUrl"]
    assert info["category"] == category

    page = {"hasExistingModel": False, "matchedId": None}
    _fake_model_api(monkeypatch, studio, **{**api, "/wiki/verify": page})
    assert call("get_3d_model_info", title="AIO", category=category)["found"] is False


def test_get_3d_model_info_without_a_model_or_studio(monkeypatch):
    from app.mcp_server.tools import studio

    _stub_tool_auth(monkeypatch)
    down = {"error": "studio_unavailable"}
    sent = _fake_model_api(monkeypatch, studio, **{"/asset-by-page": {"found": False}})
    assert call("get_3d_model_info", title="New Part") == {"found": False, "title": "New Part"}
    assert len(sent) == 1
    assert call("get_3d_model_info", title="File:X.png") == {"error": "invalid_page_title"}
    assert len(sent) == 1
    for path in ("/asset-by-page", "/models/rtx-5090-fe"):
        _fake_model_api(monkeypatch, studio, **{path: down})
        assert call("get_3d_model_info", title="RTX 5090") == down
    # History and rules are extras: the model is still reported without them.
    _fake_model_api(
        monkeypatch, studio, **{"/models/rtx-5090-fe/revisions": down, "/spec-rules": down}
    )
    info = call("get_3d_model_info", title="RTX 5090")
    assert (
        info["found"]
        and info["recentRevisions"] is None
        and info["specRules"] is None
        and info["modelingRules"] is None
    )


@pytest.mark.parametrize(
    "revisions,expected",
    [
        (
            [
                None,
                "x",
                {},
                {"revision": None},
                {"revision": "9"},
                {"revision": 1},
                {"revision": 2},
            ],
            [2, 1],
        ),
        ([], []),
        (None, None),
        ({"revision": 1}, None),
    ],
)
def test_get_3d_model_info_survives_malformed_revisions(monkeypatch, revisions, expected):
    from app.mcp_server.tools import studio

    _stub_tool_auth(monkeypatch)
    _fake_model_api(
        monkeypatch, studio, **{"/models/rtx-5090-fe/revisions": {"revisions": revisions}}
    )
    recent = call("get_3d_model_info", title="RTX 5090")["recentRevisions"]
    assert (recent and [rev["revision"] for rev in recent]) == expected


def test_get_3d_model_info_needs_a_login(monkeypatch):
    _stub_tool_auth(monkeypatch, rejected="다시 연결하세요")
    with pytest.raises(PermissionError):
        call("get_3d_model_info", title="RTX 5090")


def _fake_deletion(monkeypatch, studio, answer=None, **overrides):
    """Reads are answered from fixed replies; DELETE requests are recorded and answered with ``answer``."""
    _fake_model_api(monkeypatch, studio, **{"/models/rtx-5090-fe": AIO_DETAIL, **overrides})
    read, deleted = studio.request, []

    def fake_request(path, method="GET", **kwargs):
        if method == "GET":
            return read(path, **kwargs)
        assert method == "DELETE"
        deleted.append((path, kwargs))
        return answer

    monkeypatch.setattr(studio, "request", fake_request)
    return deleted


DELETED = {
    "partId": "rtx-5090-fe",
    "removedSlots": ["primary", "radiator"],
    "unlistedFromCatalog": True,
    "previousRevisions": {"primary": 7, "radiator": 2},
    "note": "",
}


def test_delete_3d_model_previews_by_default(monkeypatch):
    from app.mcp_server.tools import studio

    _studio_session(monkeypatch, studio, groups=["user"])
    monkeypatch.setenv("STUDIO_SERVICE_TOKEN", "svc")
    deleted = _fake_deletion(monkeypatch, studio)
    preview = call("delete_3d_model", page_title="RTX 5090")
    assert preview["dry_run"] is True and preview["deleted"] is False
    assert preview["part_id"] == "rtx-5090-fe" and preview["owner"] == "alice"
    assert preview["slots_to_remove"] == ["primary", "radiator"]
    assert preview["active_revisions"] == {"primary": 7, "radiator": 2}
    only = call("delete_3d_model", page_title="rtx_5090", slot="radiator", part_id="rtx-5090-fe")
    assert only["slots_to_remove"] == ["radiator"]
    assert not deleted


def test_delete_3d_model(monkeypatch):
    from app.mcp_server.tools import studio

    _studio_session(monkeypatch, studio, username="홍길동", groups=["user"])
    monkeypatch.setenv("STUDIO_SERVICE_TOKEN", "svc")
    deleted = _fake_deletion(monkeypatch, studio, DELETED)
    result = call("delete_3d_model", page_title="RTX 5090", reason="중복", dry_run=False)
    assert result["deleted"] is True and result["unlisted_from_catalog"] is True
    assert result["removed_slots"] == ["primary", "radiator"]
    assert result["previous_revisions"] == {"primary": 7, "radiator": 2}
    assert result["wiki_page_deleted"] is False
    ((path, sent),) = deleted
    assert path == "/models/rtx-5090-fe" and sent["params"] == {"slot": "all", "note": "중복"}
    assert sent["headers"] == {
        "X-Studio-Service-Token": "svc",
        "X-Studio-On-Behalf-Of": "%ED%99%8D%EA%B8%B8%EB%8F%99",
    }

    _fake_deletion(monkeypatch, studio, {**DELETED, "unlistedFromCatalog": False})
    result = call("delete_3d_model", page_title="RTX 5090", dry_run=False)
    assert result["deleted"] is True and result["unlisted_from_catalog"] is False
    assert "공식 모델" in result["message"]


def test_delete_3d_model_finds_a_radiator_without_waterblock(monkeypatch):
    from app.mcp_server.tools import studio

    _studio_session(monkeypatch, studio, groups=["user"])
    monkeypatch.setenv("STUDIO_SERVICE_TOKEN", "svc")
    replies = {
        "/asset-by-page": {"found": False},
        "/wiki/verify": {"hasExistingModel": True, "matchedId": "rtx-5090-fe"},
        "/models/rtx-5090-fe": {**AIO_DETAIL, "glbUrl": None},
    }
    _fake_deletion(monkeypatch, studio, **replies)
    assert call("delete_3d_model", page_title="AIO")["slots_to_remove"] == ["radiator"]
    assert call("delete_3d_model", page_title="AIO", slot="primary")["error"] == "model_not_found"
    _fake_deletion(monkeypatch, studio, **{**replies, "/wiki/verify": {"hasExistingModel": False}})
    assert call("delete_3d_model", page_title="AIO")["error"] == "model_not_found"
    down = {"error": "studio_unavailable"}
    _fake_deletion(monkeypatch, studio, **{**replies, "/wiki/verify": down})
    assert call("delete_3d_model", page_title="AIO") == down


def test_delete_3d_model_refusals(monkeypatch):
    from app.mcp_server.tools import studio

    session = _studio_session(monkeypatch, studio, groups=["user"])
    refused = {
        "error": "studio_request_failed",
        "status": 403,
        "detail": {"code": "not_model_owner"},
    }
    deleted = _fake_deletion(monkeypatch, studio, refused)
    arguments = {"page_title": "RTX 5090", "dry_run": False}
    assert call("delete_3d_model", **arguments) == {"error": "studio_service_unconfigured"}
    monkeypatch.setenv("STUDIO_SERVICE_TOKEN", "svc")
    assert (
        call("delete_3d_model", **{**arguments, "page_title": "File:X.png"})["error"]
        == "invalid_page_title"
    )
    for part_id in ("..", "a/b"):
        assert call("delete_3d_model", **arguments, part_id=part_id)["error"] == "invalid_part_id"
    mismatch = call(
        "delete_3d_model", page_title="Other Card", part_id="rtx-5090-fe", dry_run=False
    )
    assert mismatch["error"] == "page_title_mismatch" and mismatch["wiki_title"] == "RTX 5090"
    session.groups = ["pending"]
    assert call("delete_3d_model", **arguments)["error"] == "approval_pending"
    assert not deleted

    session.groups = ["user"]
    result = call("delete_3d_model", **arguments)
    assert result["deleted"] is False and result["detail"] == {"code": "not_model_owner"}
    assert len(deleted) == 1
    _fake_deletion(monkeypatch, studio, {"unexpected": True})
    result = call("delete_3d_model", **arguments)
    assert result["deleted"] is None and result["error"] == "studio_outcome_unknown"


def _upload_session_response(**overrides):
    return {
        "sessionId": "s1",
        "token": "sff_upl_secret",
        "expiresAt": "2026-12-21T00:15:00+00:00",
        "wikiTitle": "Noctua's Cooler",
        "category": "cooler",
        "validateUrl": "/api/studio/validate",
        "convertUrl": "/api/studio/convert",
        "submitUrl": "/api/studio/submissions",
        **overrides,
    }


def test_create_model_upload_session(monkeypatch):
    from app.mcp_server.tools import studio

    session = _studio_session(monkeypatch, studio, username="홍길동", groups=["user"])
    owners = []
    monkeypatch.setattr(studio.context, "_account_owner", owners.append)
    args = {"title": "noctua's_Cooler", "category": "cooler"}
    monkeypatch.setenv("STUDIO_ADMIN_TOKEN", "admin")
    # Non-admins never use STUDIO_ADMIN_TOKEN and require STUDIO_SERVICE_TOKEN.
    assert call("create_model_upload_session", **args) == {"error": "studio_service_unconfigured"}

    monkeypatch.setenv("STUDIO_API_URL", "http://studio:8000/api/studio/")
    monkeypatch.setenv("STUDIO_PUBLIC_API_URL", "https://wiki.test/build-studio/api/studio")
    sent = []

    def fake_request(path, method="GET", **kwargs):
        sent.append((path, method, kwargs))
        return _upload_session_response()

    monkeypatch.setattr(studio, "request", fake_request)

    # Admins mint through STUDIO_ADMIN_TOKEN so Studio preserves their admin publish authority.
    session.is_admin = True
    admin_result = call("create_model_upload_session", **args)
    assert sent == [
        (
            "/upload-sessions",
            "POST",
            {
                "headers": {
                    "X-Studio-Admin-Token": "admin",
                    "X-Studio-On-Behalf-Of": "%ED%99%8D%EA%B8%B8%EB%8F%99",
                },
                "json": {"wikiTitle": "noctua's_Cooler", "category": "cooler"},
            },
        )
    ]
    assert admin_result["sessionId"] == "s1"

    # Non-admins (and admins without STUDIO_ADMIN_TOKEN) mint through STUDIO_SERVICE_TOKEN.
    sent.clear()
    session.is_admin = False
    monkeypatch.setenv("STUDIO_SERVICE_TOKEN", "svc")
    result = call("create_model_upload_session", **args)
    assert sent == [
        (
            "/upload-sessions",
            "POST",
            {
                "headers": {
                    "X-Studio-Service-Token": "svc",
                    "X-Studio-On-Behalf-Of": "%ED%99%8D%EA%B8%B8%EB%8F%99",
                },
                "json": {"wikiTitle": "noctua's_Cooler", "category": "cooler"},
            },
        )
    ]
    assert owners == [session, session, session]
    hint = result.pop("cliHint")
    root = "https://wiki.test/build-studio/api/studio"
    assert result == _upload_session_response(
        validateUrl=root + "/validate",
        convertUrl=root + "/convert",
        submitUrl=root + "/submissions",
    )
    # The hint is pasted into a shell: titles are quoted and the secret is not repeated.
    assert "--title 'Noctua'\"'\"'s Cooler'" in hint and "sff_upl_secret" not in hint
    assert "--url https://wiki.test/build-studio " in hint

    # Admin falls back to STUDIO_SERVICE_TOKEN when STUDIO_ADMIN_TOKEN is unset.
    sent.clear()
    session.is_admin = True
    monkeypatch.delenv("STUDIO_ADMIN_TOKEN")
    assert call("create_model_upload_session", **args)["sessionId"] == "s1"
    assert sent[0][2]["headers"] == {
        "X-Studio-Service-Token": "svc",
        "X-Studio-On-Behalf-Of": "%ED%99%8D%EA%B8%B8%EB%8F%99",
    }


def test_create_model_upload_session_failures(monkeypatch):
    from app.mcp_server.tools import studio

    session = _studio_session(monkeypatch, studio, groups=["user"])
    monkeypatch.setattr(studio.context, "_account_owner", lambda session: session.username)
    monkeypatch.setenv("STUDIO_SERVICE_TOKEN", "svc")
    response = {"error": "studio_request_failed", "status": 403, "detail": {"code": "x"}}
    sent = []
    monkeypatch.setattr(studio, "request", lambda *a, **kw: sent.append(a) or response)
    args = {"title": "RTX 5090", "category": "gpu"}
    assert call("create_model_upload_session", **args) == response
    response = {"token": "sff_upl_secret"}
    assert call("create_model_upload_session", **args) == {"error": "studio_invalid_response"}
    sent.clear()
    assert call("create_model_upload_session", title="Talk:X", category="gpu") == {
        "error": "invalid_page_title"
    }
    session.groups = ["user", "pending"]
    assert call("create_model_upload_session", **args)["error"] == "approval_pending"
    assert not sent


def test_create_model_upload_session_needs_the_write_scope(monkeypatch):
    from app.mcp_server import context

    _stub_tool_auth(monkeypatch)
    context.get_access_token().scopes[:] = ["wiki:read"]
    with pytest.raises(PermissionError):
        call("create_model_upload_session", title="RTX 5090", category="gpu")


def test_get_3d_model_info_radiator_mount_and_case_finishes(monkeypatch):
    from app.mcp_server.tools import studio

    session = _studio_session(monkeypatch, studio, groups=["user"])
    monkeypatch.setattr(studio.context, "_session", lambda *a, **kw: session)
    aio_detail = {
        "id": "titan-360",
        "name": "Titan 360",
        "category": "aio",
        "wikiTitle": "Titan 360",
        "wikiUrl": "https://sffwiki.org/index.php/Titan_360",
        "glbUrl": "/models/titan.glb",
        "radiatorGlbUrl": "/models/titan-rad.glb",
        "mountInterface": "cooler.cpu.v1",
        "radiatorMountInterface": "rad.360.v1",
        "requiredNodes": ["mate_primary", "port_tube_1", "port_tube_2"],
        "source": "community",
        "owner": "Alice",
        "activeRevision": 1,
        "revisionCount": 1,
        "radiatorActiveRevision": 1,
        "radiatorRevisionCount": 1,
    }
    case_detail = {
        "id": "hyte-y70",
        "name": "HYTE Y70",
        "category": "case",
        "wikiTitle": "HYTE Y70",
        "wikiUrl": "https://sffwiki.org/index.php/HYTE_Y70",
        "glbUrl": "/models/y70.glb",
        "mountInterface": "case.chassis.v1",
        "requiredNodes": ["mate_primary", "socket_mobo_itx"],
        "source": "community",
        "owner": "Alice",
        "activeRevision": 1,
        "revisionCount": 1,
        "finishes": [{"id": "snow-white", "label": "Snow White", "albedoHex": "#f4f5f7"}],
        "fixedParts": [
            {"role": "feet", "hex": "#181a1f", "materialMatch": ["SFF_Case_Fixed_Feet"]}
        ],
    }
    rules = {
        "categories": {
            "aio_rad": {
                "mountInterface": "rad.240.v1",
                "requiredNodes": ["mate_primary", "port_rad_1", "port_rad_2"],
            },
            "case": {
                "mountInterface": "case.chassis.v1",
                "requiredNodes": ["mate_primary", "socket_mobo_itx"],
            },
        }
    }

    def fake_request(path, method="GET", **kwargs):
        if path == "/asset-by-page":
            title = (kwargs.get("params") or {}).get("title")
            return {"found": True, "id": "titan-360" if title == "Titan 360" else "hyte-y70"}
        if path == "/models/titan-360":
            return aio_detail
        if path == "/models/hyte-y70":
            return case_detail
        if path.endswith("/revisions"):
            return {"revisions": []}
        if path == "/spec-rules":
            return rules
        raise AssertionError(path)

    monkeypatch.setattr(studio, "request", fake_request)
    rad_info = call("get_3d_model_info", title="Titan 360", category="aio_rad")
    assert rad_info["mountInterface"] == "rad.360.v1"
    assert "finishes" not in rad_info

    case_info = call("get_3d_model_info", title="HYTE Y70", category="case")
    assert case_info["finishes"][0]["id"] == "snow-white"
    assert case_info["fixedParts"][0]["role"] == "feet"

    aio_detail["finishes"] = [{"id": "white", "label": "White", "albedoHex": "#f4f5f7"}]
    part_info = call("get_3d_model_info", title="Titan 360", category="aio")
    assert part_info["finishes"] == aio_detail["finishes"] and "fixedParts" not in part_info


@pytest.mark.parametrize("category", ["aio", "aio_rad"])
def test_model_info_propagates_radiator_lookup_error(monkeypatch, category):
    from app.mcp_server.tools import studio

    _stub_tool_auth(monkeypatch)
    outage = {"error": "studio_unavailable", "status": 503, "detail": "wiki down"}

    def fake_request(path, method="GET", **kwargs):
        if path == "/asset-by-page":
            return {"found": False}
        if path == "/wiki/verify":
            return outage
        raise AssertionError((method, path))

    monkeypatch.setattr(studio, "request", fake_request)
    assert call("get_3d_model_info", title="Titan 360", category=category) == outage


def test_set_case_finishes_radiator_only_aio(monkeypatch):
    from app.mcp_server.tools import studio

    _studio_session(monkeypatch, studio, groups=["user"])
    monkeypatch.setenv("STUDIO_SERVICE_TOKEN", "svc")
    finishes = [{"label": "White", "albedoHex": "#f4f5f7"}]
    page = {"hasExistingModel": True, "matchedId": "titan-360"}
    sent = []

    def fake_request(path, method="GET", **kwargs):
        if path == "/asset-by-page":
            return {"found": False}
        if path == "/wiki/verify":
            assert kwargs["params"] == {"title": "Titan 360", "category": "aio_rad"}
            return page
        if path == "/models/titan-360":
            return {"id": "titan-360", "category": "aio", "wikiTitle": "Titan 360"}
        if method == "PUT":
            sent.append(path)
            return {"partId": "titan-360", "finishes": finishes}
        raise AssertionError((method, path))

    monkeypatch.setattr(studio, "request", fake_request)
    res = call("set_case_finishes", page_title="Titan 360", finishes=finishes)
    assert res["updated"] is True and res["part_id"] == "titan-360"
    assert sent == ["/models/titan-360/finishes"]

    page = {"hasExistingModel": False}
    res = call("set_case_finishes", page_title="Titan 360", finishes=finishes)
    assert res["error"] == "model_not_found"

    page = {"error": "studio_unavailable"}
    res = call("set_case_finishes", page_title="Titan 360", finishes=finishes)
    assert res["error"] == "studio_unavailable" and len(sent) == 1


def test_set_case_finishes_success_clear_and_refusals(monkeypatch):
    from app.mcp_server.tools import studio

    session = _studio_session(monkeypatch, studio, groups=["user"])
    monkeypatch.setenv("STUDIO_SERVICE_TOKEN", "svc")
    sent = []
    put_reply = {
        "partId": "hyte-y70",
        "finishes": [{"id": "snow-white", "label": "Snow White", "albedoHex": "#f4f5f7"}],
        "fixedParts": [],
        "defaultFinish": "snow-white",
        "source": "model",
    }

    def fake_request(path, method="GET", **kwargs):
        if method == "PUT":
            sent.append((path, kwargs))
            return {**put_reply, "partId": "rtx-5090"} if "rtx-5090" in path else put_reply
        if path == "/asset-by-page":
            title = (kwargs.get("params") or {}).get("title")
            return {"found": True, "id": "rtx-5090" if title == "RTX 5090" else "hyte-y70"}
        if path == "/models/hyte-y70":
            return {"id": "hyte-y70", "category": "case", "wikiTitle": "HYTE Y70"}
        if path == "/models/rtx-5090":
            return {"id": "rtx-5090", "category": "gpu", "wikiTitle": "RTX 5090"}
        raise AssertionError((method, path))

    monkeypatch.setattr(studio, "request", fake_request)
    finishes = [{"label": "Snow White", "albedoHex": "#f4f5f7"}]

    res = call("set_case_finishes", page_title="HYTE Y70", finishes=finishes)
    assert res["updated"] is True and res["part_id"] == "hyte-y70" and res["cleared"] is False
    assert sent[0][0] == "/models/hyte-y70/finishes"
    assert sent[0][1]["json"] == {"finishes": finishes, "fixedParts": [], "clear": False}

    cleared = call("set_case_finishes", page_title="HYTE Y70", clear=True)
    assert cleared["updated"] is True and cleared["cleared"] is True
    assert sent[1][1]["json"] == {"finishes": [], "fixedParts": [], "clear": True}

    assert call("set_case_finishes", page_title="HYTE Y70")["error"] == "finishes_required"
    assert (
        call("set_case_finishes", page_title="File:X.png", clear=True)["error"]
        == "invalid_page_title"
    )
    assert (
        call("set_case_finishes", page_title="HYTE Y70", part_id="..", clear=True)["error"]
        == "invalid_part_id"
    )
    assert (
        call("set_case_finishes", page_title="Other Case", part_id="hyte-y70", clear=True)["error"]
        == "page_title_mismatch"
    )
    part = call("set_case_finishes", page_title="RTX 5090", finishes=finishes)
    assert part["updated"] is True and part["part_id"] == "rtx-5090"
    assert part["finishes"] == put_reply["finishes"]
    assert sent[-1][0] == "/models/rtx-5090/finishes"
    assert sent[-1][1]["json"] == {"finishes": finishes, "fixedParts": [], "clear": False}

    session.groups = ["pending"]
    assert (
        call("set_case_finishes", page_title="HYTE Y70", clear=True)["error"] == "approval_pending"
    )
    session.groups = ["user"]

    put_reply = {"unexpected": True}
    unknown = call("set_case_finishes", page_title="HYTE Y70", clear=True)
    assert unknown["updated"] is None and unknown["error"] == "studio_outcome_unknown"

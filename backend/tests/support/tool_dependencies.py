"""Patch explicit tool consumers after removal of the shared adapter namespace."""

import importlib

OWNERS = {
    "WikiApi": ["app.integrations.mediawiki.identity"],
    "_allowed_template": ["app.mcp_server.tools.wiki_read", "app.mcp_server.tools.direct"],
    "_draft_principal": [
        "app.mcp_server.context",
        "app.integrations.mediawiki.identity",
        "app.images.upload",
    ],
    "_profile_identity": ["app.mcp_server.context", "app.integrations.mediawiki.identity"],
    "_session": ["app.mcp_server.context"],
    "_write_session": ["app.mcp_server.context"],
    "candidate_payload": ["app.mcp_server.tools.images"],
    "create_page": ["app.mcp_server.tools.direct"],
    "find_product_pages": ["app.mcp_server.tools.wiki_read"],
    "get_access_token": ["app.mcp_server.context", "app.mcp_server.tools.profile"],
    "get_page_snapshot": [
        "app.mcp_server.tools.wiki_read",
        "app.mcp_server.tools.products",
        "app.mcp_server.tools.direct",
    ],
    "get_template_data": ["app.mcp_server.tools.wiki_read", "app.mcp_server.tools.direct"],
    "live_wiki_groups": ["app.mcp_server.context"],
    "update_page": ["app.mcp_server.tools.direct"],
    "upload_gallery_reports": ["app.integrations.mediawiki.uploads"],
    "validate_draft": ["app.mcp_server.tools.direct"],
    "verify_wiki_file": ["app.mcp_server.tools.wiki_read", "app.mcp_server.tools.direct"],
}


def patch_tool_dependency(monkeypatch, name, value):
    for module in OWNERS[name]:
        monkeypatch.setattr(importlib.import_module(module), name, value)

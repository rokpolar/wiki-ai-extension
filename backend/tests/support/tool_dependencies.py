"""Patch explicit tool consumers after removal of the shared adapter namespace."""

import importlib

OWNERS = {
    "WikiApi": ["app.integrations.mediawiki.identity"],
    "_allowed_template": ["app.mcp_server.tools.wiki_read"],
    "_draft_principal": [
        "app.mcp_server.context",
        "app.integrations.mediawiki.identity",
        "app.images.upload",
    ],
    "_profile_identity": ["app.mcp_server.context", "app.integrations.mediawiki.identity"],
    "_session": ["app.mcp_server.context"],
    "_write_session": ["app.mcp_server.context"],
    "candidate_payload": ["app.mcp_server.tools.images"],
    "create_page": ["app.integrations.mediawiki.revisions"],
    "find_product_pages": ["app.mcp_server.tools.wiki_read"],
    "get_access_token": [
        "app.mcp_server.context",
        "app.mcp_server.tools.profile",
        "app.mcp_server.tools.utility",
    ],
    "get_page_snapshot": [
        "app.mcp_server.tools.wiki_read",
        "app.documents.direct",
        "app.wiki.pages",
    ],
    "get_template_data": ["app.mcp_server.tools.wiki_read", "app.documents.direct"],
    "live_wiki_groups": ["app.mcp_server.context"],
    "update_page": ["app.documents.direct"],
    "upload_gallery_reports": ["app.integrations.mediawiki.uploads"],
    "validate_draft": ["app.documents.direct"],
    "verify_wiki_file": ["app.mcp_server.tools.wiki_read", "app.documents.direct"],
}


def patch_tool_dependency(monkeypatch, name, value):
    for module in OWNERS[name]:
        monkeypatch.setattr(importlib.import_module(module), name, value)

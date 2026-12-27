"""Register the public MCP tool contract.

register_tools serves the V2 surface: wiki and Studio tools. register_legacy_tools is the 0.40 surface,
no longer served; it stays only so a rollback is this one file and so its internal behaviour
tests keep running until Stage 2 removes those modules.
"""

from . import (
    dataset,
    direct,
    documents,
    drafts,
    image_jobs,
    images,
    media,
    products,
    profile,
    sources,
    studio,
    utility,
    wiki_pages,
    wiki_read,
    wiki_write,
)

V2_TOOLS = (
    "search_wiki",
    "get_wiki_page",
    "get_wiki_template",
    "save_wiki_page",
    "submit_review",
    "move_wiki_page",
    "delete_wiki_page",
    "find_page_images",
    "upload_wiki_image",
    "fetch_source_url",
    "get_profile",
    "generate_3d_model",
    "register_3d_model",
    "get_3d_model_info",
    "create_model_upload_session",
    "delete_3d_model",
    "set_case_finishes",
)


def register_tools(mcp):
    wiki_pages.register_tools(mcp)
    wiki_write.register_tools(mcp)
    media.register_tools(mcp)
    utility.register_tools(mcp)
    studio.register_tools(mcp)


def register_legacy_tools(mcp):
    documents.register_tools(mcp)
    image_jobs.register_tools(mcp)
    wiki_read.register_tools(mcp)
    sources.register_tools(mcp)
    direct.register_tools(mcp)
    images.register_tools(mcp)
    drafts.register_tools(mcp)
    products.register_tools(mcp)
    dataset.register_tools(mcp)
    profile.register_tools(mcp)

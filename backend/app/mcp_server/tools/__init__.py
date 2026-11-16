"""Register the public document and image tool contract at the MCP boundary."""

from . import (
    dataset,
    direct,
    documents,
    drafts,
    image_jobs,
    images,
    products,
    profile,
    sources,
    wiki_read,
)


def register_tools(mcp):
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

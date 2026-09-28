"""ASGI entrypoint for the SFFWiki ChatGPT MCP plugin."""

from __future__ import annotations

from pydantic import AnyHttpUrl

from mcp.server import MCPServer
from mcp.server.auth.settings import AuthSettings, ClientRegistrationOptions

from app.core.config import settings
from app.plugin.auth_provider import SCOPES, oauth_ui_routes, provider
from app.plugin.tools import register_tools

INSTRUCTIONS = """SFFWiki document tools. The server never calls an LLM; use the ChatGPT model to reason and write.
For a new page: inspect the selected template with get_wiki_template, gather facts from user text/images/web sources,
draft fields and MediaWiki body_wikitext, then call create_wiki_page only when the user intends to save.
For an edit: call get_wiki_page first, preserve unrelated content, prepare the full updated wikitext, and call
update_wiki_page with the returned revision_id. If a revision conflict occurs, read the page again and re-apply changes.
Never invent infobox facts that are not supported by the supplied or retrieved sources.
"""

auth = AuthSettings(
    issuer_url=AnyHttpUrl(settings.plugin_public_url),
    resource_server_url=AnyHttpUrl(settings.plugin_resource_url),
    required_scopes=SCOPES,
    client_registration_options=ClientRegistrationOptions(
        enabled=True,
        valid_scopes=SCOPES,
        default_scopes=SCOPES,
    ),
    validate_token_resource=True,
)

mcp = MCPServer(
    "SFFWiki",
    title="SFFWiki",
    description="Create and edit SFFWiki pages with the model already running in ChatGPT.",
    version="0.1.0",
    instructions=INSTRUCTIONS,
    auth=auth,
    auth_server_provider=provider,
)
register_tools(mcp)

app = mcp.streamable_http_app(
    streamable_http_path="/mcp",
    json_response=True,
    stateless_http=True,
    host="0.0.0.0",
    custom_starlette_routes=oauth_ui_routes(),
)

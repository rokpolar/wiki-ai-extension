"""The 0.40 tool surface, no longer served by the plugin (V2 serves eleven tools).

Its modules stay until Stage 2 removes them, so their behaviour tests run against this
test-only server instead of the public one.
"""

from mcp.server import MCPServer

from app.mcp_server.tools import register_legacy_tools

mcp = MCPServer("legacy-0.40")
register_legacy_tools(mcp)

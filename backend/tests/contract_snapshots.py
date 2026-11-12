"""Compute the MCP tool contract snapshots kept in tests/fixtures.

Two snapshots exist because they catch different changes:

- ``mcp_contracts.json`` hashes description, parameters and annotations. Any wording change
  to a tool description shows up here, because ChatGPT reads it.
- ``mcp_input_contracts.json`` hashes parameters, annotations and meta. It changes only when
  a caller would have to send something different.

Regenerate both with ``python scripts/regenerate-mcp-contracts.py`` after an intended
contract change, and say in the pull request which tools changed.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

from tests.support.mcp_tools import tool_registry

FIXTURES = Path(__file__).parent / "fixtures"
SNAPSHOTS = {
    "mcp_contracts.json": ("description", "parameters", "annotations"),
    "mcp_input_contracts.json": ("parameters", "annotations", "meta"),
}


def registered_tools():
    from mcp.server import MCPServer

    from app.mcp_server import tools

    server = MCPServer("contracts")
    tools.register_tools(server)
    return server, tool_registry(server)


def _field(tool, name):
    if name == "annotations":
        return tool.annotations.model_dump() if tool.annotations else None
    return getattr(tool, name)


def compute(filename: str) -> dict[str, str]:
    fields = SNAPSHOTS[filename]
    _, found = registered_tools()
    return {
        name: hashlib.sha256(
            json.dumps(
                {field: _field(tool, field) for field in fields}, sort_keys=True, ensure_ascii=False
            ).encode()
        ).hexdigest()
        for name, tool in found.items()
    }


def stored(filename: str) -> dict[str, str]:
    return json.loads((FIXTURES / filename).read_text())


def write(filename: str, values: dict[str, str]) -> None:
    if stored(filename) == values:
        return
    text = json.dumps(dict(sorted(values.items())), indent=2, ensure_ascii=False) + "\n"
    (FIXTURES / filename).write_text(text)

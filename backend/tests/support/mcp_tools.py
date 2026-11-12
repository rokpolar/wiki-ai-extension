"""One boundary for MCP registry internals used by contract and invocation tests."""


def tool_registry(server):
    return server._tool_manager._tools


def tool_definition(server, name):
    return tool_registry(server)[name]

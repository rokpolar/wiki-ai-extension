"""ASGI entrypoint for the SFFWiki ChatGPT MCP plugin."""

from __future__ import annotations

from mcp.server import MCPServer
from mcp.server.auth.middleware.bearer_auth import RequireAuthMiddleware
from mcp.server.auth.settings import AuthSettings, ClientRegistrationOptions
from starlette.responses import JSONResponse

from app.core.async_io import run_sync
from app.core.config import settings
from app.core.http import SecurityHeadersMiddleware, liveness, readiness_response
from app.core.versions import SERVER_VERSION
from app.mcp_server.auth.client_registration import RegistrationLimitMiddleware
from app.mcp_server.auth.login import register_login_routes
from app.mcp_server.auth.provider import READ_SCOPE, SCOPES, provider
from app.mcp_server.auth.request_auth import RequestAuthMiddleware
from app.mcp_server.instructions import INSTRUCTIONS
from app.mcp_server.request_log import RequestLogMiddleware
from app.mcp_server.tools import register_tools
from app.services.health import readiness

if not settings.plugin_public_url:
    raise RuntimeError("PLUGIN_PUBLIC_URL must be set to the public MCP origin")

auth = AuthSettings(
    # Pass a string: constructing AnyHttpUrl first adds a trailing slash to an origin URL,
    # changing the issuer. AuthSettings/OAuthMetadata preserve an empty path in a string,
    # so issuer and authorization_servers remain exactly equal to the configured origin.
    issuer_url=settings.plugin_public_url,
    resource_server_url=settings.plugin_resource_url,
    validate_token_resource=True,
    required_scopes=SCOPES,
    client_registration_options=ClientRegistrationOptions(
        enabled=True,
        valid_scopes=SCOPES,
        default_scopes=SCOPES,
    ),
)

mcp = MCPServer(
    "SFFWiki",
    title="SFFWiki",
    description="Create and edit SFFWiki pages with the model already running in ChatGPT.",
    version=SERVER_VERSION,
    instructions=INSTRUCTIONS,
    auth=auth,
    auth_server_provider=provider,
)
register_tools(mcp)
register_login_routes(mcp)


@mcp.custom_route("/livez", methods=["GET"])
async def livez(request):
    return JSONResponse(liveness())


@mcp.custom_route("/readyz", methods=["GET"])
async def readyz(request):
    result = await run_sync(readiness)
    return readiness_response(result)


def _require_read_scope_only(starlette_app) -> None:
    """Require wiki:read only at the /mcp transport layer. MCP 2.0.1 shares required_scopes
    between transport authentication and advertised scopes_supported. Advertise read/write,
    but lower only transport middleware to read so read-only tokens remain usable. Write
    tools enforce wiki:write separately.
    """
    for route in starlette_app.routes:
        if getattr(route, "path", None) == "/mcp" and isinstance(
            getattr(route, "endpoint", None), RequireAuthMiddleware
        ):
            route.endpoint.required_scopes = [READ_SCOPE]
            return
    raise RuntimeError("/mcp 인증 미들웨어를 찾지 못했습니다 (mcp 버전 변경 확인 필요).")


def create_app():
    """Create an ASGI application with a fresh MCP session-manager lifecycle on each call."""
    # Session streams support elicitation round-trips while tools run; stateless single-JSON mode
    # has no reply channel. Use one worker to preserve sessions.
    starlette_app = mcp.streamable_http_app(
        streamable_http_path="/mcp",
        json_response=False,
        stateless_http=False,
        session_idle_timeout=1800,
        max_sessions=128,
        max_request_body_size=4 * 1024 * 1024,
        host="0.0.0.0",
    )
    _require_read_scope_only(starlette_app)
    # Added after the MCP library's bearer authentication, so it wraps that check.
    starlette_app.add_middleware(RequestAuthMiddleware)
    starlette_app.add_middleware(RegistrationLimitMiddleware)
    starlette_app.add_middleware(SecurityHeadersMiddleware)
    # Last-added middleware is outermost; log registration-limit responses too.
    starlette_app.add_middleware(RequestLogMiddleware)
    return starlette_app


app = create_app()

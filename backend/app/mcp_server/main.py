"""ASGI entrypoint for the SFFWiki ChatGPT MCP plugin."""

from __future__ import annotations

from mcp.server import MCPServer
from mcp.server.auth.middleware.bearer_auth import RequireAuthMiddleware
from mcp.server.auth.settings import AuthSettings, ClientRegistrationOptions
from starlette.responses import JSONResponse

from app.core.async_io import run_sync
from app.core.config import settings
from app.core.http import liveness, readiness_response
from app.core.versions import SERVER_VERSION
from app.mcp_server.auth.client_registration import RegistrationLimitMiddleware
from app.mcp_server.auth.login import register_login_routes
from app.mcp_server.auth.provider import READ_SCOPE, SCOPES, provider
from app.mcp_server.instructions import INSTRUCTIONS
from app.mcp_server.request_log import RequestLogMiddleware
from app.mcp_server.tools import register_tools
from app.services.health import readiness

auth = AuthSettings(
    # 문자열로 넘긴다. AnyHttpUrl(...)을 먼저 만들면 pydantic이 경로 없는 URL 끝에 "/"를 붙여
    # issuer가 "https://sffwiki.org/"가 된다. AuthSettings·OAuthMetadata는 빈 경로를 보존하므로
    # 문자열이면 issuer·authorization_servers가 설정값("https://sffwiki.org")과 정확히 같아진다.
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
    """/mcp 전송 계층에서는 wiki:read만 요구한다.

    mcp 2.0.1은 required_scopes 하나로 (1) /mcp의 모든 요청에 요구할 scope와 (2) 보호 리소스
    메타데이터의 scopes_supported를 함께 정한다. read·write를 모두 광고하되 읽기 전용 토큰도
    읽기 도구를 쓸 수 있도록, /mcp 인증 미들웨어만 wiki:read로 낮춘다. 쓰기 도구는
    tools._write_session()이 wiki:write를 직접 확인한다.
    """
    for route in starlette_app.routes:
        if getattr(route, "path", None) == "/mcp" and isinstance(
            getattr(route, "endpoint", None), RequireAuthMiddleware
        ):
            route.endpoint.required_scopes = [READ_SCOPE]
            return
    raise RuntimeError("/mcp 인증 미들웨어를 찾지 못했습니다 (mcp 버전 변경 확인 필요).")


def create_app():
    """ASGI 앱을 만든다. 호출할 때마다 새 MCP 세션 매니저(수명 주기)를 가진 앱이 생긴다."""
    # 세션 스트림이어야 도구 실행 중에 elicitation 확인 창을 띄우고 답을 받을 수 있다.
    # JSON 한 번으로 끝나는 stateless 모드에는 그 왕복 채널이 없다. 워커는 1개여야 세션이 유지된다.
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
    starlette_app.add_middleware(RegistrationLimitMiddleware)
    # 마지막에 추가한 미들웨어가 가장 바깥이다 — 등록 제한 응답까지 요청 로그에 남는다
    starlette_app.add_middleware(RequestLogMiddleware)
    return starlette_app


app = create_app()

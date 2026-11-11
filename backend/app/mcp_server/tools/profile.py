"""Connected profile and client capability diagnostics."""

from __future__ import annotations

from typing import Literal

from mcp.server.auth.middleware.auth_context import get_access_token

from app.core.config import settings
from app.core.principal import DraftPrincipal
from app.drafts import automation
from app.mcp_server import context


def register_tools(mcp):
    @mcp.tool(
        title="SFFWiki connected account",
        annotations=context.READ_ONLY,
        meta={"openai/profile": True},
    )
    def get_connected_profile() -> context.ConnectedProfile:
        """Read the connected account's stable opaque profile ID. No credentials are returned.

        This ID is unchanged across token refresh, reconnection and account display changes.
        """
        session = context._session()
        identity = context._profile_identity(session)
        return context.ConnectedProfile(id=identity["account_id"], name=session.username)

    @mcp.tool(title="SFFWiki profile", annotations=context.READ_ONLY)
    def get_profile(
        client_tools: list[str] | None = None,
        expected_tool_contract_hash: str = "",
        mode: Literal["", "draft", "publish"] = "",
        execution_path: Literal["web"] = "web",
    ) -> dict:
        """Read identity and contract. For preflight supply the current HOST tool inventory,
        never the server's advertised tools. The inventory is client-reported; actual
        capability_probe calls verify prepare/submit callability without saving data.
        Article writing uses execution_path=web and its four document tools.
        Saved private drafts are reviewed and published through their web management URL.
        """
        session = context._session()
        identity = context._profile_identity(session)
        principal = DraftPrincipal(
            session.username, identity["wiki_id"], identity["user_id"], identity["account_id"]
        )
        from app.mcp_server.diagnostics import capability_preflight

        diagnostics = context._runtime_diagnostics(mcp)
        access = get_access_token()
        return {
            "username": session.username,
            "wiki": settings.MW_PUBLIC_URL or settings.MW_SITE_URL,
            "capabilities": [
                "read",
                "create",
                "revision-locked edit",
                "article move (preflight by default)",
                "article deletion (preflight by default)",
                "image upload",
            ],
            **identity,
            "automation_policy": automation.policy(principal),
            "draft_storage": "sqlite_private",
            "tool_groups": [
                "wiki_read",
                "source_read",
                "document_write",
                "draft_review",
                "dataset_read",
            ],
            **diagnostics,
            "preflight": capability_preflight(
                diagnostics,
                identity,
                client_tools=client_tools,
                expected_hash=expected_tool_contract_hash,
                scopes=access.scopes if access else [],
                mode=mode,
                execution_path=execution_path,
            ),
        }

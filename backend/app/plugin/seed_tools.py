"""Native ChatGPT Work adapters. Product services keep their existing write contracts."""

from typing import Literal

import anyio
from mcp.server.mcpserver.context import Context
from mcp.shared.exceptions import MCPError, NoBackChannelError
from mcp.types import ToolAnnotations
from pydantic import BaseModel

from app.collection import seed_work
from app.collection.seed_work import SeedManifest
from app.core.config import settings
from app.core.versions import EDITORIAL_POLICY_VERSION, PRODUCT_SCHEMA_VERSION
from app.plugin.auth_provider import READ_SCOPE, WRITE_SCOPE
from app.plugin.diagnostics import tool_schema_version

READ = ToolAnnotations(read_only_hint=True, open_world_hint=False)
WRITE = ToolAnnotations(read_only_hint=False, destructive_hint=False, open_world_hint=False)


class RetryConsent(BaseModel):
    decision: Literal["retry", "cancel"]


def register_seed_tools(mcp, session_for, owner_for, identity_for):
    @mcp.tool(title="Import Excel seed allowlist for Work", annotations=WRITE)
    def work_import_seed(manifest: SeedManifest, expected_account_id: str) -> dict:
        """Import only the user-uploaded work_bundle.py JSON into the existing Work ledger.

        Use the account_id fixed in the exported prompt. A different account is rejected.
        Private, account-scoped, draft-only. Repeat imports add missing rows and preserve saved states.
        The original Excel bytes are not verified by the server. Never invent/add rows.
        """
        session = session_for(WRITE_SCOPE)
        owner = owner_for(session, write=True)
        if not expected_account_id or identity_for(session)["account_id"] != expected_account_id:
            raise ValueError("seed_account_mismatch; use the account fixed in the export")
        return seed_work.import_manifest(owner, SeedManifest.model_validate(manifest))

    @mcp.tool(title="Start a native seed Work run", annotations=WRITE)
    def work_start_seed_run(batch_id: str, max_items: int = 3) -> dict:
        """Claim at most 3 rows from this account's explicit seed batch, never gallery items.

        Use each returned lease_token for renew/complete. Read the single-product workflow
        for each row. Resume saved checkpoints. Drafts only; never publish or upload images.
        Expired claims enter blocked review rather than being replayed automatically.
        """
        session = session_for(WRITE_SCOPE)
        owner = owner_for(session, write=True)
        return {
            **seed_work.start(owner, batch_id, max_items),
            "owner": owner,
            "editorial_policy_version": EDITORIAL_POLICY_VERSION,
            "product_schema_version": PRODUCT_SCHEMA_VERSION,
            "tool_schema_version": tool_schema_version(sorted(mcp._tool_manager._tools)),
        }

    @mcp.tool(title="Renew seed Work lease", annotations=WRITE)
    def work_renew_seed_item(item_id: str, lease_token: str) -> dict:
        """Extend an active claim before expiry. This never retries product writes."""
        session = session_for(WRITE_SCOPE)
        return seed_work.renew(owner_for(session, write=True), item_id, lease_token)

    @mcp.tool(title="Verify and complete seed Work item", annotations=WRITE)
    def work_complete_seed_item(
        item_id: str,
        lease_token: str,
        outcome: Literal["draft_reported", "done", "review", "blocked"],
        product_id: str = "",
        draft_id: str = "",
        reason: str = "",
    ) -> dict:
        """Complete a claim using actual saved Product Record/Draft/Preview checkpoints.

        First call complete_product_draft; its saved outcome and current hashes must match.
        No-change done requires its current wiki comparison. Review/blocked requires a
        concrete reason. A successful final chat message alone is never completion proof.
        This tool cannot publish. Repeating an identical accepted result is idempotent.
        """
        session = session_for(WRITE_SCOPE)
        return seed_work.complete(
            owner_for(session, write=True),
            item_id,
            lease_token,
            outcome,
            product_id,
            draft_id,
            reason,
            wiki_cookies=session.wiki_cookies,
        )

    @mcp.tool(title="List native seed Work progress", annotations=READ)
    def work_list_seed_items(batch_id: str, limit: int = 50, offset: int = 0) -> dict:
        """Read only this account's batch, including stored result and review holds.

        Counts cover the whole batch. Follow next_offset for subsequent rows. Lease tokens
        are never returned by listing. finished may include blocked rows needing review.
        """
        session = session_for(READ_SCOPE)
        return seed_work.list_items(
            owner_for(session), batch_id, max(1, min(limit, 200)), max(0, offset)
        )

    @mcp.tool(title="Retry reviewed seed Work item", annotations=WRITE)
    async def work_retry_seed_item(
        item_id: str,
        expected_updated_at: float,
        confirmed_reviewed: bool = False,
        reason: str = "",
        ctx: Context | None = None,
    ) -> dict:
        """Only on an explicit user retry after inspecting the saved checkpoints.

        Requires a live user elicitation response; confirmed_reviewed alone grants nothing.
        Requeue one blocked row, preserving its history and verified checkpoint. Never invoke this
        in an unattended batch to hide errors or replay an uncertain write. Take the exact
        expected_updated_at from work_list_seed_items to reject concurrent changes.
        """
        session = session_for(WRITE_SCOPE)
        owner = owner_for(session, write=True)
        item = seed_work.retry_summary(owner, item_id, expected_updated_at)
        if not confirmed_reviewed or not reason.strip() or len(reason) > 2000:
            raise ValueError("explicit_checkpoint_review_required")
        if ctx is None:
            return {"requeued": False, "error_code": "seed_retry_approval_unavailable"}
        try:
            with anyio.fail_after(settings.PLUGIN_APPROVAL_TIMEOUT_SEC):
                consent = await ctx.elicit(
                    f"'{item['detail']['seed']['product_name']}'의 저장된 Record/Draft를 확인하고 "
                    f"한 번 재개할까요? 사유: {reason}",
                    RetryConsent,
                )
            if consent.action != "accept" or consent.data.decision != "retry":
                return {"requeued": False, "error_code": "seed_retry_user_declined"}
        except (
            MCPError,
            NoBackChannelError,
            TimeoutError,
            ValueError,
            RuntimeError,
            AttributeError,
        ):
            return {"requeued": False, "error_code": "seed_retry_approval_unavailable"}
        return seed_work.retry(owner, item_id, expected_updated_at, True, reason)

"""Document consent and revision-safe publication. The model cannot supply approval evidence."""

from __future__ import annotations

import secrets
import time
from typing import Literal

import anyio
from mcp.shared.exceptions import MCPError, NoBackChannelError
from pydantic import BaseModel

from app.core.async_io import run_sync
from app.core.config import settings
from app.integrations.mediawiki.errors import WikiApiError, WikiPermissionError
from app.integrations.mediawiki.urls import edit_url
from app.plugin import automation, draft_management, drafts, publication_store, store
from app.plugin.principal import DraftPrincipal
from app.plugin.request_log import note


class PublishConsent(BaseModel):
    decision: Literal["publish", "cancel"]


def result(
    draft: dict,
    outcome: str,
    *,
    error_code: str | None = None,
    approval_channel: str | None = None,
    correlation_id: str | None = None,
    next_action: str | None = None,
    **extra,
) -> dict:
    return {
        "published": outcome == "published",
        "draft_id": draft["draft_id"],
        "outcome": outcome,
        "decision": "allow" if outcome == "published" else outcome,
        "error_code": error_code,
        "approval_channel": approval_channel,
        "correlation_id": correlation_id,
        "recoverable": outcome != "published",
        "next_action": next_action,
        **extra,
    }


def capabilities(ctx) -> dict:
    support = channel = None
    if ctx is not None:
        try:
            session = ctx.request_context.session
            channel = session.can_send_request
            declared = session.client_capabilities
            if declared is not None:
                elicitation = declared.elicitation
                if elicitation is None:
                    support = False
                else:
                    payload = (
                        elicitation.model_dump(exclude_none=True)
                        if hasattr(elicitation, "model_dump")
                        else elicitation
                    )
                    support = not payload or "form" in payload
        except (AttributeError, ValueError, RuntimeError):
            pass
    return {"elicitation_form": support, "backchannel": channel}


def fallback(draft: dict, principal: DraftPrincipal, correlation_id: str, reason: str) -> dict:
    if settings.PLUGIN_WEB_APPROVAL_ENABLED:
        request = publication_store.issue_request(draft, principal, "web", correlation_id)
        publication_store.set_state(
            draft["draft_id"], "approval_required", correlation_id=correlation_id
        )
        return result(
            draft,
            "approval_required",
            approval_channel="web",
            correlation_id=correlation_id,
            next_action="open_approval_url",
            approval_request_id=request["approval_id"],
            approval_url=draft_management.management_url(draft["draft_id"], request["approval_id"]),
            approval_fallback_reason=reason,
            edit_url=edit_url(draft["page_title"]),
        )
    publication_store.set_state(
        draft["draft_id"], "approval_unavailable", correlation_id=correlation_id, error_code=reason
    )
    return result(
        draft,
        "approval_unavailable",
        error_code="approval_unavailable",
        correlation_id=correlation_id,
        next_action="open_wiki_editor",
        approval_failure_reason=reason,
        wikitext=draft["wikitext"],
        edit_url=edit_url(draft["page_title"]),
    )


async def obtain_approval(
    draft: dict, principal: DraftPrincipal, ctx, *, host_action=False
) -> tuple[dict | None, dict | None]:
    from app.collection.seed_work import is_seed_draft

    seed_draft = await run_sync(is_seed_draft, draft)
    if host_action:
        # Only the submit_product write tool sets this internal flag. Its mode is
        # visible to the host's permission UI; never expose an approved Boolean.
        request = await run_sync(
            publication_store.issue_request, draft, principal, "host_action", secrets.token_hex(8)
        )
        return await run_sync(
            publication_store.decide, request["approval_id"], draft, principal, True
        ), None
    if existing := await run_sync(publication_store.approved_request, draft, principal):
        if seed_draft and existing["channel"] == "preapproval":
            pass
        elif existing["channel"] != "automation_policy" or await run_sync(
            automation.authorized_draft, draft, principal
        ):
            return existing, None
    correlation_id = secrets.token_hex(8)
    if await run_sync(automation.authorized_draft, draft, principal):
        request = await run_sync(
            publication_store.issue_request, draft, principal, "automation_policy", correlation_id
        )
        note(
            "automation_edit_authorized",
            draft_id=draft["draft_id"],
            account_id=principal.account_id,
            page_title=draft["page_title"],
            correlation_id=correlation_id,
        )
        return await run_sync(
            publication_store.decide, request["approval_id"], draft, principal, True
        ), None
    capability = capabilities(ctx)
    note("publish_approval_capabilities", correlation_id=correlation_id, **capability)
    failure = "approval_context_unavailable"
    if (
        ctx is not None
        and capability["elicitation_form"] is not False
        and capability["backchannel"] is not False
    ):
        request = await run_sync(
            publication_store.issue_request, draft, principal, "mcp_elicitation", correlation_id
        )
        if capability["backchannel"] is True and capability["elicitation_form"] is True:
            await run_sync(
                publication_store.set_state,
                draft["draft_id"],
                "awaiting_approval",
                correlation_id=correlation_id,
            )
        try:
            with anyio.fail_after(settings.PLUGIN_APPROVAL_TIMEOUT_SEC):
                response = await ctx.elicit(
                    f"'{draft['page_title']}' 초안을 게시할까요? "
                    f"({'새 문서' if draft['mode'] == 'new' else '기존 문서 수정'}, hash {draft['content_hash'][:12]})",
                    PublishConsent,
                )
            if (
                response.action in {"decline", "cancel"}
                or response.action == "accept"
                and response.data.decision == "cancel"
            ):
                await run_sync(
                    publication_store.decide, request["approval_id"], draft, principal, False
                )
                return None, result(
                    draft,
                    "user_rejected",
                    error_code="user_declined",
                    approval_channel="mcp_elicitation",
                    correlation_id=correlation_id,
                    next_action="request approval again only if the user asks",
                )
            if response.action != "accept" or response.data.decision != "publish":
                raise ValueError("invalid approval response")
            return await run_sync(
                publication_store.decide, request["approval_id"], draft, principal, True
            ), None
        except NoBackChannelError as exc:
            failure = "no_backchannel"
            note(
                "publish_elicit_failed",
                correlation_id=correlation_id,
                error_type=type(exc).__name__,
                error_code=failure,
            )
        except TimeoutError as exc:
            failure = "approval_timeout"
            note(
                "publish_elicit_failed",
                correlation_id=correlation_id,
                error_type=type(exc).__name__,
                error_code=failure,
            )
        except MCPError as exc:
            failure = "elicitation_unsupported" if exc.code == -32601 else "approval_protocol_error"
            note(
                "publish_elicit_failed",
                correlation_id=correlation_id,
                error_type=type(exc).__name__,
                error_code=failure,
                error_location="elicitation/create",
                approval_channel="mcp_elicitation",
            )
        except (ValueError, RuntimeError, AttributeError) as exc:
            failure = "approval_protocol_error"
            note(
                "publish_elicit_failed",
                correlation_id=correlation_id,
                error_type=type(exc).__name__,
                error_code=failure,
            )
        await run_sync(publication_store.unavailable, request["approval_id"], failure)
    elif capability["backchannel"] is False:
        failure = "no_backchannel"
    elif capability["elicitation_form"] is False:
        failure = "elicitation_unsupported"
    # Generic scheduled grants never authorize publication of the draft-only seed queue.
    # Preserve bounded, user-created scheduled NEW-page preapproval. Never covers edits.
    if draft["mode"] == "new" and settings.WORK_MODE == "publish" and not seed_draft:
        preapproval = await run_sync(
            store.consume_preapproval, draft["owner"], source="publish:new", namespace=0, count=1
        )
        if preapproval:
            request = await run_sync(
                publication_store.issue_request, draft, principal, "preapproval", correlation_id
            )
            return await run_sync(
                publication_store.decide, request["approval_id"], draft, principal, True
            ), None
    return None, await run_sync(fallback, draft, principal, correlation_id, failure)


def blocked(draft: dict, ready: dict, correlation_id: str | None = None) -> dict:
    code = ready["error_code"] or "validation_failed"
    outcome = "stale_draft" if ready["stale"] else "failed"
    state = "stale" if ready["stale"] else "failed"
    publication_store.set_state(
        draft["draft_id"], state, correlation_id=correlation_id, error_code=code
    )
    return result(
        draft,
        outcome,
        error_code=code,
        correlation_id=correlation_id,
        next_action=ready["next_action"],
        reason=ready["stale_reason"],
        validation_errors=ready["validation_errors"],
        review_items=ready["review_items"],
        management_url=draft_management.management_url(draft["draft_id"]),
    )


async def publish(
    principal: DraftPrincipal,
    draft_id: str,
    expected_hash: str,
    wiki_cookies: dict,
    edit_summary: str = "ChatGPT 문서 게시",
    ctx=None,
    *,
    host_action=False,
) -> dict:
    try:
        return await _publish(
            principal,
            draft_id,
            expected_hash,
            wiki_cookies,
            edit_summary,
            ctx,
            host_action=host_action,
        )
    except publication_store.PublicationAdvanced:
        # Another request may consume approval after our first lookup. Read the durable
        # result; never request a second approval or downgrade that publisher's state.
        draft = await run_sync(draft_management.require_draft, principal, draft_id)
        if (
            expected_hash.strip() != draft["content_hash"]
            or drafts.content_hash(draft["wikitext"]) != draft["content_hash"]
        ):
            return result(draft, "failed", error_code="hash_mismatch", next_action="get_wiki_draft")
        if previous := await run_sync(drafts.reconcile, draft, wiki_cookies=wiki_cookies):
            return result(
                draft, "published", **previous, published_revision_id=previous["revision_id"]
            )
        return result(draft, "publishing", next_action="get_wiki_draft")


async def _publish(
    principal: DraftPrincipal,
    draft_id: str,
    expected_hash: str,
    wiki_cookies: dict,
    edit_summary: str = "ChatGPT 문서 게시",
    ctx=None,
    *,
    host_action=False,
) -> dict:
    draft = await run_sync(draft_management.require_draft, principal, draft_id)
    # Hash validation must precede even ledger recovery; an arbitrary hash is never accepted.
    if (
        expected_hash.strip() != draft["content_hash"]
        or drafts.content_hash(draft["wikitext"]) != draft["content_hash"]
    ):
        return result(draft, "failed", error_code="hash_mismatch", next_action="get_wiki_draft")
    await run_sync(publication_store.bind_owner, principal, draft["owner"])
    if previous := await run_sync(drafts.reconcile, draft, wiki_cookies=wiki_cookies):
        return result(
            draft,
            "published",
            **previous,
            published_revision_id=previous["revision_id"],
            next_action=None,
        )
    attempt = await run_sync(publication_store.active_attempt, draft_id, principal)
    if attempt:
        try:
            recovered = await run_sync(
                drafts.reconcile, draft, wiki_cookies=wiki_cookies, attempt=attempt
            )
        except WikiApiError:
            return result(
                draft, "failed", error_code="wiki_unavailable", next_action="get_wiki_draft"
            )
        if recovered:
            return result(
                draft,
                "published",
                **recovered,
                approval_channel=attempt["approval_channel"],
                correlation_id=attempt["correlation_id"],
                published_revision_id=recovered["revision_id"],
            )
        if (
            attempt["status"] == "publishing"
            and attempt["submitted_at"] < time.time() - settings.PLUGIN_PUBLISH_LEASE_SEC
        ):
            await run_sync(publication_store.expire_claim, attempt)
            attempt = await run_sync(publication_store.active_attempt, draft_id, principal)
        if attempt["status"] != "uncertain":
            return result(
                draft,
                "publishing",
                approval_channel=attempt["approval_channel"],
                correlation_id=attempt["correlation_id"],
                next_action="get_wiki_draft",
            )
        ready = await run_sync(
            draft_management.readiness, draft, principal, wiki_cookies, expected_hash
        )
        if not ready["ready"]:
            return await run_sync(blocked, draft, ready, attempt["correlation_id"])
        if not await run_sync(publication_store.retry_uncertain, attempt):
            approval, response = await obtain_approval(
                draft, principal, ctx, host_action=host_action
            )
            if response:
                return response
            if not await run_sync(publication_store.retry_uncertain, attempt, approval):
                return result(
                    draft,
                    "publishing",
                    error_code="publication_unconfirmed",
                    correlation_id=attempt["correlation_id"],
                    next_action="get_wiki_draft",
                    management_url=draft_management.management_url(draft_id),
                )
        attempt = await run_sync(publication_store.active_attempt, draft_id, principal)
    else:
        ready = await run_sync(
            draft_management.readiness, draft, principal, wiki_cookies, expected_hash
        )
        if not ready["ready"]:
            return await run_sync(blocked, draft, ready)
        approval, response = await obtain_approval(draft, principal, ctx, host_action=host_action)
        if response:
            return response
        # Consent can wait for a human; repeat revision, Record and validation checks afterward.
        ready = await run_sync(
            draft_management.readiness, draft, principal, wiki_cookies, expected_hash
        )
        if not ready["ready"]:
            return await run_sync(blocked, draft, ready, approval["correlation_id"])
        try:
            attempt, created = await run_sync(publication_store.claim, draft, principal, approval)
        except ValueError as exc:
            return result(
                draft, "approval_required", error_code=str(exc), next_action="publish_wiki_draft"
            )
        if not created:
            return result(
                draft,
                "publishing",
                approval_channel=attempt["approval_channel"],
                correlation_id=attempt["correlation_id"],
                next_action="get_wiki_draft",
            )
    ready = await run_sync(
        draft_management.readiness, draft, principal, wiki_cookies, expected_hash
    )
    if attempt["approval_channel"] == "automation_policy" and not await run_sync(
        automation.authorized_draft, draft, principal
    ):
        await run_sync(publication_store.fail, attempt, "automation_authorization_revoked", False)
        return result(
            draft,
            "approval_required",
            error_code="automation_authorization_revoked",
            next_action="publish_wiki_draft",
        )
    if not ready["ready"]:
        await run_sync(
            publication_store.fail, attempt, ready["error_code"] or "validation_failed", False
        )
        return await run_sync(blocked, draft, ready, attempt["correlation_id"])
    from app.plugin.photo_acquisition import note_direct

    try:
        await run_sync(
            note_direct,
            principal.username,
            draft["page_title"],
            "",
            [],
            account_id=principal.account_id,
            wiki_id=principal.wiki_id,
        )
    except Exception as exc:
        await run_sync(publication_store.fail, attempt, "photo_tracking_unavailable", False)
        return result(
            draft,
            "failed",
            error_code="photo_tracking_unavailable",
            correlation_id=attempt["correlation_id"],
            detail=type(exc).__name__,
            next_action="retry publish_wiki_draft",
        )
    note(
        "publish_api_started",
        draft_id=draft_id,
        correlation_id=attempt["correlation_id"],
        approval_channel=attempt["approval_channel"],
        api_called=True,
    )
    try:
        published = await run_sync(
            drafts.publish,
            draft,
            approval_source=attempt["approval_channel"],
            summary=edit_summary.strip() or "ChatGPT 문서 게시",
            wiki_cookies=wiki_cookies,
            wiki_username=principal.username,
            attempt=attempt,
        )
    except WikiPermissionError:
        await run_sync(publication_store.fail, attempt, "permission_denied", False)
        return result(
            draft,
            "permission_denied",
            error_code="permission_denied",
            correlation_id=attempt["correlation_id"],
            next_action="check wiki permissions",
        )
    except Exception as exc:
        code = exc.code if isinstance(exc, WikiApiError) and exc.code else "publication_unconfirmed"
        stale = code in {"articleexists", "editconflict", "pagedeleted", "missingtitle"}
        uncertain = (
            not isinstance(exc, WikiApiError) or exc.transient or code == "publication_unconfirmed"
        )
        await run_sync(publication_store.fail, attempt, code, uncertain)
        note(
            "publish_api_failed",
            draft_id=draft_id,
            correlation_id=attempt["correlation_id"],
            error_code=code,
            error_type=type(exc).__name__,
            api_called=True,
            revision_obtained=False,
        )
        if stale:
            await run_sync(
                publication_store.set_state,
                draft_id,
                "stale",
                correlation_id=attempt["correlation_id"],
                error_code=code,
            )
        return result(
            draft,
            "stale_draft" if stale else "failed",
            error_code=code,
            correlation_id=attempt["correlation_id"],
            next_action="get_wiki_draft",
        )
    note(
        "publish_confirmed",
        draft_id=draft_id,
        correlation_id=attempt["correlation_id"],
        api_called=True,
        revision_obtained=True,
        revision_id=published["revision_id"],
    )
    return result(
        draft,
        "published",
        **published,
        approval_channel=attempt["approval_channel"],
        correlation_id=attempt["correlation_id"],
        published_revision_id=published["revision_id"],
    )


def web_decision(
    principal: DraftPrincipal,
    draft_id: str,
    expected_hash: str,
    wiki_cookies: dict,
    decision: Literal["approve", "reject"],
    approval_request_id: str = "",
) -> dict:
    draft = draft_management.require_draft(principal, draft_id)
    if expected_hash != draft["content_hash"]:
        raise ValueError("hash_mismatch")
    ready = draft_management.readiness(draft, principal, wiki_cookies, expected_hash)
    if not ready["ready"] or ready.get("already_published"):
        raise ValueError(ready["error_code"] or "published_draft_immutable")
    request = (
        publication_store.request_for(approval_request_id, principal)
        if approval_request_id
        else None
    )
    if approval_request_id and not request:
        raise ValueError("approval_request_not_found")
    if request and request["channel"] != "web":
        raise ValueError("approval_channel_conflict")
    request = request or publication_store.issue_request(
        draft, principal, "web", secrets.token_hex(8)
    )
    row = publication_store.decide(request["approval_id"], draft, principal, decision == "approve")
    note(
        "web_document_decision",
        correlation_id=row["correlation_id"],
        draft_id=draft_id,
        approval_channel="web",
        decision=decision,
    )
    return {
        "draft_id": draft_id,
        "published": False,
        "approval_status": row["status"],
        "approval_channel": "web",
        "expires_at": row["expires_at"],
        "next_action": "publish_wiki_draft" if decision == "approve" else None,
    }

"""Document consent and revision-safe publication. The model cannot supply approval evidence."""

from __future__ import annotations

import secrets
import time
from typing import Literal, cast

from app.core.async_io import run_sync
from app.core.config import settings
from app.core.errors import AppError
from app.core.principal import DraftPrincipal
from app.core.request_context import note
from app.drafts import automation
from app.drafts import management as draft_management
from app.drafts import service as drafts
from app.integrations.mediawiki.errors import WikiApiError, WikiPermissionError
from app.integrations.mediawiki.urls import edit_url
from app.publication import approvals as publication_store
from app.publication import attempts as publication_attempts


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
    draft: dict, principal: DraftPrincipal
) -> tuple[dict | None, dict | None]:
    if existing := await run_sync(publication_store.approved_request, draft, principal):
        if existing["channel"] != "automation_policy" or await run_sync(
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
    # Consent comes from the web workspace; the server never asks inside a tool call.
    return None, await run_sync(
        fallback, draft, principal, correlation_id, "approval_context_unavailable"
    )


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
) -> dict:
    try:
        return await _publish(principal, draft_id, expected_hash, wiki_cookies, edit_summary)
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


async def _settled_elsewhere(draft: dict, wiki_cookies: dict, attempt: dict) -> dict:
    """Our attempt stopped being active: another request finished or failed it. Report what the
    ledger or the wiki proves now, else that the outcome is unconfirmed. Never write here.
    """
    try:
        done = await run_sync(drafts.reconcile, draft, wiki_cookies=wiki_cookies, attempt=attempt)
    except WikiApiError:
        done = None
    if done:
        return result(
            draft,
            "published",
            **done,
            approval_channel=attempt["approval_channel"],
            correlation_id=attempt["correlation_id"],
            published_revision_id=done["revision_id"],
        )
    return _unconfirmed(draft, attempt)


def _unconfirmed(draft: dict, attempt: dict) -> dict:
    return result(
        draft,
        "publishing",
        error_code="publication_unconfirmed",
        correlation_id=attempt["correlation_id"],
        next_action="get_wiki_draft",
        management_url=draft_management.management_url(draft["draft_id"]),
    )


async def _publish(
    principal: DraftPrincipal,
    draft_id: str,
    expected_hash: str,
    wiki_cookies: dict,
    edit_summary: str = "ChatGPT 문서 게시",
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
    attempt = await run_sync(publication_attempts.active_attempt, draft_id, principal)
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
            await run_sync(publication_attempts.expire_claim, attempt)
            latest = await run_sync(publication_attempts.active_attempt, draft_id, principal)
            if not latest or latest["status"] == "confirmed":
                return await _settled_elsewhere(draft, wiki_cookies, attempt)
            attempt = latest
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
        if not await run_sync(publication_attempts.retry_uncertain, attempt):
            approval, response = await obtain_approval(draft, principal)
            if response:
                return response
            if not await run_sync(publication_attempts.retry_uncertain, attempt, approval):
                return _unconfirmed(draft, attempt)
        latest = await run_sync(publication_attempts.active_attempt, draft_id, principal)
        if not latest or latest["status"] != "publishing":
            return await _settled_elsewhere(draft, wiki_cookies, attempt)
        attempt = latest
    else:
        ready = await run_sync(
            draft_management.readiness, draft, principal, wiki_cookies, expected_hash
        )
        if not ready["ready"]:
            return await run_sync(blocked, draft, ready)
        approval, response = await obtain_approval(draft, principal)
        if response:
            return response
        # Repeat revision, Record and validation checks right before claiming the write.
        ready = await run_sync(
            draft_management.readiness, draft, principal, wiki_cookies, expected_hash
        )
        if not ready["ready"]:
            return await run_sync(blocked, draft, ready, cast(dict, approval)["correlation_id"])
        try:
            attempt, created = await run_sync(
                publication_attempts.claim, draft, principal, approval
            )
        except ValueError as exc:
            return result(
                draft, "approval_required", error_code=str(exc), next_action="get_wiki_draft"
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
        await run_sync(
            publication_attempts.fail, attempt, "automation_authorization_revoked", False
        )
        return result(
            draft,
            "approval_required",
            error_code="automation_authorization_revoked",
            next_action="get_wiki_draft",
        )
    if not ready["ready"]:
        await run_sync(
            publication_attempts.fail, attempt, ready["error_code"] or "validation_failed", False
        )
        return await run_sync(blocked, draft, ready, attempt["correlation_id"])
    from app.images.jobs import note_direct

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
        await run_sync(publication_attempts.fail, attempt, "photo_tracking_unavailable", False)
        return result(
            draft,
            "failed",
            error_code="photo_tracking_unavailable",
            correlation_id=attempt["correlation_id"],
            detail=type(exc).__name__,
            next_action="open management_url to retry publication",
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
        await run_sync(publication_attempts.fail, attempt, "permission_denied", False)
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
        await run_sync(publication_attempts.fail, attempt, code, uncertain)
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
        raise AppError("hash_mismatch")
    ready = draft_management.readiness(draft, principal, wiki_cookies, expected_hash)
    if not ready["ready"] or ready.get("already_published"):
        raise ValueError(ready["error_code"] or "published_draft_immutable")
    request = (
        publication_store.request_for(approval_request_id, principal)
        if approval_request_id
        else None
    )
    if approval_request_id and not request:
        raise AppError("approval_request_not_found")
    if request and request["channel"] != "web":
        raise AppError("approval_channel_conflict")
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
        "next_action": "get_wiki_draft" if decision == "approve" else None,
    }

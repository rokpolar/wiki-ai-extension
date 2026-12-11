"""Interactive articles: prepare, validate without storage, ask in chat, then publish."""

import json
import time
from types import SimpleNamespace

import anyio
import mwclient.errors
import mwparserfromhell
import requests
from mcp.shared.exceptions import MCPError, NoBackChannelError
from pydantic import BaseModel

import app.drafts.store as draft_store
import app.images.acquisition as photo_acquisition
import app.storage.requests as requests_store
from app.core.async_io import run_sync
from app.core.config import settings
from app.core.errors import AppError
from app.core.hashing import content_hash
from app.core.timeutil import utc_date, utc_iso
from app.core.titles import same_title, title_key
from app.core.versions import WEB_DOCUMENT_CONTRACT_VERSION
from app.dataset.photo_outcomes import record_published_result
from app.documents import candidates
from app.documents import store as ledger
from app.documents.compact import validation_summary
from app.drafts import management as draft_management
from app.drafts import publish as publication
from app.drafts import service as drafts
from app.images.jobs import record_intent, selection_for_hash
from app.integrations.mediawiki.errors import (
    WikiApiError,
    WikiPermissionError,
    WikiUnavailableError,
)
from app.integrations.mediawiki.native import preview
from app.integrations.mediawiki.revisions import find_published_revision, get_page_snapshot
from app.policy.editorial import policy_document
from app.products import page_identity
from app.products.revision_boxes import classify_boxes
from app.products.schema import schema_document
from app.products.search import find_product_pages
from app.products.wiki_inputs import required_title
from app.publication import engine as publication_engine
from app.wikitext import render_check
from app.wikitext.infobox import params_of

WORKFLOW_STATES = {
    "ready": "ready",
    "needs_user_input": "awaiting_user",
    "needs_revision": "needs_revision",
}
REQUIRED_TOOLS = [
    "prepare_document",
    "validate_document",
    "submit_document",
    "get_document_submission",
]


_SEARCH_ERRORS = (
    WikiApiError,
    WikiUnavailableError,
    mwclient.errors.MwClientError,
    requests.RequestException,
    OSError,
    ValueError,
)


def _existing_product_page(title, snapshot, product):
    """Return (other page, warning) for a new title that may name an existing product."""
    product = product if isinstance(product, dict) else {}
    if snapshot.exists or not product.get("manufacturer") or not product.get("model"):
        return None, None
    name = page_identity.full_name(product, with_manufacturer=False)
    try:
        found = find_product_pages(product_name=name, manufacturer=str(product["manufacturer"]))
    except _SEARCH_ERRORS:
        return None, "duplicate_check_incomplete"
    exact = found.get("exact_match")
    if exact and not same_title(exact["page_title"], title):
        return exact["page_title"], None
    if found.get("match_status") == "ambiguous":
        return found["probable_matches"][0]["page_title"], None
    return None, None if found.get("search_complete") else "duplicate_check_incomplete"


EDIT_POLICIES = ("preserve", "replace")


def edit_policy_of(prepared):
    """Preparations stored before edit_policy existed always preserved existing content."""
    return (prepared or {}).get("edit_policy") or "preserve"


def prepare(
    principal,
    cookies,
    title,
    run_key,
    publication_intent,
    *,
    product=None,
    edit_policy="preserve",
):
    title = required_title(title)
    if not run_key.strip() or len(run_key) > 160:
        raise AppError("run_key_required")
    if publication_intent not in {"publish", "draft"}:
        raise AppError("explicit_execution_intent_required")
    if edit_policy not in EDIT_POLICIES:
        raise AppError("invalid_edit_policy")
    snapshot = get_page_snapshot(title, wiki_cookies=cookies)
    candidates.mainspace(snapshot, title)
    warning = None
    if not ledger.has_preparation(principal, run_key, snapshot.page_title):
        existing, warning = _existing_product_page(title, snapshot, product)
        if existing:
            return dict(
                prepared=False,
                published=False,
                outcome="review",
                error_code="existing_page_title_differs",
                page_title=title,
                existing_page_title=existing,
                next_action="Confirm the product, then prepare the existing page title.",
            )
    payload = dict(
        preparation_id=requests_store.new_id("doc"),
        owner=principal.username,
        **principal.profile(),
        page_title=snapshot.page_title,
        run_key=run_key,
        publication_intent=publication_intent,
        product=product,
        edit_policy=edit_policy,
        page_mode="edit" if snapshot.exists else "new",
        base_revision_id=snapshot.revision_id,
        existing_wikitext=snapshot.wikitext,
        evidence_date=utc_date(),
        contract_version=WEB_DOCUMENT_CONTRACT_VERSION,
    )

    job_id = photo_acquisition.open_for_document(principal, snapshot, product or {})
    payload["image_job_id"] = job_id
    payload = ledger.save_preparation(principal, payload)
    if not payload.get("image_job_id"):
        payload = ledger.attach_image_job(principal, payload["preparation_id"], job_id)
    image_job = photo_acquisition.prepare_probe(
        payload["image_job_id"], snapshot, product if isinstance(product, dict) else {}
    )
    result = dict(
        payload,
        prepared=True,
        published=False,
        workflow=dict(
            required_tools=REQUIRED_TOOLS,
            default_question_channel="conversation",
            steps=[
                "research_and_write",
                "acquire_representative_image",
                "validate_document",
                "resolve_questions_and_revalidate",
                "submit_document",
                "get_document_submission",
                "get_document_run",
            ],
            completion_requires=["main_namespace", "actual_revision_id", "page_title", "url"],
        ),
        policy=policy_document(),
    )
    if product and product.get("category"):
        result["schema"] = schema_document(product["category"])
    if isinstance(product, dict) and product.get("manufacturer") and product.get("model"):
        result["expected_infobox_name"] = page_identity.full_name(product)
    result["image_acquisition"] = image_job
    if warning:
        result["warnings"] = [warning]
    return result


def validate(
    principal,
    cookies,
    title,
    wikitext,
    *,
    preparation_id="",
    base_revision_id=None,
    product=None,
    sources=None,
    conflicts=None,
    answers=None,
    render_preview=True,
    pin_snapshots=False,
):
    if answers and not preparation_id:
        raise AppError("preparation_required_for_answers")
    prepared = None
    if preparation_id:
        prepared = (
            ledger.record_answers(principal, preparation_id, answers)
            if answers
            else ledger.preparation(principal, preparation_id)
        )
    if prepared:
        if title and not same_title(title, prepared["page_title"]):
            raise AppError("preparation_target_conflict")
        if product is not None and product != prepared["product"]:
            raise AppError("preparation_product_conflict")
        title, product = prepared["page_title"], prepared["product"]
        base_revision_id = prepared["base_revision_id"]
    title = required_title(title)
    snapshot = get_page_snapshot(title, wiki_cookies=cookies)
    candidates.mainspace(snapshot, title)
    if snapshot.revision_id != base_revision_id:
        return dict(
            outcome="needs_revision",
            workflow_state="needs_revision",
            decision_required=False,
            ready=False,
            published=False,
            saved=False,
            error_code="wiki_revision_conflict",
            preparation_id=preparation_id or None,
            current_revision_id=snapshot.revision_id,
            next_action="Read current article and prepare with a new run_key; retain the same task context.",
        )

    image_selection = (
        selection_for_hash(prepared.get("image_job_id"))
        if prepared and prepared.get("image_job_id")
        else None
    )
    result = candidates.validate(
        title,
        wikitext,
        snapshot,
        product=product,
        sources=sources,
        conflicts=conflicts,
        evidence_date=prepared.get("evidence_date") if prepared else None,
        image_selection=image_selection,
        owner=principal.username,
        title_decision=_title_decision(prepared),
        edit_policy=edit_policy_of(prepared),
        snapshot_pins=(ledger.latest_validation(preparation_id) or {}).get("snapshots")
        if pin_snapshots and prepared
        else None,
    )
    result.update(
        preparation_id=preparation_id or None,
        contract_version=WEB_DOCUMENT_CONTRACT_VERSION,
        account_id=principal.account_id,
        wiki_id=principal.wiki_id,
        next_action="submit_document"
        if result["ready"] and prepared
        else "ask the returned questions in this conversation, then revise and validate_document"
        if result["questions"]
        else "revise and validate_document"
        if not result["ready"]
        else "review_only; do not save without a writing request",
    )
    resume = dict(
        preparation_id=preparation_id or None,
        run_key=prepared["run_key"] if prepared else None,
        candidate_hash=result["candidate_hash"],
        base_revision_id=base_revision_id,
    )
    for question in result["questions"]:
        question["resume"] = resume
    result.update(
        workflow_state=WORKFLOW_STATES[result["outcome"]],
        decision_required=bool(result["questions"]),
    )
    if result["questions"]:
        result.update(
            blocking_issue=result["questions"][0]["code"],
            question_channel="conversation",
            required_action="ask_user_in_conversation",
            resume=resume,
        )
    if prepared:
        ledger.record_questions(
            principal,
            preparation_id,
            result["questions"],
            result["candidate_hash"],
            base_revision_id,
        )
    if render_preview:
        result["preview"] = preview(title, result["wikitext"], cookies, snapshot.revision_id)
        _attach_render_check(result)
    if prepared:
        ledger.record_validation(principal, preparation_id, validation_summary(result, utc_iso()))
    return result


def _title_decision(prepared):
    for entry in ((prepared or {}).get("question_state") or {}).values():
        if entry.get("code") == "target_identity_conflict" and entry.get("answer"):
            return entry["answer"]["effect"]
    return ""


def with_pending_questions(principal, result, run_key=""):
    """Every later response repeats unanswered questions, so skipping one does not lose it."""
    key = run_key or (result.get("resume") or {}).get("run_key") or result.get("run_key")
    if key:
        pending = ledger.open_questions(principal, key)
        if pending:
            result["unresolved_questions"] = pending
    return result


def _document_status(state, questions):
    if state == "published":
        return "published"
    statuses = {entry["status"] for entry in questions}
    if ledger.QUESTION_DECLINED in statuses:
        return "user_declined"
    if ledger.QUESTION_OPEN in statuses:
        return "awaiting_user"
    if ledger.QUESTION_REDIRECTED in statuses:
        return "needs_new_target"
    if state in {"pending", "publishing", "uncertain"}:
        return "in_progress"
    if state in {"failed", "draft_saved"}:
        return state
    return "needs_revision"


def run_status(principal, run_key):
    """Per-document state of one run. Only a stored revision counts as published."""
    if not run_key.strip():
        raise AppError("run_key_required")
    newest = {}
    for payload in ledger.run_payloads(principal, run_key):
        latest = ledger.latest_submission(payload["preparation_id"])
        result = json.loads(latest["result_json"]) if latest and latest["result_json"] else {}
        questions = [
            entry
            for entry in (payload.get("question_state") or {}).values()
            if entry["status"] != "resolved"
        ]
        checked = ledger.latest_validation(payload["preparation_id"]) or {}
        newest[title_key(payload["page_title"])] = dict(
            page_title=payload["page_title"],
            preparation_id=payload["preparation_id"],
            status=_document_status(latest["state"] if latest else "", questions),
            revision_id=result.get("revision_id"),
            url=result.get("url"),
            # The latest validation of this document, if any: ready, the errors left, and the
            # applicable rows still empty. None means it was never validated in this run.
            last_validation=checked or None,
            missing=checked.get("coverage") if checked else None,
            questions=[
                {k: entry.get(k) for k in ("issue_id", "code", "question", "status")}
                for entry in questions
            ],
        )
    documents = list(newest.values())
    counts: dict[str, int] = {}
    for item in documents:
        counts[item["status"]] = counts.get(item["status"], 0) + 1
    return dict(
        run_key=run_key,
        documents=documents,
        counts=counts,
        complete=bool(documents) and set(counts) <= {"published", "draft_saved"},
        unresolved_questions=ledger.open_questions(principal, run_key),
    )


class QuestionAnswer(BaseModel):
    answer: str


async def questions(result, ctx=None, *, use_elicitation=False, principal=None):
    """Content decisions only. No approval, database transaction or publication lease."""
    if not result.get("questions"):
        return result
    capability = publication.capabilities(ctx)
    result.update(question_channel="conversation", elicitation_capabilities=capability)
    if not use_elicitation or capability != {"elicitation_form": True, "backchannel": True}:
        return result
    try:
        with anyio.fail_after(settings.PLUGIN_APPROVAL_TIMEOUT_SEC):
            answer = await ctx.elicit(
                "\n".join(
                    f"{q['issue_id']}: {q['question']}\n"
                    + "\n".join(f"{c['label']}: {c['impact']}" for c in q.get("choices", []))
                    for q in result["questions"]
                ),
                QuestionAnswer,
            )
        if answer.action != "accept":
            if principal and result.get("preparation_id"):
                ledger.decline_questions(
                    principal,
                    result["preparation_id"],
                    [q["issue_id"] for q in result["questions"]],
                    answer.action,
                )
            return dict(
                result,
                outcome="cancelled" if answer.action == "cancel" else "user_declined",
                workflow_state="user_declined",
                decision_required=False,
                elicitation_action=answer.action,
                next_action="Ask again only if the user requests continuation.",
            )
        # The model must revise the candidate and revalidate; a choice is not evidence or write consent.
        return dict(
            result,
            outcome="needs_revision",
            workflow_state="needs_revision",
            question_channel="elicitation",
            answers=dict(
                issue_ids=[q["issue_id"] for q in result["questions"]], answer=answer.data.answer
            ),
            next_action="Reflect the answers in the candidate and its evidence, then validate_document again.",
        )
    except (NoBackChannelError, MCPError, TimeoutError, ValueError) as exc:
        return dict(
            result,
            elicitation_error="timeout" if isinstance(exc, TimeoutError) else "unavailable",
            next_action="Ask the returned questions in this conversation.",
        )


def _attach_render_check(result):
    """Publishing does not render again, so this informs the reader and never blocks."""
    boxes = candidates.product_boxes(mwparserfromhell.parse(result["wikitext"]))
    if classify_boxes(boxes).has_revisions:
        checked = render_check.check_boxes(
            result["preview"],
            [(params_of(node)["버전"], params_of(node)) for node, _ in boxes],
        )
    else:
        checked = render_check.check(result["preview"], params_of(boxes[0][0]) if boxes else {})
    result["render_check"] = checked
    if checked["parse_warnings"] or checked["missing_values"]:
        result["warnings"].append(
            candidates.issue(
                "render_check_warning",
                "미리보기에서 파서 경고가 있거나 인포박스 값이 보이지 않습니다. 렌더링을 확인하세요.",
            )
        )


def read_submission(principal, preparation_id, key):
    ledger.preparation(principal, preparation_id)
    row = ledger.submission(preparation_id, key)
    if not row:
        return dict(
            outcome="not_submitted",
            published=False,
            preparation_id=preparation_id,
            idempotency_key=key,
        )
    result = json.loads(row["result_json"]) if row["result_json"] else {}
    return dict(
        result,
        outcome=result.get("outcome", row["state"]),
        preparation_id=preparation_id,
        idempotency_key=key,
        submission_id=row["submission_id"],
        published=row["state"] == "published",
        next_action=None
        if row["state"] in {"published", "draft_saved"}
        else "Ask the returned questions in this conversation, reflect the answers, validate_document, then submit changed input with a NEW key."
        if row["state"] == "needs_user_input"
        else "Revise and validate_document, then submit the changed candidate with a NEW key."
        if row["state"] == "needs_revision"
        else "Retry the SAME submit_document arguments to inspect/recover this attempt.",
    )


def _published(prepared, row, candidate, snapshot, *, already=False):
    candidates.mainspace(snapshot, prepared["page_title"])
    if (
        not snapshot.url
        or not snapshot.exists
        or content_hash(snapshot.wikitext) != candidate["content_hash"]
    ):
        raise WikiApiError(
            "게시 내용과 정식 URL을 확인하지 못했습니다.",
            code="publication_unconfirmed",
            transient=True,
        )
    result = dict(
        outcome="published",
        published=True,
        saved=True,
        already=already,
        page_title=snapshot.page_title,
        url=snapshot.url,
        page_id=snapshot.page_id,
        namespace=snapshot.namespace,
        revision_id=snapshot.revision_id,
        published_revision_id=snapshot.revision_id,
        preparation_id=prepared["preparation_id"],
        submission_id=row["submission_id"],
        idempotency_key=row["request_key"],
        product_id=candidate.get("product_id"),
        content_hash=candidate["content_hash"],
        candidate_hash=candidate["candidate_hash"],
        receipt=dict(
            account_id=prepared["account_id"],
            wiki_id=prepared["wiki_id"],
            publication_intent=prepared["publication_intent"],
            page_title=snapshot.page_title,
            revision_id=snapshot.revision_id,
            url=snapshot.url,
            request_hash=row["fingerprint"],
            content_hash=candidate["content_hash"],
            contract_version=WEB_DOCUMENT_CONTRACT_VERSION,
        ),
    )
    try:
        record_published_result(
            SimpleNamespace(
                username=prepared["owner"],
                account_id=prepared["account_id"],
                wiki_id=prepared["wiki_id"],
            ),
            prepared,
            snapshot,
            candidate,
        )
    except Exception as exc:
        result["photo_tracking_error"] = type(exc).__name__
    return ledger.confirm(prepared, row, candidate, snapshot, result)


def _reconcile(prepared, row, candidate, attempt, cookies):
    snapshot = find_published_revision(
        dict(
            candidate,
            subject_id=row["submission_id"],
            mode=prepared["page_mode"],
            page_title=prepared["page_title"],
            base_revision_id=prepared["base_revision_id"],
        ),
        attempt,
        wiki_cookies=cookies,
    )
    return _published(prepared, row, candidate, snapshot, already=True) if snapshot else None


def _save_explicit_draft(principal, cookies, prepared, row, candidate, sources):
    draft = draft_store.save_draft(
        dict(
            owner=principal.username,
            page_title=prepared["page_title"],
            mode=prepared["page_mode"],
            template_name=None,
            wikitext=candidate["wikitext"],
            content_hash=candidate["content_hash"],
            base_revision_id=prepared["base_revision_id"],
            policy_version=candidate["policy_version"],
            schema_version=candidate["schema_version"],
            validation=dict(ok=True, errors=[], warnings=candidate["warnings"], review_items=[]),
            refs=dict(sources=sources, images=[], related=[], edit_policy=edit_policy_of(prepared)),
        ),
        idempotency_key=row["submission_id"],
    )
    result = dict(
        outcome="draft_saved",
        published=False,
        saved=True,
        draft_id=draft["draft_id"],
        page_title=prepared["page_title"],
        content_hash=candidate["content_hash"],
        preparation_id=prepared["preparation_id"],
        idempotency_key=row["request_key"],
        visibility="private",
        storage_backend="sqlite",
        management_url=draft_management.management_url(draft["draft_id"]),
    )
    result["preview"] = drafts.preview(draft, wiki_cookies=cookies)
    return ledger.finish(row, result, "draft_saved")


async def _recover_attempt(prepared, row, cached_candidate, attempt, cookies):
    """Settle an earlier write attempt first: its result, or a reason to wait. None means the
    attempt is past its lease and the submission may continue.
    """
    try:
        recovered = await run_sync(_reconcile, prepared, row, cached_candidate, attempt, cookies)
    except WikiApiError:
        return dict(
            outcome="uncertain",
            published=False,
            submission_id=row["submission_id"],
            error_code="wiki_unavailable",
            next_action="Retry this same submission; do not create another candidate.",
        )
    if recovered:
        return recovered
    wait = (
        settings.PLUGIN_PUBLISH_LEASE_SEC
        if row["state"] == "publishing"
        else settings.PLUGIN_PUBLISH_RETRY_GRACE_SEC
    )
    if row["updated_at"] > time.time() - wait:
        return dict(
            outcome=row["state"],
            published=False,
            submission_id=row["submission_id"],
            next_action="Retry the SAME submission after its lease/grace period.",
        )
    return None


async def submit(
    principal,
    cookies,
    preparation_id,
    mode,
    key,
    wikitext,
    expected_candidate_hash,
    *,
    sources=None,
    conflicts=None,
    answers=None,
):
    prepared = await run_sync(ledger.preparation, principal, preparation_id)
    if mode != prepared["publication_intent"]:
        raise AppError("immutable_execution_contract")
    if not key.strip() or len(key) > 160 or not expected_candidate_hash:
        raise AppError("idempotency_key_and_validated_candidate_hash_required")
    inputs = dict(
        mode=mode,
        wikitext=wikitext,
        expected_candidate_hash=expected_candidate_hash,
        sources=sources or [],
        conflicts=conflicts or [],
        answers=answers or [],
    )
    row = await run_sync(ledger.register, prepared, key, inputs)
    if row["state"] not in {"pending", "publishing", "uncertain"}:
        return dict(json.loads(row["result_json"]), already=True)
    attempt = json.loads(row["attempt_json"]) if row["attempt_json"] else None
    cached_candidate = json.loads(row["payload_json"]).get("_candidate")
    if attempt:
        recovered = await _recover_attempt(prepared, row, cached_candidate, attempt, cookies)
        if recovered:
            return recovered
    candidate = await run_sync(
        validate,
        principal,
        cookies,
        "",
        wikitext,
        preparation_id=preparation_id,
        sources=sources,
        conflicts=conflicts,
        answers=answers,
        render_preview=False,
        pin_snapshots=True,
    )
    if not candidate["ready"]:
        if attempt:
            # An unconfirmed prior write remains unresolved even if the target changed.
            return dict(
                candidate,
                outcome="uncertain",
                error_code="previous_submission_unresolved",
                submission_id=row["submission_id"],
            )
        return await run_sync(ledger.finish, row, candidate, candidate["outcome"])
    if candidate["candidate_hash"] != expected_candidate_hash:
        result = dict(
            outcome="needs_revision",
            ready=False,
            published=False,
            error_code="candidate_changed_since_validation",
            next_action="validate_document with the exact candidate, then submit with a new key.",
        )
        if attempt:
            return dict(result, outcome="uncertain", error_code="previous_submission_unresolved")
        return await run_sync(ledger.finish, row, result, "needs_revision")

    await run_sync(record_intent, principal, prepared, row["submission_id"], candidate)
    if mode == "draft":
        return await run_sync(
            _save_explicit_draft, principal, cookies, prepared, row, candidate, sources or []
        )
    if attempt:
        if candidate["content_hash"] != cached_candidate["content_hash"]:
            return dict(
                outcome="uncertain", published=False, error_code="previous_submission_unresolved"
            )
        attempt = await run_sync(ledger.retry, prepared, row)
    else:
        attempt = await run_sync(ledger.claim, prepared, row, candidate, principal)
    if not attempt:
        return await run_sync(read_submission, principal, preparation_id, key)
    row["state"] = "publishing"
    row["attempt_json"] = json.dumps(attempt)
    try:
        return await run_sync(
            publication_engine.write_candidate,
            dict(
                candidate,
                page_title=prepared["page_title"],
                mode=prepared["page_mode"],
                base_revision_id=prepared["base_revision_id"],
            ),
            attempt,
            summary="ChatGPT 문서 게시",
            cookies=cookies,
            username=principal.username,
            confirm=lambda snapshot: _published(prepared, row, candidate, snapshot),
            reconcile=lambda: _reconcile(prepared, row, candidate, attempt, cookies),
            verify=lambda snapshot: candidates.mainspace(snapshot, prepared["page_title"]),
        )
    except WikiPermissionError:
        return await run_sync(
            ledger.finish,
            row,
            dict(outcome="permission_denied", published=False, error_code="permission_denied"),
            "failed",
        )
    except Exception as exc:
        code = exc.code if isinstance(exc, WikiApiError) and exc.code else "publication_unconfirmed"
        definite = (
            isinstance(exc, WikiApiError)
            and not exc.transient
            and code != "publication_unconfirmed"
        )
        result = dict(
            outcome="failed" if definite else "uncertain",
            published=False,
            error_code=code,
            submission_id=row["submission_id"],
            preparation_id=preparation_id,
            idempotency_key=key,
            next_action="Recover the SAME submission before changing the candidate.",
        )
        return await run_sync(ledger.finish, row, result, "failed" if definite else "uncertain")

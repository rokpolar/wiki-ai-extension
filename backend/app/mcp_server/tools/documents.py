"""ChatGPT Web article writing, separate from frozen automation contracts."""

import sqlite3
from typing import Literal

import app.images.acquisition as photo_acquisition
import app.images.judgment as photo_judgment
import app.images.upload as photo_upload
from app.core.async_io import run_sync
from app.core.errors import ApiError, AppError, error_result
from app.core.versions import WEB_DOCUMENT_CONTRACT_VERSION
from app.documents import pipeline
from app.documents.compact import compact_preparation, compact_validation
from app.integrations.mediawiki.errors import WikiApiError
from app.mcp_server import context
from app.mcp_server.auth.provider import WRITE_SCOPE

# Wiki errors whose code tells the caller what to do instead of a generic outage.
PASSTHROUGH_WIKI_CODES = frozenset({"incomplete_revision"})


def failure(exc):
    if isinstance(exc, AppError) and exc.message_ko is not None:
        return error_result(exc, outcome="needs_revision")
    if isinstance(exc, PermissionError):
        return error_result(context._permission_error_code(), outcome="permission_denied")
    if isinstance(exc, (ValueError, KeyError, TypeError)):
        return error_result(
            exc,
            outcome="needs_revision",
            next_action="Correct the input or ask a concrete question in this conversation; never fall back to a draft.",
        )
    if isinstance(exc, WikiApiError) and exc.code in PASSTHROUGH_WIKI_CODES:
        return error_result(
            exc.code,
            next_action="Read the page again with get_wiki_page; do not write until its text is readable.",
        )
    return error_result(
        exc.code.lower()
        if isinstance(exc, ApiError)
        else "wiki_unavailable"
        if isinstance(exc, WikiApiError)
        else "storage_error"
    )


def probe(mcp, principal, tool, mode):
    return dict(
        callable=True,
        capability_probe=True,
        tool=tool,
        account_id=principal.account_id,
        wiki_id=principal.wiki_id,
        mode=mode,
        contract_version=WEB_DOCUMENT_CONTRACT_VERSION,
        tool_contract_hash=context._runtime_diagnostics(mcp)["tool_contract_hash"],
        saved=False,
        published=False,
    )


ERRORS = (
    PermissionError,
    ValueError,
    KeyError,
    TypeError,
    ApiError,
    WikiApiError,
    sqlite3.Error,
)


def register_tools(mcp):
    @mcp.tool(title="Prepare an interactive article", annotations=context.PREPARE_DOCUMENT)
    def prepare_document(
        page_title: str,
        run_key: str,
        publication_intent: Literal["publish", "draft"],
        product: dict | None = None,
        capability_probe: bool = False,
        edit_policy: Literal["preserve", "replace"] = "preserve",
        compact: bool = False,
    ) -> dict:
        """Start Web article writing in main namespace (0), without creating a Draft or Work item.

        In an ordinary Web conversation, '문서를 생성/작성/수정해줘' means publication_intent=publish;
        no extra 'publish/공개' word is required. Explicit '초안만/게시하지 마' means draft.
        Do NOT call for review, summary, source sharing, code changes or prompt-writing requests.
        Resolve unclear targets/model ranges in the current conversation before preparing each article.
        product={category,manufacturer,model,hardware_revision?,variant?} identifies a product;
        omit it for general articles. For a model with several named hardware revisions give the
        model alone and write one infobox per revision (same 이름/제조사, own 버전) in one page.
        Recognized product infoboxes still require product validation.
        Intent, account/wiki and target remain fixed on resume. Reuse run_key for exact preparation retries;
        a revision conflict needs a new run_key after reading/reconciling the latest article.
        Draft requests store private versions in SQLite and return their web management URL.
        Publish requests use an internal submission ledger and do not create a review draft.
        capability_probe checks actual callability with empty title/run_key and performs no storage.
        edit_policy=preserve (default) keeps existing section headings, references, categories and files.
        Use edit_policy=replace ONLY when the user asked to delete parts of the article or rewrite it;
        validate_document then lists the removed sections so you can tell the user what goes away.
        compact=true leaves out the editorial policy (policy_version stays) and the record JSON
        Schema, keeping the category's fields and infobox_research; use it after the first
        document of a run. Call get_editorial_policy if policy_version changes.
        """
        try:
            session = context._session(WRITE_SCOPE)
            principal = context._draft_principal(session)
            if capability_probe:
                return probe(mcp, principal, "prepare_document", publication_intent)
            prepared = pipeline.prepare(
                principal,
                session.wiki_cookies,
                page_title,
                run_key,
                publication_intent,
                product=product,
                edit_policy=edit_policy,
            )
            if compact and prepared.get("prepared"):
                prepared = compact_preparation(prepared)
            return pipeline.with_pending_questions(principal, prepared, run_key)
        except ERRORS as exc:
            return failure(exc)

    @mcp.tool(title="Acquire a representative image", annotations=context.WRITE_EXTERNAL_IMAGE)
    def acquire_representative_image(
        preparation_id: str,
        sources: list[dict] | None = None,
        capability_probe: bool = False,
    ) -> dict:
        """Continue image search from URLs the caller opened (official product pages, press kits,
        retailers, reviews, or Wikimedia Commons).

        sources=[{url, kind: official_page|official_media|commons_external}]. The server fetches each
        URL, extracts product photos, validates image bytes/resolution, and returns candidate_ids
        shared with register_external_image and upload_image_candidate. This tool never uploads.
        Pick the best candidate_id (or show candidate URLs to the user if unsure) and upload with
        upload_image_candidate before validate_document.
        """

        try:
            session = context._session(WRITE_SCOPE)
            principal = context._draft_principal(session)
            if capability_probe:
                return probe(mcp, principal, "acquire_representative_image", "publish")
            prepared = pipeline.ledger.preparation(principal, preparation_id)
            identity = photo_judgment.identity_from(
                prepared.get("product") or {}, prepared["page_title"]
            )
            if isinstance(prepared.get("product"), dict):
                identity["manufacturer"] = str(prepared["product"].get("manufacturer") or "")
            if not prepared.get("image_job_id"):
                raise AppError("image_job_not_found")
            return photo_acquisition.acquire(
                prepared["image_job_id"],
                sources or [],
                fetcher=photo_acquisition.default_html_fetcher,
                identity=identity,
                file_lookup=photo_upload.default_file_lookup,
            )
        except ERRORS as exc:
            return failure(exc)

    @mcp.tool(title="Validate an unsaved article", annotations=context.READ_EXTERNAL)
    async def validate_document(
        page_title: str,
        wikitext: str,
        preparation_id: str = "",
        base_revision_id: int | None = None,
        product: dict | None = None,
        sources: list[dict] | None = None,
        conflicts: list[dict] | None = None,
        answers: list[dict] | None = None,
        use_elicitation: bool = False,
        capability_probe: bool = False,
        mode: Literal["publish", "draft"] = "publish",
        compact: bool = False,
        ctx: context.Context | None = None,
    ) -> dict:
        """Render/compare and validate the candidate WITHOUT saving its text, Record, Draft or Work state.

        When a server-verified image is selected, the returned wikitext and candidate_hash include that
        filename in an empty photo field. This tool does not upload or store the article.

        Web writing must validate here before submit_document. For review-only omit preparation_id;
        supply the current base_revision_id for an existing page (None for a new page). No save follows.
        Input is the complete candidate wikitext, including its infobox. No separate Product Record.
        sources=[{source_id,kind,url?,evidence?,targets?,locator?,read_status?,applies_to?}];
        for web sources, source_id, kind and url are enough (targets defaults to ["document"],
        locator defaults to "본문 근거", read_status defaults to "client_reported"). Targets can be
        document, body, section:<heading>, infobox:<parameter>, or infobox:<parameter>@<버전>
        (for multi-revision infobox pages; set applies_to.hardware_revision). Prose sections without
        explicit source links emit a non-blocking warning instead of blocking publication.
        A page with several infoboxes of one model, each with its own 버전, is one record: specs every
        infobox states identically are common, the rest belong to that revision only. An edit
        that changes no infobox keeps the page's record, and a source it adds for a row backs only
        that row; an edit that changes any infobox reads every row again: cite each row
        (infobox:<parameter>@<버전> for one revision), since no row keeps the sources it had.
        Trusted USER-SUPPLIED DATA uses kind=user_provided, actual supplied evidence, no invented URL.
        A user's narrative choice uses user_decision and never proves a product specification or rights.
        Researched sources use their actual kind/URL, observed or client_reported read_status and excerpt.
        Preserve failed reads; they cannot be supporting evidence. The server does not independently
        verify source semantics. Product units, model/version/configuration/SKU checks still apply.
        conflicts use existing {field,source_ids,details,severity:core|optional,alternatives?} format.
        coverage lists applicable core and recommended infobox rows still empty (what the audit
        would report); research them before submitting, never blocking.
        ready means validation only, NEVER publication. Fix needs_revision automatically when possible.
        needs_user_input means workflow_state=awaiting_user: not done, not failed, not skipped.
        Show the questions, choices and impacts in THIS conversation and wait for the user's explicit
        answer. Do not choose for the user. You may work on other documents meanwhile, but the question
        stays open and later responses repeat it in unresolved_questions until it is answered.
        After the answer pass answers=[{issue_id,effect,answer?}] with the SAME preparation_id,
        reflect it in the candidate and validate again; submit only on ready=true.
        A choice is never product evidence, image rights or write approval.
        Open question state is kept on the preparation; the article text is not.
        use_elicitation is optional for content questions, only used with declared form/backchannel support;
        unsupported/timeout falls back to conversation. Decline/cancel is not success or publication.
        Missing photos/optional specs/style warnings do not require approval or block the document.
        compact=true leaves out the rendered preview HTML and the unified diff (diff_summary counts
        the changed lines); errors, questions, warnings, coverage, render_check, removed_sections,
        the hashes and the wikitext to submit stay. The latest validation's summary is kept on the
        preparation for get_document_run.
        """
        try:
            session = await run_sync(context._session)
            principal = await run_sync(context._draft_principal, session)
            if capability_probe:
                return probe(mcp, principal, "validate_document", mode)
            result = await run_sync(
                pipeline.validate,
                principal,
                session.wiki_cookies,
                page_title,
                wikitext,
                preparation_id=preparation_id,
                base_revision_id=base_revision_id,
                product=product,
                sources=sources,
                conflicts=conflicts,
                answers=answers,
            )
            result = await pipeline.questions(
                result, ctx, use_elicitation=use_elicitation, principal=principal
            )
            if compact:
                result = compact_validation(result)
            return await run_sync(pipeline.with_pending_questions, principal, result)
        except ERRORS as exc:
            return failure(exc)

    @mcp.tool(title="Submit an interactive article", annotations=context.WRITE_PUBLISH)
    async def submit_document(
        preparation_id: str,
        mode: Literal["publish", "draft"],
        idempotency_key: str,
        wikitext: str,
        expected_candidate_hash: str,
        sources: list[dict] | None = None,
        conflicts: list[dict] | None = None,
        answers: list[dict] | None = None,
        capability_probe: bool = False,
    ) -> dict:
        """Revalidate then publish a Web article, or save ONLY an explicitly requested draft.

        Use the wikitext and candidate_hash returned by validate_document. A changed image filename or
        verification digest requires validate_document again. This tool does not add or replace a photo
        on an already validated candidate. A valid candidate with no image is still published and keeps
        a photo backfill task. Use the original evidence sent to validate_document and its candidate_hash.
        mode must match prepare_document's fixed intent. The host applies write confirmation;
        no confirmed flag or content-question answer grants permission. OAuth/account/wiki,
        sources, images, identity and current revision checks are mandatory.
        mode=publish never creates a review Draft, 초안: page or awaiting_approval item.
        On questions/failures remain in the conversation; do not silently submit mode=draft.
        Same payload retries MUST reuse preparation_id and idempotency_key. A changed candidate needs
        revalidation and a new key under the same preparation. If an old write is uncertain, first
        recover that SAME submission, never submit a new candidate or use compatibility direct writes.
        Only outcome=published with actual main-namespace title, URL and positive revision is completion.
        draft_saved/ready/data_saved/HTTP success is NOT published. Report each requested document separately.
        Host denial/cancellation may prevent this tool from running; never claim the server saw it.
        """
        try:
            session = await run_sync(
                context._session if capability_probe else context._write_session,
                *([WRITE_SCOPE] if capability_probe else []),
            )
            principal = await run_sync(context._draft_principal, session)
            if capability_probe:
                return probe(mcp, principal, "submit_document", mode)
            result = await pipeline.submit(
                principal,
                session.wiki_cookies,
                preparation_id,
                mode,
                idempotency_key,
                wikitext,
                expected_candidate_hash,
                sources=sources,
                conflicts=conflicts,
                answers=answers,
            )
            prepared = await run_sync(pipeline.ledger.preparation, principal, preparation_id)
            return await run_sync(
                pipeline.with_pending_questions, principal, result, prepared["run_key"]
            )
        except ERRORS as exc:
            return failure(exc)

    @mcp.tool(title="Read an interactive run's status", annotations=context.READ_ONLY)
    def get_document_run(run_key: str) -> dict:
        """Read every document of one run_key before reporting that work is finished.

        Each document is published, draft_saved, awaiting_user, user_declined, needs_new_target,
        needs_revision, in_progress or failed. complete=true only when all are published or
        draft_saved. Report awaiting_user documents and unresolved_questions; never drop them.
        Each document also has last_validation (its latest validate_document: ready, outcome,
        the errors left, open question count, warning codes, checked_at) and missing (the
        applicable core and recommended rows still empty then), or null if never validated.
        missing says which rows are empty, not whether you researched them.
        """
        try:
            session = context._session()
            principal = context._draft_principal(session)
            return pipeline.run_status(principal, run_key)
        except ERRORS as exc:
            return failure(exc)

    @mcp.tool(title="Read an interactive submission receipt", annotations=context.READ_ONLY)
    def get_document_submission(
        preparation_id: str,
        idempotency_key: str,
        capability_probe: bool = False,
        mode: Literal["publish", "draft"] = "publish",
    ) -> dict:
        """Read the same account/wiki's stored submission, without another wiki write.

        Verify published, actual title/URL/revision. pending/publishing/uncertain are not completion;
        recover with the exact original submit_document inputs/key. A missing receipt does not prove
        an earlier different submission failed. Do not create a new candidate while a write is uncertain.
        """
        try:
            session = context._session()
            principal = context._draft_principal(session)
            if capability_probe:
                return probe(mcp, principal, "get_document_submission", mode)
            return pipeline.read_submission(principal, preparation_id, idempotency_key)
        except ERRORS as exc:
            return failure(exc)

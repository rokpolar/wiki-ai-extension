"""automation tools."""

from __future__ import annotations

from typing import Literal

from app.plugin import tools as adapter


def register_tools(mcp):
    @mcp.tool(title="Prepare one product", annotations=adapter.PREPARE_PRODUCT)
    def prepare_product(
        category: str,
        manufacturer: str,
        model: str,
        run_key: str,
        wiki_title: str = "",
        item_id: str = "",
        run_id: str = "",
        include_contract: bool = False,
        publication_intent: Literal["", "draft", "publish"] = "",
        draft_backend: Literal["legacy", "mediawiki"] = "legacy",
        capability_probe: bool = False,
    ) -> dict:
        """Prepare one explicit product: account, contract, duplicate search, current page and checkpoints.

        Ordinary Web article requests use prepare_document and its unsaved validation flow instead.

        Prefer this over separate profile/policy/schema/matching/queue calls. Reuse run_key
        across this invocation; the policy and category schema are returned once per run.
        include_contract=true recovers a lost contract response. Existing queue workers may
        pass item_id/run_id together. The server claims only this product and renews its lease.
        Research every applicable schema infobox_research target, including optional specs;
        follow up gaps with model-specific sources before submit_product. Unknowns stay empty.
        publication_intent persists the authorized collection mode per run_key.
        Reusing that run with a conflicting mode is rejected. No wiki write here.
        draft_backend=legacy (default) stores private server drafts. Explicitly selecting
        mediawiki uses publicly readable shared 초안:<title> pages, even in draft mode.
        Choose mediawiki only when public collaborative drafts are intended.
        capability_probe=true checks this actual tool, auth and contract without saving,
        claiming products or writing to the wiki. Supply empty identity/run strings,
        the intended publication_intent and draft_backend for this probe.
        """
        try:
            session = adapter._session(adapter.WRITE_SCOPE)
            principal = adapter._draft_principal(session)
            if capability_probe:
                return adapter._capability_probe(
                    mcp, "prepare_product", principal, publication_intent, draft_backend
                )
            return adapter.product_pipeline.prepare(
                principal,
                session.wiki_cookies,
                category,
                manufacturer,
                model,
                run_key,
                wiki_title=wiki_title,
                item_id=item_id,
                run_id=run_id,
                include_contract=include_contract,
                publication_intent=publication_intent,
                draft_backend=draft_backend,
            )
        except (ValueError, adapter.work_queue.QueueError) as exc:
            return {"prepared": False, "outcome": "review", "error_code": str(exc)}
        except PermissionError:
            return {
                "prepared": False,
                "outcome": "permission_denied",
                "error_code": adapter._permission_error_code(),
            }
        except (adapter.WikiApiError, adapter.ApiError, adapter.sqlite3.Error) as exc:
            return {
                "prepared": False,
                "outcome": "blocked",
                "error_code": exc.code.lower()
                if isinstance(exc, adapter.ApiError)
                else "wiki_unavailable"
                if isinstance(exc, adapter.WikiApiError)
                else "storage_error",
            }

    @mcp.tool(title="Submit a product draft or publication", annotations=adapter.WRITE_PUBLISH)
    async def submit_product(
        preparation_id: str,
        mode: Literal["draft", "publish"],
        idempotency_key: str,
        record: dict | None = None,
        body_wikitext: str = "",
        full_wikitext: str = "",
        draft_id: str = "",
        source_review: list[dict] | None = None,
        reviews: list[dict] | None = None,
        related: list[dict] | None = None,
        representative_image_filename: str = "",
        capability_probe: bool = False,
        draft_backend: Literal["legacy", "mediawiki"] = "legacy",
    ) -> dict:
        """Save Record/Draft, Preview, validate, optionally publish, and complete Work in one call.

        Use mode=publish only for an explicit user request to write AND publish; mode=draft
        for draft-only requests. Ordinary Web '문서를 생성/수정해줘' requests do not use this
        contract; they use prepare_document/validate_document/submit_document.
        Host write confirmation applies; no extra server consent or
        preapproval. Each retry must retain preparation_id/idempotency_key and identical inputs.
        For new pages provide record and body_wikitext. Existing-page content submissions require
        full_wikitext preserving untouched content; body_wikitext alone is rejected.
        A preparation with draft_backend=mediawiki writes a publicly readable shared 초안:<title>
        page even in mode=draft. The default legacy backend keeps drafts private on the server.
        representative_image_filename accepts a verified wiki filename;
        failed image verification never blocks the document. To publish a saved checkpoint provide only draft_id and review evidence.
        source_review/reviews are optional audit notes; omission never blocks completion.
        SFF eligibility is not evaluated. Legacy sff_fit metadata is ignored.
        A model-specific source read by a supported browser/MCP tool is client-reviewed evidence even
        if server fetch failed; do not mark that successful alternate read as read_status=failed.
        Nonblocking warnings pass. Auth, identity, missing core sources, official conflicts and
        revision conflicts block publication. Only published=true with a positive revision proves
        publication; in_progress/uncertain must recover the same submission, never a new draft.
        capability_probe=true checks callability without saving or publishing; pass empty
        preparation_id/idempotency_key and the intended mode/draft_backend. The backend
        argument is used only for probes; normal submissions use the prepared backend.
        """
        try:
            session = (
                await adapter.run_sync(adapter._session, adapter.WRITE_SCOPE)
                if capability_probe
                else await adapter.run_sync(adapter._write_session)
            )
            principal = await adapter.run_sync(adapter._draft_principal, session)
            if capability_probe:
                return adapter._capability_probe(
                    mcp, "submit_product", principal, mode, draft_backend
                )
            return await adapter.product_pipeline.submit(
                principal,
                session.wiki_cookies,
                preparation_id,
                mode,
                idempotency_key=idempotency_key,
                record=record,
                body_wikitext=body_wikitext,
                full_wikitext=full_wikitext,
                draft_id=draft_id,
                source_review=source_review,
                reviews=reviews,
                related=related,
                representative_image_filename=representative_image_filename,
            )
        except (ValueError, adapter.work_queue.QueueError) as exc:
            return {
                "outcome": "review",
                "error_code": str(exc),
                "preparation_id": preparation_id,
                "next_action": "prepare_product with the same run_key to inspect checkpoints",
            }
        except PermissionError:
            return {
                "published": False,
                "outcome": "permission_denied",
                "error_code": adapter._permission_error_code(),
                "preparation_id": preparation_id,
            }
        except (adapter.WikiApiError, adapter.ApiError, adapter.sqlite3.Error) as exc:
            return {
                "published": False,
                "outcome": "blocked",
                "error_code": exc.code.lower()
                if isinstance(exc, adapter.ApiError)
                else "wiki_unavailable"
                if isinstance(exc, adapter.WikiApiError)
                else "storage_error",
                "preparation_id": preparation_id,
            }

    @mcp.tool(title="Read a product submission checkpoint", annotations=adapter.READ_ONLY)
    def get_product_submission(
        preparation_id: str,
        idempotency_key: str,
        capability_probe: bool = False,
        mode: Literal["draft", "publish"] = "draft",
        draft_backend: Literal["legacy", "mediawiki"] = "legacy",
    ) -> dict:
        """Read the stored result of the SAME submission after an uncertain delivery.

        Owner/account scoped; never submits, renews a lease or creates a draft.
        A missing result is not proof that a remote wiki write did not occur.
        capability_probe=true reads identity/contract without looking up a submission;
        use empty preparation_id/idempotency_key and the intended mode/backend.
        """
        session = adapter._session()
        principal = adapter._draft_principal(session)
        if capability_probe:
            return adapter._capability_probe(
                mcp, "get_product_submission", principal, mode, draft_backend
            )
        return adapter.product_pipeline.submission_result(
            principal, preparation_id, idempotency_key
        )

    @mcp.tool(title="Read collected product data", annotations=adapter.READ_ONLY)
    def get_collection_dataset(product_ids: list[str], latest_only: bool = True) -> dict:
        """Read retained research, source-linked facts, prose, images and real outcomes.

        Owner scoped. At most 20 explicit product IDs. Research remains available when
        publication failed; captured research is not a claim of factual verification.
        """
        from app.collection import dataset

        session = adapter._session()
        if not 1 <= len(product_ids) <= 20:
            raise ValueError("one_to_twenty_product_ids_required")
        return dataset.export_rows(
            session.username, product_ids=product_ids, latest_only=latest_only
        )

    @mcp.tool(title="Read representative-photo backfill queue", annotations=adapter.READ_ONLY)
    def get_photo_backfill(
        limit: int = 20, offset: int = 0, include_image_jobs: bool = False
    ) -> dict:
        """Read missing-photo tasks for this connected account and wiki.

        By default preserve the legacy projection response. Set
        include_image_jobs=True to include current image_jobs tasks, such as SFX
        articles, and explicitly mark unbound legacy rows for migration review.
        A pending image job is never proof of reusable image rights.
        """
        from app.collection import dataset
        from app.plugin import photo_acquisition

        session = adapter._session()
        if not 1 <= limit <= 100 or offset < 0:
            raise ValueError("invalid_backfill_pagination")
        if include_image_jobs:
            principal = adapter._draft_principal(session)
            return photo_acquisition.list_missing_photo_tasks(
                session.username,
                principal.account_id,
                principal.wiki_id,
                limit=limit,
                offset=offset,
            )
        return {"items": dataset.photo_backfill(session.username, limit=limit, offset=offset)}

    @mcp.tool(title="Start a Work run", annotations=adapter.WRITE_NEW)
    def work_start_run(
        max_items: int = 3, run_key: str = "", product_keys: list[str] | None = None
    ) -> dict:
        """Lease a few queue items for this run (default and maximum: WORK_MAX_ITEMS_PER_RUN).

        Work clients must supply a unique run_key and normally max_items=1. Retrying that
        key returns the same run and never claims more products. Keep returned run_id for
        context, lease renewal, updates and completion. Read get_work_run_workflow first.
        For a specified product list, pass its returned product_keys to restrict the claim.
        Omitting run_key preserves the legacy queue client. WORK_MODE=draft forbids publishing.
        This leases gallery candidates only. Excel allowlists use work_start_seed_run.
        """
        session = adapter._session(adapter.WRITE_SCOPE)
        adapter._account_owner(session, write=True)
        names = sorted(mcp._tool_manager._tools)
        try:
            if product_keys is not None and (not run_key):
                raise adapter.work_queue.QueueError("제품 범위 지정에는 run_key가 필요합니다.")
            result = (
                adapter.work_service.start(session.username, run_key, max_items, product_keys)
                if run_key
                else {"items": adapter.work_queue.lease(session.username, max_items)}
            )
        except adapter.work_queue.QueueError as exc:
            return {"started": False, "error": str(exc)}
        return {
            "mode": adapter.settings.WORK_MODE,
            "editorial_policy_version": adapter.EDITORIAL_POLICY_VERSION,
            "product_schema_version": adapter.PRODUCT_SCHEMA_VERSION,
            "tool_schema_version": adapter.tool_schema_version(names),
            "work_contract_version": adapter.work_service.CONTRACT_VERSION,
            **result,
        }

    @mcp.tool(title="ChatGPT Work document workflow", annotations=adapter.READ_ONLY)
    def get_work_run_workflow() -> dict:
        """Read the optional Work batch contract. prepare_product already includes its contract.

        Use remote MCP tools directly in ChatGPT Work; no Firefox runner or local computer
        is required. Explicit publication uses submit_product with host write permission.
        """
        session = adapter._session()
        principal = adapter._draft_principal(session)
        from app.plugin.diagnostics import REQUIRED_AUTOMATION_TOOLS

        return {
            **adapter._runtime_diagnostics(mcp),
            "work_contract_version": adapter.work_service.CONTRACT_VERSION,
            "mode": adapter.settings.WORK_MODE,
            "automation_policy": adapter.automation.policy(principal),
            "profile": {"username": session.username, **principal.profile()},
            "max_items_per_run": adapter.settings.WORK_MAX_ITEMS_PER_RUN,
            "lease_seconds": adapter.settings.WORK_LEASE_SEC,
            "required_tools": REQUIRED_AUTOMATION_TOOLS,
            "preflight": "Once per host session call get_profile with the host's actual tool inventory, mode and draft_backend; then capability_probe=true on every required tool. Stop on mismatch or insufficient_scope; refresh definitions/reconnect. Never infer callability from this server list.",
            "steps": [
                "prepare_product for the explicit product; reuse run_key after a lost response",
                "research every applicable schema infobox_research target, follow up gaps, and write; reuse checkpoints",
                "submit_product(mode=publish) for an explicit publish request, otherwise mode=draft; ordinary Web writing uses prepare_document/validate_document/submit_document instead",
                "server saves, renews leases, advances states, verifies Preview, publishes and completes Work",
            ],
            "settled_states": sorted(adapter.work_service.SETTLED),
            "state_transitions": {
                state: sorted(targets) for state, targets in adapter.work_queue.TRANSITIONS.items()
            },
            "blocked_reasons": list(adapter.work_queue.BLOCK_REASONS),
        }

    @mcp.tool(title="Enqueue specified products for Work", annotations=adapter.WRITE_NEW)
    def work_enqueue_products(products: list[adapter.WorkProduct]) -> dict:
        """Enqueue only the user's explicit product list for this account; repeat imports keep progress.

        Use for a supplied seed list, never to expand the task to products discovered on the web.
        Returned product_key is the Product Record product_id to retain across checkpoints.
        """
        session = adapter._session(adapter.WRITE_SCOPE)
        adapter._account_owner(session)
        try:
            return adapter.work_service.import_products(
                session.username, [p.model_dump() for p in products]
            )
        except adapter.work_queue.QueueError as exc:
            return {"enqueued": False, "error": str(exc)}

    @mcp.tool(title="Read Work item checkpoints", annotations=adapter.READ_ONLY)
    def work_get_item(item_id: str, run_id: str) -> dict:
        """Read this account/run's item, linked draft, completion and publication attempt.

        Inspect this after interrupted/lost responses. An expired lease permits reading only;
        claim a new run before continuing. Never replay an uncertain publication as a new draft.
        """
        session = adapter._session()
        adapter._account_owner(session)
        try:
            return adapter.work_service.context(session.username, item_id, run_id)
        except adapter.work_queue.QueueError as exc:
            return {"error": str(exc)}

    @mcp.tool(title="Renew a Work item lease", annotations=adapter.WRITE_NEW)
    def work_renew_lease(item_id: str, run_id: str) -> dict:
        """Extend an unexpired lease held by this exact account and Work run. Never revives expired work."""
        session = adapter._session(adapter.WRITE_SCOPE)
        adapter._account_owner(session)
        try:
            return adapter.work_service.renew(session.username, item_id, run_id)
        except adapter.work_queue.QueueError as exc:
            return {"renewed": False, "error": str(exc)}

    @mcp.tool(title="Complete a Work item from stored evidence", annotations=adapter.WRITE_NEW)
    def work_complete_item(
        item_id: str,
        run_id: str,
        outcome: Literal["draft_reported", "published", "done"],
        draft_id: str = "",
        product_id: str = "",
    ) -> dict:
        """Settle draft_reported, published, or done using actual saved server records.

        draft_reported requires a current Record/Draft Preview completion and becomes
        awaiting_approval. published requires a matching confirmed wiki revision. done requires
        complete_product_draft(no_changes=true). Retrying the same completion is idempotent.
        """
        session = adapter._session(adapter.WRITE_SCOPE)
        adapter._account_owner(session)
        try:
            return adapter.work_service.finish(
                session.username, item_id, run_id, outcome, draft_id, product_id
            )
        except adapter.work_queue.QueueError as exc:
            return {"completed": False, "error": str(exc)}

    @mcp.tool(title="Update a Work item", annotations=adapter.WRITE_NEW)
    def work_update_item(
        item_id: str,
        state: adapter.WorkState,
        draft_id: str = "",
        blocked_reason: str = "",
        error: str = "",
        run_id: str = "",
    ) -> dict:
        """Move a leased item to its next state. published needs a real publication record.

        Drafts must belong to this account and match the Work product key. Published
        requires the same title/content hash and a confirmed positive revision ID.
        wiki: keys match the exact title, SKU keys require a bound Record snapshot,
        and ambiguous aliases must first be resolved to a concrete product key.
        Seed rows require work_complete_seed_item and cannot be changed with this tool.

        Pass run_id for Work runs. Attach draft_id immediately after saving. Successful Work
        completion uses work_complete_item, not this state tool.
        blocked_reason: oauth_expired, photo_approval_pending, tool_definition_mismatch,
        source_blocked, edit_conflict, manual_edit_detected, ambiguous_product, max_attempts.
        """
        session = adapter._session(adapter.WRITE_SCOPE)
        adapter._account_owner(session)
        try:
            return adapter.work_queue.transition(
                item_id.strip(),
                session.username,
                state.strip(),
                draft_id=draft_id.strip() or None,
                blocked_reason=blocked_reason.strip() or None,
                error=error,
                run_id=run_id,
            )
        except adapter.work_queue.QueueError as exc:
            allowed = adapter.work_service.allowed_next_states(session.username, item_id, run_id)
            return {"updated": False, "error": str(exc), "allowed_next_states": allowed}

    @mcp.tool(title="List Work items", annotations=adapter.READ_ONLY)
    def work_list_items(state: str = "", limit: int = 50) -> dict:
        """List gallery queue items, optionally by state. Seed rows use account-scoped work_list_seed_items."""
        session = adapter._session()
        return {
            "items": adapter.work_queue.list_items(
                state.strip() or None, adapter._clamp(limit, 1, 200), owner=session.username
            )
        }

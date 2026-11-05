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

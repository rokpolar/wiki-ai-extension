"""document tools."""

from __future__ import annotations

import json
from typing import Literal

from app.integrations.mediawiki.deletions import delete_page
from app.integrations.mediawiki.moves import move_page
from app.plugin import tools as adapter


def register_tools(mcp):
    @mcp.tool(title="Delete SFFWiki page", annotations=adapter.WRITE_REPLACE)
    async def delete_wiki_page(
        page_title: str,
        expected_page_id: int,
        base_revision_id: int,
        reason: str,
        dry_run: bool = True,
    ) -> dict:
        """Delete one explicitly user-selected main-namespace page, not its links.

        Code changes, review, a move request, duplicate detection and held products
        do not authorize deletion. Read get_wiki_page for the exact title, page_id
        and revision_id first. Default dry_run=true checks without deleting.
        dry_run=false requires an explicit user deletion request and host write
        protection, OAuth wiki:write and the connected MediaWiki user's delete right.
        A redirect is deleted by its own ID, never by following its destination.
        No files, talk pages, subpages, Product IDs, local Records, Drafts, Work
        items or publication receipts are deleted. MediaWiki archives the deleted
        page history; restoration needs a separate authorized undelete operation.
        Revision checks are preflight only: action=delete has no atomic baserevid.
        Only deleted=true AND verified=true confirms deletion with a positive log ID
        and missing title/page ID. delete_outcome_unknown means inspect the title,
        page ID and deletion log; never retry blindly or report no changes.
        """
        session = await adapter.run_sync(adapter._write_session)
        return await adapter.run_sync(
            delete_page,
            page_title,
            expected_page_id=expected_page_id,
            base_revision_id=base_revision_id,
            reason=reason,
            wiki_cookies=session.wiki_cookies,
            wiki_username=session.username,
            dry_run=dry_run,
        )

    @mcp.tool(title="Move SFFWiki page", annotations=adapter.WRITE_REPLACE)
    async def move_wiki_page(
        page_title: str,
        new_title: str,
        expected_page_id: int,
        base_revision_id: int,
        reason: str,
        dry_run: bool = True,
    ) -> dict:
        """Rename one main-namespace article only on an explicit user move request.

        Default dry_run=true checks without moving. Read get_wiki_page first and
        pass its page_id and revision_id. Use dry_run=false only for the authorized
        exact old/new titles; host write-action protection applies. Requires
        wiki:write and live MediaWiki edit/move rights for the connected account.
        Leaves an old-title redirect and preserves article text and page identity.
        Rejects existing destinations (including redirects) and redirect sources.
        Does not move talk pages/subpages or update local Product IDs, Records,
        Drafts, Work items or publication receipts. Re-prepare pending edits.
        Revision/target checks are preflight, not an atomic concurrent-edit lock:
        MediaWiki move has no baserevid parameter. Only moved=true AND verified=true
        confirms success. move_outcome_unknown means inspect both titles, page ID
        and move log; never retry blindly or claim the move failed without writes.
        """
        session = await adapter.run_sync(adapter._write_session)
        return await adapter.run_sync(
            move_page,
            page_title,
            new_title,
            expected_page_id=expected_page_id,
            base_revision_id=base_revision_id,
            reason=reason,
            wiki_cookies=session.wiki_cookies,
            wiki_username=session.username,
            dry_run=dry_run,
        )

    @mcp.tool(
        title="Create SFFWiki page",
        annotations=adapter.WRITE_NEW,
        meta={"openai/fileParams": ["representative_image"]},
    )
    async def create_wiki_page(
        page_title: str,
        template_name: str,
        fields: dict[str, str],
        body_wikitext: str,
        edit_summary: str = "ChatGPT 문서 생성",
        representative_image: adapter.ChatGPTFile | None = None,
        existing_image_filename: str = "",
        image_policy: Literal["optional", "required"] = "optional",
        ctx: adapter.Context | None = None,
    ) -> dict:
        """Compatibility direct creation from infobox fields and MediaWiki wikitext.

        Web article writing uses prepare_document, validate_document and submit_document.
        Prefer save_wiki_draft and publish_wiki_draft for document work. Use this only
        for an explicitly requested direct write, never to publish a saved Draft or
        bypass its consent. This path does not complete any Draft or Work checkpoint.

        This tool does not call any external LLM. ChatGPT should first inspect TemplateData,
        draft the content, and call this tool only when the user intends to save it.
        Existing pages are never overwritten by this tool.

        Image sources are separate:
        - representative_image: a ChatGPT attachment; host write-action protection applies.
        - existing_image_filename: a file already on the wiki (name only, no URL, no [[File:]]).
        - External URLs are not accepted here. Use register_external_image and
          upload_image_candidate, then pass the returned filename as existing_image_filename.

        image_policy=required saves the page only when a representative image is verified on
        the wiki. Image validation/upload failures remain separate from host confirmation.
        """
        session = await adapter.run_sync(adapter._write_session)
        title = adapter._required_title(page_title)
        template = adapter._allowed_template(template_name)
        return await adapter.direct_creation.create_direct_page(
            session=session,
            title=title,
            template=template,
            fields=fields,
            body_wikitext=body_wikitext,
            edit_summary=edit_summary,
            representative_image=representative_image,
            existing_image_filename=existing_image_filename,
            image_policy=image_policy,
            ctx=ctx,
            read_template=adapter.get_template_data,
            read_page=adapter.get_page_snapshot,
            write_page=adapter.create_page,
            validate_content=adapter.validate_draft,
            snapshot_result=adapter._snapshot_dict,
            verify_file=adapter.verify_wiki_file,
        )

    @mcp.tool(
        title="Upload SFFWiki images",
        annotations=adapter.WRITE_NEW,
        meta={"openai/fileParams": ["images"]},
    )
    async def upload_wiki_images(
        page_title: str, images: list[adapter.ChatGPTFile], ctx: adapter.Context | None = None
    ) -> dict:
        """Upload user-requested ChatGPT attachments and return each file's status.

        This tool uploads files only and does not edit article text. ChatGPT applies
        write-action confirmation according to app permissions. External URLs use
        register_external_image. The files list includes each image's status and error_code.
        """
        session = await adapter.run_sync(adapter._write_session)
        title = adapter._required_title(page_title)
        photo = adapter.photo_flow.decision("skip", correlation_id=None)
        if images:
            photo = await adapter.photo_flow.ask_photo_approval(
                ctx,
                owner=session.username,
                count=len(images),
                placement="요청한 이미지 파일을 위키에 업로드합니다.",
            )
        reports: list[dict] = []
        if photo["decision"] in adapter.photo_flow.ALLOWED:
            payloads, prepared = await adapter.run_sync(adapter._prepare_attachments, images)
            reports.extend(item for item in prepared if item["status"] == "failed")
            reports.extend(
                await adapter.run_sync(
                    lambda: adapter.photo_flow.verify_gallery_reports(
                        adapter.upload_gallery_reports(
                            payloads,
                            page_title=title,
                            task_id=adapter.UPLOAD_TASK_ID,
                            wiki_cookies=session.wiki_cookies,
                            wiki_username=session.username,
                        )
                    )
                )
            )
        filenames = [item["filename"] for item in reports if item.get("status") == "verified"]
        return {
            "page_title": title,
            "filenames": filenames,
            "files": reports,
            "uploaded": len(filenames),
            "photos_included": bool(filenames),
            "photo_decision": photo["decision"],
            "error_code": photo["error_code"],
            "correlation_id": photo.get("correlation_id"),
        }

    @mcp.tool(title="Register external image candidate", annotations=adapter.WRITE_EXTERNAL_IMAGE)
    def register_external_image(
        product_id: str,
        source_page_url: str,
        image_url: str,
        match_evidence: str,
        rights_holder: str,
        reuse_basis: str,
        acquisition_job_id: str = "",
        observed_image: dict | None = None,
        reuse_basis_type: Literal[
            "creative_commons",
            "public_domain",
            "manufacturer_media_kit",
            "explicit_permission",
            "user_owned",
            "unknown",
        ] = "unknown",
        license_name: str = "",
        license_url: str = "",
        attribution_text: str = "",
    ) -> dict:
        """Record a public image URL as a candidate and validate its bytes. Does not upload.

        The first six fields are required. match_evidence says why this image shows this exact product
        and revision. reuse_basis is a stated license or permission, not just "official site".
        Source attribution is not permission. Supply image-specific license/permission evidence.
        The server verifies it against the source page; unknown/NC rights remain needs_review.
        A user_owned claim in model arguments alone cannot verify an external image.
        acquisition_job_id links the candidate to an image task. observed_image is fetched structure
        for a server product-match judgment; its verified/match_status fields are ignored.
        """
        session = adapter._write_session()
        principal = adapter._draft_principal(session)
        return adapter.register_external_candidate(
            session.username,
            product_id=product_id,
            source_page_url=source_page_url,
            image_url=image_url,
            match_evidence=match_evidence,
            rights_holder=rights_holder,
            reuse_basis=reuse_basis,
            reuse_basis_type=reuse_basis_type,
            license_name=license_name,
            license_url=license_url,
            attribution_text=attribution_text,
            acquisition_job_id=acquisition_job_id,
            observed_image=observed_image,
            account_id=principal.account_id,
            wiki_id=principal.wiki_id,
        )

    @mcp.tool(
        title="Supply missing image rights information", annotations=adapter.WRITE_EXTERNAL_IMAGE
    )
    async def review_image_candidate_rights(
        candidate_id: str, ctx: adapter.Context | None = None
    ) -> dict:
        """Collect missing license/permission information from the user via optional elicitation.

        This is additional structured information, never upload confirmation. If the host
        lacks elicitation, re-register with published evidence or attach a user-owned image.
        A rights-verified candidate can upload without calling this tool.
        """
        session = await adapter.run_sync(adapter._write_session)
        candidate = await adapter.run_sync(
            adapter.store.get_image_candidate, candidate_id.strip(), session.username
        )
        if not candidate:
            raise ValueError("이미지 후보를 찾을 수 없습니다.")
        principal = await adapter.run_sync(adapter._draft_principal, session)
        if (candidate.get("account_id"), candidate.get("wiki_id")) != (
            principal.account_id,
            principal.wiki_id,
        ):
            raise PermissionError("image_migration_or_scope_review")
        if not candidate.get("sha256"):
            return {
                "candidate_id": candidate_id,
                "status": "failed",
                "error_code": candidate.get("error_code") or "invalid_image",
            }
        if candidate.get("rights_status") == "verified":
            return {
                "candidate_id": candidate_id,
                "status": candidate["status"],
                "rights_status": "verified",
            }
        if candidate.get("rights_status") == "rejected":
            return {
                "candidate_id": candidate_id,
                "status": "rights_review_required",
                "error_code": "rights_rejected",
            }
        if ctx is None:
            return {
                "candidate_id": candidate_id,
                "status": "rights_review_required",
                "error_code": "rights_information_unavailable",
            }
        try:
            details = await ctx.elicit(
                f"이미지의 라이선스/허가 근거를 입력하세요. 출처만으로는 허가되지 않습니다. {candidate['source_page_url']}",
                adapter.ImageRightsDetails,
            )
        except adapter.photo_flow._ELICIT_FAILURES:
            return {
                "candidate_id": candidate_id,
                "status": "rights_review_required",
                "error_code": "rights_information_unavailable",
            }
        if details.action != "accept":
            return {
                "candidate_id": candidate_id,
                "status": "rights_review_required",
                "error_code": "rights_review_required",
            }
        fields = details.data.model_dump()
        fields.pop("ownership_statement")
        merged = {**candidate, **fields}
        # A declaration is evidence to review, never copyright verification.
        rights = await adapter.run_sync(adapter.assess_rights, merged)
        status = (
            "validated"
            if candidate.get("sha256") and rights["rights_status"] == "verified"
            else "rights_review_required"
        )
        await adapter.run_sync(
            adapter.store.update_image_candidate,
            candidate_id,
            **fields,
            **rights,
            status=status,
            error_code=None if status == "validated" else "rights_review_required",
        )
        return {"candidate_id": candidate_id, "status": status, **rights}

    @mcp.tool(title="Review image use authorization", annotations=adapter.WRITE_EXTERNAL_IMAGE)
    async def review_image_use(
        candidate_id: str,
        decision: Literal["approved", "held", "rejected", "revoked"],
        reason: str,
        evidence: dict | None = None,
        job_id: str = "",
    ) -> dict:
        """Administrator-only, hash-bound image approval/revocation. document_id refers to an access-controlled private evidence document; never submit document text. Approval does not upload."""
        from app.plugin.image_authority import record_review

        session = await adapter.run_sync(adapter._write_session)
        principal = await adapter.run_sync(adapter._draft_principal, session)
        return await adapter.run_sync(
            record_review,
            session,
            principal,
            candidate_id,
            decision=decision,
            reason=reason,
            evidence=evidence,
            job_id=job_id,
        )

    @mcp.tool(title="Upload external image candidate", annotations=adapter.WRITE_EXTERNAL_IMAGE)
    async def upload_image_candidate(
        candidate_id: str, page_title: str, ctx: adapter.Context | None = None
    ) -> dict:
        """Create a MediaWiki file and write its source/license description (write action).

        ChatGPT applies its app permission/confirmation policy to this tool invocation.
        No MCP elicitation is required. Server OAuth, account permissions, rate limit,
        verified reuse rights, byte/hash inspection and imageinfo checks remain mandatory.
        Use the verified filename with update_wiki_page only for an empty infobox photo.
        """
        from app.plugin.image_authority import USE_BLOCK_CODES
        from app.plugin.image_upload_receipts import record_unless_running, upload_once

        session = await adapter.run_sync(adapter._write_session)
        title = adapter._required_title(page_title)
        candidate = await adapter.run_sync(
            adapter.store.get_image_candidate, candidate_id.strip(), session.username
        )
        if not candidate:
            raise ValueError("이미지 후보를 찾을 수 없습니다.")
        principal = adapter._draft_principal(session)
        if candidate.get("account_id") and candidate["account_id"] != principal.account_id:
            raise ValueError("image_job_not_owned")
        if candidate.get("wiki_id") and candidate["wiki_id"] != principal.wiki_id:
            raise ValueError("image_job_not_owned")
        if candidate.get("acquisition_job_id"):
            from app.plugin.photo_acquisition import require_image_job

            await adapter.run_sync(
                require_image_job,
                candidate["acquisition_job_id"],
                session.username,
                principal.account_id,
                principal.wiki_id,
                candidate.get("product_id") or "",
                title,
            )
        recoverable = candidate.get("error_code") in {
            "upload_outcome_unknown",
            "provenance_write_failed",
            "verification_failed",
            "file_hash_mismatch",
            "provenance_review_required",
            "image_admin_approval_required",
            "image_rights_changed",
            *USE_BLOCK_CODES.values(),
        }
        if (
            candidate["status"] == "failed"
            and not candidate.get("wiki_filename")
            and not recoverable
        ):
            return {
                "candidate_id": candidate_id,
                "status": "failed",
                "error_code": candidate.get("error_code") or "invalid_image",
            }
        if candidate.get("rights_status") != "verified":
            return {
                "candidate_id": candidate_id,
                "status": "rights_review_required",
                "rights_status": candidate.get("rights_status", "needs_review"),
                "error_code": "rights_review_required",
            }
        if candidate.get("acquisition_job_id") and candidate.get("match_status") != "verified":
            return {
                "candidate_id": candidate_id,
                "status": "needs_review",
                "match_status": candidate.get("match_status") or "",
                "error_code": "model_mismatch"
                if candidate.get("match_status") == "rejected"
                else "product_match_unverified",
            }
        if candidate.get("match_status") != "verified":
            return {
                "candidate_id": candidate_id,
                "status": "needs_review",
                "match_status": candidate["match_status"],
                "error_code": "model_mismatch"
                if candidate["match_status"] == "rejected"
                else "product_match_unverified",
            }
        if (
            candidate["status"] not in {"validated", "verified"}
            and not candidate.get("wiki_filename")
            and not recoverable
        ):
            return {
                "candidate_id": candidate_id,
                "status": "failed",
                "error_code": candidate["error_code"] or "invalid_image",
            }
        from app.plugin.image_authority import validate_use

        try:
            await adapter.run_sync(validate_use, principal, candidate)
        except PermissionError as exc:
            detail = getattr(exc, "detail", None)
            return {
                "candidate_id": candidate_id,
                "status": "needs_review",
                "error_code": getattr(exc, "code", "image_admin_approval_required"),
                **({"product_recheck": detail} if detail else {}),
            }
        payload, check = await adapter.run_sync(adapter.candidate_payload, candidate)
        if payload is None:
            validation = check.get("file_validation") or {}
            # An unreachable source proves nothing about the image or an uncertain upload.
            keep_state = (
                recoverable
                or candidate.get("wiki_filename")
                or validation.get("result") == "download_failed"
            )
            await adapter.run_sync(
                record_unless_running,
                principal,
                candidate,
                title,
                {} if keep_state else {"status": "failed", "error_code": check["error_code"]},
                file_validation_json=json.dumps(validation),
            )
            return {"candidate_id": candidate_id, **check}
        from app.plugin.photo_acquisition import _proven_file, default_file_lookup, default_uploader

        def upload():
            from app.plugin.image_authority import validate_use

            validate_use(principal, candidate)
            return adapter.photo_flow.upload_and_verify(
                payload,
                {
                    "source": "external",
                    "candidate_id": candidate_id,
                    "source_page_url": candidate["source_page_url"],
                    "license": candidate["license_name"] or candidate["reuse_basis_type"],
                    "rights_status": candidate["rights_status"],
                },
                page_title=title,
                task_id=adapter.UPLOAD_TASK_ID,
                wiki_cookies=session.wiki_cookies,
                wiki_username=session.username,
                provenance=candidate,
            )

        recovery = default_uploader(session, title)

        def verify(name, sha):
            proven = _proven_file(default_file_lookup, name, sha)
            if not proven or proven.get("transient"):
                return None
            return {"filename": proven["filename"]}

        def commit(conn, result):
            filename = result.get("filename")
            # An uncertain attempt keeps the filename and record the last owner proved.
            uploaded = {"wiki_filename": filename} if filename else {}
            if filename and filename != candidate.get("wiki_filename"):
                uploaded["uploaded_at"] = adapter.time.time()
            if result.get("provenance_status"):
                uploaded["provenance_status"] = result["provenance_status"]
            adapter.store.write_image_candidate(
                conn,
                candidate_id,
                status=result["status"],
                error_code=result.get("error_code"),
                **uploaded,
            )

        return await adapter.run_sync(
            upload_once,
            principal,
            candidate,
            title,
            upload=upload,
            recover=recovery.recover,
            verify=verify,
            provenance=lambda name: recovery.provenance(candidate, name),
            commit=commit,
        )

    @mcp.tool(title="Revoke upload pre-approval", annotations=adapter.WRITE_NEW)
    def revoke_upload_preapproval(approval_id: str) -> dict:
        """Revoke your upload or publication preapproval by ID. No files or pages are deleted."""
        session = adapter._session(adapter.WRITE_SCOPE)
        return {"revoked": adapter.store.revoke_preapproval(approval_id.strip(), session.username)}

    @mcp.tool(title="List uploads without a page", annotations=adapter.READ_ONLY)
    def list_orphan_uploads() -> dict:
        """List files uploaded for a page that was not saved afterwards. Nothing is deleted."""
        session = adapter._session()
        return {"orphans": adapter.store.list_orphan_uploads(session.username)}

    @mcp.tool(title="SFFWiki editorial policy", annotations=adapter.READ_ONLY)
    def get_editorial_policy() -> dict:
        """Return the single versioned writing policy that drafts are validated against.

        prepare_product already includes this once per run. Use this separate read only
        outside that workflow or to recover a missing contract.
        """
        adapter._session()
        return adapter.policy_document()

    @mcp.tool(title="Save and validate a draft", annotations=adapter.WRITE_NEW)
    def save_wiki_draft(
        page_title: str,
        mode: Literal["new", "edit"],
        template_name: str = "",
        fields: dict[str, str] | None = None,
        body_wikitext: str = "",
        full_wikitext: str = "",
        base_revision_id: int | None = None,
        related: list[dict] | None = None,
        sources: list[dict] | None = None,
        image_filenames: list[str] | None = None,
        product_id: str = "",
        record_hash: str = "",
        idempotency_key: str = "",
        patches: list[dict] | None = None,
        source_draft_id: str = "",
        expected_content_hash: str = "",
    ) -> dict:
        """Store a draft on the server and validate it. Nothing is written to the wiki.

        mode=new builds the page from template_name, fields, and body_wikitext.
        mode=edit takes full_wikitext and base_revision_id from the latest get_wiki_page.
        related lists {title, relation_type, evidence}; links without both are rejected.
        Deterministic checks do not verify claims. Style findings are advisory warnings;
        source_review/reviews are optional audit notes, never publication prerequisites.
        """
        session = adapter._session(adapter.WRITE_SCOPE)
        return adapter.saving.save_draft(
            adapter._draft_principal(session),
            session.wiki_cookies,
            page_title=page_title,
            mode=mode,
            template_name=template_name,
            fields=fields,
            body_wikitext=body_wikitext,
            full_wikitext=full_wikitext,
            base_revision_id=base_revision_id,
            related=related,
            sources=sources,
            image_filenames=image_filenames,
            product_id=product_id,
            record_hash=record_hash,
            idempotency_key=idempotency_key,
            patches=patches,
            source_draft_id=source_draft_id,
            expected_content_hash=expected_content_hash,
        )

    @mcp.tool(title="List private wiki drafts", annotations=adapter.READ_ONLY)
    def list_wiki_drafts(
        status: str = "",
        category: str = "",
        title: str = "",
        mode: str = "",
        created_after: str = "",
        created_before: str = "",
        updated_after: str = "",
        updated_before: str = "",
        completed: bool | None = None,
        sort: str = "updated_desc",
        limit: int = 20,
        cursor: str = "",
    ) -> dict:
        """List this verified OAuth account's private drafts without full text.

        Default: all statuses, updated_desc, 20 rows; maximum 100. Dates are ISO 8601 (UTC
        when no offset). Sorts: updated_desc/asc, created_desc/asc, title_desc/asc. Continue
        next_cursor with unchanged filters. completed means actual confirmed publication;
        review_completed only means private draft review. Unknown wiki state yields stale=null.
        """
        session = adapter._session()
        return adapter.draft_listing.list_drafts(
            adapter._draft_principal(session),
            session.wiki_cookies,
            status=status,
            category=category,
            title=title,
            mode=mode,
            created_after=created_after,
            created_before=created_before,
            updated_after=updated_after,
            updated_before=updated_before,
            completed=completed,
            sort=sort,
            limit=limit,
            cursor=cursor,
        )

    @mcp.tool(title="Read a private wiki draft", annotations=adapter.READ_ONLY)
    def get_wiki_draft(draft_id: str) -> dict:
        """Read full private wikitext, Record/hash, reviews, approval and publish readiness.

        Use this to review or reuse a saved draft. draft_reported means private review completed,
        not publication. No approval is created and nothing is saved or published.
        """
        session = adapter._session()
        return adapter.draft_management.detail(
            adapter._draft_principal(session), draft_id.strip(), session.wiki_cookies
        )

    @mcp.tool(title="Revalidate a private draft version", annotations=adapter.WRITE_NEW)
    def revalidate_wiki_draft(
        draft_id: str,
        expected_content_hash: str,
        idempotency_key: str = "",
        product_id: str = "",
        record_hash: str = "",
    ) -> dict:
        """Revalidate unchanged full text under the current policy into a preserved child version.

        Current unchanged versions are reused. Never rewrites text or publishes. An unverified
        legacy product link requires an explicitly compared product_id and current record_hash.
        """
        session = adapter._session(adapter.WRITE_SCOPE)
        try:
            return adapter.draft_management.revalidate(
                adapter._draft_principal(session),
                draft_id.strip(),
                expected_content_hash.strip(),
                session.wiki_cookies,
                idempotency_key,
                template_data_loader=adapter.get_template_data,
                product_id=product_id,
                record_hash=record_hash,
            )
        except ValueError as exc:
            return {
                "saved": False,
                "outcome": "review",
                "error_code": str(exc),
                "next_action": "get_wiki_draft",
            }

    @mcp.tool(title="Preview a draft", annotations=adapter.READ_ONLY)
    def preview_wiki_draft(draft_id: str) -> dict:
        """Show the draft diff against the current wiki revision and whether it is stale."""
        session = adapter._session()
        draft = adapter.draft_management.require_draft(adapter._draft_principal(session), draft_id)
        return adapter.draft_service.preview(draft, wiki_cookies=session.wiki_cookies)

    @mcp.tool(title="Publish a validated draft", annotations=adapter.WRITE_PUBLISH)
    async def publish_wiki_draft(
        draft_id: str,
        content_hash: str,
        edit_summary: str = "ChatGPT 문서 게시",
        ctx: adapter.Context | None = None,
    ) -> dict:
        """Publish a validated draft with server-authorized automatic edits or document consent.

        content_hash must match the draft. A stale draft (page changed, or policy or schema
        version changed) is not published. Publishing the same draft again returns the
        recorded publication instead of saving twice. An account explicitly configured by the
        operator may automatically replace and publish a linked existing product page; the
        same validation and revision checks still apply. This permission never covers new pages.
        Otherwise, if MCP elicitation is unavailable, open
        approval_url and approve as the same wiki account, then retry this exact draft/hash.
        Never bypass approval using create_wiki_page/update_wiki_page or an approved Boolean.
        """
        try:
            session = await adapter.run_sync(adapter._write_session)
            return await adapter.publication.publish(
                await adapter.run_sync(adapter._draft_principal, session),
                draft_id.strip(),
                content_hash.strip(),
                session.wiki_cookies,
                edit_summary,
                ctx,
            )
        except PermissionError:
            return {
                "published": False,
                "draft_id": draft_id,
                "outcome": "permission_denied",
                "decision": "permission_denied",
                "error_code": "oauth_or_wiki_session_denied",
                "recoverable": True,
                "next_action": "reconnect the same wiki account",
            }
        except adapter.ApiError as exc:
            return {
                "published": False,
                "draft_id": draft_id,
                "outcome": "permission_denied" if exc.status_code in {401, 403} else "failed",
                "decision": "permission_denied" if exc.status_code in {401, 403} else "failed",
                "approval_channel": None,
                "error_code": exc.code.lower(),
                "recoverable": True,
                "next_action": "get_profile",
            }
        except ValueError as exc:
            return {
                "published": False,
                "draft_id": draft_id,
                "outcome": "failed",
                "error_code": str(exc),
                "decision": "failed",
                "approval_channel": None,
                "recoverable": True,
                "next_action": "get_wiki_draft",
            }
        except adapter.sqlite3.Error:
            return {
                "published": False,
                "draft_id": draft_id,
                "outcome": "failed",
                "error_code": "storage_error",
                "decision": "failed",
                "approval_channel": None,
                "recoverable": True,
                "next_action": "get_wiki_draft",
            }

    @mcp.tool(title="Create publish pre-approval", annotations=adapter.WRITE_NEW)
    async def create_publish_preapproval(
        max_pages: int, ttl_hours: int, ctx: adapter.Context | None = None
    ) -> dict:
        """Let scheduled runs publish validated NEW pages without a live dialog, within limits.

        Edits to existing pages are never pre-approved. The user must accept the dialog.
        """
        session = await adapter.run_sync(adapter._write_session)
        pages = adapter._clamp(max_pages, 1, adapter.settings.PLUGIN_PREAPPROVAL_MAX_FILES)
        ttl = adapter._clamp(
            ttl_hours * 3600, 3600, adapter.settings.PLUGIN_PREAPPROVAL_MAX_TTL_SEC
        )
        summary = f"예약 작업이 검증을 통과한 새 문서를 최대 {pages}개, {ttl // 3600}시간 동안 확인 창 없이 본문 이름공간에 게시하도록 허가할까요? 기존 문서 수정은 포함하지 않습니다."
        if not await adapter.photo_flow.ask_preapproval(ctx, summary):
            return {"created": False, "error_code": "approval_unavailable_or_declined"}
        row = await adapter.run_sync(
            adapter.store.create_preapproval,
            session.username,
            scope={"sources": ["publish:new"], "namespaces": [0]},
            max_files=pages,
            ttl_sec=ttl,
        )
        return {
            "created": True,
            "approval_id": row["approval_id"],
            "max_pages": pages,
            "expires_at": row["expires_at"],
        }

    @mcp.tool(title="SFFWiki product schema", annotations=adapter.READ_ONLY)
    def get_product_schema(category: str = "") -> dict:
        """Return the structured product schema (fields, units, value states, infobox params).

        The product identity fields are top-level fields in a Product Record; there is no
        nested ``identity`` object and no ``sku`` field. Record variant and hardware_revision
        explicitly at the top level for a single version. For a model with multiple versions,
        leave root revision/variant null, store scoped facts in revisions, and write version sections
        within one model page. Option-specific SKUs belong in the sourced skus list and draft option table.
        hardware_revision is optional: use null when official sources do not specify a revision.
        Missing revision labels alone are not a reason to reject or hold a product.

        Categories: case, motherboard, cpu_cooler, fan, psu, gpu, cpu, ram, ssd, accessory.
        Official specification conflicts go in source_conflicts and block publication. unknown, not_applicable,
        false, and 0 are different values. Dates keep their precision (YYYY or YYYY-MM).
        """
        adapter._session()
        return adapter.schema_document(category.strip() or None)

    @mcp.tool(title="Normalize a product record", annotations=adapter.READ_ONLY)
    def normalize_product_record(record: dict) -> dict:
        """Validate a structured product record and render its infobox fields deterministically.

        Use top-level keys product_id, category, manufacturer, model, variant,
        hardware_revision, model_number, aliases, fields, configurations, and sources.
        Do not wrap identity fields in an ``identity`` object; ``sku`` is not a supported field.

        Reports errors (missing sources, revision conflicts, bad values), unsupported_fields,
        unmapped_facts (no infobox param), missing_fields, and normalization_changes.
        Nothing is saved.
        """
        adapter._session()
        return adapter.normalize_record(record)

    @mcp.tool(title="Save a product record", annotations=adapter.WRITE_NEW)
    def save_product_record(
        record: dict,
        wiki_title: str = "",
        expected_record_hash: str = "",
        idempotency_key: str = "",
        expected_wiki_revision_id: int | None = None,
    ) -> dict:
        """Validate/save one product. Changed existing records require check_product_record's hash.

        Unsupported optional facts are retained. Retries return the same stored checkpoint;
        a reused idempotency_key with different content is an explicit conflict.
        """
        session = adapter._session(adapter.WRITE_SCOPE)
        return adapter.saving.save_record(
            adapter._account_owner(session, write=True),
            session.wiki_cookies,
            record=record,
            wiki_title=wiki_title,
            expected_record_hash=expected_record_hash,
            idempotency_key=idempotency_key,
            expected_wiki_revision_id=expected_wiki_revision_id,
        )

    @mcp.tool(title="Check a product record", annotations=adapter.READ_ONLY)
    def check_product_record(product_id: str, proposed_record: dict | None = None) -> dict:
        """Read original record/hash and optionally compare a proposed update. Nothing is saved."""
        session = adapter._session()
        adapter._account_owner(session)
        stored = adapter.store.get_product_record(product_id.strip(), session.username)
        if not stored:
            raise ValueError("제품 기록을 찾을 수 없습니다.")
        stale = {"stale": False, "reason": None}
        current = None
        if stored.get("wiki_title"):
            current = adapter.get_page_snapshot(
                stored["wiki_title"], wiki_cookies=session.wiki_cookies
            )
            stale = adapter.stale_status(stored, current)
        normalized = adapter.normalize_record(stored["record"])
        if stale["stale"]:
            normalized["infobox_fields"] = None
        result = {
            **normalized,
            **stale,
            "record": stored["record"],
            "record_hash": stored["record_hash"],
            "wiki_title": stored["wiki_title"],
            "history": adapter.store.record_history(product_id, session.username),
            "legacy_needs_review": not normalized["ok"],
            "current_wiki_revision_id": current.revision_id if current else None,
        }
        if proposed_record is not None:
            proposal = adapter.normalize_record(proposed_record)
            if proposed_record.get("product_id") != product_id:
                raise ValueError("product_id cannot change during comparison")
            result.update(
                proposed_validation=proposal,
                diff=adapter.workflow.record_diff(stored["record"], proposal["normalized_record"]),
            )
        return result

    @mcp.tool(title="Single-product draft status", annotations=adapter.READ_ONLY)
    def get_product_draft_status(product_id: str = "", wiki_title: str = "") -> dict:
        """Read one owner's saved Record/Draft/Preview checkpoints; never consume a Work item."""
        session = adapter._session()
        adapter._account_owner(session)
        try:
            return adapter.workflow.status(
                session.username, product_id.strip(), wiki_title.strip(), session.wiki_cookies
            )
        except adapter.WikiApiError:
            return {"outcome": "blocked", "error_code": "wiki_unavailable", "retryable": True}
        except adapter.sqlite3.Error:
            return {"outcome": "blocked", "error_code": "storage_error", "retryable": True}

    @mcp.tool(title="Install the collection HDD template", annotations=adapter.WRITE_PUBLISH)
    def install_hdd_template() -> dict:
        """Install the bundled HDD infobox after an explicit collection deployment request.

        Creates only Template:HDD through this wiki account's normal permissions.
        Existing templates are preserved; this is not a product publication route.
        """
        from pathlib import Path

        session = adapter._write_session()
        title = "틀:HDD"
        existing = adapter.get_page_snapshot(title, wiki_cookies=session.wiki_cookies)
        if existing.exists:
            return {
                "installed": False,
                "already": True,
                "page_title": title,
                "revision_id": existing.revision_id,
            }
        source = Path(__file__).resolve().parents[1] / "resources" / "Template_HDD.wikitext"
        saved = adapter.create_page(
            title,
            source.read_text(encoding="utf-8"),
            summary="제품 수집용 HDD 인포박스 설치",
            wiki_cookies=session.wiki_cookies,
            wiki_username=session.username,
        )
        return {
            "installed": saved.exists and bool(saved.revision_id),
            "page_title": title,
            "revision_id": saved.revision_id,
        }

    @mcp.tool(title="Single-product document workflow", annotations=adapter.READ_ONLY)
    def get_single_product_workflow(
        category: str, product_id: str = "", wiki_title: str = ""
    ) -> dict:
        """Read account, current policy/schema and recovery contract for exactly one product.

        Seed IDs are client references, never Work IDs. Follow automation_policy: authorized
        accounts can replace existing product pages. Explicitly authorized collection runs
        publish both new and existing pages using submit_product(mode=publish).
        Keep hardware versions in one model page with version sections. Official spec conflicts
        remain review. Representative-photo discovery is a default part of collection;
        follow image model/rights validation. Do not expand to unrelated products.
        """
        session = adapter._session()
        adapter._account_owner(session)
        if category not in adapter.CATEGORIES:
            return {
                "outcome": "review",
                "error_code": "unsupported_category",
                "supported": list(adapter.CATEGORIES),
            }
        principal = adapter._draft_principal(session)
        automatic = adapter.automation.enabled(principal)
        checkpoint = (
            adapter.workflow.status(
                session.username,
                product_id,
                wiki_title,
                session.wiki_cookies,
                draft_only=not automatic,
            )
            if product_id or wiki_title
            else {"state": "not_started"}
        )
        return {
            "mode": "explicit_intent",
            "legacy_mode": "draft_new_publish_edits" if automatic else "draft_only",
            "automation_policy": adapter.automation.policy(principal),
            "profile": {
                "username": session.username,
                **principal.profile(),
                **adapter._runtime_diagnostics(mcp),
            },
            "policy": adapter.policy_document(),
            "schema": adapter.schema_document(category),
            "checkpoint": checkpoint,
            "allowed_write_tools": [
                "prepare_product",
                "submit_product",
                "save_product_record",
                "save_wiki_draft",
                "complete_product_draft",
            ]
            + (["publish_wiki_draft"] if automatic else []),
            "steps": [
                "match the overall manufacturer/model title; correct wrong existing body facts from model-specific sources",
                "read model-specific sources",
                "record hardware differences in sourced revisions within one model page; headings are advisory",
                "repeat matching after identity verification",
                "save_product_record (validation included)",
                "save_wiki_draft linked to returned record_hash",
                "complete_product_draft (Preview; audit notes optional)",
            ]
            + (
                [
                    "for an existing page edit, call publish_wiki_draft; require a confirmed positive revision_id"
                ]
                if automatic
                else []
            ),
            "completion_evidence": {
                "required": False,
                "source_review": [
                    {
                        "source_ids": ["source_id from Record"],
                        "evidence": "specific comparison performed",
                        "scope": "claims",
                    }
                ],
                "reviews": "optional audit notes; no per-issue explanations required",
            },
            "outcomes": {
                "draft_reported": "Record/Draft saved, Preview current; claims remain unverified without optional client notes",
                "done": "current wiki structured facts match the Record; no Draft or wiki write",
                "review": "identity/source/revision/validation gap",
                "blocked": "authentication, transport, permission or storage failure",
                "published": "existing page edit confirmed by an actual MediaWiki revision; only under authorized account policy",
            },
        }

    @mcp.tool(title="Complete a single-product draft", annotations=adapter.WRITE_NEW)
    def complete_product_draft(
        product_id: str,
        draft_id: str = "",
        record_hash: str = "",
        content_hash: str = "",
        source_review: list[dict] | None = None,
        reviews: list[dict] | None = None,
        no_changes: bool = False,
        wiki_revision_id: int | None = None,
    ) -> dict:
        """Run Preview and persist one bound draft checkpoint, never publish it.

        no_changes=true records a current wiki comparison without creating a Draft;
        supply wiki_revision_id and record_hash. source_review/reviews are optional audit notes;
        SFF eligibility and stylistic review explanations are not required.

        Valid optional notes are client_reviewed, not server-verified facts; without them
        claims remain unverified. Current Record/Draft hashes are required. Style warnings
        never require per-issue explanations. Only actual validation/revision errors block.
        """
        session = adapter._session(adapter.WRITE_SCOPE)
        adapter._account_owner(session, write=True)
        try:
            if no_changes:
                if draft_id or content_hash:
                    raise ValueError("no_changes cannot be combined with a draft")
                return adapter.workflow.complete_unchanged(
                    session.username,
                    product_id,
                    record_hash,
                    wiki_revision_id,
                    source_review,
                    wiki_cookies=session.wiki_cookies,
                )
            result = adapter.workflow.complete(
                session.username,
                product_id,
                draft_id,
                record_hash,
                content_hash,
                source_review=source_review,
                reviews=reviews,
                wiki_cookies=session.wiki_cookies,
            )
            draft = adapter.store.get_draft(draft_id, session.username)
            if (
                result["outcome"] == "draft_reported"
                and draft
                and adapter.automation.authorized_draft(draft, adapter._draft_principal(session))
            ):
                result["next_actions"] = ["publish_wiki_draft"]
                result["automatic_edit_publication"] = True
            return result
        except ValueError as exc:
            return {
                "outcome": "review",
                "error_code": str(exc),
                "retryable": False,
                "next_actions": ["get_product_draft_status"],
            }
        except adapter.WikiApiError:
            return {"outcome": "blocked", "error_code": "wiki_unavailable", "retryable": True}
        except adapter.sqlite3.Error:
            return {"outcome": "blocked", "error_code": "storage_error", "retryable": True}

    @mcp.tool(title="Dry-run infobox migration", annotations=adapter.READ_ONLY)
    def dry_run_infobox_migration(page_title: str) -> dict:
        """Classify each infobox field of an existing page against the schema. Writes nothing.

        Statuses: parsed, composite, not_filename, unknown_param, text, empty.
        """
        session = adapter._session()
        snapshot = adapter.get_page_snapshot(page_title.strip(), wiki_cookies=session.wiki_cookies)
        if not snapshot.exists:
            raise ValueError(f"문서 '{page_title}'가 없습니다.")
        return adapter.dry_run(snapshot.page_title, snapshot.wikitext, snapshot.revision_id)

    @mcp.tool(title="TemplateData proposal", annotations=adapter.READ_ONLY)
    def get_templatedata_proposal(category: str) -> dict:
        """Proposed TemplateData descriptions, types, and examples. Not applied to the wiki."""
        adapter._session()
        return adapter.templatedata_proposal(category.strip())

    @mcp.tool(title="List collected product candidates", annotations=adapter.READ_ONLY)
    def list_product_candidates(limit: int = 20) -> dict:
        """Return product identifiers awaiting research; ambiguous identifiers need review."""
        adapter._session()
        return {
            "candidates": [
                {"candidate_key": row["candidate_key"], "needs_review": row["needs_review"]}
                for row in adapter.score_mentions(adapter.mention_rows())[
                    : adapter._clamp(limit, 1, 100)
                ]
            ]
        }

    @mcp.tool(title="Update SFFWiki page", annotations=adapter.WRITE_REPLACE)
    def update_wiki_page(
        page_title: str,
        base_revision_id: int,
        new_wikitext: str,
        edit_summary: str = "ChatGPT 문서 수정",
        representative_image_filename: str = "",
        template_name: str = "",
    ) -> dict:
        """Compatibility direct edit using optimistic revision locking.

        Prefer save_wiki_draft and publish_wiki_draft for article changes. Use this
        only for an explicitly requested direct edit or the authorized image-only
        workflow. It does not publish a saved Draft or complete Work checkpoints;
        any pending Draft based on the old revision becomes stale.

        base_revision_id must come from the latest get_wiki_page call. If another editor
        saved first, this tool rejects the write instead of silently overwriting their work.
        new_wikitext is the full page. Insert new facts into the matching section and keep
        the rest of the article. This tool saves the text exactly as given, so write MediaWiki syntax.
        To add a representative photo, pass representative_image_filename and template_name:
        the server inserts only into an empty photo field, preserves existing photos, checks
        the file before saving, and rereads and verifies the resulting infobox after saving.
        Include an uploaded filename in the infobox photo field only when that field is empty.
        Preserve all other article text as supplied.
        """
        session = adapter._write_session()
        current = adapter.get_page_snapshot(page_title.strip(), wiki_cookies=session.wiki_cookies)
        template_name = adapter.normalize_template_name(template_name).replace("_", " ")
        image_name = None
        image_param = None
        if representative_image_filename:
            image_name = adapter.normalize_file_name(representative_image_filename)
            if not image_name or not template_name:
                raise ValueError("검증된 위키 파일명과 template_name이 필요합니다.")
            if current.revision_id != base_revision_id:
                raise ValueError("편집 충돌: 최신 revision을 다시 읽으세요.")
            checked = adapter.verify_wiki_file(image_name)
            if checked["status"] != "verified":
                return {"saved": False, "error_code": "verification_failed"}
            image_param = adapter.find_representative_image_param(
                adapter.get_template_data(template_name)
            )
            old_fields = adapter.current_infobox(current.wikitext, template_name)
            if any(
                old_fields.get(key)
                for key in (*adapter.REPRESENTATIVE_IMAGE_PARAM_CANDIDATES, image_param)
            ):
                return {"saved": False, "error_code": "existing_image_preserved"}
            from app.plugin.photo_acquisition import apply_photo_field, same_non_photo

            if not same_non_photo(current.wikitext, new_wikitext):
                return {"saved": False, "error_code": "article_body_not_preserved"}
            try:
                applied = apply_photo_field(current.wikitext, image_name)
            except ValueError as exc:
                raise ValueError("대표 이미지를 넣을 인포박스가 없습니다.") from exc
            if not same_non_photo(current.wikitext, applied["wikitext"]):
                return {"saved": False, "error_code": "article_body_not_preserved"}
            new_wikitext = applied["wikitext"]
        validation = adapter.validate_draft(
            new_wikitext,
            template_name=template_name or None,
            image_param=image_param,
            mode="edit",
            base_wikitext=current.wikitext,
        )
        if not validation["ok"]:
            return {"saved": False, "page_title": page_title.strip(), "validation": validation}
        snapshot = adapter.update_page(
            page_title.strip(),
            new_wikitext,
            base_revision_id=base_revision_id,
            summary=edit_summary.strip() or "ChatGPT 문서 수정",
            wiki_cookies=session.wiki_cookies,
            wiki_username=session.username,
        )
        if image_name:
            checked = adapter.verify_wiki_file(image_name)
            final = adapter.get_page_snapshot(page_title.strip(), wiki_cookies=session.wiki_cookies)
            referenced = adapter.infobox_references_file(
                final.wikitext, template_name, image_param, image_name
            )
            return {
                **adapter._snapshot_dict(final),
                "saved": True,
                "validation": validation,
                "status": "verified"
                if checked["status"] == "verified" and referenced
                else "failed",
                "image_verified": checked["status"] == "verified" and referenced,
                "infobox_image_referenced": referenced,
                "error_code": None
                if checked["status"] == "verified" and referenced
                else "verification_failed",
            }
        return {**adapter._snapshot_dict(snapshot), "saved": True, "validation": validation}

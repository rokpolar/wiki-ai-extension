"""Images tool registration."""

from __future__ import annotations

import json
import time
from typing import Literal

import app.images.candidates_store as candidate_store
from app.core.async_io import run_sync
from app.core.errors import AppError
from app.images import flow as photo_flow
from app.images.candidates import candidate_payload, register_external_candidate
from app.images.rights import assess_rights
from app.mcp_server import context
from app.products.wiki_inputs import required_title as _required_title


def register_tools(mcp):
    @mcp.tool(title="Register external image candidate", annotations=context.WRITE_EXTERNAL_IMAGE)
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
        session = context._write_session()
        principal = context._draft_principal(session)
        return register_external_candidate(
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
        title="Supply missing image rights information", annotations=context.WRITE_EXTERNAL_IMAGE
    )
    async def review_image_candidate_rights(
        candidate_id: str, ctx: context.Context | None = None
    ) -> dict:
        """Collect missing license/permission information from the user via optional elicitation.

        This is additional structured information, never upload confirmation. If the host
        lacks elicitation, re-register with published evidence or attach a user-owned image.
        A rights-verified candidate can upload without calling this tool.
        """
        session = await run_sync(context._write_session)
        candidate = await run_sync(
            candidate_store.get_image_candidate, candidate_id.strip(), session.username
        )
        if not candidate:
            raise ValueError("이미지 후보를 찾을 수 없습니다.")
        principal = await run_sync(context._draft_principal, session)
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
                context.ImageRightsDetails,
            )
        except photo_flow._ELICIT_FAILURES:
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
        rights = await run_sync(assess_rights, merged)
        status = (
            "validated"
            if candidate.get("sha256") and rights["rights_status"] == "verified"
            else "rights_review_required"
        )
        await run_sync(
            candidate_store.update_image_candidate,
            candidate_id,
            **fields,
            **rights,
            status=status,
            error_code=None if status == "validated" else "rights_review_required",
        )
        return {"candidate_id": candidate_id, "status": status, **rights}

    @mcp.tool(title="Upload external image candidate", annotations=context.WRITE_EXTERNAL_IMAGE)
    async def upload_image_candidate(
        candidate_id: str, page_title: str, ctx: context.Context | None = None
    ) -> dict:
        """Create a MediaWiki file and write its source/license description (write action).

        ChatGPT applies its app permission/confirmation policy to this tool invocation.
        No MCP elicitation is required. Server OAuth, account permissions, rate limit,
        verified reuse rights, byte/hash inspection and imageinfo checks remain mandatory.
        Use the verified filename with update_wiki_page only for an empty infobox photo.
        """
        from app.images.authority import USE_BLOCK_CODES
        from app.images.receipts import record_unless_running, upload_once

        session = await run_sync(context._write_session)
        title = _required_title(page_title)
        candidate = await run_sync(
            candidate_store.get_image_candidate, candidate_id.strip(), session.username
        )
        if not candidate:
            raise ValueError("이미지 후보를 찾을 수 없습니다.")
        principal = context._draft_principal(session)
        if candidate.get("account_id") and candidate["account_id"] != principal.account_id:
            raise AppError("image_job_not_owned")
        if candidate.get("wiki_id") and candidate["wiki_id"] != principal.wiki_id:
            raise AppError("image_job_not_owned")
        if candidate.get("acquisition_job_id"):
            from app.images.jobs import require_image_job

            await run_sync(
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
        from app.images.authority import validate_use

        try:
            await run_sync(validate_use, principal, candidate)
        except PermissionError as exc:
            detail = getattr(exc, "detail", None)
            return {
                "candidate_id": candidate_id,
                "status": "needs_review",
                "error_code": getattr(exc, "code", "image_admin_approval_required"),
                **({"product_recheck": detail} if detail else {}),
            }
        payload, check = await run_sync(candidate_payload, candidate)
        if payload is None:
            validation = check.get("file_validation") or {}
            # An unreachable source proves nothing about the image or an uncertain upload.
            keep_state = (
                recoverable
                or candidate.get("wiki_filename")
                or validation.get("result") == "download_failed"
            )
            await run_sync(
                record_unless_running,
                principal,
                candidate,
                title,
                {} if keep_state else {"status": "failed", "error_code": check["error_code"]},
                file_validation_json=json.dumps(validation),
            )
            return {"candidate_id": candidate_id, **check}
        from app.images.upload import _proven_file, default_file_lookup, default_uploader

        def upload():
            from app.images.authority import validate_use

            validate_use(principal, candidate)
            return photo_flow.upload_and_verify(
                payload,
                {
                    "source": "external",
                    "candidate_id": candidate_id,
                    "source_page_url": candidate["source_page_url"],
                    "license": candidate["license_name"] or candidate["reuse_basis_type"],
                    "rights_status": candidate["rights_status"],
                },
                page_title=title,
                task_id=context.UPLOAD_TASK_ID,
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
                uploaded["uploaded_at"] = time.time()
            if result.get("provenance_status"):
                uploaded["provenance_status"] = result["provenance_status"]
            candidate_store.write_image_candidate(
                conn,
                candidate_id,
                status=result["status"],
                error_code=result.get("error_code"),
                **uploaded,
            )

        return await run_sync(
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

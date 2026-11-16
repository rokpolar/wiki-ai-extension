"""Images tool registration."""

from __future__ import annotations

import json
import time
from typing import Literal

import app.images.candidates_store as candidate_store
from app.core.async_io import run_sync
from app.core.errors import AppError
from app.images import flow as photo_flow
from app.images.candidates import (
    candidate_payload,
    register_external_candidate,
    update_candidate_rights,
)
from app.mcp_server import context
from app.products.wiki_inputs import required_title as _required_title


def _recoverable(candidate):
    """A previous failure that a retry may settle rather than repeat."""
    from app.images.authority import USE_BLOCK_CODES

    return candidate.get("error_code") in {
        "upload_outcome_unknown",
        "provenance_write_failed",
        "verification_failed",
        "file_hash_mismatch",
        "provenance_review_required",
        "image_admin_approval_required",
        "image_rights_changed",
        *USE_BLOCK_CODES.values(),
    }


def _upload_blocked(candidate_id, candidate, recoverable):
    """The response that stops an upload before any download, or None."""
    if candidate["status"] == "failed" and not candidate.get("wiki_filename") and not recoverable:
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
    return None


async def _upload_candidate(candidate_id, page_title):
    """Upload one verified candidate once; recover an uncertain earlier attempt first."""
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
    job = None
    if candidate.get("acquisition_job_id"):
        from app.images.jobs import require_image_job

        job = await run_sync(
            require_image_job,
            candidate["acquisition_job_id"],
            session.username,
            principal.account_id,
            principal.wiki_id,
            candidate.get("product_id") or "",
            title,
        )
        if json.loads(job["lock_json"]).get("until", 0) > time.time():
            return {
                "candidate_id": candidate_id,
                "status": "failed",
                "error_code": "image_job_already_running",
            }
    recoverable = _recoverable(candidate)
    blocked = _upload_blocked(candidate_id, candidate, recoverable)
    if blocked:
        return blocked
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
    from app.images.upload import default_file_lookup, default_uploader, proven_file

    def upload():
        from app.images.authority import validate_use

        validate_use(principal, candidate)
        # Reconcile a pre-consolidation acquisition intent before a new remote write.
        pending = json.loads(job["selected_json"]).get("upload_intent") if job else None
        if pending and job["upload_status"] not in {"uploaded", "recovered", "verified"}:
            recovered = recovery.recover(pending)
            if not (recovered or {}).get("absent"):
                name = (recovered or {}).get("filename")
                if (
                    pending.get("sha256") != candidate["sha256"]
                    or not name
                    or not verify(name, candidate["sha256"])
                ):
                    return {"status": "failed", "error_code": "upload_outcome_unknown"}
                provenance = recovery.provenance(candidate, name)
                return {
                    "filename": name,
                    "status": "verified" if provenance == "written" else "failed",
                    "provenance_status": provenance,
                    "error_code": None if provenance == "written" else "provenance_write_failed",
                }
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
        proven = proven_file(default_file_lookup, name, sha)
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
        if job and result.get("status") == "verified" and filename:
            from app.images.jobs import fetch_job_row

            current = fetch_job_row(conn, job["job_id"])
            selected = json.loads(current["selected_json"])
            image = {
                **candidate,
                "file_validation": json.loads(candidate.get("file_validation_json") or "{}"),
                "filename": filename,
                "file_status": "verified",
            }
            selected["candidates"] = [
                item
                for item in selected.get("candidates", [])
                if item.get("candidate_id") != candidate_id
            ] + [image]
            selected["selected"] = image
            selected.pop("upload_intent", None)
            conn.execute(
                "UPDATE image_jobs SET selected_json=?, wiki_filename=?, upload_status='uploaded', "
                "file_status='verified', match_status='verified', rights_status='verified', "
                "failure_reason='', updated_at=? WHERE job_id=?",
                (json.dumps(selected), filename, time.time(), job["job_id"]),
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


def register_tools(mcp):
    @mcp.tool(
        title="Register or supplement external image", annotations=context.WRITE_EXTERNAL_IMAGE
    )
    async def register_external_image(
        product_id: str = "",
        source_page_url: str = "",
        image_url: str = "",
        match_evidence: str = "",
        rights_holder: str = "",
        reuse_basis: str = "",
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
        candidate_id: str = "",
        rights_evidence: dict | None = None,
        use_elicitation: bool = False,
        ctx: context.Context | None = None,
    ) -> dict:
        """Register a public image, or supplement the same candidate's rights evidence. Never uploads.

        New candidates require product_id, source_page_url, image_url, match_evidence,
        rights_holder and reuse_basis. acquisition_job_id binds the candidate to a document.
        The server checks bytes, product match and published image-specific rights.
        Source attribution or an official site alone does not grant permission.
        For an existing candidate pass candidate_id and rights_evidence containing only
        rights_holder, reuse_basis, reuse_basis_type, license_name, license_url or attribution_text.
        Existing identity/URLs stay fixed. Rights are rechecked, never accepted from caller verdicts.
        use_elicitation optionally requests missing rights information; unsupported elicitation
        returns rights_information_unavailable. An answer is neither verified rights nor upload consent.
        Upload verified candidates through upload_image_candidate.
        """
        session = await run_sync(context._write_session)
        principal = await run_sync(context._draft_principal, session)
        if candidate_id:
            if (
                any(
                    (
                        product_id,
                        source_page_url,
                        image_url,
                        match_evidence,
                        acquisition_job_id,
                        rights_holder,
                        reuse_basis,
                        license_name,
                        license_url,
                        attribution_text,
                    )
                )
                or reuse_basis_type != "unknown"
                or observed_image is not None
            ):
                raise ValueError("기존 후보에는 candidate_id와 rights_evidence를 사용하세요.")
            result = await run_sync(
                update_candidate_rights,
                session.username,
                candidate_id.strip(),
                principal.account_id,
                principal.wiki_id,
                rights_evidence or {},
            )
        else:
            if rights_evidence is not None:
                raise ValueError("권리 근거 보완에는 candidate_id가 필요합니다.")
            result = await run_sync(
                register_external_candidate,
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
        if not use_elicitation or result.get("rights_status") in {"verified", "rejected"}:
            return result
        if not result.get("sha256"):
            return result
        candidate_id = result["candidate_id"]
        try:
            if ctx is None:
                raise ValueError("no elicitation channel")
            details = await ctx.elicit(
                f"이미지의 라이선스/허가 근거를 입력하세요. 출처만으로는 허가되지 않습니다. {result['source_page_url']}",
                context.ImageRightsDetails,
            )
        except (*photo_flow._ELICIT_FAILURES, ValueError):
            return {**result, "error_code": "rights_information_unavailable"}
        if details.action != "accept":
            return result
        fields = details.data.model_dump()
        fields.pop("ownership_statement", None)
        return await run_sync(
            update_candidate_rights,
            session.username,
            candidate_id,
            principal.account_id,
            principal.wiki_id,
            fields,
        )

    @mcp.tool(title="Upload external image candidate", annotations=context.WRITE_EXTERNAL_IMAGE)
    async def upload_image_candidate(
        candidate_id: str, page_title: str, ctx: context.Context | None = None
    ) -> dict:
        """Create a MediaWiki file and write its source/license description (write action).

        ChatGPT applies its app permission/confirmation policy to this tool invocation.
        No MCP elicitation is required. Server OAuth, account permissions, rate limit,
        verified reuse rights, byte/hash inspection and imageinfo checks remain mandatory.
        Accepts candidate_ids from acquire_representative_image or register_external_image.
        Use the verified filename with set_representative_image for an empty infobox photo,
        or validate_document then submit_document for an article in progress.
        """
        return await _upload_candidate(candidate_id, page_title)

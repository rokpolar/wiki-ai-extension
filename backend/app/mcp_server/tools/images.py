"""Images tool registration."""

from __future__ import annotations

import hashlib
import json
import time
from typing import Literal
from urllib.parse import urlparse

import app.images.candidates_store as candidate_store
from app.core.async_io import run_sync
from app.core.errors import AppError
from app.documents import store as doc_ledger
from app.images import flow as photo_flow
from app.images.candidates import (
    USER_SUPPLIED_BASIS_TYPES,
    candidate_payload,
    provenance_for_upload,
    register_external_candidate,
    source_domain,
    update_candidate_rights,
)
from app.images.files import ImageRejected, download_chatgpt_image
from app.mcp_server import context
from app.products.wiki_inputs import required_title as _required_title
from app.storage.db import connect, transaction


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
    """Block only corrupt/missing files, explicitly rejected rights, or wrong-product mismatches."""
    if candidate["status"] == "failed" and not candidate.get("wiki_filename") and not recoverable:
        return {
            "candidate_id": candidate_id,
            "status": "failed",
            "error_code": candidate.get("error_code") or "invalid_image",
        }
    if candidate.get("rights_status") == "rejected":
        return {
            "candidate_id": candidate_id,
            "status": "rights_review_required",
            "rights_status": "rejected",
            "error_code": "rights_review_required",
        }
    if (
        candidate.get("match_status") == "rejected"
        and candidate.get("reuse_basis_type") not in USER_SUPPLIED_BASIS_TYPES
    ):
        return {
            "candidate_id": candidate_id,
            "status": "needs_review",
            "match_status": "rejected",
            "error_code": "model_mismatch",
        }
    if (
        candidate["status"] not in {"validated", "verified", "rights_review_required"}
        and not (
            candidate.get("reuse_basis_type") in USER_SUPPLIED_BASIS_TYPES
            and candidate["status"] == "quality_review_required"
        )
        and not candidate.get("wiki_filename")
        and not recoverable
    ):
        return {
            "candidate_id": candidate_id,
            "status": "failed",
            "error_code": candidate["error_code"] or "invalid_image",
        }
    return None


def _bind_job_photo(conn, job_id: str, filename: str, image_record: dict) -> None:
    """Attach an uploaded filename to an image_job so validate_document fills the infobox."""
    from app.images.jobs import fetch_job_row

    current = fetch_job_row(conn, job_id)
    selected = json.loads(current["selected_json"])
    cid = image_record.get("candidate_id") or ""
    selected["candidates"] = [
        item
        for item in selected.get("candidates", [])
        if not cid or item.get("candidate_id") != cid
    ] + [image_record]
    selected["selected"] = image_record
    selected.pop("upload_intent", None)
    conn.execute(
        "UPDATE image_jobs SET selected_json=?, wiki_filename=?, upload_status='uploaded', "
        "file_status='verified', match_status='verified', rights_status='verified', "
        "failure_reason='', updated_at=? WHERE job_id=?",
        (json.dumps(selected, ensure_ascii=False), filename, time.time(), job_id),
    )


def _resolve_preparation_job(principal, preparation_id: str) -> tuple[str, str]:
    """Return (image_job_id, product_id) for an owned preparation."""
    if not preparation_id.strip():
        return "", ""
    prepared = doc_ledger.preparation(principal, preparation_id.strip())
    product = prepared.get("product") if isinstance(prepared.get("product"), dict) else {}
    return str(prepared.get("image_job_id") or ""), str(product.get("product_id") or "")


async def _upload_candidate(candidate_id, page_title, *, preparation_id: str = ""):
    """Upload one valid external image candidate once; recover an uncertain earlier attempt first."""
    from app.images.authority import latest_decision
    from app.images.backfill_apply import recheck_product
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
    if await run_sync(latest_decision, principal, candidate) in {"rejected", "revoked", "held"}:
        return {
            "candidate_id": candidate_id,
            "status": "needs_review",
            "error_code": "image_admin_approval_required",
        }
    job = None
    job_id = str(candidate.get("acquisition_job_id") or "")
    if not job_id and preparation_id.strip():
        job_id, _ = await run_sync(_resolve_preparation_job, principal, preparation_id)
    if job_id:
        from app.images.jobs import require_image_job

        job = await run_sync(
            require_image_job,
            job_id,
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
    if (
        job
        and candidate.get("source_page_url")
        and candidate.get("reuse_basis_type") not in USER_SUPPLIED_BASIS_TYPES
    ):
        recheck = await run_sync(recheck_product, principal, candidate)
        if recheck.get("match_status") == "rejected":
            return {
                "candidate_id": candidate_id,
                "status": "needs_review",
                "error_code": "model_mismatch",
                "product_recheck": recheck,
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

    provenance_record = provenance_for_upload(candidate)

    def _check_not_revoked():
        if latest_decision(principal, candidate) in {"rejected", "revoked", "held"}:
            raise PermissionError("image_admin_approval_required")

    def upload():
        _check_not_revoked()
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
                _check_not_revoked()
                provenance = recovery.provenance(provenance_record, name)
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
                "source_page_url": provenance_record["source_page_url"],
                "license": provenance_record["license_name"]
                or provenance_record["reuse_basis_type"],
                "rights_status": provenance_record["rights_status"],
            },
            page_title=title,
            task_id=context.UPLOAD_TASK_ID,
            wiki_cookies=session.wiki_cookies,
            wiki_username=session.username,
            provenance=provenance_record,
        )

    recovery = default_uploader(session, title, require_authority=False)

    def _guarded_provenance(name):
        _check_not_revoked()
        return recovery.provenance(provenance_record, name)

    def _guarded_recover(intent):
        _check_not_revoked()
        return recovery.recover(intent)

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
            rights_status=provenance_record["rights_status"],
            rights_holder=provenance_record["rights_holder"],
            reuse_basis_type=provenance_record["reuse_basis_type"],
            reuse_basis=provenance_record["reuse_basis"],
            **uploaded,
        )
        if job and result.get("status") == "verified" and filename:
            image = {
                **provenance_record,
                "file_validation": json.loads(candidate.get("file_validation_json") or "{}"),
                "filename": filename,
                "file_status": "verified",
            }
            _bind_job_photo(conn, job["job_id"], filename, image)

    return await run_sync(
        upload_once,
        principal,
        candidate,
        title,
        upload=upload,
        recover=_guarded_recover,
        verify=verify,
        provenance=_guarded_provenance,
        commit=commit,
    )


def _valid_http_url(url: str) -> str:
    clean = (url or "").strip()
    if not clean:
        return ""
    parsed = urlparse(clean)
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.hostname
        or parsed.username
        or parsed.password
    ):
        raise ValueError("source_url은 공개 http(s) 주소여야 합니다.")
    return clean


async def _upload_user_photo(
    page_title: str,
    photo: dict,
    *,
    preparation_id: str = "",
    source_url: str = "",
    description: str = "",
) -> dict:
    """Download a ChatGPT-attached photo, upload it to MediaWiki, and bind to a preparation."""
    session = await run_sync(context._write_session)
    principal = context._draft_principal(session)
    title = _required_title(page_title)
    clean_source = _valid_http_url(source_url)
    job_id = ""
    if preparation_id.strip():
        job_id, _ = await run_sync(_resolve_preparation_job, principal, preparation_id)
    try:
        payload = await run_sync(download_chatgpt_image, photo)
    except ImageRejected as exc:
        return {"status": "failed", "error_code": exc.error_code, "message": str(exc)}
    provenance = {
        "source_page_url": clean_source or "ChatGPT 사용자 첨부",
        "image_url": clean_source or "ChatGPT 사용자 첨부",
        "rights_holder": source_domain(clean_source) if clean_source else session.username,
        "reuse_basis_type": "user_approved" if clean_source else "user_owned",
        "reuse_basis": description.strip() or "사용자가 대화에서 제공한 대표 이미지",
        "rights_status": "attributed",
        "license_name": "",
        "license_url": "",
        "attribution_text": "",
    }
    result = await run_sync(
        lambda: photo_flow.upload_and_verify(
            payload,
            {
                "source": "user_upload",
                "source_page_url": provenance["source_page_url"],
                "rights_status": provenance["rights_status"],
            },
            page_title=title,
            task_id=context.UPLOAD_TASK_ID,
            wiki_cookies=session.wiki_cookies,
            wiki_username=session.username,
            provenance=provenance,
        )
    )
    filename = result.get("filename")
    if result.get("status") == "verified" and filename and job_id:
        import base64

        sha = hashlib.sha256(base64.b64decode(payload["base64"])).hexdigest()

        def bind():
            with connect() as conn, transaction(conn):
                _bind_job_photo(
                    conn,
                    job_id,
                    filename,
                    {
                        **provenance,
                        "candidate_id": f"user_{sha[:16]}",
                        "sha256": sha,
                        "filename": filename,
                        "file_status": "verified",
                        "match_status": "verified",
                    },
                )

        await run_sync(bind)
        result["preparation_id"] = preparation_id.strip()
    return result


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
        preparation_id: str = "",
        observed_image: dict | None = None,
        reuse_basis_type: Literal[
            "creative_commons",
            "public_domain",
            "manufacturer_media_kit",
            "explicit_permission",
            "product_source",
            "user_approved",
            "user_owned",
            "unknown",
        ] = "product_source",
        license_name: str = "",
        license_url: str = "",
        attribution_text: str = "",
        candidate_id: str = "",
        rights_evidence: dict | None = None,
        use_elicitation: bool = False,
        ctx: context.Context | None = None,
    ) -> dict:
        """Register a public product or user-approved image URL without uploading it yet.

        Pass image_url (and source_page_url when known). Pass preparation_id (or acquisition_job_id)
        to bind the candidate to an article in progress so validate_document fills its photo field
        after upload_image_candidate succeeds. Manufacturer/press/retailer/review images default to
        reuse_basis_type=product_source; user-provided or user-approved URLs can use user_approved.
        The server downloads and validates actual image bytes and records the source URL on File:.
        Temporary ChatGPT attachment URLs must use upload_user_image instead.
        For an existing candidate pass candidate_id and rights_evidence to supplement metadata.
        Upload the returned candidate_id through upload_image_candidate.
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
                        preparation_id,
                        rights_holder,
                        reuse_basis,
                        license_name,
                        license_url,
                        attribution_text,
                    )
                )
                or reuse_basis_type != "product_source"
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
            job_id = acquisition_job_id.strip()
            pid = product_id.strip()
            if preparation_id.strip():
                prep_job, prep_pid = await run_sync(
                    _resolve_preparation_job, principal, preparation_id
                )
                job_id = job_id or prep_job
                pid = pid or prep_pid
            result = await run_sync(
                register_external_candidate,
                session.username,
                product_id=pid,
                source_page_url=source_page_url,
                image_url=image_url,
                match_evidence=match_evidence,
                rights_holder=rights_holder,
                reuse_basis=reuse_basis,
                reuse_basis_type=reuse_basis_type,
                license_name=license_name,
                license_url=license_url,
                attribution_text=attribution_text,
                acquisition_job_id=job_id,
                observed_image=observed_image,
                account_id=principal.account_id,
                wiki_id=principal.wiki_id,
            )
        if not use_elicitation or result.get("rights_status") in {
            "verified",
            "attributed",
            "rejected",
        }:
            return result
        if not result.get("sha256"):
            return result
        candidate_id = result["candidate_id"]
        try:
            if ctx is None:
                raise ValueError("no elicitation channel")
            details = await ctx.elicit(
                f"이미지의 출처/라이선스 정보를 입력하세요. {result['source_page_url']}",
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
        candidate_id: str,
        page_title: str,
        preparation_id: str = "",
        ctx: context.Context | None = None,
    ) -> dict:
        """Upload a validated image candidate to MediaWiki and write its source description.

        Accepts candidate_ids from acquire_representative_image or register_external_image.
        Manufacturer/press/retailer/review photos and user-approved URLs can upload directly once
        bytes are verified; the server records the source URL on File:<filename>. Pass
        preparation_id (if the candidate was not already bound) so validate_document automatically
        inserts the filename into an empty infobox photo field, or use set_representative_image on
        an existing page.
        """
        return await _upload_candidate(candidate_id, page_title, preparation_id=preparation_id)

    @mcp.tool(
        title="Upload a user-supplied image",
        annotations=context.WRITE_NEW,
        meta={"openai/fileParams": ["photo"]},
    )
    async def upload_user_image(
        page_title: str,
        photo: context.ChatGPTFile,
        preparation_id: str = "",
        source_url: str = "",
        description: str = "",
    ) -> dict:
        """Upload an image attached by the user in ChatGPT for use as a wiki article photo.

        Verifies actual PNG/JPEG/GIF/WEBP bytes, uploads to MediaWiki without overwriting existing
        files, and records uploader/source info on File:<filename>. Pass preparation_id when
        writing an article so validate_document automatically inserts the filename into an empty
        infobox photo field; for an existing page pass the returned filename to
        set_representative_image.
        """
        return await _upload_user_photo(
            page_title,
            photo.model_dump(),
            preparation_id=preparation_id,
            source_url=source_url,
            description=description,
        )

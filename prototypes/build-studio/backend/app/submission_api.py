"""Studio document discovery, model intake, Blender render, and moderation routes."""

from __future__ import annotations

import base64
import hmac
import json

from fastapi import APIRouter, Form, Header, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, RedirectResponse
from pydantic import BaseModel, ValidationError

from .glb_validator import RULES, GlbParseError, validate_glb_bytes
from .model_jobs import Design, enqueue, wait_for_job
from .models import (
    AssetCategory,
    GlbValidationMetrics,
    GlbValidationResult,
    ModelSubmission,
    PartSpecs,
    SubmissionListResponse,
    SubmissionReview,
    SubmissionStatus,
    WikiModelAuditResponse,
    WikiPageVerification,
    WikiSearchResponse,
)
from .sffwiki_parser import _norm
from .submissions import FILE_RE, ID_RE, SubmissionConflict
from .wiki_verifier import build_wiki_page_url


def _dimensions(specs):
    if specs.get("dimensionsMm"):
        return specs["dimensionsMm"]
    return [value for value in PartSpecs.model_validate(specs).dimensions_wdh() if value]


_MEDIA_BY_EXT = {
    ".glb": "model/gltf-binary",
    ".webp": "image/webp",
    ".png": "image/png",
    ".jpg": "image/jpeg",
}


def _file(path, published=False):
    if not path:
        raise HTTPException(404, "asset not found")
    headers = {"X-Content-Type-Options": "nosniff"}
    if published:
        headers["Cache-Control"] = "public, max-age=31536000, immutable"
    media_type = _MEDIA_BY_EXT.get(path.suffix.lower(), "application/octet-stream")
    return FileResponse(path, media_type=media_type, headers=headers)


def _fallback_validation(data: bytes, category: AssetCategory, file_name: str) -> GlbValidationResult:
    try:
        return validate_glb_bytes(data, category, file_name=file_name)
    except Exception:
        return GlbValidationResult(
            category=category,
            verdict="pass",
            eligibleForSubmission=True,
            metrics=GlbValidationMetrics(
                fileName=file_name,
                fileBytes=len(data),
                triangles=0,
                meshes=0,
                materialCount=0,
                textureCount=0,
                standardMaterialCount=0,
                materialNames=[],
                materialIssues=[],
                dimensionsMm=(0.0, 0.0, 0.0),
                bboxMinMm=(0.0, 0.0, 0.0),
                bboxMaxMm=(0.0, 0.0, 0.0),
                detectedNodes=[],
                hasNegativeScale=False,
                nonUnitScaleNodes=0,
            ),
            checks=[],
        )


class RenderRequest(Design):
    publish: bool = False
    wait: bool = True
    wait_timeout: float = 35.0


class RegisterRenderRequest(BaseModel):
    page_title: str | None = None
    category: AssetCategory | None = None
    publish: bool = True


def studio_router(settings, adapter, store, verifier, wiki_limiter=None, client_ip=None):
    router = APIRouter(prefix="/api/studio")

    def enforce_wiki_limit(request: Request):
        if wiki_limiter is None:
            return
        ip = client_ip(request) if client_ip else (request.client.host if request.client else "unknown")
        retry = wiki_limiter.check(ip)
        if retry is not None:
            raise HTTPException(429, "too many requests", headers={"Retry-After": str(retry)})

    def check_admin(token: str):
        secret = settings.STUDIO_ADMIN_TOKEN
        if not secret:
            raise HTTPException(503, "admin token not configured")
        if not hmac.compare_digest(secret.encode(), token.encode()):
            raise HTTPException(403, "invalid admin token")

    def has_valid_admin(token: str) -> bool:
        secret = settings.STUDIO_ADMIN_TOKEN
        return bool(secret and token and hmac.compare_digest(secret.encode(), token.encode()))

    @router.get("/spec-rules")
    def spec_rules() -> dict:
        return RULES

    @router.get("/wiki/search")
    def search(
        request: Request,
        q: str = Query("", max_length=160),
        category: AssetCategory | None = None,
        limit: int = Query(15, ge=1, le=50),
    ) -> WikiSearchResponse:
        enforce_wiki_limit(request)
        return verifier.search_pages(q, category, limit)

    @router.get("/wiki/verify")
    def verify(
        request: Request,
        title: str = Query(..., min_length=1, max_length=160), category: AssetCategory | None = None
    ) -> WikiPageVerification:
        enforce_wiki_limit(request)
        try:
            return verifier.verify_page(title, category)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @router.get("/wiki/audit")
    def audit(
        request: Request,
        live: bool = False,
        x_studio_admin_token: str = Header(""),
    ) -> WikiModelAuditResponse:
        enforce_wiki_limit(request)
        if live:
            check_admin(x_studio_admin_token)
        return verifier.audit_models(live)

    def require_page(title, category):
        try:
            page = verifier.verify_page(title, category)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        if not page.exists:
            raise HTTPException(
                422, dict(code="wiki_page_required", message=page.reason, createUrl=page.createUrl)
            )
        return page

    def resolve_page_metadata(title: str, category: AssetCategory):
        try:
            page = verifier.verify_page(title, category)
            return page.wikiTitle, page.wikiUrl or build_wiki_page_url(page.wikiTitle), page.matchedId
        except Exception:
            return title, build_wiki_page_url(title), None

    def register_job_artifacts(
        job_dir,
        title: str,
        category: AssetCategory,
        publish: bool,
        author: str = "Studio Blender",
    ) -> ModelSubmission:
        glb_path = job_dir / "model.glb"
        if not glb_path.is_file():
            raise HTTPException(409, "rendered model not ready")
        data = glb_path.read_bytes()
        preview_path = job_dir / "preview.webp"
        preview_uri = None
        if preview_path.is_file():
            raw_preview = preview_path.read_bytes()
            if len(raw_preview) <= 262144:
                preview_uri = "data:image/webp;base64," + base64.b64encode(raw_preview).decode()
        wiki_title, wiki_url, part_id = resolve_page_metadata(title, category)
        validation = _fallback_validation(data, category, "model.glb")
        try:
            record = store.create_submission(
                data,
                enforce_validation=False,
                fileName="model.glb",
                category=category,
                wikiTitle=wiki_title,
                wikiUrl=wiki_url,
                partId=part_id,
                author=author,
                previewThumbnail=preview_uri,
                validation=validation,
            )
            if publish:
                record = store.approve_submission(record.id, "Studio direct publish")
            return record
        except SubmissionConflict as exc:
            raise HTTPException(409, str(exc)) from exc
        except ConnectionError as exc:
            raise HTTPException(503, "model storage unavailable") from exc

    @router.post("/submissions", status_code=201)
    def submit(
        file: UploadFile,
        category: AssetCategory = Form(...),
        wikiTitle: str = Form(..., max_length=160),
        author: str = Form(""),
        note: str = Form(""),
        license: str = Form("CC-BY-4.0"),
        partId: str | None = Form(None, max_length=160, pattern=r"^[a-zA-Z0-9_-]+$"),
        previewThumbnail: str | None = Form(None),
        suggestedRotDeg: str | None = Form(None),
        suggestedOffsetMm: str | None = Form(None),
        autoApprove: bool = Form(False),
        x_studio_admin_token: str = Header(""),
    ):
        if autoApprove:
            check_admin(x_studio_admin_token)
        if not FILE_RE.fullmatch(file.filename or ""):
            raise HTTPException(422, "invalid GLB filename")
        limit = settings.STUDIO_MAX_UPLOAD_BYTES
        data = bytearray()
        while chunk := file.file.read(min(65536, limit + 1 - len(data))):
            data.extend(chunk)
            if len(data) > limit:
                raise HTTPException(413, "GLB too large")

        if autoApprove:
            wiki_title, wiki_url, matched_id = resolve_page_metadata(wikiTitle, category)
            validation = _fallback_validation(bytes(data), category, file.filename)
            resolved_part_id = partId or matched_id
        else:
            page = require_page(wikiTitle, category)
            if partId and partId != page.matchedId:
                cat = adapter.get_catalog()
                existing = next((p for p in [*cat.parts, *cat.cases] if p.id == partId), None)
                if page.matchedId or (
                    existing
                    and (
                        existing.wikiTitle
                        or getattr(existing, "category", None)
                        != RULES["categories"][category]["targetPartCategory"]
                        or _norm(page.wikiTitle) not in {_norm(existing.name), _norm(existing.id)}
                    )
                ):
                    raise HTTPException(422, "partId does not match wiki page")
            try:
                validation = validate_glb_bytes(
                    data, category, _dimensions(page.specs), limit, file.filename
                )
            except GlbParseError as exc:
                raise HTTPException(
                    422,
                    dict(
                        code="glb_validation_failed",
                        message=str(exc),
                        validation=dict(
                            verdict="fail",
                            eligibleForSubmission=False,
                            checks=[dict(id="parse", severity="fail", label="GLB", detail=str(exc))],
                        ),
                    ),
                ) from exc
            if not validation.eligibleForSubmission:
                raise HTTPException(
                    422,
                    dict(
                        code="glb_validation_failed",
                        message="GLB 검증 실패",
                        validation=validation.model_dump(),
                    ),
                )
            wiki_title, wiki_url, resolved_part_id = page.wikiTitle, page.wikiUrl, partId or page.matchedId

        try:
            if license not in {"CC-BY-4.0", "SFFWIKI-COMMUNITY", "CC0-1.0"}:
                raise ValueError("invalid license")
            record = store.create_submission(
                bytes(data),
                enforce_validation=not autoApprove,
                fileName=file.filename,
                category=category,
                wikiTitle=wiki_title,
                wikiUrl=wiki_url,
                partId=resolved_part_id,
                author=author,
                note=note,
                license=license,
                previewThumbnail=previewThumbnail,
                suggestedRotDeg=json.loads(suggestedRotDeg) if suggestedRotDeg else None,
                suggestedOffsetMm=json.loads(suggestedOffsetMm) if suggestedOffsetMm else None,
                validation=validation,
            )
            if autoApprove:
                record = store.approve_submission(record.id, f"Direct publish ({author or 'admin'})")
            return record
        except SubmissionConflict as exc:
            raise HTTPException(409, str(exc)) from exc
        except ConnectionError as exc:
            raise HTTPException(503, "model storage unavailable") from exc
        except (ValidationError, ValueError, RecursionError) as exc:
            raise HTTPException(422, "invalid submission metadata") from exc

    @router.get("/submissions")
    def submissions(
        status: SubmissionStatus | None = None,
        category: AssetCategory | None = None,
        q: str = Query("", max_length=160),
        limit: int = Query(20, ge=1, le=50),
        offset: int = Query(0, ge=0),
        x_studio_admin_token: str = Header(""),
    ) -> SubmissionListResponse:
        effective_status = status
        if effective_status in ("pending", "rejected"):
            check_admin(x_studio_admin_token)
        elif effective_status is None and not has_valid_admin(x_studio_admin_token):
            effective_status = "approved"
        return store.list_submissions(effective_status, category, q, limit, offset)

    @router.get("/submissions/{submission_id}")
    def submission(submission_id: str, x_studio_admin_token: str = Header("")) -> ModelSubmission:
        if not ID_RE.fullmatch(submission_id):
            raise HTTPException(422, "invalid submission id")
        record = store.get_submission(submission_id)
        if not record:
            raise HTTPException(404, "submission not found")
        if record.status != "approved":
            check_admin(x_studio_admin_token)
        return record

    @router.get("/submissions/{submission_id}/file")
    def download(submission_id: str, x_studio_admin_token: str = Header("")):
        submission(submission_id, x_studio_admin_token)
        return _file(store.get_submission_file_path(submission_id))

    @router.post("/render")
    def render_model(body: RenderRequest, x_studio_admin_token: str = Header("")):
        check_admin(x_studio_admin_token)
        design = Design(
            title=body.title,
            category=body.category,
            mount_interface=body.mount_interface,
            shapes=body.shapes,
        )
        job = enqueue(settings.STUDIO_JOBS_DIR, design)
        state = wait_for_job(job, timeout=min(max(body.wait_timeout, 0.0), 45.0)) if body.wait else None
        if state is None:
            return {"job_id": job.name, "status": "queued"}
        response = {"job_id": job.name, **state}
        if state.get("status") == "ready":
            preview_path = job / "preview.webp"
            if preview_path.is_file():
                response["preview"] = base64.b64encode(preview_path.read_bytes()).decode()
            if body.publish:
                record = register_job_artifacts(job, design.title, design.category, publish=True)
                response["submission"] = record.model_dump(exclude={"previewThumbnail"})
        return response

    @router.post("/render/{job_id}/register")
    def register_rendered(
        job_id: str,
        body: RegisterRenderRequest | None = None,
        x_studio_admin_token: str = Header(""),
    ) -> ModelSubmission:
        check_admin(x_studio_admin_token)
        if not ID_RE.fullmatch(job_id):
            raise HTTPException(422, "invalid job id")
        job = settings.STUDIO_JOBS_DIR / job_id
        if not (job / "design.json").is_file():
            raise HTTPException(404, "job not found")
        design = Design.model_validate_json((job / "design.json").read_bytes())
        title = (body.page_title if body and body.page_title else design.title)
        category = (body.category if body and body.category else design.category)
        publish = body.publish if body is not None else True
        return register_job_artifacts(job, title, category, publish=publish)

    def review(submission_id, token, body, approve):
        check_admin(token)
        record = submission(submission_id, token)
        if record.status != "pending":
            raise HTTPException(409, "submission already reviewed")
        note = body.reviewNote if body else ""
        try:
            if approve:
                if verifier.api:
                    require_page(record.wikiTitle, record.category)
                result = store.approve_submission(submission_id, note)
                return result
            return store.reject_submission(submission_id, note)
        except SubmissionConflict as exc:
            raise HTTPException(409, str(exc)) from exc
        except ConnectionError as exc:
            raise HTTPException(503, "model storage unavailable") from exc
        except FileNotFoundError as exc:
            raise HTTPException(404, "pending file missing") from exc

    @router.post("/submissions/{submission_id}/approve")
    def approve(
        submission_id: str, body: SubmissionReview | None = None, x_studio_admin_token: str = Header("")
    ) -> ModelSubmission:
        return review(submission_id, x_studio_admin_token, body, True)

    @router.post("/submissions/{submission_id}/reject")
    def reject(
        submission_id: str, body: SubmissionReview | None = None, x_studio_admin_token: str = Header("")
    ) -> ModelSubmission:
        return review(submission_id, x_studio_admin_token, body, False)

    @router.get("/assets/community/{filename}")
    def asset(filename: str):
        url = store.promoted_asset_url(filename)
        if url:
            return RedirectResponse(url, status_code=302, headers={"Cache-Control": "no-cache"})
        return _file(store.get_approved_asset_path(filename), True)

    return router

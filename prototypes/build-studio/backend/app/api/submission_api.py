"""Studio discovery, model intake, render, and moderation routes (auth: submission_auth; logic: submission_services)."""

from __future__ import annotations

import json
import re
from threading import BoundedSemaphore

from fastapi import APIRouter, Form, Header, HTTPException, Query, Request, Response, UploadFile
from fastapi.responses import FileResponse, RedirectResponse
from pydantic import BaseModel, Field, ValidationError

from ..adapters.converter import ConvertedGlbTooLarge, ConversionFailed, ConverterUnavailable, convert_to_glb
from ..domain.glb_validator import RULES
from ..adapters.model_jobs import CONVERT_EXTENSIONS, Design, enqueue, wait_for_job
from ..domain.models import (
    AssetCategory,
    ModelSubmission,
    SubmissionListResponse,
    SubmissionReview,
    SubmissionSource,
    SubmissionStatus,
    SubmissionType,
    WikiModelAuditResponse,
    WikiPageVerification,
    WikiSearchResponse,
)
from .submission_auth import _ON_BEHALF_RE, AUTH_MESSAGES, Actor, SubmissionAuthContext
from ..services.submission_services import (
    LICENSES,
    SubmissionServices,
    _dimensions,
    _fallback_validation,
    _job_artifacts_payload,
    _summarize_validation,
)
from ..adapters.submissions import FILE_RE, _atomic_write
from ..adapters.wiki_auth import WikiPageCreator, WikiSessionAuth

# Re-exported for backwards compatibility with callers importing from this module.
__all__ = [
    "AUTH_MESSAGES",
    "LICENSES",
    "Actor",
    "RegisterRenderRequest",
    "RenderRequest",
    "_ON_BEHALF_RE",
    "_dimensions",
    "_fallback_validation",
    "_file",
    "_job_artifacts_payload",
    "_summarize_validation",
    "studio_router",
]

_MEDIA_BY_EXT = {
    ".glb": "model/gltf-binary",
    ".webp": "image/webp",
    ".png": "image/png",
    ".jpg": "image/jpeg",
}
_JOB_OWNER_MISMATCH = dict(code="job_owner_mismatch", message="다른 계정의 렌더 작업입니다.")


def _file(path, published=False):
    if not path:
        raise HTTPException(404, "asset not found")
    headers = {"X-Content-Type-Options": "nosniff"}
    if published:
        headers["Cache-Control"] = "public, max-age=31536000, immutable"
    media_type = _MEDIA_BY_EXT.get(path.suffix.lower(), "application/octet-stream")
    return FileResponse(path, media_type=media_type, headers=headers)


def _read_upload(file: UploadFile, limit: int, chunk_size: int, detail: str) -> bytes:
    data = bytearray()
    while chunk := file.file.read(min(chunk_size, limit + 1 - len(data))):
        data.extend(chunk)
        if len(data) > limit:
            raise HTTPException(413, detail)
    return bytes(data)


class RenderRequest(Design):
    publish: bool = False
    wait: bool = True
    wait_timeout: float = 35.0
    submission_type: SubmissionType | None = None
    license: str = "CC-BY-4.0"


class RegisterRenderRequest(BaseModel):
    page_title: str | None = None
    category: AssetCategory | None = None
    publish: bool = True
    submission_type: SubmissionType | None = None
    note: str = Field(default="", max_length=2000)
    license: str = "CC-BY-4.0"


def studio_router(settings, adapter, store, verifier, wiki_limiter=None, client_ip=None, wiki_auth=None,
                  render_limiter=None, wiki_editor=None, converter=None,
                  read_limiter=None, auth_miss_limiter=None):
    router = APIRouter(prefix="/api/studio")
    wiki_auth = wiki_auth or WikiSessionAuth(settings)
    wiki_editor = wiki_editor or WikiPageCreator(settings)
    convert_slots = BoundedSemaphore(2)
    converter = converter or convert_to_glb
    auth = SubmissionAuthContext(
        settings, wiki_auth, client_ip=client_ip, wiki_limiter=wiki_limiter, read_limiter=read_limiter,
        auth_miss_limiter=auth_miss_limiter, render_limiter=render_limiter,
    )
    services = SubmissionServices(settings, adapter, store, verifier, auth, wiki_editor)

    @router.get("/me")
    def me(request: Request, response: Response) -> dict:
        response.headers["Cache-Control"] = "no-store"
        auth.enforce_wiki_limit(request)
        cookie_header = request.headers.get("cookie") or ""
        auth.enforce_auth_miss_limit(request, cookie_header)
        return auth.session_status(cookie_header)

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
        auth.enforce_wiki_limit(request)
        return verifier.search_pages(q, category, limit)

    @router.get("/wiki/verify")
    def verify(
        request: Request,
        title: str = Query(..., min_length=1, max_length=160), category: AssetCategory | None = None
    ) -> WikiPageVerification:
        auth.enforce_wiki_limit(request)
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
        auth.enforce_wiki_limit(request)
        if live:
            auth.check_admin(x_studio_admin_token)
        return verifier.audit_models(live)

    @router.post("/submissions", status_code=201)
    def submit(
        request: Request,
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
        submissionType: SubmissionType | None = Form(None),
        sourceChannel: SubmissionSource | None = Form(None),
        x_studio_admin_token: str = Header(""),
        x_studio_service_token: str = Header(""),
        x_studio_on_behalf_of: str = Header(""),
    ):
        actor = auth.resolve_actor(request, x_studio_admin_token, x_studio_service_token,
                                   x_studio_on_behalf_of, browser=True)
        if actor.kind == "anonymous" and autoApprove:
            auth.check_admin(x_studio_admin_token)
        if actor.verified:
            author = actor.username
        if actor.kind in ("browser", "anonymous"):
            channel = "web_upload"
        else:
            channel = sourceChannel or ("gpt_plugin" if actor.username else "web_upload")
        if not FILE_RE.fullmatch(file.filename or ""):
            raise HTTPException(422, "invalid GLB filename")
        data = _read_upload(file, settings.STUDIO_MAX_UPLOAD_BYTES, 65536, "GLB too large")
        return services.create_upload_submission(
            actor, data, file_name=file.filename, category=category, wiki_title_in=wikiTitle,
            author=author, note=note, license=license, part_id=partId, preview_thumbnail=previewThumbnail,
            suggested_rot=suggestedRotDeg, suggested_offset=suggestedOffsetMm, auto_approve=autoApprove,
            submission_type=submissionType, channel=channel,
        )

    @router.post("/convert")
    def convert(
        request: Request,
        file: UploadFile,
        category: AssetCategory = Form(...),
        mountInterface: str = Form("", max_length=60),
        x_studio_admin_token: str = Header(""),
    ):
        """Convert .blend/.fbx/.obj/.stl/.ply/.gltf to GLB through the offline Blender worker."""
        actor = auth.resolve_actor(request, x_studio_admin_token, "", "", browser=True)
        name = file.filename or ""
        ext = ("." + name.rsplit(".", 1)[-1].lower()) if "." in name else ""
        if ext not in CONVERT_EXTENSIONS:
            raise HTTPException(422, dict(
                code="unsupported_format",
                message="지원 형식: " + ", ".join(CONVERT_EXTENSIONS) + " (.glb는 변환 없이 바로 검수)",
            ))
        if mountInterface and not re.fullmatch(r"[a-z0-9_.-]{3,60}", mountInterface):
            raise HTTPException(422, "invalid mountInterface")
        auth.enforce_render_limit(request, actor)
        if not convert_slots.acquire(blocking=False):
            raise HTTPException(429, dict(code="converter_busy", message="변환 작업이 진행 중입니다. 잠시 후 다시 시도하세요."))
        try:
            data = _read_upload(file, settings.STUDIO_MAX_CONVERT_BYTES, 1 << 20, "modeling file too large")
            if not data:
                raise HTTPException(422, dict(code="conversion_failed", message="빈 파일입니다."))
            rules = RULES["categories"][category]
            interface = mountInterface or rules.get("mountInterface") or (rules.get("mountInterfaces") or [""])[0]
            result = converter(settings, data, ext, category, interface)
        except ConverterUnavailable as exc:
            raise HTTPException(503, dict(
                code="converter_unavailable",
                message="변환 서버(Blender)가 응답하지 않습니다. 잠시 후 다시 시도하거나 .glb로 직접 내보내 주세요.",
            )) from exc
        except ConvertedGlbTooLarge as exc:
            raise HTTPException(413, dict(code="converted_glb_too_large")) from exc
        except ConversionFailed as exc:
            raise HTTPException(422, dict(code="conversion_failed", message=str(exc))) from exc
        finally:
            convert_slots.release()
        if len(result.glb) > settings.STUDIO_MAX_UPLOAD_BYTES:
            raise HTTPException(413, dict(code="converted_glb_too_large"))
        return Response(
            result.glb,
            media_type="model/gltf-binary",
            headers={
                "X-Converted-From": ext,
                "X-Auto-Mate-Primary": "true" if result.auto_mate_primary else "false",
                "Cache-Control": "no-store",
            },
        )

    @router.get("/submissions")
    def submissions(
        request: Request,
        status: SubmissionStatus | None = None,
        category: AssetCategory | None = None,
        q: str = Query("", max_length=160),
        limit: int = Query(20, ge=1, le=50),
        offset: int = Query(0, ge=0),
        x_studio_admin_token: str = Header(""),
    ) -> SubmissionListResponse:
        auth.enforce_read_limit(request)
        effective_status = status
        if effective_status in ("pending", "rejected"):
            auth.check_admin(x_studio_admin_token)
        elif effective_status is None and not auth.has_valid_admin(x_studio_admin_token):
            effective_status = "approved"
        return store.list_submissions(effective_status, category, q, limit, offset)

    @router.get("/submissions/{submission_id}")
    def submission(submission_id: str, x_studio_admin_token: str = Header("")) -> ModelSubmission:
        return services.get_submission(submission_id, x_studio_admin_token)

    @router.get("/submissions/{submission_id}/file")
    def download(submission_id: str, x_studio_admin_token: str = Header("")):
        services.get_submission(submission_id, x_studio_admin_token)
        return _file(store.get_submission_file_path(submission_id))

    @router.post("/render")
    def render_model(
        request: Request,
        body: RenderRequest,
        x_studio_admin_token: str = Header(""),
        x_studio_service_token: str = Header(""),
        x_studio_on_behalf_of: str = Header(""),
    ):
        actor = auth.resolve_actor(request, x_studio_admin_token, x_studio_service_token,
                                   x_studio_on_behalf_of, browser=False)
        try:
            design = Design(
                title=body.title,
                category=body.category,
                mount_interface=body.mount_interface,
                shapes=body.shapes,
            )
        except ValidationError as exc:
            raise HTTPException(422, exc.errors(include_url=False, include_context=False)) from exc
        auth.enforce_render_limit(request, actor)
        job = enqueue(settings.STUDIO_JOBS_DIR, design)
        _atomic_write(job / "meta.json", json.dumps(
            {"owner": actor.username or None, "admin": actor.kind == "admin"}).encode())
        state = wait_for_job(job, timeout=min(max(body.wait_timeout, 0.0), 45.0)) if body.wait else None
        existing = services.existing_model_info(design.title, design.category)
        if state is None:
            return {"job_id": job.name, "status": "queued", "existing_model": existing}
        response = {"job_id": job.name, **state, "existing_model": existing}
        if state.get("status") == "ready":
            response.update(_job_artifacts_payload(job, design.category, max_bytes=settings.STUDIO_MAX_UPLOAD_BYTES))
            if body.publish:
                val = response.get("validation")
                if not val or not val.get("eligible"):
                    response["publish_blocked"] = True
                else:
                    record = services.register_job_artifacts(
                        job, design.title, design.category, publish=True, actor=actor, job_id=job.name,
                        submission_type=body.submission_type, license=body.license,
                    )
                    response["submission"] = record.model_dump(exclude={"previewThumbnail"})
        return response

    @router.get("/render/{job_id}")
    def get_render_job(
        request: Request,
        job_id: str,
        x_studio_admin_token: str = Header(""),
        x_studio_service_token: str = Header(""),
        x_studio_on_behalf_of: str = Header(""),
    ):
        actor = auth.resolve_actor(request, x_studio_admin_token, x_studio_service_token,
                                   x_studio_on_behalf_of, browser=False)
        job = services.load_job(job_id)
        if (actor.kind != "admin" and services.read_owner(job) != actor.username
                and not services.is_published_reference(job_id)):
            raise HTTPException(403, _JOB_OWNER_MISMATCH)
        design = Design.model_validate_json((job / "design.json").read_bytes())
        base = {"job_id": job_id, "design": design.model_dump(mode="json")}
        result_path = job / "result.json"
        if not result_path.is_file():
            return {**base, "status": "queued"}
        state = json.loads(result_path.read_text())
        response = {**base, **state}
        if state.get("status") == "ready":
            response.update(_job_artifacts_payload(job, design.category, max_bytes=settings.STUDIO_MAX_UPLOAD_BYTES))
        return response

    @router.post("/render/{job_id}/register")
    def register_rendered(
        request: Request,
        job_id: str,
        body: RegisterRenderRequest | None = None,
        x_studio_admin_token: str = Header(""),
        x_studio_service_token: str = Header(""),
        x_studio_on_behalf_of: str = Header(""),
    ) -> ModelSubmission:
        actor = auth.resolve_actor(request, x_studio_admin_token, x_studio_service_token,
                                   x_studio_on_behalf_of, browser=False)
        job = services.load_job(job_id)
        if actor.kind != "admin" and services.read_owner(job) != actor.username:
            raise HTTPException(403, _JOB_OWNER_MISMATCH)
        result_path = job / "result.json"
        if result_path.is_file():
            state = json.loads(result_path.read_text())
            if state.get("status") != "ready":
                raise HTTPException(409, state.get("reason") or "rendered model not ready")
        if not (job / "model.glb").is_file():
            raise HTTPException(409, "rendered model not ready")
        design = Design.model_validate_json((job / "design.json").read_bytes())
        if body and body.category and body.category != design.category:
            raise HTTPException(
                422, f"category mismatch: rendered as '{design.category}', cannot register as '{body.category}'")
        val = _summarize_validation(job / "model.glb", design.category, settings.STUDIO_MAX_UPLOAD_BYTES)
        if not val or not val.get("eligible"):
            raise HTTPException(422, {"code": "glb_validation_failed", "validation": val})
        body = body or RegisterRenderRequest()
        return services.register_job_artifacts(
            job, body.page_title or design.title, design.category, publish=body.publish, actor=actor,
            job_id=job_id, submission_type=body.submission_type, license=body.license, note=body.note,
        )

    @router.post("/submissions/{submission_id}/approve")
    def approve(
        submission_id: str, body: SubmissionReview | None = None, x_studio_admin_token: str = Header("")
    ) -> ModelSubmission:
        return services.review_submission(submission_id, x_studio_admin_token, body, True)

    @router.post("/submissions/{submission_id}/reject")
    def reject(
        submission_id: str, body: SubmissionReview | None = None, x_studio_admin_token: str = Header("")
    ) -> ModelSubmission:
        return services.review_submission(submission_id, x_studio_admin_token, body, False)

    @router.get("/assets/community/{filename}")
    def asset(filename: str):
        url = store.promoted_asset_url(filename)
        if url:
            return RedirectResponse(url, status_code=302, headers={"Cache-Control": "no-cache"})
        return _file(store.get_approved_asset_path(filename), True)

    return router

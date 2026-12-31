"""Studio discovery, model intake, render, and moderation routes (auth: submission_auth; logic: submission_services)."""

from __future__ import annotations

import json
import re
from threading import BoundedSemaphore
from typing import Optional

from fastapi import APIRouter, Form, Header, HTTPException, Query, Request, Response, UploadFile
from fastapi.responses import FileResponse, RedirectResponse
from pydantic import BaseModel, Field, ValidationError

from ..adapters.converter import ConvertedGlbTooLarge, ConversionFailed, ConverterUnavailable, convert_to_glb
from ..domain.glb_validator import RULES
from ..adapters.model_jobs import (CONVERT_EXTENSIONS, Design, JobStorageUnavailable, RenderQueueFull, enqueue,
                                   wait_for_job)
from ..adapters.storage import RateLimiter
from ..domain.models import (
    ApiTokenCreateRequest,
    ApiTokenCreateResponse,
    ApiTokenListResponse,
    ApiTokenRevokeResponse,
    AssetCategory,
    AssetSlot,
    CatalogDeletionRequest,
    GlbValidateResponse,
    ModelDeleteResponse,
    ModelDeleteSlot,
    ModelDetailResponse,
    ModelFinishesResponse,
    ModelFinishesUpdateRequest,
    ModelRevisionListResponse,
    ModelRollbackRequest,
    ModelRollbackResponse,
    ModelSubmission,
    SubmissionDiscardResponse,
    SubmissionListResponse,
    SubmissionReview,
    SubmissionSource,
    SubmissionStatus,
    SubmissionType,
    UploadSessionCreateRequest,
    UploadSessionCreateResponse,
    WikiModelAuditResponse,
    WikiPageVerification,
    WikiSearchResponse,
)
from ..domain.ports import TokenRepository
from .http_guards import _ON_BEHALF_RE
from .submission_auth import AUTH_MESSAGES, Actor, SubmissionAuthContext, extract_bearer_token
from ..services.submission_services import (
    LICENSES,
    SubmissionServices,
    _dimensions,
    _fallback_validation,
    _job_artifacts_payload,
    _summarize_validation,
)
from ..adapters.submissions import FILE_RE
from ..adapters.tokens import TokenLimitExceeded, TokenStore
from ..adapters.wiki_auth import WikiPageCreator, WikiSessionAuth, WikiUser

# Re-exported for backwards compatibility with callers importing from this module.
__all__ = [
    "AUTH_MESSAGES",
    "LICENSES",
    "Actor",
    "DraftPublishRequest",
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
_TOKEN_ID_RE = re.compile(r"[A-Za-z0-9_-]{1,64}")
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


class DraftPublishRequest(BaseModel):
    note: Optional[str] = Field(default=None, max_length=2000)


def studio_router(settings, adapter, store, verifier, wiki_limiter=None, client_ip=None, wiki_auth=None,
                  render_limiter=None, wiki_editor=None, converter=None,
                  read_limiter=None, auth_miss_limiter=None, validate_limiter=None,
                  token_store: TokenRepository | None = None,
                  anon_hour_limiter: RateLimiter | None = None, anon_day_limiter: RateLimiter | None = None,
                  admin_failure_limiter: RateLimiter | None = None):
    router = APIRouter(prefix="/api/studio")
    wiki_auth = wiki_auth or WikiSessionAuth(settings)
    wiki_editor = wiki_editor or WikiPageCreator(settings)
    tokens: TokenRepository = token_store or TokenStore(settings)
    convert_slots = BoundedSemaphore(2)
    render_wait_slots = BoundedSemaphore(settings.STUDIO_RENDER_WAIT_SLOTS)
    converter = converter or convert_to_glb
    anon_hour_limiter = anon_hour_limiter or RateLimiter(
        settings.STUDIO_ANON_UPLOAD_RATE_LIMIT_PER_HOUR, window_sec=3600.0)
    anon_day_limiter = anon_day_limiter or RateLimiter(
        settings.STUDIO_ANON_UPLOAD_RATE_LIMIT_PER_DAY, window_sec=86400.0)
    auth = SubmissionAuthContext(
        settings, wiki_auth, client_ip=client_ip, wiki_limiter=wiki_limiter, read_limiter=read_limiter,
        auth_miss_limiter=auth_miss_limiter, render_limiter=render_limiter,
        validate_limiter=validate_limiter, token_store=tokens,
        anon_hour_limiter=anon_hour_limiter, anon_day_limiter=anon_day_limiter,
        admin_failure_limiter=admin_failure_limiter or RateLimiter(settings.STUDIO_ADMIN_FAILURE_RATE_LIMIT_PER_MIN),
    )
    services = SubmissionServices(settings, adapter, store, verifier, auth, wiki_editor)

    def read_glb(file: UploadFile) -> tuple[str, bytes]:
        file_name = file.filename or ""
        if not FILE_RE.fullmatch(file_name):
            raise HTTPException(422, "invalid GLB filename")
        return file_name, _read_upload(file, settings.STUDIO_MAX_UPLOAD_BYTES, 65536, "GLB too large")

    def private_wiki_request(request: Request, response: Response) -> None:
        response.headers["Cache-Control"] = "no-store"
        auth.enforce_wiki_limit(request)

    def session_reader(request: Request) -> Actor | None:
        auth.enforce_auth_miss_limit(request, request.headers.get("cookie") or "")
        return auth.resolve_session_actor(request)

    def token_reader(request: Request, *, allow_upload_session: bool = False) -> Actor:
        actor = auth.resolve_pat_actor(request, allow_upload_session=allow_upload_session)
        auth.require_scope(actor, "models:read", "models:submit")
        return actor

    def require_submission_binding(actor: Actor | None, submission_id: str) -> None:
        """Upload sessions may only touch submissions for their own page and category."""
        if actor is not None and actor.kind == "upload_session":
            record = services.load_submission(submission_id)
            auth.require_upload_binding(actor, record.category, record.wikiTitle)

    def draft_writer(request: Request, submission_id: str, admin: str, service: str, behalf: str) -> Actor:
        actor = auth.resolve_actor(request, admin, service, behalf, browser=True, allow_upload_session=True)
        auth.require_scope(actor, "models:submit")
        auth.identify_service_account(actor)
        require_submission_binding(actor, submission_id)
        return actor

    def readable_submission(request: Request, submission_id: str, admin_token: str) -> ModelSubmission:
        """Authorize a GET of one submission. A bad Bearer token fails even for public records."""
        auth.enforce_read_limit(request)
        actor: Actor | None = None
        if auth.has_valid_admin(admin_token):
            actor = Actor("admin")
        elif extract_bearer_token(request) is not None:
            actor = token_reader(request, allow_upload_session=True)
            if services.load_submission(submission_id).status != "approved":
                require_submission_binding(actor, submission_id)
        elif not admin_token and services.load_submission(submission_id).status != "approved":
            # Public records never need the session, so they stay readable while the wiki is down.
            actor = session_reader(request)
        elif admin_token and services.load_submission(submission_id).status != "approved":
            auth.check_admin(admin_token, request)
        return services.get_submission_for_actor(submission_id, actor, admin_token)

    @router.get("/me")
    def me(request: Request, response: Response) -> dict:
        private_wiki_request(request, response)
        if extract_bearer_token(request) is not None:
            return auth.pat_status(auth.resolve_pat_actor(request, allow_upload_session=True))
        cookie_header = request.headers.get("cookie") or ""
        auth.enforce_auth_miss_limit(request, cookie_header)
        return auth.session_status(cookie_header)

    # --- personal access tokens (browser session only) ---------------------------------------

    def token_manager(request: Request, response: Response, *, check_csrf: bool) -> WikiUser:
        private_wiki_request(request, response)
        auth.enforce_auth_miss_limit(request, request.headers.get("cookie") or "")
        return auth.require_browser_token_manager(request, check_csrf=check_csrf)

    @router.post("/tokens", response_model=ApiTokenCreateResponse, status_code=201)
    def create_api_token(
        request: Request, response: Response, body: ApiTokenCreateRequest
    ) -> ApiTokenCreateResponse:
        user = token_manager(request, response, check_csrf=True)
        try:
            raw_token, record = tokens.create_token(
                user.username, user.user_id, body.name, list(body.scopes), body.expiresInDays,
                max_per_user=settings.STUDIO_PAT_MAX_PER_USER,
                default_ttl_days=settings.STUDIO_PAT_DEFAULT_TTL_DAYS,
                max_ttl_days=settings.STUDIO_PAT_MAX_TTL_DAYS,
            )
        except TokenLimitExceeded as exc:
            raise HTTPException(409, dict(code="token_limit_exceeded", message=str(exc))) from exc
        except ValueError as exc:
            raise HTTPException(422, dict(code="invalid_token_request", message=str(exc))) from exc
        return ApiTokenCreateResponse(token=raw_token, record=record)

    @router.get("/tokens", response_model=ApiTokenListResponse)
    def list_api_tokens(request: Request, response: Response) -> ApiTokenListResponse:
        user = token_manager(request, response, check_csrf=False)
        return ApiTokenListResponse(tokens=tokens.list_tokens(user.username, user.user_id))

    @router.delete("/tokens/{token_id}", response_model=ApiTokenRevokeResponse)
    def revoke_api_token(token_id: str, request: Request, response: Response) -> ApiTokenRevokeResponse:
        user = token_manager(request, response, check_csrf=True)
        if not _TOKEN_ID_RE.fullmatch(token_id) or not tokens.revoke_token(user.username, token_id, user.user_id):
            raise HTTPException(404, dict(
                code="token_not_found", message="토큰을 찾을 수 없거나 이미 폐기되었습니다."))
        return ApiTokenRevokeResponse(revoked=True, id=token_id)

    # --- upload sessions ----------------------------------------------------------------------

    @router.post("/upload-sessions", response_model=UploadSessionCreateResponse, status_code=201)
    def create_upload_session(
        request: Request,
        response: Response,
        body: UploadSessionCreateRequest,
        x_studio_admin_token: str = Header(""),
        x_studio_service_token: str = Header(""),
        x_studio_on_behalf_of: str = Header(""),
    ) -> UploadSessionCreateResponse:
        """Mint a short-lived token that may only upload one category of model for one wiki page."""
        private_wiki_request(request, response)
        if not x_studio_admin_token and not x_studio_service_token:
            auth.enforce_auth_miss_limit(request, request.headers.get("cookie") or "")
        actor = auth.resolve_upload_session_creator(
            request, x_studio_admin_token, x_studio_service_token, x_studio_on_behalf_of)
        # Bind to the canonical title: drafts are stored under it and checked again when published.
        page = services.lookup_page(body.wikiTitle, body.category)
        raw_token, session = tokens.create_upload_session(
            actor.username, actor.user_id, page.wikiTitle, body.category, body.ttlMinutes,
            is_admin=actor.can_admin_publish,
        )
        return UploadSessionCreateResponse(
            sessionId=session["sessionId"],
            token=raw_token,
            expiresAt=session["expiresAt"],
            wikiTitle=session["wikiTitle"],
            category=session["category"],
            validateUrl="/api/studio/validate",
            convertUrl="/api/studio/convert",
            submitUrl="/api/studio/submissions",
        )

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
            auth.check_admin(x_studio_admin_token, request)
        return verifier.audit_models(live)

    @router.post("/validate", response_model=GlbValidateResponse)
    def validate(
        request: Request,
        file: UploadFile,
        category: AssetCategory = Form(...),
        wikiTitle: str = Form("", max_length=160),
        x_studio_admin_token: str = Header(""),
        x_studio_service_token: str = Header(""),
        x_studio_on_behalf_of: str = Header(""),
    ) -> GlbValidateResponse:
        """Dry run of the submission checks: nothing is stored or published."""
        actor = auth.resolve_actor(request, x_studio_admin_token, x_studio_service_token,
                                   x_studio_on_behalf_of, browser=True, allow_upload_session=True)
        auth.require_scope(actor, "models:validate")
        auth.require_upload_binding(actor, category, wikiTitle.strip() or None)
        auth.enforce_validate_limit(request, actor)
        file_name, data = read_glb(file)
        return services.validate_glb(data, file_name=file_name, category=category, wiki_title=wikiTitle)

    def authorize_model_read(request: Request) -> None:
        """Models are public, but a bad or unscoped Bearer token still fails."""
        auth.enforce_read_limit(request)
        if extract_bearer_token(request) is not None:
            auth.require_scope(auth.resolve_pat_actor(request, allow_upload_session=True), "models:read")

    @router.get("/models/{part_id}", response_model=ModelDetailResponse)
    def model_detail(part_id: str, request: Request) -> ModelDetailResponse:
        authorize_model_read(request)
        return services.get_model_detail(part_id)

    @router.get("/models/{part_id}/revisions", response_model=ModelRevisionListResponse)
    def model_revisions(part_id: str, request: Request, slot: AssetSlot = "primary") -> ModelRevisionListResponse:
        """One slot's history; an AIO's radiator (``slot=radiator``) is numbered separately."""
        authorize_model_read(request)
        return services.list_model_revisions(part_id, slot)

    @router.post("/models/{part_id}/catalog-deletion")
    def catalog_deletion(
        part_id: str,
        request: Request,
        body: CatalogDeletionRequest,
        x_studio_admin_token: str = Header(""),
        x_studio_service_token: str = Header(""),
        x_studio_on_behalf_of: str = Header(""),
    ) -> dict:
        # Private half of MCP's combined deletion. Never accepts PATs, upload sessions or cookies.
        actor = auth.resolve_actor(request, x_studio_admin_token, x_studio_service_token,
                                   x_studio_on_behalf_of, browser=False, allow_pat=False)
        # A quota consumed by the initial check/stage must not prevent compensation.
        if body.phase in ("check", "stage"):
            auth.enforce_render_limit(request, actor)
        auth.identify_service_account(actor)
        return services.catalog_deletion(part_id, body, actor)

    @router.delete("/models/{part_id}", response_model=ModelDeleteResponse)
    def delete_model(
        part_id: str,
        request: Request,
        slot: ModelDeleteSlot = "all",
        note: str = Query("", max_length=500),
        x_studio_admin_token: str = Header(""),
        x_studio_service_token: str = Header(""),
        x_studio_on_behalf_of: str = Header(""),
    ) -> ModelDeleteResponse:
        """Unlist a published model; its files, revisions, and wiki page are kept."""
        actor = auth.resolve_actor(request, x_studio_admin_token, x_studio_service_token,
                                   x_studio_on_behalf_of, browser=True)
        auth.require_scope(actor, "models:submit")
        auth.enforce_render_limit(request, actor)
        auth.identify_service_account(actor)
        return services.delete_model(part_id, actor, slot=slot, note=note)

    @router.put("/models/{part_id}/finishes", response_model=ModelFinishesResponse)
    def update_model_finishes(
        part_id: str,
        request: Request,
        body: ModelFinishesUpdateRequest,
        x_studio_admin_token: str = Header(""),
        x_studio_service_token: str = Header(""),
        x_studio_on_behalf_of: str = Header(""),
    ) -> ModelFinishesResponse:
        """Set or clear custom/two-tone color finishes for a case or part model."""
        actor = auth.resolve_actor(request, x_studio_admin_token, x_studio_service_token,
                                   x_studio_on_behalf_of, browser=True)
        auth.require_scope(actor, "models:submit")
        auth.enforce_render_limit(request, actor)
        auth.identify_service_account(actor)
        return services.update_model_finishes(part_id, body, actor)

    @router.post("/models/{part_id}/rollback", response_model=ModelRollbackResponse)
    def rollback_model(
        part_id: str,
        request: Request,
        body: ModelRollbackRequest,
        x_studio_admin_token: str = Header(""),
        x_studio_service_token: str = Header(""),
        x_studio_on_behalf_of: str = Header(""),
    ) -> ModelRollbackResponse:
        actor = auth.resolve_actor(request, x_studio_admin_token, x_studio_service_token,
                                   x_studio_on_behalf_of, browser=True)
        auth.require_scope(actor, "models:submit")
        auth.enforce_render_limit(request, actor)
        auth.identify_service_account(actor)
        return services.rollback_model_revision(
            part_id, body.targetRevision, actor, note=body.note, asset_slot=body.assetSlot)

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
        draft: bool = Form(False),
        x_studio_admin_token: str = Header(""),
        x_studio_service_token: str = Header(""),
        x_studio_on_behalf_of: str = Header(""),
    ):
        actor = auth.resolve_actor(request, x_studio_admin_token, x_studio_service_token,
                                   x_studio_on_behalf_of, browser=True, allow_upload_session=True,
                                   allow_anon=True)
        anonymous = actor.kind == "anonymous"
        if not anonymous:
            auth.require_scope(actor, "models:submit")
        auth.identify_service_account(actor)
        auth.require_upload_binding(actor, category, wikiTitle)
        if anonymous and autoApprove:
            auth.check_admin(x_studio_admin_token, request)
        if draft and anonymous:
            raise auth.auth_error(401, "login_required")  # nobody could ever publish or discard it
        if anonymous and settings.STUDIO_REQUIRE_AUTH:
            # Logged-out uploads only ever reach the review queue.
            # A full queue is refused before it can use up the caller's hourly and daily slots.
            services.require_anonymous_queue_room()
            auth.enforce_anon_upload_limit(request)
            author = author.strip() or "anonymous"
        if actor.verified:
            author = actor.username
        if actor.kind in ("browser", "anonymous"):
            channel = "web_upload"
        elif actor.kind in ("pat", "upload_session"):
            channel = "api_token"
        else:
            channel = sourceChannel or ("gpt_plugin" if actor.username else "web_upload")
        file_name, data = read_glb(file)
        return services.create_upload_submission(
            actor, data, file_name=file_name, category=category, wiki_title_in=wikiTitle,
            author=author, note=note, license=license, part_id=partId, preview_thumbnail=previewThumbnail,
            suggested_rot=suggestedRotDeg, suggested_offset=suggestedOffsetMm, auto_approve=autoApprove,
            submission_type=submissionType, channel=channel, draft=draft,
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
        actor = auth.resolve_actor(request, x_studio_admin_token, "", "", browser=True,
                                   allow_upload_session=True)
        auth.require_scope(actor, "models:convert")
        auth.require_upload_binding(actor, category)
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
        response: Response,
        status: SubmissionStatus | None = None,
        category: AssetCategory | None = None,
        q: str = Query("", max_length=160),
        limit: int = Query(20, ge=1, le=50),
        offset: int = Query(0, ge=0),
        x_studio_admin_token: str = Header(""),
    ) -> SubmissionListResponse:
        auth.enforce_read_limit(request)
        effective_status = status
        if effective_status in ("draft", "pending", "rejected"):
            auth.require_admin_reviewer(request, x_studio_admin_token, mutating=False)
        elif effective_status is None and not auth.can_list_all_submissions(request, x_studio_admin_token):
            effective_status = "approved"
        if effective_status != "approved":
            response.headers["Cache-Control"] = "no-store"
        return store.list_submissions(effective_status, category, q, limit, offset)

    # Must be declared before /submissions/{submission_id}.
    @router.get("/submissions/mine", response_model=SubmissionListResponse)
    def my_submissions(
        request: Request,
        response: Response,
        status: SubmissionStatus | None = None,
        limit: int = Query(20, ge=1, le=50),
        offset: int = Query(0, ge=0),
        x_studio_admin_token: str = Header(""),
        x_studio_service_token: str = Header(""),
        x_studio_on_behalf_of: str = Header(""),
    ) -> SubmissionListResponse:
        response.headers["Cache-Control"] = "no-store"
        auth.enforce_read_limit(request)
        actor: Actor | None
        if x_studio_admin_token:
            actor = auth.resolve_actor(request, x_studio_admin_token, "", x_studio_on_behalf_of, browser=False)
        elif x_studio_service_token:
            actor = auth.resolve_service_reader(request, x_studio_service_token, x_studio_on_behalf_of)
        elif extract_bearer_token(request) is not None:
            actor = token_reader(request)
        else:
            actor = session_reader(request)
        if actor is None:
            raise auth.auth_error(401, "login_required")
        return store.list_submissions_by_owner(
            actor.username, actor.user_id, status=status, limit=limit, offset=offset)

    @router.get("/submissions/{submission_id}")
    def submission(
        submission_id: str, request: Request, response: Response, x_studio_admin_token: str = Header("")
    ) -> ModelSubmission:
        record = readable_submission(request, submission_id, x_studio_admin_token)
        if record.status != "approved":
            response.headers["Cache-Control"] = "no-store"
        return record

    @router.get("/submissions/{submission_id}/file")
    def download(submission_id: str, request: Request, x_studio_admin_token: str = Header("")):
        record = readable_submission(request, submission_id, x_studio_admin_token)
        response = _file(store.get_submission_file_path(submission_id))
        if record.status != "approved":
            response.headers["Cache-Control"] = "no-store"
        return response

    @router.post("/submissions/{submission_id}/publish", response_model=ModelSubmission)
    def publish_draft(
        submission_id: str,
        request: Request,
        body: DraftPublishRequest | None = None,
        x_studio_admin_token: str = Header(""),
        x_studio_service_token: str = Header(""),
        x_studio_on_behalf_of: str = Header(""),
    ) -> ModelSubmission:
        actor = draft_writer(request, submission_id, x_studio_admin_token,
                             x_studio_service_token, x_studio_on_behalf_of)
        return services.publish_draft(submission_id, actor, note=body.note if body else None)

    @router.delete("/submissions/{submission_id}", response_model=SubmissionDiscardResponse)
    def discard_draft(
        submission_id: str,
        request: Request,
        x_studio_admin_token: str = Header(""),
        x_studio_service_token: str = Header(""),
        x_studio_on_behalf_of: str = Header(""),
    ) -> SubmissionDiscardResponse:
        actor = draft_writer(request, submission_id, x_studio_admin_token,
                             x_studio_service_token, x_studio_on_behalf_of)
        return services.discard_draft(submission_id, actor)

    def render_actor(request: Request, admin: str, service: str, behalf: str, *, read: bool = False) -> Actor:
        actor = auth.resolve_actor(request, admin, service, behalf, browser=False)
        if read:
            auth.require_scope(actor, "models:read", "models:submit")
        else:
            auth.require_scope(actor, "models:submit")
        return actor

    @router.post("/render")
    def render_model(
        request: Request,
        body: RenderRequest,
        x_studio_admin_token: str = Header(""),
        x_studio_service_token: str = Header(""),
        x_studio_on_behalf_of: str = Header(""),
    ):
        actor = render_actor(request, x_studio_admin_token, x_studio_service_token, x_studio_on_behalf_of)
        try:
            design = Design(
                title=body.title,
                category=body.category,
                mount_interface=body.mount_interface,
                chassis_layout=body.chassis_layout,
                shapes=body.shapes,
            )
        except ValidationError as exc:
            raise HTTPException(422, exc.errors(include_url=False, include_context=False)) from exc
        auth.enforce_render_limit(request, actor)
        try:
            job = enqueue(
                settings.STUDIO_JOBS_DIR, design,
                meta={"owner": actor.username or None, "admin": actor.kind == "admin"},
                max_unfinished=settings.STUDIO_RENDER_MAX_QUEUED,
                min_free_bytes=settings.STUDIO_JOBS_MIN_FREE_MB << 20,
            )
        except RenderQueueFull as exc:
            raise HTTPException(429, dict(
                code="render_queue_full", message="렌더 대기열이 가득 찼습니다. 잠시 후 다시 시도하세요.",
            ), headers={"Retry-After": "30"}) from exc
        except JobStorageUnavailable as exc:
            raise HTTPException(503, dict(
                code="render_storage_unavailable", message="렌더 작업을 저장할 수 없습니다. 잠시 후 다시 시도하세요.",
            )) from exc
        state = None
        # Waiting blocks a server thread, so only a few requests may; the others poll the job.
        if body.wait and render_wait_slots.acquire(blocking=False):
            try:
                state = wait_for_job(job, timeout=min(max(body.wait_timeout, 0.0), 45.0))
            finally:
                render_wait_slots.release()
        existing, spec = services.model_context(design.title, design.category)
        if state is None:
            return {"job_id": job.name, "status": "queued", "existing_model": existing}
        response = {"job_id": job.name, **state, "existing_model": existing}
        if state.get("status") == "ready":
            response.update(_job_artifacts_payload(
                job, design.category, max_bytes=settings.STUDIO_MAX_UPLOAD_BYTES, spec=spec))
            if body.publish:
                val = response.get("validation")
                if not val or not val.get("eligible"):
                    response["publish_blocked"] = True
                else:
                    auth.identify_service_account(actor)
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
        auth.enforce_read_limit(request)
        actor = render_actor(request, x_studio_admin_token, x_studio_service_token, x_studio_on_behalf_of, read=True)
        job = services.load_job(job_id)
        if (not services.owns_job(job, actor)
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
            _, spec = services.model_context(design.title, design.category)
            response.update(_job_artifacts_payload(
                job, design.category, max_bytes=settings.STUDIO_MAX_UPLOAD_BYTES, spec=spec))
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
        actor = render_actor(request, x_studio_admin_token, x_studio_service_token, x_studio_on_behalf_of)
        job = services.load_job(job_id)
        if not services.owns_job(job, actor):
            raise HTTPException(403, _JOB_OWNER_MISMATCH)
        auth.identify_service_account(actor)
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
        submission_id: str, request: Request, body: SubmissionReview | None = None,
        x_studio_admin_token: str = Header(""),
    ) -> ModelSubmission:
        auth.require_admin_reviewer(request, x_studio_admin_token, mutating=True)
        return services.review_submission(submission_id, x_studio_admin_token, body, True, authorized_admin=True)

    @router.post("/submissions/{submission_id}/reject")
    def reject(
        submission_id: str, request: Request, body: SubmissionReview | None = None,
        x_studio_admin_token: str = Header(""),
    ) -> ModelSubmission:
        auth.require_admin_reviewer(request, x_studio_admin_token, mutating=True)
        return services.review_submission(submission_id, x_studio_admin_token, body, False, authorized_admin=True)

    @router.get("/assets/community/{filename}")
    def asset(filename: str):
        url = store.promoted_asset_url(filename)
        if url:
            return RedirectResponse(url, status_code=302, headers={"Cache-Control": "no-cache"})
        return _file(store.get_approved_asset_path(filename), True)

    return router

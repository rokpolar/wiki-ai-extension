"""Studio document discovery, model intake, Blender render, and moderation routes."""

from __future__ import annotations

import base64
import hmac
import json
import re
from dataclasses import dataclass, field
from threading import BoundedSemaphore
from urllib.parse import unquote

from fastapi import APIRouter, Form, Header, HTTPException, Query, Request, Response, UploadFile
from fastapi.responses import FileResponse, RedirectResponse
from pydantic import BaseModel, Field, ValidationError

from .glb_validator import RULES, GlbParseError, validate_glb_bytes
from .converter import ConvertedGlbTooLarge, ConversionFailed, ConverterUnavailable, convert_to_glb
from .model_jobs import CONVERT_EXTENSIONS, Design, enqueue, wait_for_job
from .models import (
    AssetCategory,
    SubmissionSource,
    SubmissionType,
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
from .submissions import FILE_RE, ID_RE, SubmissionConflict, _atomic_write
from .wiki_auth import (
    ANONYMOUS,
    WikiAuthUnavailable,
    WikiEditFailed,
    WikiPageCreator,
    WikiSessionAuth,
    WikiUser,
    login_url,
    origin_of,
    signup_url,
    site_url,
    wiki_cookies,
)
from .wiki_verifier import _UNAVAILABLE as WIKI_UNAVAILABLE, build_wiki_page_url

LICENSES = {"CC-BY-4.0", "SFFWIKI-COMMUNITY", "CC0-1.0"}

_ON_BEHALF_RE = re.compile(r"^[^\x00-\x1f\x7f-\x9f#<>\[\]|{}/]{1,80}$")
AUTH_MESSAGES = {
    "login_required": "3D 모델을 업로드하려면 SFFWiki에 로그인해야 합니다.",
    "approval_pending": (
        "SFFWiki 가입 승인 대기 중입니다. 검수 제출만 가능하며, "
        "DCinside upza 갤러리 가입 신청 승인 완료 후 즉시 게시할 수 있습니다."
    ),
    "account_blocked": "차단된 SFFWiki 계정은 3D 모델을 업로드할 수 없습니다.",
    "auth_unavailable": "SFFWiki 로그인 상태를 확인할 수 없습니다. 잠시 후 다시 시도하세요.",
    "csrf_failed": "허용되지 않은 출처의 업로드 요청입니다. Build Studio 화면에서 다시 시도하세요.",
}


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
    submission_type: SubmissionType | None = None
    license: str = "CC-BY-4.0"


class RegisterRenderRequest(BaseModel):
    page_title: str | None = None
    category: AssetCategory | None = None
    publish: bool = True
    submission_type: SubmissionType | None = None
    note: str = Field(default="", max_length=2000)
    license: str = "CC-BY-4.0"


@dataclass
class Actor:
    """Who is calling: admin token, MCP service token (on behalf of a wiki account),
    a browser SFFWiki session, or anyone when STUDIO_REQUIRE_AUTH is off."""

    kind: str  # "admin" | "service" | "browser" | "anonymous"
    username: str = ""
    user_id: int | None = None
    pending: bool = False
    cookies: dict = field(default_factory=dict)

    @property
    def verified(self) -> bool:
        return self.kind in ("service", "browser") or (self.kind == "admin" and bool(self.username))


def studio_router(settings, adapter, store, verifier, wiki_limiter=None, client_ip=None, wiki_auth=None,
                  render_limiter=None, wiki_editor=None, converter=None,
                  read_limiter=None, auth_miss_limiter=None):
    router = APIRouter(prefix="/api/studio")
    wiki_auth = wiki_auth or WikiSessionAuth(settings)
    wiki_editor = wiki_editor or WikiPageCreator(settings)
    convert_slots = BoundedSemaphore(2)
    converter = converter or convert_to_glb

    def auth_error(status: int, code: str) -> HTTPException:
        return HTTPException(
            status,
            dict(
                code=code,
                message=AUTH_MESSAGES[code],
                loginUrl=login_url(settings),
                signupUrl=signup_url(settings),
            ),
        )

    def allowed_origins() -> set[str]:
        origins = {origin_of(o) for o in settings.cors_origins if o != "*"}
        origins.add(origin_of(site_url(settings)))
        return {o for o in origins if o}

    def check_csrf(request: Request):
        origin = (request.headers.get("origin") or "").strip()
        source = origin_of(origin) if origin and origin != "null" else None
        if not origin:
            source = origin_of(request.headers.get("referer") or "")
        client = (request.headers.get("x-studio-client") or "").strip().lower()
        requested_with = (request.headers.get("x-requested-with") or "").strip()
        if source not in allowed_origins() or not (client == "web" or requested_with):
            raise auth_error(403, "csrf_failed")

    def resolve_user(request: Request) -> WikiUser:
        try:
            return wiki_auth.resolve(request.headers.get("cookie") or "")
        except WikiAuthUnavailable as exc:
            raise auth_error(503, "auth_unavailable") from exc

    def require_uploader(request: Request) -> WikiUser:
        check_csrf(request)
        user = resolve_user(request)
        if not user.authenticated:
            raise auth_error(401, "login_required")
        if user.blocked:
            raise auth_error(403, "account_blocked")
        if user.pending:
            raise auth_error(403, "approval_pending")
        return user

    def has_valid_service(token: str) -> bool:
        secret = settings.STUDIO_SERVICE_TOKEN
        return bool(secret and token and hmac.compare_digest(secret.encode(), token.encode()))

    def on_behalf_name(raw: str) -> str:
        name = unquote((raw or "").strip()).strip()
        if name and not _ON_BEHALF_RE.fullmatch(name):
            raise HTTPException(422, "invalid X-Studio-On-Behalf-Of")
        return name

    def enforce_wiki_limit(request: Request):
        if wiki_limiter is None:
            return
        ip = client_ip(request) if client_ip else (request.client.host if request.client else "unknown")
        retry = wiki_limiter.check(ip)
        if retry is not None:
            raise HTTPException(429, "too many requests", headers={"Retry-After": str(retry)})

    def enforce_read_limit(request: Request):
        if read_limiter is None:
            return
        ip = client_ip(request) if client_ip else (request.client.host if request.client else "unknown")
        retry = read_limiter.check(ip)
        if retry is not None:
            raise HTTPException(429, "too many requests", headers={"Retry-After": str(retry)})

    def enforce_auth_miss_limit(request: Request, cookie_header: str):
        if auth_miss_limiter is None:
            return
        is_cached = getattr(wiki_auth, "is_cached", None)
        if callable(is_cached) and is_cached(cookie_header):
            return
        if not callable(is_cached) and not cookie_header:
            return
        ip = client_ip(request) if client_ip else (request.client.host if request.client else "unknown")
        retry = auth_miss_limiter.check(ip)
        if retry is not None:
            raise HTTPException(429, "too many auth checks", headers={"Retry-After": str(retry)})

    def check_admin(token: str):
        secret = settings.STUDIO_ADMIN_TOKEN
        if not secret:
            raise HTTPException(503, "admin token not configured")
        if not hmac.compare_digest(secret.encode(), token.encode()):
            raise HTTPException(403, "invalid admin token")

    def has_valid_admin(token: str) -> bool:
        secret = settings.STUDIO_ADMIN_TOKEN
        return bool(secret and token and hmac.compare_digest(secret.encode(), token.encode()))

    @router.get("/me")
    def me(request: Request, response: Response) -> dict:
        response.headers["Cache-Control"] = "no-store"
        enforce_wiki_limit(request)
        cookie_header = request.headers.get("cookie") or ""
        enforce_auth_miss_limit(request, cookie_header)
        result = dict(
            authenticated=False,
            username=None,
            userId=None,
            groups=[],
            canUpload=not settings.STUDIO_REQUIRE_AUTH,
            canPublishImmediately=not settings.STUDIO_REQUIRE_AUTH,
            pending=False,
            blocked=False,
            reason=None,
            authRequired=settings.STUDIO_REQUIRE_AUTH,
            authUnavailable=False,
            loginUrl=login_url(settings),
            signupUrl=signup_url(settings),
        )
        try:
            user = wiki_auth.resolve(cookie_header)
        except WikiAuthUnavailable:
            user = ANONYMOUS
            result.update(authUnavailable=True, reason="auth_unavailable")
            if settings.STUDIO_REQUIRE_AUTH:
                result["canUpload"] = result["canPublishImmediately"] = False
            return result
        if not user.authenticated:
            if settings.STUDIO_REQUIRE_AUTH:
                result["reason"] = "login_required"
            return result
        reason = "account_blocked" if user.blocked else "approval_pending" if user.pending else None
        result.update(
            authenticated=True,
            username=user.username,
            userId=user.user_id,
            groups=list(user.groups),
            pending=user.pending,
            blocked=user.blocked,
            reason=reason,
            # Pending accounts may submit to the review queue; approved members publish immediately.
            canUpload=not user.blocked or not settings.STUDIO_REQUIRE_AUTH,
            canPublishImmediately=user.can_upload or not settings.STUDIO_REQUIRE_AUTH,
        )
        return result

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

    def lookup_page(title, category) -> WikiPageVerification:
        try:
            return verifier.verify_page(title, category)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    def resolve_page_metadata(title: str, category: AssetCategory):
        try:
            page = verifier.verify_page(title, category)
            return page.wikiTitle, page.wikiUrl or build_wiki_page_url(page.wikiTitle), page.matchedId
        except Exception:
            return title, build_wiki_page_url(title), None

    # --- Caller identity -------------------------------------------------------------------

    def resolve_actor(request: Request, admin_token: str, service_token: str, behalf_raw: str,
                      *, browser: bool) -> Actor:
        """Admin token > service token (+On-Behalf-Of) > browser SFFWiki session."""
        behalf = on_behalf_name(behalf_raw)
        if admin_token:
            check_admin(admin_token)
            return Actor("admin", behalf)
        if service_token:
            if not has_valid_service(service_token):
                raise HTTPException(403, "invalid service token")
            if not behalf:
                raise HTTPException(422, "X-Studio-On-Behalf-Of required")
            return Actor("service", behalf)
        if not browser:
            check_admin("")
            raise HTTPException(403, "invalid admin token")
        if not settings.STUDIO_REQUIRE_AUTH:
            return Actor("anonymous")
        check_csrf(request)
        user = resolve_user(request)
        if not user.authenticated:
            raise auth_error(401, "login_required")
        if user.blocked:
            raise auth_error(403, "account_blocked")
        return Actor(
            "browser", user.username[:80], user_id=user.user_id, pending=user.pending,
            cookies=wiki_cookies(request.headers.get("cookie") or ""),
        )

    def enforce_render_limit(request: Request, actor: Actor):
        if render_limiter is None or actor.kind == "admin":
            return
        ip = client_ip(request) if client_ip else (request.client.host if request.client else "unknown")
        for key in (f"user:{actor.username.casefold()}", f"ip:{ip}"):
            retry = render_limiter.check(key)
            if retry is not None:
                raise HTTPException(
                    429, dict(code="render_rate_limited", message="렌더/변환 요청이 너무 많습니다. 잠시 후 다시 시도하세요."),
                    headers={"Retry-After": str(retry)},
                )

    def resolve_submission_type(requested, has_existing: bool, existing_glb: str | None):
        if requested == "new" and has_existing:
            raise HTTPException(422, dict(
                code="model_already_exists",
                message="이미 3D 모델이 등록된 제품입니다. '기존 모델 수정' 모드로 제출해 주세요.",
                existingGlbUrl=existing_glb,
            ))
        if requested == "update" and not has_existing:
            raise HTTPException(422, dict(
                code="existing_model_required",
                message="아직 등록된 3D 모델이 없습니다. '신규 모델 제출' 모드로 제출해 주세요.",
            ))
        return requested or ("update" if has_existing else "new")

    def ensure_publish_page(actor: Actor, page: WikiPageVerification, category: AssetCategory) -> WikiPageVerification:
        """Approved members publish immediately; create a minimal draft page when it is missing."""
        if actor.kind == "service":
            try:
                user = wiki_auth.service_user(actor.username)
            except WikiAuthUnavailable as exc:
                raise auth_error(503, "auth_unavailable") from exc
            if not user.can_upload:
                raise auth_error(403, "account_blocked" if user.blocked else "approval_pending")
        if page.source != "mediawiki" or page.reason == WIKI_UNAVAILABLE:
            raise HTTPException(503, dict(code="wiki_unavailable", message=WIKI_UNAVAILABLE))
        if page.exists:
            return page
        if actor.kind != "browser":
            raise HTTPException(422, dict(
                code="wiki_page_required",
                message=page.reason or "SFFWiki 문서를 먼저 만들어야 합니다.",
                createUrl=page.createUrl,
            ))
        try:
            wiki_editor.create_if_missing(page.wikiTitle, actor.cookies)
        except WikiEditFailed as exc:
            status = 401 if exc.code == "login_required" else 503 if exc.code in (
                "wiki_unavailable", "wiki_unconfigured") else 403
            raise HTTPException(status, dict(
                code="wiki_page_create_failed",
                message="SFFWiki 문서를 자동으로 만들지 못했습니다. 문서를 직접 만든 뒤 다시 시도해 주세요.",
                reason=exc.code,
                createUrl=page.createUrl,
            )) from exc
        refreshed = lookup_page(page.wikiTitle, category)
        if refreshed.exists and refreshed.source == "mediawiki":
            return refreshed
        raise HTTPException(503, dict(code="wiki_unavailable", message=WIKI_UNAVAILABLE))

    def publish_record(record: ModelSubmission, note: str) -> ModelSubmission:
        record = store.approve_submission(record.id, note)
        adapter.invalidate_cache()
        return record

    def register_job_artifacts(
        job_dir,
        title: str,
        category: AssetCategory,
        publish: bool,
        *,
        actor: Actor | None = None,
        job_id: str | None = None,
        submission_type=None,
        license: str = "CC-BY-4.0",
        note: str = "",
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
        if license not in LICENSES:
            raise HTTPException(422, "invalid license")
        member = actor is not None and (actor.kind == "service" or (publish and bool(actor.username)))
        page_missing = False
        if member:
            page = lookup_page(title, category)
            page_missing = not page.exists
            wiki_title = page.wikiTitle
            wiki_url = page.wikiUrl or build_wiki_page_url(wiki_title)
            part_id = page.matchedId
            has_existing, existing_glb = page.hasExistingModel, page.existingGlbUrl
            validation = validate_glb_bytes(
                data, category, _dimensions(page.specs) if page.exists else None,
                settings.STUDIO_MAX_UPLOAD_BYTES, "model.glb",
            )
            if not validation.eligibleForSubmission:
                raise HTTPException(422, dict(
                    code="glb_validation_failed", message="GLB 검증 실패", validation=validation.model_dump(),
                ))
        else:
            try:
                page = verifier.verify_page(title, category)
                wiki_title, wiki_url, part_id = page.wikiTitle, page.wikiUrl or build_wiki_page_url(page.wikiTitle), page.matchedId
                has_existing, existing_glb = page.hasExistingModel, page.existingGlbUrl
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from exc
            except Exception:
                wiki_title, wiki_url, part_id = title, build_wiki_page_url(title), None
                has_existing, existing_glb = False, None
            validation = _fallback_validation(data, category, "model.glb")
        resolved_type = resolve_submission_type(submission_type, has_existing, existing_glb)
        if member and publish:
            page = ensure_publish_page(actor, page, category)
            wiki_title, wiki_url, page_missing = page.wikiTitle, page.wikiUrl, False
        author = actor.username if actor and actor.username else "Studio Blender"
        try:
            record = store.create_submission(
                data,
                enforce_validation=member,
                fileName="model.glb",
                category=category,
                wikiTitle=wiki_title,
                wikiUrl=wiki_url,
                partId=part_id,
                author=author,
                verifiedAuthor=bool(actor and actor.username),
                submissionType=resolved_type,
                sourceChannel="gpt_plugin",
                renderJobId=job_id,
                replacedGlbUrl=existing_glb if resolved_type == "update" else None,
                wikiPageMissing=page_missing,
                note=note,
                license=license,
                previewThumbnail=preview_uri,
                validation=validation,
            )
            if publish:
                record = publish_record(record, f"Studio direct publish ({author})")
            return record
        except SubmissionConflict as exc:
            raise HTTPException(409, str(exc)) from exc
        except ConnectionError as exc:
            raise HTTPException(503, "model storage unavailable") from exc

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
        actor = resolve_actor(request, x_studio_admin_token, x_studio_service_token,
                              x_studio_on_behalf_of, browser=True)
        if actor.kind == "anonymous" and autoApprove:
            check_admin(x_studio_admin_token)
        # Admin autoApprove bypasses validation; members publish only after Datum v2 validation.
        admin_bypass = actor.kind == "admin" and autoApprove and not actor.username
        publish = (actor.kind in ("admin", "service") and autoApprove) or (
            actor.kind == "browser" and not actor.pending)
        if actor.verified:
            author = actor.username
        if actor.kind == "browser" or actor.kind == "anonymous":
            channel = "web_upload"
        else:
            channel = sourceChannel or ("gpt_plugin" if actor.username else "web_upload")

        if not FILE_RE.fullmatch(file.filename or ""):
            raise HTTPException(422, "invalid GLB filename")
        limit = settings.STUDIO_MAX_UPLOAD_BYTES
        data = bytearray()
        while chunk := file.file.read(min(65536, limit + 1 - len(data))):
            data.extend(chunk)
            if len(data) > limit:
                raise HTTPException(413, "GLB too large")

        page_missing = False
        if admin_bypass:
            try:
                page = verifier.verify_page(wikiTitle, category)
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from exc
            except Exception:
                page = None
            if page is not None:
                wiki_title, wiki_url = page.wikiTitle, page.wikiUrl or build_wiki_page_url(page.wikiTitle)
                matched_id, has_existing, existing_glb = page.matchedId, page.hasExistingModel, page.existingGlbUrl
            else:
                wiki_title, wiki_url, matched_id = wikiTitle, build_wiki_page_url(wikiTitle), None
                has_existing, existing_glb = False, None
            validation = _fallback_validation(bytes(data), category, file.filename)
            resolved_part_id = partId or matched_id
        else:
            if publish:
                page = lookup_page(wikiTitle, category)
            elif actor.kind == "anonymous":
                page = require_page(wikiTitle, category)
            else:
                # Review-queue submissions (pending accounts, plugin drafts) may precede the page;
                # pending accounts cannot edit the wiki, so the reviewer creates/links it later.
                page = lookup_page(wikiTitle, category)
                if not page.exists and page.reason == WIKI_UNAVAILABLE:
                    raise HTTPException(503, dict(code="wiki_unavailable", message=page.reason))
                page_missing = not page.exists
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
                    data, category, _dimensions(page.specs) if page.exists else None, limit, file.filename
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
            wiki_title = page.wikiTitle
            wiki_url = page.wikiUrl or build_wiki_page_url(page.wikiTitle)
            resolved_part_id = partId or page.matchedId
            has_existing, existing_glb = page.hasExistingModel, page.existingGlbUrl

        resolved_type = resolve_submission_type(submissionType, has_existing, existing_glb)
        if publish and not admin_bypass and license in LICENSES:
            page = ensure_publish_page(actor, page, category)
            wiki_title, wiki_url = page.wikiTitle, page.wikiUrl
        try:
            if license not in LICENSES:
                raise ValueError("invalid license")
            record = store.create_submission(
                bytes(data),
                enforce_validation=not admin_bypass,
                fileName=file.filename,
                category=category,
                wikiTitle=wiki_title,
                wikiUrl=wiki_url,
                partId=resolved_part_id,
                author=author,
                verifiedAuthor=actor.verified,
                wikiUserId=actor.user_id,
                submissionType=resolved_type,
                sourceChannel=channel,
                replacedGlbUrl=existing_glb if resolved_type == "update" else None,
                wikiPageMissing=page_missing,
                note=note,
                license=license,
                previewThumbnail=previewThumbnail,
                suggestedRotDeg=json.loads(suggestedRotDeg) if suggestedRotDeg else None,
                suggestedOffsetMm=json.loads(suggestedOffsetMm) if suggestedOffsetMm else None,
                validation=validation,
            )
            if publish:
                record = publish_record(record, f"Direct publish ({author or 'admin'})")
            return record
        except SubmissionConflict as exc:
            raise HTTPException(409, str(exc)) from exc
        except ConnectionError as exc:
            raise HTTPException(503, "model storage unavailable") from exc
        except (ValidationError, ValueError, RecursionError) as exc:
            raise HTTPException(422, "invalid submission metadata") from exc

    @router.post("/convert")
    def convert(
        request: Request,
        file: UploadFile,
        category: AssetCategory = Form(...),
        mountInterface: str = Form("", max_length=60),
        x_studio_admin_token: str = Header(""),
    ):
        """Convert .blend/.fbx/.obj/.stl/.ply/.gltf to GLB through the offline Blender worker."""
        actor = resolve_actor(request, x_studio_admin_token, "", "", browser=True)
        name = file.filename or ""
        ext = ("." + name.rsplit(".", 1)[-1].lower()) if "." in name else ""
        if ext not in CONVERT_EXTENSIONS:
            raise HTTPException(422, dict(
                code="unsupported_format",
                message="지원 형식: " + ", ".join(CONVERT_EXTENSIONS) + " (.glb는 변환 없이 바로 검수)",
            ))
        if mountInterface and not re.fullmatch(r"[a-z0-9_.-]{3,60}", mountInterface):
            raise HTTPException(422, "invalid mountInterface")
        enforce_render_limit(request, actor)
        if not convert_slots.acquire(blocking=False):
            raise HTTPException(429, dict(code="converter_busy", message="변환 작업이 진행 중입니다. 잠시 후 다시 시도하세요."))
        try:
            limit = settings.STUDIO_MAX_CONVERT_BYTES
            data = bytearray()
            while chunk := file.file.read(min(1 << 20, limit + 1 - len(data))):
                data.extend(chunk)
                if len(data) > limit:
                    raise HTTPException(413, "modeling file too large")
            if not data:
                raise HTTPException(422, dict(code="conversion_failed", message="빈 파일입니다."))
            rules = RULES["categories"][category]
            interface = mountInterface or rules.get("mountInterface") or (rules.get("mountInterfaces") or [""])[0]
            result = converter(settings, bytes(data), ext, category, interface)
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
        enforce_read_limit(request)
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

    def _summarize_validation(glb_path, category: AssetCategory) -> dict | None:
        if not glb_path.is_file():
            return None
        try:
            val = validate_glb_bytes(glb_path.read_bytes(), category, file_name="model.glb")
        except Exception as exc:
            return {
                "verdict": "fail",
                "eligible": False,
                "issues": [{"id": "parse", "severity": "fail", "detail": str(exc)}],
            }
        return {
            "verdict": val.verdict,
            "eligible": val.eligibleForSubmission,
            "issues": [
                {"id": c.id, "severity": c.severity, "detail": c.detail}
                for c in val.checks
                if c.severity != "pass"
            ],
        }

    def _job_artifacts_payload(job, category: AssetCategory) -> dict:
        out: dict = {}
        preview_path = job / "preview.webp"
        if preview_path.is_file():
            out["preview"] = base64.b64encode(preview_path.read_bytes()).decode()
        sheet_path = job / "sheet.webp"
        if sheet_path.is_file():
            out["inspection_sheet"] = base64.b64encode(sheet_path.read_bytes()).decode()
        metrics_path = job / "metrics.json"
        if metrics_path.is_file():
            try:
                out["metrics"] = json.loads(metrics_path.read_text())
            except ValueError:
                pass
        val = _summarize_validation(job / "model.glb", category)
        if val is not None:
            out["validation"] = val
        return out

    def read_owner(job) -> str | None:
        try:
            meta = json.loads((job / "meta.json").read_text())
        except (OSError, ValueError):
            return None
        owner = meta.get("owner") if isinstance(meta, dict) else None
        return owner if isinstance(owner, str) and owner else None

    def is_published_reference(job_id: str) -> bool:
        try:
            return any(sub.renderJobId == job_id for sub in store.list_approved_submissions())
        except Exception:
            return False

    def existing_model_info(title: str, category: AssetCategory) -> dict:
        try:
            page = verifier.verify_page(title, category)
        except Exception:
            return {"exists": False, "pageExists": False}
        return {
            "exists": page.hasExistingModel,
            "pageExists": page.exists,
            "wikiTitle": page.wikiTitle,
            "glbUrl": page.existingGlbUrl,
            "previewUrl": page.existingPreviewUrl,
            "renderJobId": page.existingRenderJobId,
            "suggestedSubmissionType": "update" if page.hasExistingModel else "new",
        }

    def load_job(job_id: str):
        if not ID_RE.fullmatch(job_id):
            raise HTTPException(422, "invalid job id")
        job = settings.STUDIO_JOBS_DIR / job_id
        if not (job / "design.json").is_file():
            raise HTTPException(404, "job not found")
        return job

    @router.post("/render")
    def render_model(
        request: Request,
        body: RenderRequest,
        x_studio_admin_token: str = Header(""),
        x_studio_service_token: str = Header(""),
        x_studio_on_behalf_of: str = Header(""),
    ):
        actor = resolve_actor(request, x_studio_admin_token, x_studio_service_token,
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
        enforce_render_limit(request, actor)
        job = enqueue(settings.STUDIO_JOBS_DIR, design)
        _atomic_write(job / "meta.json", json.dumps(
            {"owner": actor.username or None, "admin": actor.kind == "admin"}).encode())
        state = wait_for_job(job, timeout=min(max(body.wait_timeout, 0.0), 45.0)) if body.wait else None
        existing = existing_model_info(design.title, design.category)
        if state is None:
            return {"job_id": job.name, "status": "queued", "existing_model": existing}
        response = {"job_id": job.name, **state, "existing_model": existing}
        if state.get("status") == "ready":
            response.update(_job_artifacts_payload(job, design.category))
            if body.publish:
                val = response.get("validation")
                if not val or not val.get("eligible"):
                    response["publish_blocked"] = True
                else:
                    record = register_job_artifacts(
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
        actor = resolve_actor(request, x_studio_admin_token, x_studio_service_token,
                              x_studio_on_behalf_of, browser=False)
        job = load_job(job_id)
        if actor.kind != "admin" and read_owner(job) != actor.username and not is_published_reference(job_id):
            raise HTTPException(403, dict(code="job_owner_mismatch", message="다른 계정의 렌더 작업입니다."))
        design = Design.model_validate_json((job / "design.json").read_bytes())
        base = {"job_id": job_id, "design": design.model_dump(mode="json")}
        result_path = job / "result.json"
        if not result_path.is_file():
            return {**base, "status": "queued"}
        state = json.loads(result_path.read_text())
        response = {**base, **state}
        if state.get("status") == "ready":
            response.update(_job_artifacts_payload(job, design.category))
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
        actor = resolve_actor(request, x_studio_admin_token, x_studio_service_token,
                              x_studio_on_behalf_of, browser=False)
        job = load_job(job_id)
        if actor.kind != "admin" and read_owner(job) != actor.username:
            raise HTTPException(403, dict(code="job_owner_mismatch", message="다른 계정의 렌더 작업입니다."))
        result_path = job / "result.json"
        if result_path.is_file():
            state = json.loads(result_path.read_text())
            if state.get("status") != "ready":
                raise HTTPException(409, state.get("reason") or "rendered model not ready")
        if not (job / "model.glb").is_file():
            raise HTTPException(409, "rendered model not ready")
        design = Design.model_validate_json((job / "design.json").read_bytes())
        if body and body.category and body.category != design.category:
            raise HTTPException(422, f"category mismatch: rendered as '{design.category}', cannot register as '{body.category}'")
        val = _summarize_validation(job / "model.glb", design.category)
        if not val or not val.get("eligible"):
            raise HTTPException(422, {"code": "glb_validation_failed", "validation": val})
        body = body or RegisterRenderRequest()
        title = body.page_title or design.title
        return register_job_artifacts(
            job, title, design.category, publish=body.publish, actor=actor, job_id=job_id,
            submission_type=body.submission_type, license=body.license, note=body.note,
        )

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
                adapter.invalidate_cache()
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

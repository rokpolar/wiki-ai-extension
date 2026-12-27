"""SFFWiki Build Studio API.  Run: uvicorn app.main:app (from backend/)."""
from __future__ import annotations

import mimetypes
from pathlib import Path
import re
from typing import Optional

from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.exception_handlers import http_exception_handler
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import ValidationError

from .health import health_router
from .http_guards import CallerKeys, UploadGuard, _client_ip, _is_trusted_proxy, _read_bounded_body, enforce_rate_limit
from ..adapters.r2 import r2_enabled
from .submission_api import studio_router
from ..adapters.submissions import SubmissionStore
from ..adapters.tokens import TokenStore
from ..adapters.wiki_auth import WikiPageCreator, WikiSessionAuth
from ..adapters.wiki_verifier import WikiPageVerifier
from ..domain import compatibility
from ..domain.errors import ServiceError
from ..domain.ports import TokenRepository
from ..config import StudioSettings, get_settings
from ..domain.models import (AssetLookupResponse, AvailableModelsResponse, BuildLikeResponse,
                     BuildListResponse, CaseAppearanceProfile, CaseId,
                     CatalogResponse, CompatibilityRequest,
                     CompatibilityResponse, GallerySort, ResolvePartsResponse, SavedBuildPayload,
                     SavedBuildRecord)
from ..adapters.sffwiki_adapter import SffwikiAdapter
from ..adapters.storage import (BuildStore, InvalidBuildId, RateLimiter, RedisBuildStore,
                      SqliteBuildStore)

mimetypes.add_type("image/webp", ".webp")

# Re-exported for backwards compatibility (tests import _is_trusted_proxy from app.main).
__all__ = ["UploadGuard", "_client_ip", "_is_trusted_proxy", "_read_bounded_body", "create_app"]


# Vite names built files "<name>-<8 character hash>.<ext>"; a lowercase word is not taken for a hash.
_HASHED_ASSET_RE = re.compile(r"assets/[^/]+-(?=[^.]*[A-Z0-9])[A-Za-z0-9_-]{8}\.[a-z0-9]+")


class FrontendFiles(StaticFiles):
    """The built frontend. Only files whose name changes with their content are cached for good."""

    async def get_response(self, path: str, scope) -> Response:
        response = await super().get_response(path, scope)
        if response.status_code in (200, 206, 304) and _HASHED_ASSET_RE.fullmatch(path.replace("\\", "/")):
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return response


def _make_store(settings: StudioSettings) -> BuildStore:
    if settings.STUDIO_STORAGE_BACKEND == "redis":
        return RedisBuildStore.from_url(settings.REDIS_URL)
    return SqliteBuildStore(settings.db_path)


def create_app(settings: Optional[StudioSettings] = None, store: Optional[BuildStore] = None,
               adapter: Optional[SffwikiAdapter] = None,
               limiter: Optional[RateLimiter] = None,
               like_limiter: Optional[RateLimiter] = None,
               list_limiter: Optional[RateLimiter] = None,
               submission_store: Optional[SubmissionStore] = None,
               wiki_verifier: Optional[WikiPageVerifier] = None,
               upload_limiter: Optional[RateLimiter] = None,
               wiki_auth: Optional[WikiSessionAuth] = None,
               render_limiter: Optional[RateLimiter] = None,
               wiki_editor: Optional[WikiPageCreator] = None,
               converter=None,
               read_limiter: Optional[RateLimiter] = None,
               auth_miss_limiter: Optional[RateLimiter] = None,
               validate_limiter: Optional[RateLimiter] = None,
               token_store: Optional[TokenRepository] = None,
               anon_hour_limiter: Optional[RateLimiter] = None,
               anon_day_limiter: Optional[RateLimiter] = None,
               admin_failure_limiter: Optional[RateLimiter] = None) -> FastAPI:
    settings = settings or get_settings()
    store = store or _make_store(settings)
    adapter = adapter or SffwikiAdapter(settings)
    submission_store = submission_store or adapter.submission_store or SubmissionStore(settings)
    if adapter.submission_store is not submission_store:
        adapter.submission_store = submission_store
        adapter.invalidate_cache()
    wiki_verifier = wiki_verifier or WikiPageVerifier(settings, adapter)
    adapter.wiki_pages = wiki_verifier.pages
    wiki_auth = wiki_auth or WikiSessionAuth(settings)
    wiki_editor = wiki_editor or WikiPageCreator(settings)
    render_limiter = render_limiter or RateLimiter(settings.STUDIO_RENDER_RATE_LIMIT_PER_MIN)
    upload_limiter = upload_limiter or RateLimiter(settings.STUDIO_UPLOAD_RATE_LIMIT_PER_MIN)
    limiter = limiter or RateLimiter(settings.STUDIO_BUILD_RATE_LIMIT_PER_MIN)
    like_limiter = like_limiter or RateLimiter(settings.STUDIO_LIKE_RATE_LIMIT_PER_MIN)
    list_limiter = list_limiter or RateLimiter(120)
    read_limiter = read_limiter or RateLimiter(settings.STUDIO_READ_RATE_LIMIT_PER_MIN)
    auth_miss_limiter = auth_miss_limiter or RateLimiter(settings.STUDIO_AUTH_MISS_RATE_LIMIT_PER_MIN)
    validate_limiter = validate_limiter or RateLimiter(settings.STUDIO_VALIDATE_RATE_LIMIT_PER_MIN)
    token_store = token_store or TokenStore(settings)  # opens SQLite on first use
    anon_hour_limiter = anon_hour_limiter or RateLimiter(
        settings.STUDIO_ANON_UPLOAD_RATE_LIMIT_PER_HOUR, window_sec=3600.0)
    anon_day_limiter = anon_day_limiter or RateLimiter(
        settings.STUDIO_ANON_UPLOAD_RATE_LIMIT_PER_DAY, window_sec=86400.0)
    wiki_limiter = RateLimiter(settings.STUDIO_WIKI_RATE_LIMIT_PER_MIN)
    view_limiter = RateLimiter(60)

    callers = CallerKeys(settings)

    def enforce_read_limit(request: Request) -> None:
        enforce_rate_limit(read_limiter, callers.bucket(request))

    docs_url = "/docs" if settings.STUDIO_ENABLE_DOCS else None
    redoc_url = "/redoc" if settings.STUDIO_ENABLE_DOCS else None
    openapi_url = "/openapi.json" if settings.STUDIO_ENABLE_DOCS else None
    app = FastAPI(
        title="SFFWiki Build Studio API",
        docs_url=docs_url,
        redoc_url=redoc_url,
        openapi_url=openapi_url,
    )

    @app.exception_handler(ServiceError)
    async def service_error_handler(request: Request, exc: ServiceError) -> Response:
        # Delegate to FastAPI's own HTTPException renderer so status, headers and
        # the {"detail": ...} body stay identical to a raised HTTPException.
        return await http_exception_handler(request, HTTPException(exc.status_code, exc.detail, exc.headers))

    app.include_router(
        studio_router(
            settings,
            adapter,
            submission_store,
            wiki_verifier,
            wiki_limiter=wiki_limiter,
            client_ip=callers.ip,
            wiki_auth=wiki_auth,
            render_limiter=render_limiter,
            wiki_editor=wiki_editor,
            converter=converter,
            read_limiter=read_limiter,
            auth_miss_limiter=auth_miss_limiter,
            validate_limiter=validate_limiter,
            token_store=token_store,
            anon_hour_limiter=anon_hour_limiter,
            anon_day_limiter=anon_day_limiter,
            admin_failure_limiter=admin_failure_limiter,
        )
    )
    app.include_router(health_router(settings))

    app.add_middleware(UploadGuard, limiter=upload_limiter, max_bytes=settings.STUDIO_MAX_UPLOAD_BYTES,
                       convert_max_bytes=settings.STUDIO_MAX_CONVERT_BYTES,
                       # Same limit but separate counters, so one request never uses two slots.
                       validate_limiter=RateLimiter(validate_limiter.limit), bucket=callers.bucket)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["GET", "POST", "DELETE"],
        allow_headers=["*"],
    )

    @app.get("/api/studio/health")
    def health() -> dict:
        cat = adapter.get_catalog()
        return {
            "status": "ok",
            "r2Enabled": r2_enabled(settings),
            "storageBackend": settings.STUDIO_STORAGE_BACKEND,
            "catalogSource": cat.source,
            "cases": len(cat.cases),
            "parts": len(cat.parts),
            "savedBuilds": store.count(),
        }

    @app.get("/api/studio/catalog", response_model=CatalogResponse)
    def catalog(request: Request, caseId: Optional[str] = None, category: Optional[str] = None,
                q: Optional[str] = Query(None, max_length=100)) -> CatalogResponse:
        enforce_read_limit(request)
        cat = adapter.get_catalog()
        cases, parts = cat.cases, cat.parts
        if caseId:
            cases = [c for c in cases if c.id == caseId]
            if not cases:
                raise HTTPException(404, f"unknown caseId: {caseId}")
            parts = [p for p in parts if p.category in cases[0].supportedCategories]
        if category:
            parts = [p for p in parts if p.category == category]
        if q and q.strip():
            needle = q.strip().lower()
            parts = [p for p in parts
                     if needle in f"{p.id} {p.brand} {p.name} {p.subtitle}".lower()]
        return CatalogResponse(source=cat.source, cases=cases, parts=parts)

    @app.get("/api/studio/available-models", response_model=AvailableModelsResponse)
    def available_models(request: Request, response: Response) -> AvailableModelsResponse:
        enforce_read_limit(request)
        response.headers["Cache-Control"] = "no-cache"
        return adapter.available_models()

    @app.get("/api/studio/resolve-parts", response_model=ResolvePartsResponse)
    def resolve_parts(
        request: Request, response: Response,
        title: list[str] = Query([], description="Repeat once per title; titles may contain commas."),
        titles: str = Query("", description="Comma-separated titles, used only without `title`."),
    ) -> ResolvePartsResponse:
        enforce_read_limit(request)
        if sum(map(len, title)) + len(titles) > 2000:
            raise HTTPException(422, "titles are limited to 2000 characters in total")
        names = [name.strip() for name in title if name.strip()] or [
            name.strip() for name in titles.split(",") if name.strip()]
        if not names:
            raise HTTPException(422, "at least one title is required")
        response.headers["Cache-Control"] = "no-cache"
        return adapter.resolve_parts(names)

    @app.get("/api/studio/asset-by-page", response_model=AssetLookupResponse)
    def asset_by_page(request: Request, response: Response, title: str = Query(..., min_length=1, max_length=160)) -> AssetLookupResponse:
        enforce_read_limit(request)
        response.headers["Cache-Control"] = "no-cache"
        result = adapter.lookup_asset_by_page(title)
        if not result.found:
            # Nginx must not keep a miss: the page may just have been moved or its model published.
            response.headers["Cache-Control"] = "no-store"
        return result

    @app.get("/api/studio/cases/{case_id}/appearance", response_model=CaseAppearanceProfile)
    def case_appearance(case_id: str, request: Request) -> CaseAppearanceProfile:
        enforce_read_limit(request)
        cat = adapter.get_catalog()
        case = next((c for c in cat.cases if c.id == case_id), None)
        if case is None:
            raise HTTPException(404, f"unknown caseId: {case_id}")
        return CaseAppearanceProfile(
            caseId=case.id,
            wikiTitle=case.wikiTitle,
            source=case.appearanceSource,
            finishes=case.finishes,
            fixedParts=case.fixedParts,
            defaultLed=case.defaultLed,
        )

    @app.post("/api/studio/compatibility", response_model=CompatibilityResponse)
    def check_compat(req: CompatibilityRequest, request: Request) -> CompatibilityResponse:
        enforce_read_limit(request)
        cat = adapter.get_catalog()
        case = next((c for c in cat.cases if c.id == req.caseId), None)
        if case is None:
            raise HTTPException(422, "unknown caseId")
        return compatibility.evaluate(req, case, {p.id: p for p in cat.parts})

    @app.get("/api/studio/builds", response_model=BuildListResponse)
    def list_builds(
        request: Request,
        caseId: Optional[CaseId] = None,
        q: Optional[str] = Query(None, max_length=80),
        sort: GallerySort = "latest",
        limit: int = Query(20, ge=1, le=50),
        offset: int = Query(0, ge=0, le=1000),
    ) -> BuildListResponse:
        enforce_rate_limit(list_limiter, callers.bucket(request))
        if caseId is not None and not any(c.id == caseId for c in adapter.get_catalog().cases):
            raise HTTPException(422, "unknown caseId")
        items, total = store.list_builds(case_id=caseId, q=q, sort=sort, limit=limit, offset=offset)
        return BuildListResponse(items=items, total=total, limit=limit, offset=offset)

    @app.post("/api/studio/builds", response_model=SavedBuildRecord, status_code=201)
    async def create_build(request: Request) -> SavedBuildRecord:
        enforce_rate_limit(limiter, callers.bucket(request))
        raw = await _read_bounded_body(request, settings.STUDIO_MAX_PAYLOAD_BYTES)
        # The catalog and the database block, which must not hold up the event loop.
        return await run_in_threadpool(save_build, raw)

    def save_build(raw: bytes) -> SavedBuildRecord:
        try:
            payload = SavedBuildPayload.model_validate_json(raw)
        except ValidationError as exc:
            raise HTTPException(422, exc.errors(include_url=False, include_context=False, include_input=False))
        if not any(c.id == payload.caseId for c in adapter.get_catalog().cases):
            raise HTTPException(422, "unknown caseId")
        return store.create(payload)

    @app.get("/api/studio/builds/{build_id}", response_model=SavedBuildRecord)
    def get_build(build_id: str, request: Request, countView: bool = False) -> SavedBuildRecord:
        enforce_read_limit(request)
        should_count = countView and view_limiter.check(callers.ip(request)) is None
        try:
            rec = store.get(build_id, increment_view=should_count)
        except InvalidBuildId:
            raise HTTPException(422, "invalid build id")
        if rec is None:
            raise HTTPException(404, "build not found")
        return rec

    @app.post("/api/studio/builds/{build_id}/like", response_model=BuildLikeResponse)
    def like_build(build_id: str, request: Request) -> BuildLikeResponse:
        ip = callers.ip(request)
        enforce_rate_limit(like_limiter, ip)
        try:
            res = store.like(build_id, voter_key=ip)
        except InvalidBuildId:
            raise HTTPException(422, "invalid build id")
        if res is None:
            raise HTTPException(404, "build not found")
        likes, already_liked = res
        return BuildLikeResponse(id=build_id, likes=likes, alreadyLiked=already_liked)

    # Optionally serve the built frontend (STUDIO_STATIC_DIR) so one container hosts API + UI
    static_dir = settings.STUDIO_STATIC_DIR
    if static_dir and Path(static_dir).is_dir():
        app.mount("/", FrontendFiles(directory=static_dir, html=True), name="studio-ui")

    return app


_default_app: Optional[FastAPI] = None


def __getattr__(name: str) -> FastAPI:
    """Build the default ``app`` lazily so importing this module never opens stores."""
    global _default_app
    if name == "app":
        if _default_app is None:
            _default_app = create_app()
        return _default_app
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

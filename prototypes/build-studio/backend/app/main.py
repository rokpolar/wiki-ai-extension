"""SFFWiki Build Studio API.  Run: uvicorn app.main:app (from backend/)."""
from __future__ import annotations

from pathlib import Path
import ipaddress
import mimetypes
from typing import Optional

mimetypes.add_type("image/webp", ".webp")

from fastapi import FastAPI, HTTPException, Query, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import ValidationError

from .r2 import r2_enabled
from .submission_api import studio_router
from .submissions import SubmissionStore
from .wiki_auth import WikiPageCreator, WikiSessionAuth
from .wiki_verifier import WikiPageVerifier
from . import compatibility
from .config import StudioSettings, get_settings
from .models import (AssetLookupResponse, AvailableModelsResponse, BuildLikeResponse,
                     BuildListResponse, CaseAppearanceProfile, CaseId,
                     CatalogResponse, CompatibilityRequest,
                     CompatibilityResponse, GallerySort, ResolvePartsResponse, SavedBuildPayload,
                     SavedBuildRecord)
from .sffwiki_adapter import SffwikiAdapter
from .storage import (BuildStore, InvalidBuildId, RateLimiter, RedisBuildStore,
                      SqliteBuildStore)


def _make_store(settings: StudioSettings) -> BuildStore:
    if settings.STUDIO_STORAGE_BACKEND == "redis":
        return RedisBuildStore.from_url(settings.REDIS_URL)
    return SqliteBuildStore(settings.db_path)


def _is_trusted_proxy(peer_host: str) -> bool:
    try:
        ip = ipaddress.ip_address(peer_host)
        if ip.is_loopback:
            return True
        # Host-side nginx forwarding to a loopback-mapped Docker port arrives from bridge gateway (.1)
        if ip.version == 4 and ip in ipaddress.ip_network("172.16.0.0/12") and str(ip).endswith(".1"):
            return True
    except ValueError:
        pass
    return False


def _client_ip(request: Request) -> str:
    peer = request.client.host if request.client else "unknown"
    if _is_trusted_proxy(peer):
        forwarded = (request.headers.get("x-real-ip") or "").strip()
        try:
            return str(ipaddress.ip_address(forwarded))
        except ValueError:
            pass
    return peer


async def _read_bounded_body(request: Request, max_bytes: int) -> bytes:
    """Read request body incrementally and abort with 413 as soon as max_bytes is exceeded."""
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > max_bytes:
        raise HTTPException(413, "payload too large")
    chunks: list[bytes] = []
    total = 0
    async for chunk in request.stream():
        total += len(chunk)
        if total > max_bytes:
            raise HTTPException(413, "payload too large")
        chunks.append(chunk)
    return b"".join(chunks)


class UploadGuard:
    """Rate limit before multipart parsing and bound the entire stream, including chunked uploads."""

    def __init__(self, app, limiter: RateLimiter, max_bytes: int, convert_max_bytes: Optional[int] = None):
        self.app = app
        self.limiter = limiter
        # multipart headers and metadata on top of the file budget
        self.limits = {
            "/api/studio/submissions": max_bytes + min(384 * 1024, max(128 * 1024, max_bytes)),
            "/api/studio/convert": (convert_max_bytes or max_bytes) + 128 * 1024,
        }

    async def __call__(self, scope, receive, send):
        path = scope["path"].rstrip("/") if scope["type"] == "http" else ""
        if scope["type"] != "http" or scope["method"] != "POST" or path not in self.limits:
            return await self.app(scope, receive, send)
        request = Request(scope)
        retry = self.limiter.check(_client_ip(request))
        if retry is not None:
            response = JSONResponse({"detail": "too many requests"}, status_code=429,
                                    headers={"Retry-After": str(retry)})
            return await response(scope, receive, send)
        remaining = self.limits[path]
        length = request.headers.get("content-length", "")
        if length.isdigit() and (len(length) > 20 or int(length) > remaining):
            response = JSONResponse({"detail": "GLB too large"}, status_code=413)
            return await response(scope, receive, send)

        async def bounded_receive():
            nonlocal remaining
            message = await receive()
            remaining -= len(message.get("body", b""))
            if remaining < 0:
                raise HTTPException(413, "GLB too large")
            return message

        return await self.app(scope, bounded_receive, send)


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
               auth_miss_limiter: Optional[RateLimiter] = None) -> FastAPI:
    settings = settings or get_settings()
    store = store or _make_store(settings)
    adapter = adapter or SffwikiAdapter(settings)
    submission_store = submission_store or adapter.submission_store or SubmissionStore(settings)
    if adapter.submission_store is not submission_store:
        adapter.submission_store = submission_store
        adapter.invalidate_cache()
    wiki_verifier = wiki_verifier or WikiPageVerifier(settings, adapter)
    wiki_auth = wiki_auth or WikiSessionAuth(settings)
    wiki_editor = wiki_editor or WikiPageCreator(settings)
    render_limiter = render_limiter or RateLimiter(settings.STUDIO_RENDER_RATE_LIMIT_PER_MIN)
    upload_limiter = upload_limiter or RateLimiter(settings.STUDIO_UPLOAD_RATE_LIMIT_PER_MIN)
    limiter = limiter or RateLimiter(settings.STUDIO_BUILD_RATE_LIMIT_PER_MIN)
    like_limiter = like_limiter or RateLimiter(settings.STUDIO_LIKE_RATE_LIMIT_PER_MIN)
    list_limiter = list_limiter or RateLimiter(120)
    read_limiter = read_limiter or RateLimiter(settings.STUDIO_READ_RATE_LIMIT_PER_MIN)
    auth_miss_limiter = auth_miss_limiter or RateLimiter(settings.STUDIO_AUTH_MISS_RATE_LIMIT_PER_MIN)
    wiki_limiter = RateLimiter(settings.STUDIO_WIKI_RATE_LIMIT_PER_MIN)
    view_limiter = RateLimiter(60)

    def enforce_read_limit(request: Request) -> None:
        retry = read_limiter.check(_client_ip(request))
        if retry is not None:
            raise HTTPException(429, "too many requests", headers={"Retry-After": str(retry)})

    docs_url = "/docs" if settings.STUDIO_ENABLE_DOCS else None
    redoc_url = "/redoc" if settings.STUDIO_ENABLE_DOCS else None
    openapi_url = "/openapi.json" if settings.STUDIO_ENABLE_DOCS else None
    app = FastAPI(
        title="SFFWiki Build Studio API",
        docs_url=docs_url,
        redoc_url=redoc_url,
        openapi_url=openapi_url,
    )
    app.include_router(
        studio_router(
            settings,
            adapter,
            submission_store,
            wiki_verifier,
            wiki_limiter=wiki_limiter,
            client_ip=_client_ip,
            wiki_auth=wiki_auth,
            render_limiter=render_limiter,
            wiki_editor=wiki_editor,
            converter=converter,
            read_limiter=read_limiter,
            auth_miss_limiter=auth_miss_limiter,
        )
    )

    app.add_middleware(UploadGuard, limiter=upload_limiter, max_bytes=settings.STUDIO_MAX_UPLOAD_BYTES,
                       convert_max_bytes=settings.STUDIO_MAX_CONVERT_BYTES)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_methods=["GET", "POST"],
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
        cat = adapter.get_catalog(include_unregistered_cases=bool(caseId))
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
    def resolve_parts(request: Request, response: Response, titles: str = Query(..., min_length=1, max_length=2000)) -> ResolvePartsResponse:
        enforce_read_limit(request)
        response.headers["Cache-Control"] = "no-cache"
        return adapter.resolve_parts([title.strip() for title in titles.split(",") if title.strip()])

    @app.get("/api/studio/asset-by-page", response_model=AssetLookupResponse)
    def asset_by_page(request: Request, response: Response, title: str = Query(..., min_length=1, max_length=160)) -> AssetLookupResponse:
        enforce_read_limit(request)
        response.headers["Cache-Control"] = "no-cache"
        return adapter.lookup_asset_by_page(title)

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
        case = next(c for c in cat.cases if c.id == req.caseId)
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
        retry = list_limiter.check(_client_ip(request))
        if retry is not None:
            raise HTTPException(429, "too many requests", headers={"Retry-After": str(retry)})
        items, total = store.list_builds(case_id=caseId, q=q, sort=sort, limit=limit, offset=offset)
        return BuildListResponse(items=items, total=total, limit=limit, offset=offset)

    @app.post("/api/studio/builds", response_model=SavedBuildRecord, status_code=201)
    async def create_build(request: Request) -> SavedBuildRecord:
        retry = limiter.check(_client_ip(request))
        if retry is not None:
            raise HTTPException(429, "too many requests", headers={"Retry-After": str(retry)})
        raw = await _read_bounded_body(request, settings.STUDIO_MAX_PAYLOAD_BYTES)
        try:
            payload = SavedBuildPayload.model_validate_json(raw)
        except ValidationError as exc:
            raise HTTPException(422, exc.errors(include_url=False, include_context=False, include_input=False))
        return store.create(payload)

    @app.get("/api/studio/builds/{build_id}", response_model=SavedBuildRecord)
    def get_build(build_id: str, request: Request, countView: bool = False) -> SavedBuildRecord:
        should_count = countView and view_limiter.check(_client_ip(request)) is None
        try:
            rec = store.get(build_id, increment_view=should_count)
        except InvalidBuildId:
            raise HTTPException(422, "invalid build id")
        if rec is None:
            raise HTTPException(404, "build not found")
        return rec

    @app.post("/api/studio/builds/{build_id}/like", response_model=BuildLikeResponse)
    def like_build(build_id: str, request: Request) -> BuildLikeResponse:
        ip = _client_ip(request)
        retry = like_limiter.check(ip)
        if retry is not None:
            raise HTTPException(429, "too many requests", headers={"Retry-After": str(retry)})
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
        app.mount("/", StaticFiles(directory=static_dir, html=True), name="studio-ui")

    return app


app = create_app()

"""Wiki page resolution, GLB validation, job artifacts, and submission persistence for the Studio API."""

from __future__ import annotations

import base64
import json
from pathlib import Path

from pydantic import ValidationError

from ..domain.auth_types import Actor, SubmissionAuthPort
from ..domain.glb_validator import MAX_BYTES, RULES, GlbParseError, validate_glb_bytes
from ..domain.models import (
    AssetCategory,
    GlbValidationMetrics,
    GlbValidationResult,
    ModelSubmission,
    PartSpecs,
    WikiPageVerification,
)
from ..adapters.sffwiki_parser import _norm
from ..domain.errors import ServiceError
from ..adapters.submissions import ID_RE, SubmissionConflict
from ..adapters.wiki_auth import WikiEditFailed, WikiPageCreator
from ..adapters.wiki_verifier import _UNAVAILABLE as WIKI_UNAVAILABLE, build_wiki_page_url

LICENSES = {"CC-BY-4.0", "SFFWIKI-COMMUNITY", "CC0-1.0"}
_MAX_PREVIEW_BYTES = 262144


# --- GLB validation helpers ----------------------------------------------------------------


def _dimensions(specs):
    if specs.get("dimensionsMm"):
        return specs["dimensionsMm"]
    return [value for value in PartSpecs.model_validate(specs).dimensions_wdh() if value]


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


def _parse_failed(exc: GlbParseError) -> ServiceError:
    return ServiceError(422, dict(
        code="glb_validation_failed",
        message=str(exc),
        validation=dict(
            verdict="fail",
            eligibleForSubmission=False,
            checks=[dict(id="parse", severity="fail", label="GLB", detail=str(exc))],
        ),
    ))


def _summarize_validation(glb_path: Path, category: AssetCategory, max_bytes: int | None = None) -> dict | None:
    if not glb_path.is_file():
        return None
    try:
        val = validate_glb_bytes(glb_path.read_bytes(), category, None,
                                 max_bytes if max_bytes is not None else MAX_BYTES, "model.glb")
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


def _validation_failed(validation: GlbValidationResult) -> ServiceError:
    return ServiceError(422, dict(
        code="glb_validation_failed", message="GLB 검증 실패", validation=validation.model_dump(),
    ))


def _job_artifacts_payload(job: Path, category: AssetCategory, max_bytes: int | None = None) -> dict:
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
    val = _summarize_validation(job / "model.glb", category, max_bytes=max_bytes)
    if val is not None:
        out["validation"] = val
    return out


def resolve_submission_type(requested, has_existing: bool, existing_glb: str | None):
    if requested == "new" and has_existing:
        raise ServiceError(422, dict(
            code="model_already_exists",
            message="이미 3D 모델이 등록된 제품입니다. '기존 모델 수정' 모드로 제출해 주세요.",
            existingGlbUrl=existing_glb,
        ))
    if requested == "update" and not has_existing:
        raise ServiceError(422, dict(
            code="existing_model_required",
            message="아직 등록된 3D 모델이 없습니다. '신규 모델 제출' 모드로 제출해 주세요.",
        ))
    return requested or ("update" if has_existing else "new")


def _page_link(page: WikiPageVerification) -> tuple[str, str]:
    return page.wikiTitle, page.wikiUrl or build_wiki_page_url(page.wikiTitle)


class SubmissionServices:
    """Domain operations behind the Studio submission/render routes."""

    def __init__(self, settings, adapter, store, verifier, auth: SubmissionAuthPort,
                 wiki_editor: WikiPageCreator):
        self.settings = settings
        self.adapter = adapter
        self.store = store
        self.verifier = verifier
        self.auth = auth
        self.wiki_editor = wiki_editor

    # --- wiki pages -----------------------------------------------------------------------

    def lookup_page(self, title, category) -> WikiPageVerification:
        try:
            return self.verifier.verify_page(title, category)
        except ValueError as exc:
            raise ServiceError(422, str(exc)) from exc

    def require_page(self, title, category) -> WikiPageVerification:
        page = self.lookup_page(title, category)
        if not page.exists:
            raise ServiceError(
                422, dict(code="wiki_page_required", message=page.reason, createUrl=page.createUrl)
            )
        return page

    def try_lookup_page(self, title, category) -> WikiPageVerification | None:
        """Like lookup_page, but wiki outages (anything but a bad title) yield None."""
        try:
            return self.verifier.verify_page(title, category)
        except ValueError as exc:
            raise ServiceError(422, str(exc)) from exc
        except Exception:
            return None

    def resolve_page_metadata(self, title: str, category: AssetCategory):
        try:
            page = self.verifier.verify_page(title, category)
            return page.wikiTitle, page.wikiUrl or build_wiki_page_url(page.wikiTitle), page.matchedId
        except Exception:
            return title, build_wiki_page_url(title), None

    def existing_model_info(self, title: str, category: AssetCategory) -> dict:
        try:
            page = self.verifier.verify_page(title, category)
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

    def ensure_publish_page(self, actor: Actor, page: WikiPageVerification,
                            category: AssetCategory) -> WikiPageVerification:
        """Approved members publish immediately; create a minimal draft page when it is missing."""
        if actor.kind == "service":
            self.auth.require_service_publisher(actor.username)
        if page.source != "mediawiki" or page.reason == WIKI_UNAVAILABLE:
            raise ServiceError(503, dict(code="wiki_unavailable", message=WIKI_UNAVAILABLE))
        if page.exists:
            return page
        if actor.kind != "browser":
            raise ServiceError(422, dict(
                code="wiki_page_required",
                message=page.reason or "SFFWiki 문서를 먼저 만들어야 합니다.",
                createUrl=page.createUrl,
            ))
        try:
            self.wiki_editor.create_if_missing(page.wikiTitle, actor.cookies)
        except WikiEditFailed as exc:
            status = 401 if exc.code == "login_required" else 503 if exc.code in (
                "wiki_unavailable", "wiki_unconfigured") else 403
            raise ServiceError(status, dict(
                code="wiki_page_create_failed",
                message="SFFWiki 문서를 자동으로 만들지 못했습니다. 문서를 직접 만든 뒤 다시 시도해 주세요.",
                reason=exc.code,
                createUrl=page.createUrl,
            )) from exc
        refreshed = self.lookup_page(page.wikiTitle, category)
        if refreshed.exists and refreshed.source == "mediawiki":
            return refreshed
        raise ServiceError(503, dict(code="wiki_unavailable", message=WIKI_UNAVAILABLE))

    def check_part_id(self, part_id: str | None, page: WikiPageVerification, category: AssetCategory) -> None:
        if not part_id or part_id == page.matchedId:
            return
        cat = self.adapter.get_catalog()
        existing = next((p for p in [*cat.parts, *cat.cases] if p.id == part_id), None)
        if page.matchedId or (
            existing
            and (
                existing.wikiTitle
                or getattr(existing, "category", None) != RULES["categories"][category]["targetPartCategory"]
                or _norm(page.wikiTitle) not in {_norm(existing.name), _norm(existing.id)}
            )
        ):
            raise ServiceError(422, "partId does not match wiki page")

    # --- persistence ----------------------------------------------------------------------

    def publish_record(self, record: ModelSubmission, note: str) -> ModelSubmission:
        record = self.store.approve_submission(record.id, note)
        self.adapter.invalidate_cache()
        return record

    def _create(self, data: bytes, publish: bool, publish_note: str, **fields) -> ModelSubmission:
        try:
            record = self.store.create_submission(data, **fields)
            if publish:
                record = self.publish_record(record, publish_note)
            return record
        except SubmissionConflict as exc:
            raise ServiceError(409, str(exc)) from exc
        except ConnectionError as exc:
            raise ServiceError(503, "model storage unavailable") from exc

    def create_upload_submission(
        self, actor: Actor, data: bytes, *, file_name: str, category: AssetCategory, wiki_title_in: str,
        author: str, note: str, license: str, part_id: str | None, preview_thumbnail: str | None,
        suggested_rot: str | None, suggested_offset: str | None, auto_approve: bool,
        submission_type, channel: str,
    ) -> ModelSubmission:
        # Admin autoApprove bypasses validation; members publish only after Datum v2 validation.
        admin_bypass = actor.kind == "admin" and auto_approve and not actor.username
        publish = (actor.kind in ("admin", "service") and auto_approve) or (
            actor.kind == "browser" and not actor.pending)
        page_missing = False
        page: WikiPageVerification | None = None
        wiki_url: str | None
        if admin_bypass:
            page = self.try_lookup_page(wiki_title_in, category)
            if page is not None:
                wiki_title, wiki_url = _page_link(page)
                matched_id, has_existing, existing_glb = page.matchedId, page.hasExistingModel, page.existingGlbUrl
            else:
                wiki_title, wiki_url, matched_id = wiki_title_in, build_wiki_page_url(wiki_title_in), None
                has_existing, existing_glb = False, None
            validation = _fallback_validation(data, category, file_name)
            resolved_part_id = part_id or matched_id
        else:
            if publish:
                page = self.lookup_page(wiki_title_in, category)
            elif actor.kind == "anonymous":
                page = self.require_page(wiki_title_in, category)
            else:
                # Review-queue submissions (pending accounts, plugin drafts) may precede the page;
                # pending accounts cannot edit the wiki, so the reviewer creates/links it later.
                page = self.lookup_page(wiki_title_in, category)
                if not page.exists and page.reason == WIKI_UNAVAILABLE:
                    raise ServiceError(503, dict(code="wiki_unavailable", message=page.reason))
                page_missing = not page.exists
            self.check_part_id(part_id, page, category)
            try:
                validation = validate_glb_bytes(
                    data, category, _dimensions(page.specs) if page.exists else None,
                    self.settings.STUDIO_MAX_UPLOAD_BYTES, file_name,
                )
            except GlbParseError as exc:
                raise _parse_failed(exc) from exc
            if not validation.eligibleForSubmission:
                raise _validation_failed(validation)
            wiki_title, wiki_url = _page_link(page)
            resolved_part_id = part_id or page.matchedId
            has_existing, existing_glb = page.hasExistingModel, page.existingGlbUrl

        resolved_type = resolve_submission_type(submission_type, has_existing, existing_glb)
        if publish and not admin_bypass and license in LICENSES:
            assert page is not None  # set by the non-bypass branch above
            page = self.ensure_publish_page(actor, page, category)
            wiki_title, wiki_url = page.wikiTitle, page.wikiUrl
        try:
            if license not in LICENSES:
                raise ValueError("invalid license")
            fields = dict(
                enforce_validation=not admin_bypass,
                fileName=file_name,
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
                previewThumbnail=preview_thumbnail,
                suggestedRotDeg=json.loads(suggested_rot) if suggested_rot else None,
                suggestedOffsetMm=json.loads(suggested_offset) if suggested_offset else None,
                validation=validation,
            )
            return self._create(data, publish, f"Direct publish ({author or 'admin'})", **fields)
        except (ValidationError, ValueError, RecursionError) as exc:
            raise ServiceError(422, "invalid submission metadata") from exc

    # --- render jobs ----------------------------------------------------------------------

    def load_job(self, job_id: str) -> Path:
        if not ID_RE.fullmatch(job_id):
            raise ServiceError(422, "invalid job id")
        job = self.settings.STUDIO_JOBS_DIR / job_id
        if not (job / "design.json").is_file():
            raise ServiceError(404, "job not found")
        return job

    @staticmethod
    def read_owner(job: Path) -> str | None:
        try:
            meta = json.loads((job / "meta.json").read_text())
        except (OSError, ValueError):
            return None
        owner = meta.get("owner") if isinstance(meta, dict) else None
        return owner if isinstance(owner, str) and owner else None

    def is_published_reference(self, job_id: str) -> bool:
        try:
            return any(sub.renderJobId == job_id for sub in self.store.list_approved_submissions())
        except Exception:
            return False

    def register_job_artifacts(
        self,
        job_dir: Path,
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
            raise ServiceError(409, "rendered model not ready")
        data = glb_path.read_bytes()
        preview_path = job_dir / "preview.webp"
        preview_uri = None
        if preview_path.is_file():
            raw_preview = preview_path.read_bytes()
            if len(raw_preview) <= _MAX_PREVIEW_BYTES:
                preview_uri = "data:image/webp;base64," + base64.b64encode(raw_preview).decode()
        if license not in LICENSES:
            raise ServiceError(422, "invalid license")
        member = actor is not None and (actor.kind == "service" or (publish and bool(actor.username)))
        page_missing = False
        page: WikiPageVerification | None
        wiki_url: str | None
        if member:
            page = self.lookup_page(title, category)
            page_missing = not page.exists
            wiki_title, wiki_url = _page_link(page)
            part_id = page.matchedId
            has_existing, existing_glb = page.hasExistingModel, page.existingGlbUrl
            try:
                validation = validate_glb_bytes(
                    data, category, _dimensions(page.specs) if page.exists else None,
                    self.settings.STUDIO_MAX_UPLOAD_BYTES, "model.glb",
                )
            except GlbParseError as exc:
                raise _parse_failed(exc) from exc
            if not validation.eligibleForSubmission:
                raise _validation_failed(validation)
        else:
            page = self.try_lookup_page(title, category)
            if page is not None:
                wiki_title, wiki_url = _page_link(page)
                part_id, has_existing, existing_glb = page.matchedId, page.hasExistingModel, page.existingGlbUrl
            else:
                wiki_title, wiki_url, part_id = title, build_wiki_page_url(title), None
                has_existing, existing_glb = False, None
            validation = _fallback_validation(data, category, "model.glb")
        resolved_type = resolve_submission_type(submission_type, has_existing, existing_glb)
        if member and publish:
            assert actor is not None and page is not None  # member implies both
            page = self.ensure_publish_page(actor, page, category)
            wiki_title, wiki_url, page_missing = page.wikiTitle, page.wikiUrl, False
        author = actor.username if actor and actor.username else "Studio Blender"
        return self._create(
            data, publish, f"Studio direct publish ({author})",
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

    # --- moderation -----------------------------------------------------------------------

    def get_submission(self, submission_id: str, admin_token: str) -> ModelSubmission:
        if not ID_RE.fullmatch(submission_id):
            raise ServiceError(422, "invalid submission id")
        record = self.store.get_submission(submission_id)
        if not record:
            raise ServiceError(404, "submission not found")
        if record.status != "approved":
            self.auth.check_admin(admin_token)
        return record

    def review_submission(self, submission_id: str, token: str, body, approve: bool) -> ModelSubmission:
        self.auth.check_admin(token)
        record = self.get_submission(submission_id, token)
        if record.status != "pending":
            raise ServiceError(409, "submission already reviewed")
        note = body.reviewNote if body else ""
        try:
            if approve:
                if self.verifier.api:
                    self.require_page(record.wikiTitle, record.category)
                return self.publish_record(record, note)
            return self.store.reject_submission(submission_id, note)
        except SubmissionConflict as exc:
            raise ServiceError(409, str(exc)) from exc
        except ConnectionError as exc:
            raise ServiceError(503, "model storage unavailable") from exc
        except FileNotFoundError as exc:
            raise ServiceError(404, "pending file missing") from exc

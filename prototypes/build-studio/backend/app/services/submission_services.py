"""Wiki page resolution, GLB validation, job artifacts, and submission persistence for the Studio API."""

from __future__ import annotations

import base64
from collections.abc import Iterator
from contextlib import contextmanager
import json
import logging
from pathlib import Path
from typing import Literal, NamedTuple

from pydantic import ValidationError

from ..domain.auth_types import Actor, SubmissionAuthPort
from ..domain.glb_validator import (DIMENSION_FAIL_MM, DIMENSION_TOLERANCE_MM, MAX_BYTES, RULES, GlbParseError,
                                    dimension_error, validate_glb_bytes)
from ..domain.models import (
    AssetCategory,
    AssetSlot,
    CatalogDeletionRequest,
    CaseSpec,
    HardwarePartSpec,
    GlbValidateResponse,
    GlbValidationCheck,
    GlbValidationMetrics,
    GlbValidationResult,
    ModelDeleteResponse,
    ModelDeleteSlot,
    ModelDetailResponse,
    ModelFinishesResponse,
    ModelFinishesUpdateRequest,
    ModelRevisionListResponse,
    ModelRollbackResponse,
    ModelSubmission,
    PartSpecs,
    SubmissionDiscardResponse,
    WikiPageVerification,
    normalize_case_finishes,
    normalize_case_fixed_parts,
)
from ..adapters.sffwiki_parser import _norm
from ..domain.errors import ServiceError
from ..domain.wiki_titles import title_key
from ..adapters.submissions import (ID_RE, ActiveRevisionChanged, AnonymousQueueFull, SubmissionConflict,
                                    asset_slot_for, is_owned_by, sibling_slot)
from ..adapters.wiki_auth import WikiEditFailed, WikiPageCreator, site_url
from ..adapters.wiki_identity import ModelTarget, WikiLookupFailed, WikiPageIdentity
from ..adapters.wiki_verifier import _UNAVAILABLE as WIKI_UNAVAILABLE, build_wiki_page_url

logger = logging.getLogger(__name__)

LICENSES = {"CC-BY-4.0", "SFFWIKI-COMMUNITY", "CC0-1.0"}
_MAX_PREVIEW_BYTES = 262144
_MODEL_NOT_FOUND = dict(code="model_not_found", message="모델을 찾을 수 없습니다.")
_NOT_MODEL_OWNER = "not_model_owner"
_NOT_OWNER = dict(code="not_submission_owner", message="다른 계정의 제출입니다.")
_WIKI_UNAVAILABLE = dict(code="wiki_unavailable", message=WIKI_UNAVAILABLE)
_ANON_QUEUE_FULL = dict(
    code="anon_queue_full",
    message="비로그인 검수 대기열이 가득 찼습니다. SFFWiki 로그인 후 제출하거나 잠시 후 다시 시도하세요.",
)


# --- GLB validation helpers ----------------------------------------------------------------


def _dimensions(specs):
    if specs.get("dimensionsMm"):
        return specs["dimensionsMm"]
    return [value for value in PartSpecs.model_validate(specs).dimensions_wdh() if value]


def _target_dimensions(category: AssetCategory, page: WikiPageVerification) -> list[float] | None:
    """The stated dimensions a model must have. An AIO's describe its waterblock, so its radiator has none."""
    if not page.exists or category == "aio_rad":
        return None
    return _dimensions(page.specs) or None


def _empty_metrics(file_name: str, file_bytes: int) -> GlbValidationMetrics:
    return GlbValidationMetrics(
        fileName=file_name,
        fileBytes=file_bytes,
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
    )


def _fallback_validation(data: bytes, category: AssetCategory, file_name: str) -> GlbValidationResult:
    try:
        return validate_glb_bytes(data, category, file_name=file_name)
    except Exception:
        return GlbValidationResult(
            category=category,
            verdict="pass",
            eligibleForSubmission=True,
            metrics=_empty_metrics(file_name, len(data)),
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


class SpecDimensions(NamedTuple):
    """The dimensions a product page states, or why there are none to compare with."""

    status: Literal["known", "unconfirmed", "unknown"]
    values: tuple[float, ...] = ()


def _spec_dimensions(page: WikiPageVerification) -> SpecDimensions:
    if page.exists and page._wiki_dimensions:
        return SpecDimensions("known", tuple(page._wiki_dimensions))
    outage = page._specs_unavailable if page.exists else page.reason == WIKI_UNAVAILABLE
    return SpecDimensions("unknown" if outage else "unconfirmed")


def _compare_dimensions(measured: tuple[float, ...], spec: SpecDimensions) -> dict:
    out: dict = {"status": spec.status, "specMm": list(spec.values) or None, "measuredMm": list(measured)}
    if spec.values:
        error = dimension_error(measured, spec.values)
        out.update(status="match" if error <= DIMENSION_TOLERANCE_MM else "mismatch", errorMm=round(error, 2))
    return out


def _summarize_validation(glb_path: Path, category: AssetCategory, max_bytes: int | None = None,
                          spec: SpecDimensions | None = None) -> dict | None:
    """Verdict and problems of a rendered GLB.

    ``spec`` adds a comparison with the product's stated dimensions. It only warns here and never
    changes the verdict; registering the model as a member still enforces the dimensions.
    """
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
    issues = [
        {"id": c.id, "severity": c.severity, "detail": c.detail}
        for c in val.checks
        if c.severity != "pass"
    ]
    out: dict = {
        "verdict": val.verdict,
        "eligible": val.eligibleForSubmission,
        "issues": issues,
    }
    if spec is not None:
        out["dimensions"] = compared = _compare_dimensions(
            val._body_dimensions_mm or val.metrics.dimensionsMm, spec)
        if compared["status"] == "mismatch":
            issues.append({
                "id": "spec-dims", "severity": "warn",
                "detail": f"위키 치수와 최대 {compared['errorMm']:g} mm 차이." + (
                    " 회원 등록 시 치수 검증에서 거부될 수 있습니다."
                    if compared["errorMm"] > DIMENSION_FAIL_MM else "")})
    return out


def _validation_failed(validation: GlbValidationResult) -> ServiceError:
    return ServiceError(422, dict(
        code="glb_validation_failed", message="GLB 검증 실패", validation=validation.model_dump(),
    ))


def _job_artifacts_payload(job: Path, category: AssetCategory, max_bytes: int | None = None,
                           spec: SpecDimensions | None = None) -> dict:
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
    val = _summarize_validation(job / "model.glb", category, max_bytes=max_bytes, spec=spec)
    if val is not None:
        out["validation"] = val
    return out


@contextmanager
def _storage_errors() -> Iterator[None]:
    try:
        yield
    except SubmissionConflict as exc:
        raise ServiceError(409, str(exc)) from exc
    except ConnectionError as exc:
        raise ServiceError(503, "model storage unavailable") from exc
    except FileNotFoundError as exc:
        raise ServiceError(404, "submission file missing") from exc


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


def _submission_change(requested, page: WikiPageVerification | None) -> tuple[str, str | None]:
    """Resolve new vs update and retain a replaced URL only for updates."""
    existing = page.existingGlbUrl if page is not None else None
    kind = resolve_submission_type(requested, page is not None and page.hasExistingModel, existing)
    return kind, existing if kind == "update" else None


def _revision_key(item: CaseSpec | HardwarePartSpec | None, part_id: str) -> str:
    return (item._revision_part_id if item else None) or part_id


def _page_id(page: WikiPageVerification | None) -> int | None:
    return page._identity.page_id if page is not None and page._identity is not None else None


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

    def _page_url(self, title: str) -> str:
        return build_wiki_page_url(title, site_url(self.settings))

    def _page_link(self, page: WikiPageVerification) -> tuple[str, str]:
        return page.wikiTitle, page.wikiUrl or self._page_url(page.wikiTitle)

    def _submission_link(self, page: WikiPageVerification | None, title: str) -> tuple[str, str]:
        return self._page_link(page) if page is not None else (title, self._page_url(title))

    def lookup_page(self, title, category) -> WikiPageVerification:
        try:
            return self.verifier.verify_page(title, category)
        except ValueError as exc:
            raise ServiceError(422, str(exc)) from exc

    def require_page(self, title, category) -> WikiPageVerification:
        page = self.lookup_page(title, category)
        self._require_wiki(page)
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
            return page.wikiTitle, page.wikiUrl or self._page_url(page.wikiTitle), page.matchedId
        except Exception:
            return title, self._page_url(title), None

    def model_context(self, title: str, category: AssetCategory) -> tuple[dict, SpecDimensions]:
        """What a design's wiki page already has: its model, and the product dimensions to compare with."""
        try:
            page = self.verifier.verify_page(title, category)
        except ValueError:
            return {"exists": False, "pageExists": False}, SpecDimensions("unconfirmed")
        except Exception:
            return {"exists": False, "pageExists": False}, SpecDimensions("unknown")
        spec = SpecDimensions("unconfirmed") if category == "aio_rad" else _spec_dimensions(page)
        return self._existing_model(page), spec

    def existing_model_info(self, title: str, category: AssetCategory) -> dict:
        return self.model_context(title, category)[0]

    @staticmethod
    def _existing_model(page: WikiPageVerification) -> dict:
        if page.reason == WIKI_UNAVAILABLE and not page.hasExistingModel:
            # Unknown, so do not suggest a new model.
            return {"exists": False, "pageExists": False, "wikiUnavailable": True, "wikiTitle": page.wikiTitle}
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
            raise ServiceError(503, _WIKI_UNAVAILABLE)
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
        raise ServiceError(503, _WIKI_UNAVAILABLE)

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

    # --- dry-run validation and model lookup ------------------------------------------------

    def validate_glb(self, data: bytes, *, file_name: str, category: AssetCategory,
                     wiki_title: str = "") -> GlbValidateResponse:
        """Run the submission checks without storing anything; an unreadable GLB is a normal "fail"."""
        title: str | None = wiki_title.strip() or None
        exists: bool | None = None
        spec_dims: list[float] | None = None
        if title:
            page = self.lookup_page(title, category)
            title = page.wikiTitle
            if page.exists:
                exists, spec_dims = True, _target_dimensions(category, page)
            elif page.reason != WIKI_UNAVAILABLE:
                exists = False
        try:
            validation = validate_glb_bytes(
                data, category, spec_dims, self.settings.STUDIO_MAX_UPLOAD_BYTES, file_name, wiki_title=title)
        except GlbParseError as exc:
            validation = GlbValidationResult(
                category=category,
                verdict="fail",
                eligibleForSubmission=False,
                metrics=_empty_metrics(file_name, len(data)),
                checks=[GlbValidationCheck(id="parse", label="GLB", severity="fail", detail=str(exc))],
            )
        return GlbValidateResponse(
            eligible=validation.eligibleForSubmission,
            verdict=validation.verdict,
            category=category,
            wikiTitle=title,
            wikiExists=exists,
            specDimensionsMm=spec_dims,
            validation=validation,
        )

    def get_model_detail(self, part_id: str) -> ModelDetailResponse:
        item = self._catalog_item(part_id)
        if item is None:
            raise ServiceError(404, _MODEL_NOT_FOUND)
        part = item if isinstance(item, HardwarePartSpec) else None
        # A part with nothing but a radiator is described by that.
        submission = self._serving_submission(item, "primary" if item.glbUrl else "radiator")
        key = _revision_key(item, item.id)
        revisions = self.store.list_revisions(key, "primary")
        radiators = self.store.list_revisions(key, "radiator") if part else []
        category: AssetCategory = part.category if part else "case"
        # The catalog files AIOs under "cooler", but they have their own datum rules (tube ports).
        if part and category == "cooler" and (
                part.specs.coolerStyle == "aio" or part.radiatorGlbUrl
                or (submission is not None and submission.category == "aio")):
            category = "aio"
        rules = RULES["categories"][category]
        preview_url = item.previewUrl
        if not preview_url and item.glbUrl:
            preview_url = self.adapter._resolve_asset_meta(item.glbUrl)[1]
        radiator_sub = self._serving_submission(item, "radiator") if part and part.radiatorGlbUrl else None
        radiator_mount: str | None = None
        if part and (part.radiatorGlbUrl or category == "aio"):
            radiator_mount = radiator_sub.validation.mount_interface if radiator_sub else None
            if not radiator_mount and part.specs.radiatorSizeMm:
                radiator_mount = f"rad.{int(round(part.specs.radiatorSizeMm))}.v1"
        return ModelDetailResponse(
            id=item.id,
            kind="part" if part else "case",
            category=category,
            name=item.name,
            brand=item.brand,
            wikiTitle=item.wikiTitle,
            wikiUrl=item.wikiUrl,
            glbUrl=item.glbUrl,
            radiatorGlbUrl=part.radiatorGlbUrl if part else None,
            previewUrl=preview_url,
            dimensionsMm=_dimensions(item.specs.model_dump(exclude_none=True)) if isinstance(item, HardwarePartSpec)
            else item.dimensionsMm,
            mountInterface=item.mountInterface or rules.get("mountInterface"),
            source="community" if submission else "seed",
            # Unverified author names are free text (anyone logged out can type one), not an owner.
            owner=(submission.author or None) if submission and (
                submission.verifiedAuthor or submission.wikiUserId is not None) else None,
            latestSubmissionId=submission.id if submission else None,
            renderJobId=submission.renderJobId if submission else None,
            datumSpecVersion=RULES["specVersion"],
            requiredNodes=rules["requiredNodes"],
            activeRevision=next((rev.revision for rev in revisions if rev.active), None),
            revisionCount=len(revisions),
            radiatorActiveRevision=next((rev.revision for rev in radiators if rev.active), None),
            radiatorRevisionCount=len(radiators),
            radiatorMountInterface=radiator_mount,
            finishes=list(item.finishes),
            fixedParts=list(item.fixedParts),
        )

    # --- revisions and update protection ----------------------------------------------------

    def _catalog_item(self, part_id: str) -> CaseSpec | HardwarePartSpec | None:
        # Community chassis without an assembly profile are models too, as in /available-models.
        catalog = self.adapter.get_catalog()
        return next((i for i in [*catalog.cases, *catalog.parts] if i.id == part_id), None)

    @staticmethod
    def _slot_url(item: CaseSpec | HardwarePartSpec, slot: AssetSlot) -> str | None:
        return item.glbUrl if slot == "primary" else getattr(item, "radiatorGlbUrl", None)

    def _serving_submission(self, item: CaseSpec | HardwarePartSpec,
                            slot: AssetSlot = "primary") -> ModelSubmission | None:
        """The community submission whose GLB the catalog serves for ``item``; None for official models.

        The overlay serves the active revision, so the GLB URL identifies it even when several SKUs
        share one wiki page. Rolling back republishes the original submission, not a copy.
        """
        url = self._slot_url(item, slot)
        return self.store.approved_for_glb(url) if url else None

    def _has_model(self, part_id: str | None, item: CaseSpec | HardwarePartSpec | None, slot: AssetSlot) -> bool:
        if item is not None and (self._slot_url(item, slot) or (
                slot == "primary" and getattr(item, "modelTier", None) == "glb"
                and not self._slot_url(item, "radiator"))):
            return True
        # A history without a catalog entry still belongs to somebody.
        return part_id is not None and self.store.get_active_revision(part_id, slot) is not None

    def _owns_model(self, actor: Actor, part_id: str, item: CaseSpec | HardwarePartSpec | None,
                    slot: AssetSlot = "primary") -> bool:
        """Whether ``actor`` submitted the slot's active community model, whoever approved or rolled back to it.

        Author names on unverified submissions are free text, so they never confer ownership.
        """
        active = self.store.get_active_revision(part_id, slot)
        owner = self.store.get_submission(active.submissionId) if active else (
            self._serving_submission(item, slot) if item is not None else None)
        return owner is not None and owner.verifiedAuthor and self.is_submission_owner(owner, actor)

    def _can_auto_publish_target(self, actor: Actor, existing_model_info: CaseSpec | HardwarePartSpec | None,
                                 target_part_id: str | None, slot: AssetSlot = "primary") -> bool:
        """Members publish new models and update their own; any other update needs an admin review.

        Adding the missing half of an AIO changes the model that is already there, so it takes the
        owner of the other half.
        """
        if actor.can_admin_publish:
            return True
        if actor.pending or not actor.verified:
            return False
        item = existing_model_info
        part_id = target_part_id or (item.id if item is not None else None)
        for existing in (slot, sibling_slot(slot)):
            if self._has_model(part_id, item, existing):
                return part_id is not None and self._owns_model(actor, part_id, item, existing)
        return True

    def _may_publish(self, actor: Actor, category: AssetCategory, page: WikiPageIdentity | None,
                     part_id: str | None, page_id: int | None = None) -> bool:
        """The update policy for a caller who may otherwise publish; False queues the submission.

        Without a page lookup it is unknown whose model would be replaced, so nobody may publish.
        """
        if page is not None:
            target = self.adapter.resolve_publish_target(category, page, part_id, page_id=page_id)
            if actor.kind == "admin" or (
                    not target.conflict and self._can_auto_publish_target(
                        actor, target.item, target.key, asset_slot_for(category))):
                return True
        elif actor.kind == "admin":
            return True  # publish_record asks the wiki again and queues the submission if it cannot
        if actor.kind == "service":
            # Queued instead of published, but blocked and pending accounts are still refused.
            self.auth.require_service_publisher(actor.username)
        return False

    @staticmethod
    def _require_wiki(page: WikiPageVerification) -> None:
        if not page.exists and page.reason == WIKI_UNAVAILABLE:
            raise ServiceError(503, _WIKI_UNAVAILABLE)

    def list_model_revisions(self, part_id: str, slot: AssetSlot = "primary") -> ModelRevisionListResponse:
        item = self._catalog_item(part_id)
        history = self.store.list_revisions(_revision_key(item, part_id))
        revisions = [rev for rev in history if rev.assetSlot == slot]
        if item is None and not history:
            raise ServiceError(404, _MODEL_NOT_FOUND)
        return ModelRevisionListResponse(
            partId=part_id,
            activeRevision=next((rev.revision for rev in revisions if rev.active), None),
            revisions=revisions,
        )

    def catalog_deletion(self, part_id: str, body: CatalogDeletionRequest, actor: Actor) -> dict:
        """Coordinate unlisting with the wiki-authorized MCP caller; no draft or file deletion."""
        if actor.kind == "service":
            self.auth.require_service_publisher(actor.username)
        elif actor.kind != "admin":
            raise ServiceError(403, "trusted caller required")
        args = (body.operationId, part_id, body.expectedRevision, body.pageId)
        result = {"operationId": body.operationId, "partId": part_id, "phase": body.phase}
        if body.phase in ("commit", "restore"):
            with _storage_errors():
                self.store.finish_catalog_deletion(*args, None if actor.kind == "admin" else actor.username,
                                                   restore=body.phase == "restore")
            self.adapter.invalidate_cache(live=True)
            return result

        item = self._catalog_item(part_id)
        active = self.store.get_active_revision(part_id)
        if not item or not active:
            raise ServiceError(404, _MODEL_NOT_FOUND)
        owner = self.store.get_submission(active.submissionId)
        if (not owner or owner.status != "approved" or not item._community_asset
                or item._revision_part_id != part_id or active.revision != body.expectedRevision
                or active.publishedGlbUrl != item.glbUrl or item.wikiTitle != body.wikiTitle
                or owner.wikiPageId != body.pageId or item._wiki_detached
                or getattr(item, "source", None) == "seed"):
            raise ServiceError(409, "catalog and page must match the exact active community revision")
        if actor.kind != "admin" and not (owner.verifiedAuthor and self.is_submission_owner(owner, actor)):
            raise ServiceError(403, _NOT_OWNER)
        radiator = self.store.get_active_revision(part_id, "radiator")
        if radiator and actor.kind != "admin" and not self._owns_model(actor, part_id, item, "radiator"):
            raise ServiceError(403, _NOT_OWNER)  # the radiator is unlisted together with the page
        catalog = self.adapter.get_catalog()
        if any(other.id != part_id and (other._wiki_page_id == body.pageId
               or other.wikiTitle == body.wikiTitle) for other in [*catalog.cases, *catalog.parts]):
            raise ServiceError(409, "multiple products share this wiki page")
        if body.phase == "stage":
            with _storage_errors():
                self.store.stage_catalog_deletion(
                    *args, actor.username, expected_radiator=radiator.revision if radiator else 0)
            self.adapter.invalidate_cache()
            # A seed or legacy submission might be exposed by removing this overlay.
            fallback = self._catalog_item(part_id)
            if fallback and (fallback.glbUrl or self._slot_url(fallback, "radiator")):
                with _storage_errors():
                    self.store.finish_catalog_deletion(*args, actor.username, restore=True)
                self.adapter.invalidate_cache()
                raise ServiceError(409, "catalog contains a fallback model")
        return result

    def delete_model(self, part_id: str, actor: Actor, *, slot: ModelDeleteSlot = "all",
                     note: str = "") -> ModelDeleteResponse:
        """Take a published model out of the catalog; files, history, and the wiki page stay.

        Members remove their own community models, which brings back an official model underneath.
        Admins remove any model, and nothing replaces it until something is published again.
        """
        item = self._catalog_item(part_id)
        key = _revision_key(item, part_id)
        requested: tuple[AssetSlot, ...] = ("primary", "radiator") if slot == "all" else (slot,)
        active = {s: self._active_revision_number(key, s) for s in requested}
        slots = [s for s in requested if active[s] or (item is not None and self._slot_url(item, s))]
        if not slots:
            if self.store.page_deletion_state(key) == "staged":
                raise ServiceError(409, "page deletion in progress")
            raise ServiceError(404, _MODEL_NOT_FOUND)
        if actor.kind == "service":
            self.auth.require_service_publisher(actor.username)
        admin = actor.kind == "admin"
        if not admin and (actor.pending or not actor.verified
                          or not all(self._owns_model(actor, key, item, s) for s in slots)):
            raise ServiceError(403, dict(
                code=_NOT_MODEL_OWNER, message="이 모델의 소유자나 관리자만 삭제할 수 있습니다."))
        name = actor.username or "admin"
        with _storage_errors():
            previous = self.store.unlist_model(
                key, slots, actor_name=name, note=note, expected_active={s: active[s] for s in slots})
            self.adapter.invalidate_cache()
            for s in slots:
                self._hide_legacy_models(part_id, key, s, name, note)
            if admin:
                # The history may be kept under another id than the official product it replaced.
                for target in dict.fromkeys([key, item.id if item else key]):
                    self.store.unlist_model(target, slots, actor_name=name, note=note,
                                            expected_active={s: 0 for s in slots}, suppress_fallback=True)
                self.adapter.invalidate_cache()
        logger.info("model unlisted: part=%r slots=%s actor=%r note=%r", key, slots, name, note)
        left = self._catalog_item(part_id)
        return ModelDeleteResponse(
            partId=part_id, removedSlots=slots,
            unlistedFromCatalog=left is None or not any(self._slot_url(left, s) for s in slots),
            previousRevisions={s: previous[s] for s in slots}, note=note)

    def update_model_finishes(self, part_id: str, body: ModelFinishesUpdateRequest,
                              actor: Actor) -> ModelFinishesResponse:
        """Set or clear a case's or part's custom/two-tone color finishes without touching backend code."""
        item = self._catalog_item(part_id)
        if item is None:
            raise ServiceError(404, _MODEL_NOT_FOUND)
        key = _revision_key(item, item.id)
        if actor.kind == "service":
            self.auth.require_service_publisher(actor.username)
        # A radiator published before its waterblock is the only model there is, so its owner decides.
        radiator_only = isinstance(item, HardwarePartSpec) and not item.glbUrl and bool(item.radiatorGlbUrl)
        slot: AssetSlot = "radiator" if radiator_only else "primary"
        if actor.kind != "admin" and (actor.pending or not actor.verified
                                      or not self._owns_model(actor, key, item, slot)):
            raise ServiceError(403, dict(
                code=_NOT_MODEL_OWNER, message="이 모델의 소유자나 관리자만 색상 팔레트를 수정할 수 있습니다."))
        with _storage_errors():
            if body.clear:
                for target in dict.fromkeys([key, item.id]):
                    self.store.delete_model_finishes(target)
            else:
                finishes = normalize_case_finishes(body.finishes)
                fixed_parts = normalize_case_fixed_parts(body.fixedParts)
                self.store.set_model_finishes(key, finishes, fixed_parts, actor_name=actor.username or "admin")
                if key != item.id:
                    self.store.delete_model_finishes(item.id)
        self.adapter.invalidate_cache()
        updated = self._catalog_item(part_id)
        assert updated is not None
        return ModelFinishesResponse(
            partId=updated.id,
            finishes=list(updated.finishes),
            fixedParts=list(updated.fixedParts),
            defaultFinish=updated.defaultFinish or (updated.finishes[0].id if updated.finishes else "default"),
            source=updated.appearanceSource or "model",
        )

    def _hide_legacy_models(self, part_id: str, key: str, slot: AssetSlot, actor_name: str, note: str) -> None:
        """Hide submissions approved before revisions existed, which the deleted model had superseded.

        They are hidden one by one, by submission id: hiding the part would hide its official model too.
        """
        hidden: set[str] = set()
        while (item := self._catalog_item(part_id)) and not self.store.get_active_revision(key, slot):
            legacy = self._serving_submission(item, slot)
            if legacy is None or legacy.id in hidden:
                return
            hidden.add(legacy.id)
            self.store.unlist_model(legacy.id, [slot], actor_name=actor_name, note=note, suppress_fallback=True)
            self.adapter.invalidate_cache()

    def rollback_model_revision(self, part_id: str, target_revision: int, actor: Actor,
                                note: str = "", asset_slot: AssetSlot = "primary") -> ModelRollbackResponse:
        """Republish an older revision of one slot; for admins and the owner of its active community model."""
        item = self._catalog_item(part_id)
        key = _revision_key(item, part_id)
        active = self.store.get_active_revision(key, asset_slot)
        # A deleted model can come back, but not one that was unlisted together with its wiki page.
        if item is None and active is None and (
                not self.store.list_revisions(key, asset_slot) or self.store.page_deletion_state(key)):
            raise ServiceError(404, _MODEL_NOT_FOUND)
        if actor.kind == "service":
            self.auth.require_service_publisher(actor.username)
        if actor.kind != "admin" and (
                actor.pending or active is None or not self._owns_model(actor, key, item, asset_slot)):
            raise ServiceError(403, dict(
                code=_NOT_MODEL_OWNER, message="이 모델의 소유자나 관리자만 이전 버전으로 되돌릴 수 있습니다."))
        with _storage_errors():
            revision = self.store.rollback_revision(
                key, target_revision, actor_name=actor.username or "admin", actor_user_id=actor.user_id, note=note,
                expected_active=active.revision if active else 0, asset_slot=asset_slot)
        if revision is None:
            raise ServiceError(404, dict(code="revision_not_found", message="해당 버전을 찾을 수 없습니다."))
        self.adapter.invalidate_cache()
        return ModelRollbackResponse(partId=part_id, revision=revision)

    # --- persistence ----------------------------------------------------------------------

    def _resolve_target(self, record: ModelSubmission, page: WikiPageIdentity) -> ModelTarget:
        return self.adapter.resolve_publish_target(
            record.category, page, record.partId, record.id, page_id=record.wikiPageId)

    @staticmethod
    def _confirm_target(target: ModelTarget, chosen: str | None) -> str:
        """The key an admin review publishes to; anything uncertain needs an explicit ``chosen``."""
        if chosen is not None:
            if chosen in (target.choices or (target.key,)):
                return chosen
            raise ServiceError(422, dict(
                code="invalid_model_target", message="targetPartId가 이 문서의 모델 후보가 아닙니다.",
                candidates=list(target.choices or (target.key,))))
        if target.conflict:
            raise ServiceError(409, dict(
                code="model_target_conflict",
                message="문서 이동, 넘겨주기 또는 이름 중복으로 대상 모델이 확실하지 않습니다. "
                        "targetPartId로 게시할 모델을 지정해 주세요.",
                reason=target.conflict,
                candidates=list(target.choices),
            ))
        return target.key

    def publish_record(self, record: ModelSubmission, note: str, actor: Actor | None = None,
                       target_part_id: str | None = None) -> ModelSubmission:
        """Approve a pending submission; it stays pending if ``actor`` may not replace the current model.

        Without an actor this is an admin review. The policy is checked again here, against the exact
        revision being replaced, because the page or the model may have changed since the request started.
        """
        try:
            page = self.verifier.identify_page(record.wikiTitle, trace=True)
        except ValueError as exc:
            raise ServiceError(422, str(exc)) from exc
        except WikiLookupFailed as exc:
            if actor is None:
                raise ServiceError(503, _WIKI_UNAVAILABLE) from exc
            return record
        target = self._resolve_target(record, page)
        if actor is None:
            part_id = self._confirm_target(target, target_part_id)
        else:
            part_id = target.key
            if target.conflict:
                return record
        if actor is None or actor.kind == "admin":
            record = self.store.approve_submission(record.id, note, part_id=part_id, wiki_page_id=page.page_id)
        elif page.status == "missing":
            return record
        elif actor.can_admin_publish:
            record = self.store.approve_submission(record.id, note, part_id=part_id, wiki_page_id=page.page_id)
        else:
            slot = asset_slot_for(record.category)
            expected = self._active_revision_number(part_id, slot)
            for _ in range(2):
                sibling = self._active_revision_number(part_id, sibling_slot(slot))
                # Resolved again on purpose: anything published before the numbers were read is seen
                # here, and anything published after it makes the approval below fail.
                if self._resolve_target(record, page).key != part_id or not self._may_publish(
                        actor, record.category, page, record.partId, record.wikiPageId):
                    return record
                try:
                    record = self.store.approve_submission(
                        record.id, note, part_id=part_id, expected_active=expected, expected_sibling=sibling,
                        wiki_page_id=page.page_id)
                    break
                except ActiveRevisionChanged:
                    # Both halves of an AIO may be uploaded at once: decide again if only the other changed.
                    if self._active_revision_number(part_id, slot) != expected:
                        return record
            else:
                return record
        self.adapter.invalidate_cache()
        return record

    def _active_revision_number(self, part_id: str, slot: AssetSlot) -> int:
        active = self.store.get_active_revision(part_id, slot)
        return active.revision if active else 0

    def _create(self, data: bytes, publish: bool, publish_note: str, actor: Actor | None = None,
                **fields) -> ModelSubmission:
        try:
            record = self.store.create_submission(data, **fields)
            if publish:
                record = self.publish_record(record, publish_note, actor)
            return record
        except SubmissionConflict as exc:
            raise ServiceError(409, str(exc)) from exc
        except AnonymousQueueFull as exc:
            raise ServiceError(429, _ANON_QUEUE_FULL) from exc
        except ConnectionError as exc:
            raise ServiceError(503, "model storage unavailable") from exc

    def require_anonymous_queue_room(self) -> None:
        """Fast early reject; ``create_submission`` enforces the same cap atomically."""
        if self.store.count_pending_anonymous() >= self.settings.STUDIO_ANON_MAX_PENDING_TOTAL:
            raise ServiceError(429, _ANON_QUEUE_FULL)

    def _upload_page(self, actor: Actor, title: str, category: AssetCategory,
                     publish: bool) -> WikiPageVerification:
        if publish:
            return self.lookup_page(title, category)
        if actor.kind == "anonymous" and not self.settings.STUDIO_REQUIRE_AUTH:
            return self.require_page(title, category)
        # Drafts and queued submissions may precede the page, but a wiki outage is an error.
        page = self.lookup_page(title, category)
        self._require_wiki(page)
        return page

    def _validate_submission(self, data: bytes, category: AssetCategory, page: WikiPageVerification,
                             file_name: str) -> GlbValidationResult:
        try:
            validation = validate_glb_bytes(
                data, category, _target_dimensions(category, page),
                self.settings.STUDIO_MAX_UPLOAD_BYTES, file_name, wiki_title=page.wikiTitle,
            )
        except GlbParseError as exc:
            raise _parse_failed(exc) from exc
        if not validation.eligibleForSubmission:
            raise _validation_failed(validation)
        return validation

    def create_upload_submission(
        self, actor: Actor, data: bytes, *, file_name: str, category: AssetCategory, wiki_title_in: str,
        author: str, note: str, license: str, part_id: str | None, preview_thumbnail: str | None,
        suggested_rot: str | None, suggested_offset: str | None, auto_approve: bool,
        submission_type, channel: str, draft: bool = False,
    ) -> ModelSubmission:
        """Validate and store an upload, publishing it if the caller may; drafts are only ever stored."""
        auto_approve = auto_approve and not draft
        # Admin autoApprove bypasses validation; members publish only after Datum v2 validation.
        admin_bypass = actor.kind == "admin" and auto_approve and not actor.username
        publish = not draft and ((actor.kind in ("admin", "service") and auto_approve) or (
            actor.kind in ("browser", "pat", "upload_session") and not actor.pending))
        page_missing = False
        page: WikiPageVerification | None = None
        wiki_url: str | None
        if admin_bypass:
            page = self.try_lookup_page(wiki_title_in, category)
            validation = _fallback_validation(data, category, file_name)
        else:
            page = self._upload_page(actor, wiki_title_in, category, publish)
            page_missing = not publish and not page.exists
            self.check_part_id(part_id, page, category)
            validation = self._validate_submission(data, category, page, file_name)
        wiki_title, wiki_url = self._submission_link(page, wiki_title_in)
        resolved_part_id = part_id or (page.matchedId if page is not None else None)
        resolved_type, replaced_glb = _submission_change(submission_type, page)
        identity = page._identity if page is not None else None
        if publish and not self._may_publish(actor, category, identity, resolved_part_id):
            assert page is not None  # only admins skip the page lookup, and they always may publish
            self._require_wiki(page)
            publish, page_missing = False, not page.exists
        if publish and not admin_bypass and license in LICENSES:
            assert page is not None  # set by the non-bypass branch above
            page = self.ensure_publish_page(actor, page, category)
            wiki_title, wiki_url = page.wikiTitle, page.wikiUrl
        try:
            if license not in LICENSES:
                raise ValueError("invalid license")
            fields = dict(
                enforce_validation=not admin_bypass,
                initial_status="draft" if draft else "pending",
                max_pending_anonymous=self.settings.STUDIO_ANON_MAX_PENDING_TOTAL if (
                    actor.kind == "anonymous" and self.settings.STUDIO_REQUIRE_AUTH) else None,
                fileName=file_name,
                category=category,
                wikiTitle=wiki_title,
                wikiUrl=wiki_url,
                wikiPageId=_page_id(page),
                partId=resolved_part_id,
                author=author,
                verifiedAuthor=actor.verified,
                wikiUserId=actor.user_id,
                submissionType=resolved_type,
                sourceChannel=channel,
                replacedGlbUrl=replaced_glb,
                wikiPageMissing=page_missing,
                note=note,
                license=license,
                previewThumbnail=preview_thumbnail,
                suggestedRotDeg=json.loads(suggested_rot) if suggested_rot else None,
                suggestedOffsetMm=json.loads(suggested_offset) if suggested_offset else None,
                validation=validation,
            )
            return self._create(data, publish, f"Direct publish ({author or 'admin'})", actor, **fields)
        except (ValidationError, ValueError, RecursionError) as exc:
            raise ServiceError(422, "invalid submission metadata") from exc

    # --- drafts ---------------------------------------------------------------------------

    def is_submission_owner(self, record: ModelSubmission, actor: Actor) -> bool:
        return actor.verified and is_owned_by(record, actor.username, actor.user_id)

    def _require_own_draft(self, submission_id: str, actor: Actor) -> ModelSubmission:
        record = self.load_submission(submission_id)
        if record.status != "draft":
            raise ServiceError(409, dict(code="not_a_draft", message="초안 상태의 제출만 처리할 수 있습니다."))
        if actor.kind != "admin" and not self.is_submission_owner(record, actor):
            raise ServiceError(403, _NOT_OWNER)
        return record

    def _can_publish(self, actor: Actor) -> bool:
        if actor.kind == "service":
            return self.auth.service_can_publish(actor.username)
        return actor.kind == "admin" or (actor.kind in ("browser", "pat", "upload_session") and not actor.pending)

    def publish_draft(self, submission_id: str, actor: Actor, *, note: str | None = None) -> ModelSubmission:
        """Re-check a draft against the current wiki and rules, then publish it or queue it for review."""
        record = self._require_own_draft(submission_id, actor)
        category = record.category
        publish = self._can_publish(actor)
        page = self.lookup_page(record.wikiTitle, category)
        self._require_wiki(page)
        self.check_part_id(record.partId, page, category)
        with _storage_errors():
            path = self.store.get_submission_file_path(submission_id)
            if path is None:
                raise FileNotFoundError(submission_id)
            data = path.read_bytes()
        validation = self._validate_submission(data, category, page, record.fileName)
        resolved_type = resolve_submission_type(record.submissionType, page.hasExistingModel, page.existingGlbUrl)
        publish = publish and self._may_publish(
            actor, category, page._identity, record.partId or page.matchedId, record.wikiPageId)
        # As in review_submission, admins may publish without a configured wiki API.
        if publish and not (actor.kind == "admin" and not self.verifier.api):
            page = self.ensure_publish_page(actor, page, category)
        wiki_title, wiki_url = self._page_link(page)
        with _storage_errors():
            promoted = self.store.promote_draft_to_pending(submission_id, note=note, updates=dict(
                wikiTitle=wiki_title,
                wikiUrl=wiki_url,
                wikiPageId=record.wikiPageId or _page_id(page),
                wikiPageMissing=not page.exists,
                partId=record.partId or page.matchedId,
                submissionType=resolved_type,
                replacedGlbUrl=page.existingGlbUrl if resolved_type == "update" else None,
                validation=validation.model_dump(),
            ))
            if promoted is None:
                raise ServiceError(404, "submission not found")
            if publish:
                return self.publish_record(promoted, f"Direct publish ({actor.username or 'admin'})", actor)
            return promoted

    def discard_draft(self, submission_id: str, actor: Actor) -> SubmissionDiscardResponse:
        self._require_own_draft(submission_id, actor)
        with _storage_errors():
            if not self.store.delete_draft(submission_id):
                raise ServiceError(404, "submission not found")
        return SubmissionDiscardResponse(deleted=True, id=submission_id)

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

    def owns_job(self, job: Path, actor: Actor) -> bool:
        owner = self.read_owner(job)
        return actor.kind == "admin" or (owner is not None and title_key(owner) == title_key(actor.username))

    def is_published_reference(self, job_id: str) -> bool:
        try:
            return any(sub.renderJobId == job_id for sub in self.store.list_approved_for_catalog())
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
        # Pending accounts always go through the review queue, whatever they asked for.
        publish = publish and not (actor is not None and actor.pending)
        member = actor is not None and (actor.kind in ("service", "pat") or (publish and bool(actor.username)))
        page_missing = False
        page: WikiPageVerification | None
        wiki_url: str | None
        if member:
            page = self.lookup_page(title, category)
            page_missing = not page.exists
            validation = self._validate_submission(data, category, page, "model.glb")
        else:
            page = self.try_lookup_page(title, category)
            validation = _fallback_validation(data, category, "model.glb")
        wiki_title, wiki_url = self._submission_link(page, title)
        part_id = page.matchedId if page is not None else None
        resolved_type, replaced_glb = _submission_change(submission_type, page)
        identity = page._identity if page is not None else None
        if publish and actor is not None and not self._may_publish(actor, category, identity, part_id):
            assert page is not None  # as above
            self._require_wiki(page)
            publish = False
        if member and publish:
            assert actor is not None and page is not None  # member implies both
            page = self.ensure_publish_page(actor, page, category)
            wiki_title, wiki_url, page_missing = page.wikiTitle, page.wikiUrl, False
        author = actor.username if actor and actor.username else "Studio Blender"
        return self._create(
            data, publish, f"Studio direct publish ({author})", actor,
            enforce_validation=member,
            fileName="model.glb",
            category=category,
            wikiTitle=wiki_title,
            wikiUrl=wiki_url,
            wikiPageId=_page_id(page),
            partId=part_id,
            author=author,
            verifiedAuthor=bool(actor and actor.username),
            wikiUserId=actor.user_id if actor else None,
            submissionType=resolved_type,
            sourceChannel="api_token" if actor and actor.kind == "pat" else "gpt_plugin",
            renderJobId=job_id,
            replacedGlbUrl=replaced_glb,
            wikiPageMissing=page_missing,
            note=note,
            license=license,
            previewThumbnail=preview_uri,
            validation=validation,
        )

    # --- moderation -----------------------------------------------------------------------

    def load_submission(self, submission_id: str) -> ModelSubmission:
        """Fetch without any access check; callers must authorize before returning the record."""
        if not ID_RE.fullmatch(submission_id):
            raise ServiceError(422, "invalid submission id")
        record = self.store.get_submission(submission_id)
        if not record:
            raise ServiceError(404, "submission not found")
        return record

    def get_submission_for_actor(self, submission_id: str, actor: Actor | None,
                                 admin_token: str = "") -> ModelSubmission:
        """Approved submissions are public; anything else is for admins and its owner."""
        record = self.load_submission(submission_id)
        if record.status == "approved" or (
                actor is not None and (actor.kind == "admin" or self.is_submission_owner(record, actor))):
            return record
        if admin_token:
            self.auth.check_admin(admin_token)
            return record
        raise ServiceError(403, _NOT_OWNER)

    def review_submission(self, submission_id: str, token: str, body, approve: bool, *,
                          authorized_admin: bool = False) -> ModelSubmission:
        """``authorized_admin`` is for callers that already ran ``require_admin_reviewer``."""
        if not authorized_admin:
            self.auth.check_admin(token)
        record = self.load_submission(submission_id)
        if record.status == "draft":
            raise ServiceError(409, "draft submissions must be published before review")
        if record.status != "pending":
            raise ServiceError(409, "submission already reviewed")
        note = body.reviewNote if body else ""
        try:
            if approve:
                if self.verifier.api:
                    self.require_page(record.wikiTitle, record.category)
                return self.publish_record(record, note, target_part_id=body.targetPartId if body else None)
            return self.store.reject_submission(submission_id, note)
        except SubmissionConflict as exc:
            raise ServiceError(409, str(exc)) from exc
        except ConnectionError as exc:
            raise ServiceError(503, "model storage unavailable") from exc
        except FileNotFoundError as exc:
            raise ServiceError(404, "pending file missing") from exc

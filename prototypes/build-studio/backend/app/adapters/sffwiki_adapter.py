"""SFFWiki (rokpolar/sffwiki) `/api/group/{template}` adapter + seed merge.

Live records are *additive*: curated seed entries (cases, 3D GLB bindings, ids)
always win; live data only adds new parametric parts and fills missing specs.
Each product group fails on its own: a group that is unreachable or malformed keeps
its last good rows for a limited time, then falls back to the seed.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import datetime, timezone
import json
import logging
from pathlib import Path
import threading
import time
from typing import Any, Callable, Literal, Optional, cast, get_args
from urllib.parse import quote

import httpx

from .case_appearance import AppearanceInput, CaseAppearanceExtractor, extract_appearance_rules
from .submissions import PUBLIC_PREFIX, SubmissionStore, default_part_id
from ..config import SEED_PATH, StudioSettings
from ..domain.models import (
    PSU_INTERFACE_BY_FORM_FACTOR,
    AssetLookupResponse,
    AvailableModel,
    AvailableModelsResponse,
    SeedCaseId,
    CaseFinishSpec,
    CaseSpec,
    CatalogResponse,
    HardwarePartSpec,
    ModelRevision,
    ModelSubmission,
    PartCategory,
    ResolvedProduct,
    ResolvePartsResponse,
    derive_mount_interface,
)

from ..domain.wiki_titles import build_wiki_page_url, title_key

# Keep the adapter's existing import surface while the implementation lives in these modules.
from .sffwiki_merge import merge_live_cases, merge_live_parts, relocate_seed
from .sffwiki_parser import (
    ALLOWED_WIKI_HOSTS,
    SOCKETS,
    TEMPLATE_CATEGORY,
    _norm,
    _sanitize_wiki_url,
    check_group_payload,
    parse_sffwiki_group_payload,
    slugify,
)
from .wiki_auth import site_url
from .wiki_identity import ModelTarget, WikiPageIdentity, WikiPageIndex

__all__ = [
    "ALLOWED_WIKI_HOSTS",
    "SffwikiAdapter",
    "TEMPLATE_CATEGORY",
    "_sanitize_wiki_url",
    "load_seed",
    "parse_sffwiki_group_payload",
    "slugify",
]

log = logging.getLogger(__name__)


def load_seed() -> dict:
    with open(SEED_PATH, encoding="utf-8") as fh:
        return json.load(fh)


Product = CaseSpec | HardwarePartSpec


@dataclass(frozen=True)
class _PageLink:
    """Where the page a submission was made for is now."""

    title: str
    moved: bool = False
    # Another page has taken over the submission's title; its id, if so.
    reused_by: Optional[int] = None

    @property
    def detached(self) -> bool:
        return self.reused_by is not None and not self.moved


class _TitleIndex:
    """Looks items up by wiki title. The first curated SKU of a title supplies its default asset."""

    def __init__(self, items: list[Product]):
        items = [item for item in items if item.wikiTitle and not item.isGeneric and not item._wiki_detached]
        self.exact: dict[str, Product] = {}
        # Spelling-insensitive keys are for lookups only: different pages can share one.
        self.by_norm: dict[str, Product] = {}
        for item in items:
            self._add(item, cast(str, item.wikiTitle))
        for item in items:
            for alias in item.wikiAliases:
                self._add(item, alias)

    def _add(self, item: Product, title: str) -> None:
        self.exact.setdefault(title_key(title), item)
        if key := _norm(title):
            self.by_norm.setdefault(key, item)

    def find(self, title: str) -> Optional[Product]:
        return self.exact.get(title_key(title)) or self.by_norm.get(_norm(title))


def _titles(item: Product) -> set[str]:
    return {title_key(title) for title in (item.wikiTitle, *item.wikiAliases) if title}


def _is_live_row(item: Product) -> bool:
    """A part known only from the wiki database, without a model."""
    return getattr(item, "source", None) == "sffwiki" and not item.glbUrl


class SffwikiAdapter:
    FAILURE_TTL_SEC = 30

    def __init__(self, settings: StudioSettings, clock: Callable[[], float] = time.monotonic,
                 http_get: Optional[Callable[[str], Any]] = None,
                 appearance_extractor: Optional[CaseAppearanceExtractor] = None,
                 submission_store: Optional[SubmissionStore] = None):
        self.submission_store = submission_store
        # Set by create_app from the verifier, so both use the same MediaWiki client.
        self.wiki_pages: Optional[WikiPageIndex] = None
        self._settings = settings
        self._clock = clock
        self._http_get = http_get or self._default_get
        self._extractor = appearance_extractor or CaseAppearanceExtractor(
            db_path=settings.db_path,
            llm_enabled=settings.STUDIO_APPEARANCE_LLM_ENABLED,
            gemini_api_key=settings.GEMINI_API_KEY,
            gemini_model=settings.STUDIO_APPEARANCE_LLM_MODEL,
        )
        self._lock = threading.Lock()
        self._refresh_lock = threading.Lock()
        self._warming_appearances = False
        self._cache: Optional[tuple[float, CatalogResponse]] = None
        self._last_catalog: Optional[CatalogResponse] = None
        # Last good rows of each Filter group, so that one failing group never affects the others.
        self._good_groups: dict[str, tuple[float, list[dict]]] = {}
        self._overlay_lock = threading.Lock()
        # (base catalog, submission store version), expiry, catalog with community models
        self._overlay_cache: Optional[tuple[tuple, float, CatalogResponse]] = None
        self._asset_meta_cache: dict[str, tuple[Optional[int], Optional[str]]] = {}

    def invalidate_cache(self, *, live: bool = False) -> None:
        """Drop everything derived from submissions; ``live`` also refetches the wiki database."""
        with self._refresh_lock, self._lock:
            if live:
                self._cache = None
            self._overlay_cache = None
            self._asset_meta_cache.clear()

    @staticmethod
    def _community_case(sub: ModelSubmission, live: dict[str, Any], common: dict[str, Any]) -> CaseSpec:
        """Create an assembly profile only from approved metadata and known wiki specifications."""
        metrics = sub.validation.metrics
        x, y, z = metrics.dimensionsMm
        dims = live.get("dimensionsMm") or [x, z, y]
        measured = not live.get("dimensionsMm")
        sockets = set(metrics.detectedNodes)
        categories: list[PartCategory] = []
        if "socket_mobo_itx" in sockets:
            categories.extend(["mobo", "ram", "gpu", "cooler"])
        factors = []
        for ff in PSU_INTERFACE_BY_FORM_FACTOR:
            prefix = "socket_psu_" + ff.lower().replace(" ", "_")
            if any(n == prefix or n.startswith(prefix + "_") for n in sockets):
                factors.append(ff)
        if factors:
            categories.append("psu")
        if any(n.startswith("socket_fan_top_") for n in sockets):
            categories.append("fan_top")
        if any(n.startswith("socket_fan_rear_") for n in sockets):
            categories.append("fan_rear")
        fan_support: dict[str, Any] = dict(live.get("fanSupport") or {})
        if not fan_support:
            for zone in ("top", "bottom", "front", "rear", "side"):
                prefix = f"socket_fan_{zone}_"
                count = sum(1 for n in sockets if n.startswith(prefix))
                if count:
                    fan_support[zone] = [120] * count
        appearance = extract_appearance_rules(
            common["id"], sub.wikiTitle, live.get("colorText", ""), live.get("descriptionText", ""))
        finishes = appearance.finishes or [CaseFinishSpec(
            id="original", label="Original", swatchHex="#888888", albedoHex="#888888",
            secondaryHex="#888888", railHex="#888888")]
        case = CaseSpec(
            **common, layout="direct", dimensionsMm=dims,
            volumeL=live.get("volumeL", dims[0] * dims[1] * dims[2] / 1_000_000),
            maxGpuLengthMm=live.get("maxGpuLengthMm", 0), maxGpuSlots=live.get("maxGpuSlots", 0),
            maxCoolerHeightMm=live.get("maxCoolerHeightMm", 0),
            fanSupport=fan_support,
            supportedPsuFormFactors=factors,
            supportedPsuInterfaces=sorted({PSU_INTERFACE_BY_FORM_FACTOR[ff] for ff in factors}),
            supportedCategories=categories, finishes=finishes, defaultFinish=finishes[0].id,
            fixedParts=appearance.fixedParts, appearanceSource=appearance.source,
            defaultSelection=dict.fromkeys(("mobo", "ram", "gpu", "cooler", "psu", "fan_top", "fan_rear")),
        )
        # Legacy socket names alone do not identify the chassis layout or PSU form factor.
        title_key = _norm(sub.wikiTitle)
        if title_key == "velkasevelka3" and "socket_psu_sfx" in sockets:
            case.layout = "sandwich"
            case.supportedPsuFormFactors = ["Flex ATX"]
            case.supportedPsuInterfaces = [PSU_INTERFACE_BY_FORM_FACTOR["Flex ATX"]]
            case.subtitle = "Mini-ITX / Flex ATX / 3.99 L"
            case.maxGpuThicknessMm = 43
            case.conditions = "PCIe 라이저 필요. GPU 길이 175 mm까지 두께 43 mm, 179 mm까지 두께 41 mm. 파워 길이 최대 165 mm."
        if title_key in {"coolermastermasterboxnr200p", "ssupdmeshroomsv2"} and "SFX" in factors:
            if "SFX-L" not in factors:
                case.supportedPsuFormFactors.append("SFX-L")
            case.radSupportMm = [240, 280]
            case.maxGpuSlots = 3
            if title_key == "ssupdmeshroomsv2":
                case.layout = "sandwich"
                case.maxGpuLengthMm = 332
                case.maxGpuThicknessMm = 63
                case.maxCoolerHeightMm = 74
                case.fanSupport = {"front": [[120, 140], [120, 140]]}
                case.subtitle = "Mini-ITX / 14.92 L"
                case.conditions = "3슬롯 모드, 수직 GPU와 하단 SFX 구성. 전면 라디에이터와 팬 두께 합계 최대 63 mm."
            else:
                case.maxGpuLengthMm = 330
                case.maxGpuThicknessMm = 60
                case.maxCoolerHeightMm = 155
                case.fanSupport = {"top": [120, 120], "bottom": [120, 120], "rear": [92], "side": [[120, 140], [120, 140]]}
                case.subtitle = "Mini-ITX / 18.25 L"
                case.conditions = "통풍 패널과 수평 GPU 구성. 280 mm 라디에이터는 측면 전용. 2.5슬롯 초과 GPU에는 하단 슬림 팬 권장."
        if title_key == "fractaldesignera2" and "SFX" in factors:
            case.layout = "sandwich"
            case.maxGpuLengthMm = 326
            case.maxGpuSlots = 3
            case.maxGpuThicknessMm = 63
            case.maxCoolerHeightMm = 55
            if "SFX-L" not in factors:
                case.supportedPsuFormFactors.append("SFX-L")
            case.fanSupport = {"top": [[120, 140], [120, 140]], "bottom": [120, 120]}
            case.radSupportMm = [240, 280]
            case.subtitle = "Mini-ITX / SFX · SFX-L"
            case.conditions = "출고 시 중앙판 3번 기준. GPU 높이 최대 137 mm, 두께 최대 63 mm, CPU 쿨러 최대 55 mm. 파워 길이 최대 130 mm."
        if title_key in {"lianlia3matx", "lianlia3matxwood", "lianlia3matxwoodedition"}:
            case.maxGpuLengthMm = 415
            case.maxGpuSlots = 4
            case.maxCoolerHeightMm = 165
            case.volumeL = 26.3
            if "socket_mobo_matx" in sockets:
                case.supportedMotherboards = ["Mini-ITX", "Micro-ATX"]
            if "SFX" in factors and "SFX-L" not in factors:
                case.supportedPsuFormFactors.append("SFX-L")
            if "socket_rad_top" in sockets:
                case.radSupportMm = [240, 360]
                if "socket_rad_side" in sockets:
                    case.radSupportMm.insert(1, 280)
            if len(case.fanSupport.get("side", [])) == 3:
                case.fanSupport["side"] = [[120, 140], [120, 140], 120]
            case.subtitle = "Micro-ATX / 26.3 L"
            case.conditions = "280 mm 라디에이터는 측면 전용. 파워 브래킷 위치에 따라 GPU와 상단 라디에이터 공간이 달라집니다."
        if _norm(sub.wikiTitle) == "mcprueapolloseair":
            # SE Air uses the Apollo S v5 satin palette on a smaller chassis.
            apollo = next(c for c in load_seed()["cases"] if c["id"] == "mcprue-apollo-s-v5")
            case.finishes = [CaseFinishSpec.model_validate(f) for f in apollo["finishes"]]
            case.defaultFinish = apollo["defaultFinish"]
            case.appearanceSource = "seed"
            case.subtitle = "Inverted / 15.6L / Mini-ITX"
            case.dimensionsMm, measured = [171.8, 357.6, 252.7], False
            case.volumeL = 15.6
            case.maxGpuLengthMm = 330
            case.maxGpuThicknessMm = 65
            case.maxCoolerHeightMm = 148
            case.supportedMotherboards = ["Mini-ITX", "Mini-DTX"]
            case.radSupportMm = [240, 280]
            case.fanSupport = {
                "top": [[120, 140], [120, 140]], "side": [[120, 140], [120, 140]],
                "front": [[120, 140]], "rear": [92],
            }
            case.conditions = (
                "GPU 폭 145 mm 이하 권장. GPU 두께 60 mm 사용 시 상단 슬림 팬 필요. "
                "측면 라디에이터 사용 시 펌프 높이 최대 60 mm."
            )
        if measured:
            case._measured_axes = frozenset({"dimensionsMm"})
        return case

    def _page_url(self, title: str) -> str:
        return build_wiki_page_url(title, site_url(self._settings))

    def _page_links(self, submissions: list[ModelSubmission]) -> tuple[dict[str, _PageLink], bool]:
        """Follow the page of every submission: by page id when recorded, else through redirects.

        The flag is False when some pages could not be looked up.
        """
        links = {sub.id: _PageLink(sub.wikiTitle) for sub in submissions}
        if self.wiki_pages is None or not submissions:
            return links, True
        titles = {sub.wikiTitle for sub in submissions}
        ids = {sub.wikiPageId for sub in submissions if sub.wikiPageId}
        by_title = self.wiki_pages.titles(titles)
        by_id = self.wiki_pages.page_ids(ids)
        for sub in submissions:
            here = by_title.get(sub.wikiTitle)
            if sub.wikiPageId is None:
                # Without an id or a redirect a move cannot be told apart from a deletion.
                if here and here.redirected and not here.ambiguous:
                    links[sub.id] = _PageLink(here.title, moved=True)
                continue
            if sub.wikiPageId not in by_id:
                continue
            page = by_id[sub.wikiPageId]
            reused = here.page_id if here and not here.ambiguous and here.page_id != sub.wikiPageId else None
            if page is None:
                links[sub.id] = _PageLink(sub.wikiTitle, reused_by=reused)
            elif not page.ambiguous and title_key(page.title) != title_key(sub.wikiTitle):
                links[sub.id] = _PageLink(page.title, moved=True, reused_by=reused)
        return links, len(by_title) == len(titles) and len(by_id) == len(ids)

    @staticmethod
    def _claim_page(catalog: CatalogResponse, category: str, sub: ModelSubmission, part_id: str,
                    link: _PageLink, active: dict[str, ModelRevision]) -> str:
        """Make room for a moved model under its new title; returns the title it can be filed under.

        The wiki database lists the new title as a product of its own. That record supplies the specs,
        but the model keeps its id, which saved builds and the revision history refer to.
        """
        if category == "case":
            other = next((c for c in catalog.cases if c.id != part_id and title_key(c.wikiTitle or "")
                          == title_key(link.title)), None)
            return sub.wikiTitle if other else link.title
        parts = catalog.parts
        rows = [p for p in parts if p.category == category and not p.isGeneric]
        native = next((p for p in rows if title_key(p.wikiTitle or "") == title_key(link.title)), None)
        if native is None or native.id == part_id:
            return link.title
        if not _is_live_row(native) or native.id in active or native._revision_part_id:
            return sub.wikiTitle  # another product already owns that page
        current = next((p for p in rows if p.id == part_id), None)
        if current is not None and not _is_live_row(current):
            parts.remove(native)
            return link.title
        if current is not None:
            parts.remove(current)
        if all(p.id != part_id for p in parts):
            parts[parts.index(native)] = native.model_copy(deep=True, update={"id": part_id})
        return link.title

    def _overlay(self, base: CatalogResponse) -> CatalogResponse:
        """``base`` with the approved community models, rebuilt when either of them changes."""
        if not self.submission_store:
            return base
        with self._overlay_lock:
            # Read first: an approval during the build makes this entry stale rather than wrong.
            version = self.submission_store.catalog_version()
            cached = self._overlay_cache
            if cached and cached[0][0] is base and cached[0][1] == version and self._clock() < cached[1]:
                return cached[2]
            catalog, complete = self._apply_submissions(base, self.submission_store)
            ttl = self._settings.SFFWIKI_CACHE_TTL_SEC if complete else self.FAILURE_TTL_SEC
            self._overlay_cache = ((base, version), self._clock() + ttl, catalog)
            return catalog

    def _apply_submissions(self, catalog: CatalogResponse, store: SubmissionStore) -> tuple[CatalogResponse, bool]:
        # Revisions first: an approval landing in between is then merely treated as not yet active.
        revisions = store.list_all_revisions()
        approved = store.list_approved_for_catalog()
        if not approved:
            return catalog, True
        active = {rev.partId: rev for rev in revisions if rev.active}
        serving = {rev.submissionId: rev for rev in active.values()}
        links, complete = self._page_links(approved)
        recorded = set()
        titles_by_part: dict[str, list[str]] = {}
        for rev in revisions:
            recorded.add(rev.submissionId)
            if rev.submissionId not in links or links[rev.submissionId].reused_by is None:
                titles_by_part.setdefault(rev.partId, []).append(rev.wikiTitle)
        # Models with a history serve exactly their active revision. Submissions approved before
        # revisions existed follow, and only fill models without a history (newest wins).
        queue: list[tuple[ModelSubmission, ModelRevision | None]] = [
            (sub, serving[sub.id]) for sub in approved if sub.id in serving]
        queue += [(sub, None) for sub in approved if sub.id not in recorded]
        # A model published for a page goes before one that was moved or redirected there.
        queue.sort(key=lambda entry: links[entry[0].id].moved)
        catalog = catalog.model_copy(update={"cases": list(catalog.cases), "parts": list(catalog.parts)})
        for sub, revision in queue:
            glb_url = revision.publishedGlbUrl if revision else sub.publishedGlbUrl
            if not glb_url:
                continue
            category = "cooler" if sub.category == "aio" else sub.category
            records = cast(
                "list[CaseSpec | HardwarePartSpec]",
                catalog.cases if category == "case" else catalog.parts,
            )
            link, title = links[sub.id], sub.wikiTitle
            known_id = revision.partId if revision else sub.partId
            stable_id = default_part_id(sub.wikiTitle, known_id, sub.id)
            if link.reused_by is not None:
                # The wiki record now under the old title is a different product and needs its own id.
                for index, part in enumerate(catalog.parts):
                    if part.id == stable_id and _is_live_row(part) and title_key(
                            part.wikiTitle or "") == title_key(sub.wikiTitle):
                        catalog.parts[index] = part.model_copy(
                            deep=True, update={"id": f"{part.id}-{link.reused_by}"})
            if link.moved:
                title = self._claim_page(catalog, category, sub, stable_id, link, active)
            match: Optional[Product]
            if link.detached:
                match = next((item for item in records if item.id == known_id and not item.isGeneric), None)
            else:
                match = self._match_model(catalog, category, title, known_id)
                if match is None and title != sub.wikiTitle and link.reused_by is None:
                    match = self._match_model(catalog, category, sub.wikiTitle, None)
            if match is not None and (match.id in active or match._revision_part_id) and (
                    revision is None or match.id != revision.partId):
                # The matched model has its own history, which this submission is not part of.
                if revision is None:
                    continue
                match = None
            if match is None:
                live = {} if link.detached else catalog._live_products.get((category, _norm(title)), {})
                part_id = self._new_part_id(catalog, sub.wikiTitle, known_id, sub.id)
                common: dict[str, Any] = dict(
                    id=part_id, name=title, brand=live.get("brand") or title.split()[0],
                    subtitle="SFFWiki Community", wikiTitle=title,
                    wikiUrl=sub.wikiUrl if title == sub.wikiTitle else self._page_url(title),
                )
                if category == "case":
                    match = self._community_case(sub, live, common)
                    catalog.cases.append(match)
                else:
                    match = HardwarePartSpec(
                        **common, category=cast(PartCategory, category), socketId=SOCKETS[category],
                        source="community", modelTier="glb", glbUrl=glb_url,
                        specs=live.get("specs", {}),
                    )
                    catalog.parts.append(match)
                match._wiki_detached = link.detached
            else:
                index = records.index(match)
                match = match.model_copy(deep=True)
                records[index] = match
                if title != sub.wikiTitle and title_key(match.wikiTitle or "") == title_key(sub.wikiTitle):
                    match.wikiTitle, match.wikiUrl = title, self._page_url(title)
                    match.wikiAliases = [alias for alias in match.wikiAliases if alias != title]

            # Every title the model was published under keeps resolving to it, whichever revision is active.
            titles = [title, *([sub.wikiTitle] if link.reused_by is None else []),
                      *(titles_by_part.get(revision.partId, []) if revision else [])]
            for name in dict.fromkeys(titles):
                if match.wikiTitle and _norm(name) != _norm(match.wikiTitle) and name not in match.wikiAliases:
                    match.wikiAliases.append(name)
            match._wiki_page_id = sub.wikiPageId
            if title != sub.wikiTitle:
                match._moved_from = sub.wikiTitle
            match.glbUrl = glb_url
            match.previewUrl = revision.publishedPreviewUrl if revision else sub.publishedPreviewUrl
            match._revision_part_id = revision.partId if revision else None
            match.wikiTitle = match.wikiTitle or sub.wikiTitle
            match.wikiUrl = match.wikiUrl or sub.wikiUrl
            match.mountInterface = sub.validation.mount_interface or match.mountInterface
            match._community_asset = True
            if isinstance(match, HardwarePartSpec):
                match.modelTier = "glb"
                if category == "psu":
                    form_factor = match.specs.formFactor
                    if not form_factor or derive_mount_interface(category, form_factor) != match.mountInterface:
                        match.specs.formFactor = next(
                            (factor for factor, interface in PSU_INTERFACE_BY_FORM_FACTOR.items()
                             if interface == match.mountInterface), form_factor,
                        )
                if sub.category == "aio":
                    match.specs.coolerStyle = "aio"
                # Use measured GLB bounds for axes absent from the product specs.
                x, y, z = sub.validation.metrics.dimensionsMm
                fields = ("widthMm", "lengthMm", "heightMm")
                for field, known, measured in zip(fields, match.specs.dimensions_wdh(), (x, z, y)):
                    if known is None and measured > 0:
                        setattr(match.specs, field, measured)
                        match._measured_axes |= {field}
        return catalog, complete

    def _match_model(self, catalog: CatalogResponse, category: str, title: str,
                     part_id: str | None) -> CaseSpec | HardwarePartSpec | None:
        """The catalog item a submission publishes onto: its part id, else its wiki title or alias."""
        products: list[CaseSpec | HardwarePartSpec] = [*catalog.cases, *catalog.parts]
        records = [item for item in products if getattr(item, "category", "case") == category]
        match = next((item for item in records if item.id == part_id and not item.isGeneric), None)
        return match or _TitleIndex(records).find(title)

    def resolve_model_target(self, category: str, wiki_title: str, part_id: str | None = None,
                             submission_id: str = "") -> tuple[str, CaseSpec | HardwarePartSpec | None]:
        """Where a submission would publish: its revision history key and the current catalog item, if any.

        The key of a brand-new model may need ``submission_id`` to be unique.
        """
        catalog = self.get_catalog()
        match = self._match_model(catalog, "cooler" if category == "aio" else category, wiki_title, part_id)
        if match is not None:
            return match._revision_part_id or match.id, match
        return self._new_part_id(catalog, wiki_title, part_id, submission_id), None

    def resolve_publish_target(self, category: str, page: WikiPageIdentity, part_id: str | None = None,
                               submission_id: str = "", page_id: int | None = None) -> ModelTarget:
        """Like :meth:`resolve_model_target`, but decided by a fresh page lookup instead of similar names.

        ``page_id`` is the page the submission was originally made for. Anything the wiki does not
        settle is reported as a conflict, so that it is never published without a decision.
        """
        if page.status == "unchecked":
            return ModelTarget(*self.resolve_model_target(category, page.title, part_id, submission_id))
        catalog = self.get_catalog()
        kind = "cooler" if category == "aio" else category
        products: list[Product] = [*catalog.cases, *catalog.parts]
        records = [item for item in products
                   if getattr(item, "category", "case") == kind and not item.isGeneric]
        here, former = title_key(page.title), {title_key(title) for title in page.former_titles}
        unrelated = {title_key(title) for title in page.other_redirects}
        direct: list[Product] = []
        linked: list[Product] = []
        doubtful: list[Product] = []  # evidence that the item belongs to another page
        similar: list[Product] = []  # nothing but the name matches
        for item in records:
            titles = _titles(item)
            own = title_key(item.wikiTitle) if item.wikiTitle else None
            other_page = bool(page.page_id and item._wiki_page_id and item._wiki_page_id != page.page_id)
            if page.page_id and item._wiki_page_id == page.page_id:
                direct.append(item)
            elif own == here:
                # A cached redirect put the item here; the wiki must still confirm it.
                unproven = item._moved_from is not None and title_key(item._moved_from) not in former
                (doubtful if other_page or unproven else direct).append(item)
            elif titles & former:
                (doubtful if other_page else linked).append(item)
            elif titles & unrelated:
                doubtful.append(item)
            elif here in titles or _norm(page.title) in {
                    _norm(name) for name in (item.wikiTitle, *item.wikiAliases, item.name, item.id) if name}:
                similar.append(item)

        def models(items: list[Product]) -> list[Product]:
            return [item for item in items if item.glbUrl]

        found = direct + linked
        conflict = "page_mismatch" if models(doubtful) or (
            page_id is not None and page.page_id is not None and page_id != page.page_id) else None
        if not found:
            # The page exists, yet no title or redirect ties it to the model with a similar name.
            if page.status == "found" and models(similar):
                conflict = conflict or "similar_title"
            found = similar
        found = models(found) or found
        if len({title_key(item.wikiTitle or "") for item in models(found)}) > 1:
            conflict = conflict or "competing_models"
        named = next((item for item in records if item.id == part_id), None) if part_id else None
        if named is not None and named not in found:
            if found or named.wikiTitle:
                # Another product is named; replacing its model is not what the page says.
                if models([named]) or models(found):
                    conflict = conflict or "part_mismatch"
            if not found:
                found = [named]
        target: Optional[Product] = named if named in found else next(iter(found), None)
        new_key = self._new_part_id(catalog, page.title, None if named else part_id, submission_id)
        key = (target._revision_part_id or target.id) if target is not None else new_key
        choices: tuple[str, ...] = ()
        if conflict:
            candidates = models([*found, *doubtful, *([named] if named else [])])
            choices = tuple(dict.fromkeys([*(i._revision_part_id or i.id for i in candidates), new_key]))
        return ModelTarget(key, target, conflict, choices)

    @staticmethod
    def _new_part_id(catalog: CatalogResponse, wiki_title: str, part_id: str | None, submission_id: str) -> str:
        new_id = default_part_id(wiki_title, part_id, submission_id)
        if new_id in {item.id for item in catalog.cases} | {item.id for item in catalog.parts}:
            new_id += "-" + submission_id
        return new_id

    def _asset_root_dirs(self) -> list[Path]:
        roots: list[Path] = []
        if self._settings.STUDIO_STATIC_DIR:
            p = Path(self._settings.STUDIO_STATIC_DIR)
            if p.is_dir():
                roots.append(p)
        # Dev fallback: prototypes/build-studio/public relative to backend/app/adapters/sffwiki_adapter.py
        dev_public = Path(__file__).resolve().parents[3] / "public"
        if dev_public.is_dir() and dev_public not in roots:
            roots.append(dev_public)
        return roots

    def _resolve_asset_meta(
        self, glb_url: Optional[str], radiator_glb_url: Optional[str] = None
    ) -> tuple[Optional[int], Optional[str]]:
        cache_key = f"{glb_url or ''}|{radiator_glb_url or ''}"
        cached = self._asset_meta_cache.get(cache_key)
        if cached is not None:
            return cached

        roots = self._asset_root_dirs()
        total_bytes = 0
        found_any = False
        preview_url: Optional[str] = None

        for rel in (glb_url, radiator_glb_url):
            if not rel:
                continue
            if not rel.startswith("/"):
                if self.submission_store and (size := self.submission_store.promoted_glb_size(rel)) is not None:
                    total_bytes += size
                    found_any = True
                continue
            if rel.startswith(PUBLIC_PREFIX) and self.submission_store:
                fname = rel.removeprefix(PUBLIC_PREFIX)
                asset = self.submission_store.get_approved_asset_path(fname)
                if asset:
                    total_bytes += asset.stat().st_size
                    found_any = True
                    if preview_url is None and rel == glb_url:
                        preview_url = self.submission_store.get_approved_preview_url(fname)
                continue
            clean_rel = rel.lstrip("/")
            if ".." in Path(clean_rel).parts:
                continue
            for root in roots:
                candidate = (root / clean_rel).resolve()
                try:
                    candidate.relative_to(root.resolve())
                except ValueError:
                    continue
                if candidate.is_file():
                    total_bytes += candidate.stat().st_size
                    found_any = True
                    if preview_url is None and rel == glb_url:
                        stem = candidate.stem
                        prev_rel = f"previews/{stem}.webp"
                        if (root / prev_rel).is_file():
                            preview_url = f"/{prev_rel}"
                    break

        result = (total_bytes if found_any else None, preview_url)
        self._asset_meta_cache[cache_key] = result
        return result

    @staticmethod
    def _default_get(url: str) -> Any:
        resp = httpx.get(url, timeout=4.0, follow_redirects=True)
        resp.raise_for_status()
        return resp.json()

    def _fetch_one(self, base: str, template: str) -> tuple[list[dict], bool]:
        try:
            payload = self._http_get(f"{base}/api/group/{quote(template, safe='')}")
            check_group_payload(payload)
            return parse_sffwiki_group_payload(template, payload), True
        except Exception as exc:
            log.warning("SFFWiki live fetch failed for template %s: %s", template, exc)
            return [], False

    def _group_rows(self, template: str, rows: list[dict], ok: bool) -> list[dict]:
        """This group's rows, falling back to its own last good copy while that is recent enough."""
        now = self._clock()
        if ok:
            self._good_groups[template] = (now, rows)
            return rows
        fetched_at, good = self._good_groups.get(template, (now, []))
        if now - fetched_at > self._settings.STUDIO_CATALOG_MAX_STALE_SEC:
            del self._good_groups[template]
            return []
        return good

    def _fetch_live(self) -> tuple[list[dict], list[dict], bool]:
        """Live parts and cases, and whether every group is current."""
        base = (self._settings.SFFWIKI_FILTER_API_URL or "").rstrip("/")
        templates = ["Case", *TEMPLATE_CATEGORY.keys()]
        live_parts: list[dict] = []
        live_cases: list[dict] = []
        complete = True
        with ThreadPoolExecutor(max_workers=len(templates)) as pool:
            futures = [(t, pool.submit(self._fetch_one, base, t)) for t in templates]
            for t, fut in futures:
                rows, ok = fut.result()
                complete &= ok
                (live_cases if t == "Case" else live_parts).extend(self._group_rows(t, rows, ok))
        return live_parts, live_cases, complete

    def _build(self) -> tuple[CatalogResponse, bool, set[AppearanceInput]]:
        seed = load_seed()
        moved: dict[str, str] = {}
        pages_known = True
        if self.wiki_pages is not None:
            titles = {item["wikiTitle"] for item in [*seed["cases"], *seed["parts"]] if item.get("wikiTitle")}
            # Look pages up together with the live records, so both describe the same moment.
            self.wiki_pages.expire()
            pages = self.wiki_pages.titles(titles)
            pages_known = len(pages) == len(titles)
            moved = relocate_seed(seed, pages)
        pending: set[AppearanceInput] = set()
        source, cases, parts, ok = "seed", seed["cases"], seed["parts"], True
        live_parts: list[dict] = []
        live_cases: list[dict] = []
        if self._settings.SFFWIKI_FILTER_API_URL:
            live_parts, live_cases, complete = self._fetch_live()
            cases, cases_changed = merge_live_cases(seed, live_cases, self._extractor, pending.add)
            parts, parts_changed = merge_live_parts(seed, live_parts)
            source = "sffwiki+seed" if (cases_changed or parts_changed) else "seed"
            ok = bool(complete)
        for row in [*cases, *parts]:
            if row.get("wikiTitle") and not row.get("wikiUrl"):
                row["wikiUrl"] = self._page_url(row["wikiTitle"])
        resp = CatalogResponse(
            source=source,  # type: ignore[arg-type]
            cases=[CaseSpec.model_validate(c) for c in cases],
            parts=[HardwarePartSpec.model_validate(p) for p in parts],
        )
        resp._live_products = {
            (record.get("category", "case"), _norm(record["title"])): record
            for record in [*live_cases, *live_parts]
        }
        resp._incomplete = not ok
        products: list[Product] = [*resp.cases, *resp.parts]
        for item in products:
            item._moved_from = moved.get(item.id)
        return resp, ok and pages_known, pending

    def _warm_appearances(self, pending: set[AppearanceInput]) -> None:
        enriched = False
        try:
            for args in pending:
                try:
                    profile = self._extractor.extract(*args, allow_llm=True)
                    enriched |= profile.source == "wiki-llm"
                except Exception:
                    log.exception("Failed to warm case appearance for %s", args[0])
        finally:
            # Serialize invalidation with catalog publication, which may be in progress.
            with self._refresh_lock, self._lock:
                if enriched:
                    self._cache = None
                self._warming_appearances = False

    def _find_moved(self, index: _TitleIndex, titles: list[str]) -> dict[str, Product]:
        """Items for titles the catalog does not know yet, found through redirects that point to them."""
        if self.wiki_pages is None or not titles:
            return {}
        found: dict[str, Product] = {}
        for title, former in self.wiki_pages.former_titles(titles).items():
            item = next((index.exact[key] for key in map(title_key, former) if key in index.exact), None)
            if item is not None and item._wiki_page_id:
                page = self.wiki_pages.titles([title]).get(title)
                item = item if page and page.page_id == item._wiki_page_id else None
            if item is not None:
                found[title] = item
        return found

    @staticmethod
    def _product_fields(item) -> dict:
        case = isinstance(item, CaseSpec)
        return dict(id=item.id, kind="case" if case else "part",
                    category="case" if case else item.category, wikiTitle=item.wikiTitle)

    def available_models(self) -> AvailableModelsResponse:
        catalog = self.get_catalog()
        products: list[CaseSpec | HardwarePartSpec] = [*catalog.cases, *catalog.parts]
        items = [item for item in products if item.glbUrl]
        models: dict[tuple[Literal["case", "part"], str], AvailableModel] = {}
        by_title = _TitleIndex(items).by_norm
        for item in items:
            preview_url = item.previewUrl or self._resolve_asset_meta(item.glbUrl)[1]
            model = AvailableModel(
                **self._product_fields(item), name=item.name,
                normalizedTitle=_norm(item.wikiTitle) if item.wikiTitle else None,
                isGeneric=item.isGeneric,
                mountInterface=cast(str, item.mountInterface), glbUrl=cast(str, item.glbUrl), previewUrl=preview_url,
                dimensionsMm=cast(
                    "list[float | None]",
                    item.dimensionsMm if isinstance(item, CaseSpec) else item.specs.dimensions_wdh(),
                ),
                source="community" if item._community_asset else "seed",
            )
            models[(model.kind, model.id)] = model
        for model in models.values():
            if model.normalizedTitle in by_title:
                primary = by_title[model.normalizedTitle]
                if primary.id != model.id:
                    kind: Literal["case", "part"] = "case" if isinstance(primary, CaseSpec) else "part"
                    models[(kind, primary.id)].variants.append(model.id)
        return AvailableModelsResponse(
            updatedAt=datetime.now(timezone.utc).isoformat(),
            count=len(models), models=list(models.values()),
            byWikiTitle={
                title: models[(("case" if isinstance(item, CaseSpec) else "part"), item.id)]
                for title, item in by_title.items()
            },
        )

    def resolve_parts(self, titles: list[str]) -> ResolvePartsResponse:
        catalog = self.get_catalog()
        index = _TitleIndex([*catalog.cases, *catalog.parts])
        items = {title: index.find(title) for title in titles}
        moved = self._find_moved(index, [title for title, item in items.items() if item is None])
        resolved, unresolved = {}, []
        for title in titles:
            item = items[title] or moved.get(title)
            if item is not None:
                resolved[title] = ResolvedProduct(**self._product_fields(item))
            else:
                unresolved.append(title)
        return ResolvePartsResponse(resolved=resolved, unresolved=unresolved)

    def lookup_asset_by_page(self, title: str) -> AssetLookupResponse:
        """Look up a real 3D GLB case or part by SFFWiki page title or alias."""
        needle = _norm(title)
        if not needle:
            return AssetLookupResponse(found=False)
        cat = self.get_catalog()
        products: list[Product] = [*cat.cases, *cat.parts]
        items = [item for item in products if item.glbUrl]
        index = _TitleIndex(items)
        match = index.find(title)
        items = [item for item in items if not item._wiki_detached]
        if match is None and title_key(title) in _TitleIndex(products).exact:
            # The page has a product without a model; a model whose id merely looks alike is not it.
            return AssetLookupResponse(found=False)
        if match is None and not any(needle in {_norm(item.id), _norm(item.name)} for item in items):
            match = self._find_moved(index, [title]).get(title)
        for c in cat.cases:
            candidates = [c.id, c.name, c.wikiTitle or "", *c.wikiAliases]
            if c.glbUrl and not c.isGeneric and not c._wiki_detached and (
                match is c or (match is None and needle in map(_norm, candidates))
            ):
                page_title = c.wikiTitle or c.name
                file_size, preview_url = self._resolve_asset_meta(c.glbUrl)
                return AssetLookupResponse(
                    found=True,
                    kind="case",
                    id=c.id,
                    name=c.name,
                    brand=c.brand,
                    category="case",
                    wikiTitle=page_title,
                    wikiUrl=c.wikiUrl,
                    glbUrl=c.glbUrl,
                    fileSizeBytes=file_size,
                    previewUrl=c.previewUrl or preview_url,
                    dimensionsMm=c.dimensionsMm,
                    finishes=c.finishes,
                    fixedParts=c.fixedParts,
                    embedUrl=(
                        f"/build-studio/?embed=case&case={quote(c.id)}" if c.id in get_args(SeedCaseId)
                        else f"/build-studio/?embed=case&title={quote(page_title)}"
                    ),
                    studioUrl=f"/build-studio/?case={quote(c.id)}",
                )
        for p in cat.parts:
            if p.modelTier != "glb" or not p.glbUrl or p.isGeneric or p._wiki_detached:
                continue
            candidates = [p.id, p.name.replace("★", ""), p.wikiTitle or "", *p.wikiAliases]
            if match is p or (match is None and needle in map(_norm, candidates)):
                page_title = p.wikiTitle or p.name.replace("★", "").strip()
                dims: Optional[list[float]] = None
                if p.specs.lengthMm or p.specs.widthMm or p.specs.heightMm:
                    dims = [
                        p.specs.lengthMm or 0.0,
                        p.specs.widthMm or 0.0,
                        p.specs.heightMm or 0.0,
                    ]
                file_size, preview_url = self._resolve_asset_meta(p.glbUrl, p.radiatorGlbUrl)
                return AssetLookupResponse(
                    found=True,
                    kind="part",
                    id=p.id,
                    name=p.name,
                    brand=p.brand,
                    category=p.category,
                    wikiTitle=page_title,
                    wikiUrl=p.wikiUrl,
                    glbUrl=p.glbUrl,
                    radiatorGlbUrl=p.radiatorGlbUrl,
                    fileSizeBytes=file_size,
                    previewUrl=p.previewUrl or preview_url,
                    dimensionsMm=dims,
                    embedUrl=f"/build-studio/?embed=part&part={quote(p.id)}",
                    studioUrl=f"/build-studio/?part={quote(p.id)}",
                )
        return AssetLookupResponse(found=False)

    def _seed_catalog(self) -> CatalogResponse:
        seed = load_seed()
        return CatalogResponse(
            source="seed",
            cases=[CaseSpec.model_validate(c) for c in seed["cases"]],
            parts=[HardwarePartSpec.model_validate(p) for p in seed["parts"]],
        )

    def get_catalog(self) -> CatalogResponse:
        # Cached separately, so approvals and rollbacks do not refetch the wiki database.
        return self._overlay(self._get_base_catalog())

    def _get_base_catalog(self) -> CatalogResponse:
        now = self._clock()
        with self._lock:
            if self._cache and self._cache[0] > now:
                return self._cache[1]
        # Single-flight refresh prevents thundering herd on cache expiry
        with self._refresh_lock:
            now = self._clock()
            with self._lock:
                if self._cache and self._cache[0] > now:
                    return self._cache[1]
            pending: set[AppearanceInput] = set()
            try:
                resp, ok, pending = self._build()
                self._last_catalog = resp
            except Exception as exc:
                log.exception("Catalog build failed; serving fallback catalog: %s", exc)
                resp = self._last_catalog or self._seed_catalog()
                ok = False
            ttl = self._settings.SFFWIKI_CACHE_TTL_SEC if ok else self.FAILURE_TTL_SEC
            with self._lock:
                self._cache = (self._clock() + ttl, resp)
                start_warmup = bool(pending) and not self._warming_appearances
                if start_warmup:
                    self._warming_appearances = True
        if start_warmup:
            try:
                threading.Thread(target=self._warm_appearances, args=(pending,), daemon=True).start()
            except RuntimeError:
                with self._lock:
                    self._warming_appearances = False
                log.exception("Failed to start case appearance warmup")
        return resp

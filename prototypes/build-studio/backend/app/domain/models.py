"""Pydantic v2 schemas. Field names mirror src/engine/types.ts (camelCase)."""
from __future__ import annotations

import base64
import math
import re
from typing import Annotated, Any, Literal, Optional, get_args

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, FiniteFloat, PrivateAttr, field_validator, model_validator
from typing_extensions import TypedDict

CaseId = Annotated[str, Field(min_length=1, max_length=256)]
SeedCaseId = Literal["lp-p8", "formd-t1", "ncase-m2-round", "dan-a4-h2o", "fractal-design-terra", "fractal-design-ridge", "jonsplus-z20", "fractal-design-mood", "deepcool-ch170", "fractal-design-meshify-2", "fractal-design-define-7", "fractal-design-north", "fractal-design-north-xl", "hyte-x50", "mcprue-apollo-s-v5"]
SpineSlotMode = Literal[2.0, 2.25, 2.5, 2.75, 3.0, 3.25]  # type: ignore[valid-type]
PartCategory = Literal["mobo", "ram", "gpu", "psu", "cooler", "fan_top", "fan_rear"]
GallerySort = Literal["latest", "popular"]
PowerConnector = Literal["atx24", "eps8", "12v2x6", "pcie8"]

_THUMBNAIL_RE = re.compile(r"^data:image/(webp|jpeg);base64,([A-Za-z0-9+/]+=*)$")
MAX_THUMBNAIL_CHARS = 36_000
CASE_MOUNT_INTERFACE = "case.chassis.v1"
ChassisLayout = Literal["direct", "sandwich"]
FAN_ZONES = ("top", "bottom", "front", "rear", "side")
RADIATOR_SIZES_MM = (120, 140, 240, 280, 360, 420)


class SpineModeLimits(BaseModel):
    spineSlot: SpineSlotMode
    maxCoolerHeightMm: float
    maxGpuThicknessMm: float
    maxGpuSlots: float


_HEX_COLOR_RE = re.compile(r"^#[0-9a-fA-F]{6}$")
_FINISH_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,47}$")
MAX_CUSTOM_FINISHES = 16
MAX_CUSTOM_FIXED_PARTS = 8
MAX_PART_FINISHES = 16


def _slug_finish_id(raw: str) -> str:
    slug = re.sub(r"[^a-z0-9_-]+", "-", raw.strip().lower()).strip("-_")
    return slug[:48]


def normalize_stored_part_finishes(raw: Any) -> dict[str, str]:
    """Clean ``partFinishes`` of a build saved before they were validated: unusable entries are dropped."""
    if not isinstance(raw, dict):
        return {}
    cleaned: dict[str, str] = {}
    for category in get_args(PartCategory):
        value = raw.get(category)
        if not isinstance(value, str):
            continue
        # A valid id stays verbatim: slugging would strip a trailing hyphen or underscore.
        fid = value.strip()
        if not _FINISH_ID_RE.fullmatch(fid):
            fid = _slug_finish_id(fid)
        if _FINISH_ID_RE.fullmatch(fid):
            cleaned[category] = fid
    return cleaned


def _parse_hex(value: Any, field_name: str) -> str:
    if not isinstance(value, str) or not _HEX_COLOR_RE.fullmatch(value.strip()):
        raise ValueError(f"{field_name} must be a 6-digit hex color like #e7eaef")
    return value.strip().lower()


def _parse_unit_float(value: Any, field_name: str, default: float) -> float:
    if value is None:
        return default
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ValueError(f"{field_name} must be a finite number between 0 and 1")
    num = float(value)
    if not (0.0 <= num <= 1.0):
        raise ValueError(f"{field_name} must be between 0 and 1")
    return num


def normalize_case_finishes(raw: Any) -> list["CaseFinishSpec"]:
    """Validate and normalize 1..16 custom/two-tone finishes from GLB extras or API input."""
    if not isinstance(raw, list) or not (1 <= len(raw) <= MAX_CUSTOM_FINISHES):
        raise ValueError(f"finishes must be a list of 1 to {MAX_CUSTOM_FINISHES} items")
    out: list[CaseFinishSpec] = []
    seen: set[str] = set()
    for idx, entry in enumerate(raw):
        data = entry.model_dump() if isinstance(entry, CaseFinishSpec) else entry
        if not isinstance(data, dict):
            raise ValueError(f"finishes[{idx}] must be an object")
        label = data.get("label")
        if not isinstance(label, str) or not (1 <= len(label.strip()) <= 64):
            raise ValueError(f"finishes[{idx}].label must be 1..64 characters")
        label = label.strip()
        raw_id = data.get("id")
        if raw_id is None or (isinstance(raw_id, str) and not raw_id.strip()):
            fid = _slug_finish_id(label)
        elif isinstance(raw_id, str):
            fid = raw_id.strip().lower()
        else:
            raise ValueError(f"finishes[{idx}].id must be a string")
        if not _FINISH_ID_RE.fullmatch(fid):
            raise ValueError(f"finishes[{idx}].id '{fid}' must match [a-z0-9][a-z0-9_-]{{0,47}}")
        if fid == "default" and idx > 0:
            raise ValueError(f"finishes[{idx}].id 'default' is reserved for the model's native look")
        if fid in seen:
            raise ValueError(f"duplicate finish id '{fid}'")
        seen.add(fid)
        albedo = _parse_hex(data.get("albedoHex"), f"finishes[{idx}].albedoHex")
        swatch = _parse_hex(data["swatchHex"], f"finishes[{idx}].swatchHex") if data.get("swatchHex") is not None else albedo
        secondary = _parse_hex(data["secondaryHex"], f"finishes[{idx}].secondaryHex") if data.get("secondaryHex") is not None else albedo
        rail = _parse_hex(data["railHex"], f"finishes[{idx}].railHex") if data.get("railHex") is not None else secondary
        metalness = _parse_unit_float(data.get("metalness"), f"finishes[{idx}].metalness", 0.8)
        roughness = _parse_unit_float(data.get("roughness"), f"finishes[{idx}].roughness", 0.3)
        raw_two = data.get("isTwoTone")
        if raw_two is None:
            is_two_tone = secondary != albedo
        elif isinstance(raw_two, bool):
            is_two_tone = raw_two
        else:
            raise ValueError(f"finishes[{idx}].isTwoTone must be a boolean")
        # Unset means the secondary zone shares the primary surface, so no default is filled in.
        secondary_surface = {
            key: _parse_unit_float(data[key], f"finishes[{idx}].{key}", 0.0)
            for key in ("secondaryMetalness", "secondaryRoughness") if data.get(key) is not None
        }
        out.append(CaseFinishSpec(
            id=fid, label=label, swatchHex=swatch, albedoHex=albedo,
            secondaryHex=secondary, railHex=rail, metalness=metalness,
            roughness=roughness, isTwoTone=is_two_tone, **secondary_surface,
        ))
    return out


def normalize_case_fixed_parts(raw: Any) -> list["CaseFixedPartSpec"]:
    """Validate and normalize 0..8 fixed material parts from GLB extras or API input."""
    if not isinstance(raw, list) or len(raw) > MAX_CUSTOM_FIXED_PARTS:
        raise ValueError(f"fixedParts must be a list of at most {MAX_CUSTOM_FIXED_PARTS} items")
    out: list[CaseFixedPartSpec] = []
    for idx, entry in enumerate(raw):
        data = entry.model_dump() if isinstance(entry, CaseFixedPartSpec) else entry
        if not isinstance(data, dict):
            raise ValueError(f"fixedParts[{idx}] must be an object")
        role = data.get("role")
        if not isinstance(role, str) or not (1 <= len(role.strip()) <= 48):
            raise ValueError(f"fixedParts[{idx}].role must be 1..48 characters")
        label = data.get("label")
        if label is not None and (not isinstance(label, str) or len(label.strip()) > 64):
            raise ValueError(f"fixedParts[{idx}].label must be at most 64 characters")
        hex_color = _parse_hex(data.get("hex"), f"fixedParts[{idx}].hex")
        match_raw = data.get("materialMatch") or []
        if not isinstance(match_raw, list) or len(match_raw) > 16 or not all(
                isinstance(tok, str) and 1 <= len(tok.strip()) <= 64 for tok in match_raw):
            raise ValueError(f"fixedParts[{idx}].materialMatch must be a list of up to 16 non-empty strings")
        out.append(CaseFixedPartSpec(
            role=role.strip(),
            label=label.strip() if isinstance(label, str) and label.strip() else None,
            hex=hex_color,
            materialMatch=[tok.strip() for tok in match_raw],
        ))
    return out


class CaseFinishSpec(BaseModel):
    id: str
    label: str
    swatchHex: str
    albedoHex: str
    secondaryHex: str
    railHex: str
    metalness: float = 0.8
    roughness: float = 0.3
    isTwoTone: bool = False
    # Secondary-zone surface; the zone shares metalness / roughness when unset.
    secondaryMetalness: Optional[float] = None
    secondaryRoughness: Optional[float] = None


class CaseFixedPartSpec(BaseModel):
    role: str
    label: Optional[str] = None
    hex: str
    materialMatch: list[str] = Field(default_factory=list)


class LedProfileSpec(BaseModel):
    zone: str
    hex: str
    mode: Literal["fixed", "argb", "off"] = "fixed"


class CaseAppearanceProfile(BaseModel):
    caseId: str
    wikiTitle: Optional[str] = None
    source: Literal["seed", "wiki-rules", "wiki-llm", "model"] = "seed"
    finishes: list[CaseFinishSpec] = Field(default_factory=list)
    fixedParts: list[CaseFixedPartSpec] = Field(default_factory=list)
    defaultLed: Optional[LedProfileSpec] = None
    notes: Optional[str] = None


class WikiLinkedModel(BaseModel):
    _community_asset: bool = PrivateAttr(default=False)
    # Key of the revision history behind this item, when it has one (normally its own id).
    _revision_part_id: Optional[str] = PrivateAttr(default=None)
    # Wiki page id recorded with the served submission; None for curated and older models.
    _wiki_page_id: Optional[int] = PrivateAttr(default=None)
    # Title this item was filed under before the catalog followed a redirect to its current one.
    _moved_from: Optional[str] = PrivateAttr(default=None)
    # The model's page is gone and its title now belongs to a different page.
    _wiki_detached: bool = PrivateAttr(default=False)
    # Dimension fields filled from the model's own bounds, so they say nothing about the real product.
    _measured_axes: frozenset[str] = PrivateAttr(default=frozenset())
    previewUrl: Optional[str] = None
    wikiTitle: Optional[str] = None
    wikiUrl: Optional[str] = None
    glbUrl: Optional[str] = None
    isGeneric: bool = False

    @model_validator(mode="after")
    def _require_document(self):
        from .wiki_titles import build_wiki_page_url

        if self.isGeneric:
            if self.wikiTitle is not None or self.wikiUrl is not None or self.wikiAliases:
                raise ValueError("Generic models cannot link to a SFFWiki document")
            return self
        if self.glbUrl or getattr(self, "modelTier", None) == "glb":
            if not (self.wikiTitle or "").strip():
                raise ValueError("3D model requires a linked SFFWiki wikiTitle")
        if self.wikiTitle and self.wikiUrl is None:
            self.wikiUrl = build_wiki_page_url(self.wikiTitle)
        return self


class CaseSpec(WikiLinkedModel):
    id: str
    name: str
    brand: str
    subtitle: str
    layout: ChassisLayout
    volumeL: float
    dimensionsMm: list[float]
    maxGpuLengthMm: float
    maxGpuSlots: float
    maxCoolerHeightMm: float
    specs: dict[str, Any] = Field(default_factory=dict)
    supportedMotherboards: list[str] = Field(default_factory=lambda: ["Mini-ITX"])
    maxGpuThicknessMm: Optional[float] = None
    conditions: Optional[str] = None
    fanSupport: dict[str, list[int | list[int]]] = Field(default_factory=dict)
    supportedPsuFormFactors: list[str]
    # Mechanical Datum Contract v2 — case-level interface and the PSU interfaces its sockets accept.
    mountInterface: str = CASE_MOUNT_INTERFACE
    supportedPsuInterfaces: list[str] = Field(default_factory=list)
    supportedCategories: list[PartCategory]
    defaultFinish: str
    finishes: list[CaseFinishSpec] = Field(default_factory=list)
    fixedParts: list[CaseFixedPartSpec] = Field(default_factory=list)
    defaultLed: Optional[LedProfileSpec] = None
    appearanceSource: Literal["seed", "wiki-rules", "wiki-llm", "model"] = "seed"
    defaultSelection: dict[str, Optional[str]]
    spineModes: Optional[list[SpineModeLimits]] = None
    defaultSpineSlot: Optional[SpineSlotMode] = None
    radSupportMm: list[int] = Field(default_factory=list)
    maxRadiatorStackMm: Optional[float] = None
    wikiAliases: list[str] = Field(default_factory=list)


class PartSpecs(BaseModel):
    memoryStandard: Optional[str] = None
    lengthMm: Optional[float] = None
    widthMm: Optional[float] = None
    heightMm: Optional[float] = None
    slots: Optional[float] = None
    wattage: Optional[float] = None
    fanSizeMm: Optional[float] = None
    fanThicknessMm: Optional[float] = None
    airflowCfm: Optional[float] = None
    radiatorSizeMm: Optional[float] = None
    radiatorThicknessMm: Optional[float] = None
    tubeLengthMm: Optional[float] = Field(default=None, ge=0)
    cableLengthsMm: dict[PowerConnector, Annotated[FiniteFloat, Field(gt=0)]] | None = None
    tdpW: Optional[float] = None
    recommendedPsuW: Optional[float] = None
    formFactor: Optional[str] = None
    coolerStyle: Optional[str] = None

    def dimensions_wdh(self) -> list[float | None]:
        return [
            self.widthMm or self.fanSizeMm,
            self.lengthMm or self.fanSizeMm,
            self.heightMm or self.fanThicknessMm,
        ]


PSU_INTERFACE_BY_FORM_FACTOR = {
    "TFX": "psu.tfx.v1", "SFX": "psu.sfx.v1", "SFX-L": "psu.sfx.v1", "ATX": "psu.atx.v1", "Flex ATX": "psu.flex_atx.v1",
}
MOUNT_INTERFACE_BY_CATEGORY = {
    "mobo": "mobo.atx_family.v1", "ram": "dimm.ddr5.v1", "gpu": "pcie.x16.v1",
    "cooler": "cooler.cpu.v1", "fan_top": "fan.120.v1", "fan_rear": "fan.120.v1",
}


def _fan_interface_for_size(fan_size_mm: float) -> str:
    """Same thresholds as `fanInterfaceForSize` in the frontend's matingSystem.ts."""
    if fan_size_mm >= 170:
        return "fan.180.v1"
    if fan_size_mm >= 135:
        return "fan.140.v1"
    if fan_size_mm <= 85:
        return "fan.80.v1"
    if fan_size_mm <= 96:
        return "fan.92.v1"
    return "fan.120.v1"


def derive_mount_interface(
    category: str, form_factor: Optional[str] = None, fan_size_mm: Optional[float] = None,
) -> Optional[str]:
    """Default v2 mountInterface for a part.

    PSUs depend on their form factor (unknown → SFX like the legacy default), fans on their frame size when known.
    """
    if category in ("fan_top", "fan_rear") and fan_size_mm and math.isfinite(fan_size_mm):
        return _fan_interface_for_size(fan_size_mm)
    if category == "mobo" and form_factor in ("Micro-ATX", "ATX"):
        return "mobo.matx.v1" if form_factor == "Micro-ATX" else "mobo.atx.v1"
    if category == "psu":
        return PSU_INTERFACE_BY_FORM_FACTOR.get(form_factor or "SFX", "psu.sfx.v1")
    return MOUNT_INTERFACE_BY_CATEGORY.get(category)


class HardwarePartSpec(WikiLinkedModel):
    id: str
    category: PartCategory
    brand: str
    name: str
    subtitle: str
    modelTier: Literal["glb", "parametric"]
    source: Literal["seed", "sffwiki", "community"] = "seed"
    socketId: str
    specs: PartSpecs = Field(default_factory=PartSpecs)
    accentColor: Optional[str] = None
    wikiAliases: list[str] = Field(default_factory=list)
    # Mechanical Datum Contract v2: GLBs carry `mate_primary` at their local origin, so no per-part transform exists.
    mountInterface: Optional[str] = None
    radiatorGlbUrl: Optional[str] = None
    defaultLed: Optional[LedProfileSpec] = None
    # Official colorways; finishes[0] is the look the GLB was authored in.
    finishes: list[CaseFinishSpec] = Field(default_factory=list)
    defaultFinish: Optional[str] = None
    fixedParts: list[CaseFixedPartSpec] = Field(default_factory=list)
    appearanceSource: Optional[Literal["seed", "wiki-rules", "wiki-llm", "model"]] = None

    @model_validator(mode="after")
    def _fill_mount_interface(self):
        if not self.mountInterface:
            self.mountInterface = derive_mount_interface(
                self.category, self.specs.formFactor, self.specs.fanSizeMm or self.specs.widthMm)
        return self


class AssetLookupResponse(BaseModel):
    found: bool
    kind: Optional[Literal["case", "part"]] = None
    id: Optional[str] = None
    name: Optional[str] = None
    brand: Optional[str] = None
    category: Optional[str] = None
    wikiTitle: Optional[str] = None
    wikiUrl: Optional[str] = None
    glbUrl: Optional[str] = None
    radiatorGlbUrl: Optional[str] = None
    fileSizeBytes: Optional[int] = None
    previewUrl: Optional[str] = None
    dimensionsMm: Optional[list[float]] = None
    finishes: list[CaseFinishSpec] = Field(default_factory=list)
    fixedParts: list[CaseFixedPartSpec] = Field(default_factory=list)
    embedUrl: Optional[str] = None
    studioUrl: Optional[str] = None


class CatalogResponse(BaseModel):
    _live_products: dict[tuple[str, str], dict] = PrivateAttr(default_factory=dict)
    # Some product groups could not be fetched, so a missing specification may just be unknown.
    _incomplete: bool = PrivateAttr(default=False)
    source: Literal["seed", "sffwiki+seed"]
    cases: list[CaseSpec]
    parts: list[HardwarePartSpec]


class ProductReference(BaseModel):
    id: str
    kind: Literal["case", "part"]
    category: Literal["case"] | PartCategory


class ResolvedProduct(ProductReference):
    wikiTitle: str


class AvailableModel(ProductReference):
    name: str
    wikiTitle: str | None
    normalizedTitle: str | None
    isGeneric: bool = False
    variants: list[str] = Field(default_factory=list)
    mountInterface: str
    glbUrl: str
    previewUrl: str | None
    dimensionsMm: list[float | None]
    source: Literal["seed", "community"]


class AvailableModelsResponse(BaseModel):
    updatedAt: str
    count: int
    models: list[AvailableModel]
    byWikiTitle: dict[str, AvailableModel]


class ResolvePartsResponse(BaseModel):
    resolved: dict[str, ResolvedProduct]
    unresolved: list[str]


class CompatibilityRequest(BaseModel):
    caseId: CaseId
    spineSlotMode: Optional[SpineSlotMode] = None
    selection: dict[PartCategory, Optional[str]]


class CompatibilityNotice(BaseModel):
    level: Literal["ok", "warn", "info"]
    message: str


class CompatibilityResponse(BaseModel):
    caseId: CaseId
    spineSlotMode: Optional[SpineSlotMode] = None
    effectiveMaxCoolerMm: float
    effectiveMaxGpuSlots: float
    notices: list[CompatibilityNotice]
    disclaimer: str


class CameraPose(BaseModel):
    position: tuple[float, float, float]
    target: tuple[float, float, float]
    focalLengthMm: Optional[int] = None


_ALLOWED_PRESETS = frozenset({"white-studio", "dark-gaming", "daylight-desk"})
_ALLOWED_QUALITY_TIERS = frozenset({"high", "standard", "mobile"})
_ALLOWED_VIEW_MODES = frozenset({"assemble", "studio", "airflow", "explode"})
_ALLOWED_CABLE_STYLES = frozenset({
    "carbon-black",
    "titanium-grey",
    "black-vermilion",
    "unsleeved-silicon",
    "silver-plated",
    "pure-white",
})
_ALLOWED_CABLE_DENSITIES = frozenset({"off", "essential", "full"})
_ALLOWED_FOCAL_LENGTHS = frozenset({35, 50, 85, 135})
_STUDIO_NUMERIC_BOUNDS: dict[str, tuple[float, float]] = {
    "exposure": (0.6, 1.8),
    "colorTempK": (3200.0, 7500.0),
    "caseOpacity": (0.15, 1.0),
    "explodeAmount": (0.0, 1.0),
}
_STUDIO_BOOL_KEYS = frozenset({
    "shadowsEnabled",
    "rgbEnabled",
    "sidePanelOpen",
    "cameraLocked",
    "showMatePoints",
    "showPowerCables",
})


_CUSTOM_FINISH_TEXTURES = frozenset({"anodized", "powder-coat", "cerakote-matte", "brushed-metal", "satin-gloss"})


def _validate_custom_finish(raw: Any) -> dict[str, Any]:
    """Custom paint of a saved build. Same fields and bounds as `sanitizeCustomCaseFinish` in studioConfig.ts.

    Unknown keys are dropped, and so is the secondary surface while the two-tone option is off.
    """
    name = "studioConfig.customFinish"
    if not isinstance(raw, dict):
        raise ValueError(f"{name} must be an object")

    def flag(key: str) -> bool:
        value = raw.get(key)
        if value is not None and not isinstance(value, bool):
            raise ValueError(f"invalid {name}.{key}")
        return bool(value)

    def surface(key: str, low: float, high: float) -> float:
        return max(low, min(high, _parse_unit_float(raw[key], f"{name}.{key}", 0.0)))

    def texture(key: str) -> str:
        if not isinstance(raw[key], str) or raw[key] not in _CUSTOM_FINISH_TEXTURES:
            raise ValueError(f"invalid {name}.{key}")
        return raw[key]

    out: dict[str, Any] = {"enabled": flag("enabled")}
    for key in ("primaryHex", "secondaryHex", "railHex"):
        out[key] = _parse_hex(raw.get(key), f"{name}.{key}")
    for key in ("metalness", "roughness"):
        if raw.get(key) is None:
            raise ValueError(f"{name}.{key} is required")
    out["metalness"] = surface("metalness", 0.0, 1.0)
    out["roughness"] = surface("roughness", 0.05, 0.95)
    if raw.get("texturePreset") is not None:
        out["texturePreset"] = texture("texturePreset")
    if flag("twoToneEnabled"):
        out["twoToneEnabled"] = True
        if raw.get("secondaryMetalness") is not None:
            out["secondaryMetalness"] = surface("secondaryMetalness", 0.0, 1.0)
        if raw.get("secondaryRoughness") is not None:
            out["secondaryRoughness"] = surface("secondaryRoughness", 0.05, 0.95)
        if raw.get("secondaryTexturePreset") is not None:
            out["secondaryTexturePreset"] = texture("secondaryTexturePreset")
    return out


_FAN_SLOT_KEY_RE = re.compile(r"^socket_fan_(top|bottom|front|rear|side)_[a-z0-9_]+$")
_GPU_SOCKET_KEY_RE = re.compile(r"^socket_gpu_[a-z0-9_]+$")
MAX_FAN_SLOT_KEY_LEN = 64
MAX_FAN_SLOTS = 24


class FanSlotOverride(BaseModel):
    """Per-socket fan override. Unset fields inherit category defaults; ``partId: None`` empties the slot."""

    model_config = ConfigDict(extra="ignore")

    partId: Optional[str] = None
    direction: Optional[Literal["intake", "exhaust"]] = None
    railOffsetMm: Optional[int] = Field(default=None, ge=-600, le=600)
    finishId: Optional[str] = None

    @field_validator("partId")
    @classmethod
    def _validate_part_id(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return None
        v = v.strip()
        if not (1 <= len(v) <= 80):
            raise ValueError("fan slot partId must be 1..80 chars")
        return v

    @field_validator("finishId")
    @classmethod
    def _validate_finish_id(cls, v: Optional[str]) -> Optional[str]:
        v = (v or "").strip()
        if not v:
            return None
        if not _FINISH_ID_RE.fullmatch(v):
            raise ValueError("fan slot finishId must match [a-z0-9][a-z0-9_-]{0,47}")
        return v

    @field_validator("railOffsetMm", mode="before")
    @classmethod
    def _round_rail_offset(cls, v: Any) -> Any:
        if isinstance(v, bool):
            raise ValueError("railOffsetMm must be a number")
        if isinstance(v, float):
            if not math.isfinite(v):
                raise ValueError("railOffsetMm must be finite")
            return round(v)
        return v


class MountOptions(BaseModel):
    psuPosition: Literal["front", "side", "atx-adapter"] = "front"
    psuFlip: bool = False
    gpuMountMode: Literal["horizontal", "vertical"] = "horizontal"
    gpuSocketId: Optional[str] = None
    fanTopDirection: Literal["exhaust", "intake"] = "exhaust"
    fanRearDirection: Literal["exhaust", "intake"] = "exhaust"
    fanRailOffsetMm: float = Field(default=0, ge=-30, le=30)
    aioHoseOrientationDeg: Literal[0, 90, 180, 270] = 0
    coolerOrientationDeg: Literal[0, 90] = 0
    fanSlots: Optional[dict[str, FanSlotOverride]] = None

    @field_validator("gpuSocketId", mode="before")
    @classmethod
    def _validate_gpu_socket_id(cls, v: Any) -> Optional[str]:
        if v is None or v == "":
            return None
        if isinstance(v, str) and len(v) <= MAX_FAN_SLOT_KEY_LEN and _GPU_SOCKET_KEY_RE.fullmatch(v):
            return v
        return None

    @field_validator("fanSlots", mode="before")
    @classmethod
    def _filter_fan_slot_keys(cls, v: Any) -> Any:
        if v is None or not isinstance(v, dict):
            return v
        kept: dict[str, Any] = {}
        for key, value in v.items():
            if len(kept) >= MAX_FAN_SLOTS:
                break
            if isinstance(key, str) and len(key) <= MAX_FAN_SLOT_KEY_LEN and _FAN_SLOT_KEY_RE.fullmatch(key):
                kept[key] = value
        return kept

    @field_validator("fanSlots")
    @classmethod
    def _drop_empty_fan_slots(cls, v: Optional[dict[str, FanSlotOverride]]) -> Optional[dict[str, FanSlotOverride]]:
        if v is None:
            return None
        kept = {k: slot for k, slot in v.items() if slot.model_fields_set}
        return kept or None

    def to_storage(self) -> dict[str, Any]:
        """Serialize for persistence: omit ``fanSlots`` / ``gpuSocketId`` when absent; keep unset-vs-null distinction per slot."""
        data = self.model_dump(exclude={"fanSlots", "gpuSocketId"})
        if self.gpuSocketId:
            data["gpuSocketId"] = self.gpuSocketId
        slots: dict[str, Any] = {}
        for key, slot in (self.fanSlots or {}).items():
            stored = slot.model_dump(exclude_unset=True)
            if stored.get("finishId") is None:
                stored.pop("finishId", None)  # unlike partId, an empty finish means the same as an unset one
            if stored:
                slots[key] = stored
        if slots:
            data["fanSlots"] = slots
        return data


class SavedBuildPayload(BaseModel):
    model_config = ConfigDict(extra="ignore")

    schemaVersion: Literal[1] = 1
    title: str = Field(default="", max_length=120)
    author: str = Field(default="", max_length=32)
    note: str = Field(default="", max_length=200)
    thumbnail: Optional[str] = Field(default=None, max_length=MAX_THUMBNAIL_CHARS)
    caseId: CaseId
    spineSlotMode: Optional[SpineSlotMode] = None
    selection: dict[PartCategory, Optional[str]]
    partFinishes: dict[str, str] = Field(default_factory=dict)
    studioConfig: dict[str, Any]
    airflow: dict[str, Any]
    cameraPose: Optional[CameraPose] = None

    @field_validator("partFinishes")
    @classmethod
    def _validate_part_finishes(cls, v: dict[str, str]) -> dict[str, str]:
        if len(v) > MAX_PART_FINISHES:
            raise ValueError(f"partFinishes must have at most {MAX_PART_FINISHES} entries")
        cleaned: dict[str, str] = {}
        for category, raw in v.items():
            if category not in get_args(PartCategory):
                raise ValueError(f"invalid partFinishes category: {category!r}")
            finish_id = raw.strip()
            if not _FINISH_ID_RE.fullmatch(finish_id):
                raise ValueError(f"invalid partFinishes.{category}")
            cleaned[category] = finish_id
        return cleaned

    @field_validator("studioConfig")
    @classmethod
    def _validate_studio_config(cls, v: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(v, dict):
            raise ValueError("studioConfig must be an object")
        cleaned = dict(v)
        if "mountOptions" in cleaned:
            cleaned["mountOptions"] = MountOptions.model_validate(cleaned["mountOptions"]).to_storage()
        if "preset" in cleaned:
            if not isinstance(cleaned["preset"], str) or cleaned["preset"] not in _ALLOWED_PRESETS:
                raise ValueError(f"invalid studioConfig.preset: {cleaned['preset']!r}")
        if "qualityTier" in cleaned:
            if not isinstance(cleaned["qualityTier"], str) or cleaned["qualityTier"] not in _ALLOWED_QUALITY_TIERS:
                raise ValueError("invalid studioConfig.qualityTier")
        if "viewMode" in cleaned:
            if not isinstance(cleaned["viewMode"], str) or cleaned["viewMode"] not in _ALLOWED_VIEW_MODES:
                raise ValueError("invalid studioConfig.viewMode")
        if "cableStudy" in cleaned and not isinstance(cleaned["cableStudy"], bool):
            raise ValueError("invalid studioConfig.cableStudy")
        if "cableLengthsMm" in cleaned:
            lengths = cleaned["cableLengthsMm"]
            if not isinstance(lengths, dict) or any(
                key not in get_args(PowerConnector) or type(mm) is not int or not 1 <= mm <= 10_000
                for key, mm in lengths.items()
            ):
                raise ValueError("invalid studioConfig.cableLengthsMm")
        if "cableStyle" in cleaned:
            if not isinstance(cleaned["cableStyle"], str) or cleaned["cableStyle"] not in _ALLOWED_CABLE_STYLES:
                raise ValueError("invalid studioConfig.cableStyle")
        if "cableDensity" in cleaned:
            density = cleaned["cableDensity"]
            if not isinstance(density, str) or density not in _ALLOWED_CABLE_DENSITIES:
                raise ValueError("invalid studioConfig.cableDensity")
            # Older clients only read the boolean, so store the two in agreement.
            cleaned["showPowerCables"] = density != "off"
        if "focalLengthMm" in cleaned:
            fl = cleaned["focalLengthMm"]
            if isinstance(fl, bool) or not isinstance(fl, (int, float)) or not math.isfinite(fl) or int(fl) not in _ALLOWED_FOCAL_LENGTHS:
                raise ValueError("invalid studioConfig.focalLengthMm")
            cleaned["focalLengthMm"] = int(fl)
        if "caseFinish" in cleaned:
            cf = cleaned["caseFinish"]
            if not isinstance(cf, str) or not (1 <= len(cf) <= 48):
                raise ValueError("invalid studioConfig.caseFinish")
        if "customFinish" in cleaned:
            if cleaned["customFinish"] is None:
                del cleaned["customFinish"]
            else:
                cleaned["customFinish"] = _validate_custom_finish(cleaned["customFinish"])
        for key, (lo, hi) in _STUDIO_NUMERIC_BOUNDS.items():
            if key in cleaned:
                raw_num = cleaned[key]
                if isinstance(raw_num, bool) or not isinstance(raw_num, (int, float)) or not math.isfinite(raw_num):
                    raise ValueError(f"invalid studioConfig.{key}")
                cleaned[key] = max(lo, min(hi, float(raw_num)))
        for bkey in _STUDIO_BOOL_KEYS:
            if bkey in cleaned and not isinstance(cleaned[bkey], bool):
                raise ValueError(f"invalid studioConfig.{bkey}")
        return cleaned

    @field_validator("thumbnail")
    @classmethod
    def _validate_thumbnail(cls, v: Optional[str]) -> Optional[str]:
        if v is None or v == "":
            return None
        if len(v) > MAX_THUMBNAIL_CHARS:
            raise ValueError("thumbnail exceeds max length")
        m = _THUMBNAIL_RE.fullmatch(v)
        if not m:
            raise ValueError("thumbnail must be a small base64 data:image/webp or data:image/jpeg URI")
        fmt, b64 = m.group(1), m.group(2)
        try:
            raw = base64.b64decode(b64, validate=True)
        except Exception as exc:
            raise ValueError("thumbnail contains invalid base64") from exc
        if fmt == "webp":
            if len(raw) < 12 or raw[:4] != b"RIFF" or raw[8:12] != b"WEBP":
                raise ValueError("thumbnail webp magic header invalid")
        elif fmt == "jpeg":
            if len(raw) < 3 or raw[:3] != b"\xff\xd8\xff":
                raise ValueError("thumbnail jpeg magic header invalid")
        return v


class SavedBuildRecord(BaseModel):
    id: str
    createdAt: str
    views: int = 0
    likes: int = 0
    payload: SavedBuildPayload


class SavedBuildSummary(BaseModel):
    id: str
    createdAt: str
    title: str
    author: str = ""
    note: str = ""
    caseId: CaseId
    spineSlotMode: Optional[SpineSlotMode] = None
    caseFinish: Optional[str] = None
    preset: Optional[str] = None
    selection: dict[PartCategory, Optional[str]]
    thumbnail: Optional[str] = None
    views: int = 0
    likes: int = 0


class BuildListResponse(BaseModel):
    items: list[SavedBuildSummary]
    total: int
    limit: int
    offset: int


class BuildLikeResponse(BaseModel):
    id: str
    likes: int
    alreadyLiked: bool = False


AssetCategory = Literal["case", "aio", "aio_rad", PartCategory]
# An AIO cooler is one catalog part made of two published models, each with its own revision history.
AssetSlot = Literal["primary", "radiator"]


def catalog_category(category: str) -> str:
    """The catalog category an asset category is filed under: both halves of an AIO are coolers."""
    return "cooler" if category in ("aio", "aio_rad") else category


SubmissionStatus = Literal["draft", "pending", "approved", "rejected"]
SubmissionType = Literal["new", "update"]
SubmissionSource = Literal["web_upload", "gpt_plugin", "api_token"]
RENDER_JOB_ID_PATTERN = r"^[A-Za-z0-9_-]{8,24}$"
Vector = tuple[FiniteFloat, FiniteFloat, FiniteFloat]


class GlbValidationCheck(BaseModel):
    id: str
    label: str
    severity: Literal["pass", "warn", "fail", "info"]
    detail: str


class SocketMetadata(TypedDict, total=False):
    """What a case socket declares in its GLB node ``extras``. Only stated, valid values are present."""

    mountInterface: str
    compatibleInterfaces: list[str]
    zone: Literal["top", "bottom", "front", "rear", "side"]
    sizes_mm: list[int]
    rad_support_mm: int
    rad_max_stack_mm: float
    max_thickness_mm: float
    default_dir: Literal["intake", "exhaust"]
    exclusiveGroup: str


class GlbValidationMetrics(BaseModel):
    fileName: str
    fileBytes: int
    triangles: int
    meshes: int
    materialCount: int
    textureCount: int
    standardMaterialCount: int
    materialNames: list[str]
    materialIssues: list[str]
    dimensionsMm: Vector
    bboxMinMm: Vector
    bboxMaxMm: Vector
    detectedNodes: list[str]
    mountInterface: str | None = None
    # Cases only. Absent from records stored before these were extracted.
    chassisLayout: ChassisLayout | None = None
    socketMetadata: dict[str, SocketMetadata] = Field(default_factory=dict)
    finishes: list[CaseFinishSpec] = Field(default_factory=list)
    fixedParts: list[CaseFixedPartSpec] = Field(default_factory=list)
    hasNegativeScale: bool
    nonUnitScaleNodes: int


class GlbValidationResult(BaseModel):
    category: AssetCategory
    verdict: Literal["pass", "warn", "fail"]
    eligibleForSubmission: bool
    metrics: GlbValidationMetrics
    checks: list[GlbValidationCheck]
    # Without nodes marked excludeFromBodyBounds. Set by the validator only, never stored.
    _body_dimensions_mm: Optional[Vector] = PrivateAttr(default=None)

    @property
    def mount_interface(self) -> str | None:
        if self.metrics.mountInterface:
            return self.metrics.mountInterface
        # Older approved records stored the verified interface in the datum check.
        datum = next((check for check in self.checks if check.id == "datum" and check.severity == "pass"), None)
        if datum:
            return (datum.detail.partition(" / ")[2] or datum.detail.partition(" \u00b7 ")[2]) or None
        return None


class GlbValidateResponse(BaseModel):
    """Dry-run validation result; nothing is stored."""

    eligible: bool
    verdict: Literal["pass", "warn", "fail"]
    category: AssetCategory
    wikiTitle: Optional[str] = None
    # None when no title was given or the wiki could not be reached.
    wikiExists: Optional[bool] = None
    specDimensionsMm: Optional[list[float]] = None
    validation: GlbValidationResult


class ModelDetailResponse(BaseModel):
    id: str
    kind: Literal["case", "part"]
    category: Optional[AssetCategory] = None
    name: str
    brand: Optional[str] = None
    wikiTitle: Optional[str] = None
    wikiUrl: Optional[str] = None
    glbUrl: Optional[str] = None
    radiatorGlbUrl: Optional[str] = None
    previewUrl: Optional[str] = None
    dimensionsMm: list[float] = Field(default_factory=list)
    mountInterface: Optional[str] = None
    source: Literal["seed", "community"]
    owner: Optional[str] = None
    latestSubmissionId: Optional[str] = None
    # Render job of the model being served; None for official and directly uploaded models.
    renderJobId: Optional[str] = None
    datumSpecVersion: str = "2.0"
    requiredNodes: list[str] = Field(default_factory=list)
    activeRevision: Optional[int] = None
    revisionCount: int = 0
    # History of an AIO's separately published radiator; the two fields above cover ``glbUrl`` only.
    radiatorActiveRevision: Optional[int] = None
    radiatorRevisionCount: int = 0
    radiatorMountInterface: Optional[str] = None
    finishes: list[CaseFinishSpec] = Field(default_factory=list)
    fixedParts: list[CaseFixedPartSpec] = Field(default_factory=list)


class ModelRevision(BaseModel):
    """One entry of a model's append-only publication history."""

    partId: str
    revision: int
    submissionId: str
    wikiTitle: str
    category: AssetCategory
    # Who made this revision: the submitter, or whoever rolled back to an older one.
    author: str
    wikiUserId: Optional[int] = None
    publishedGlbUrl: str
    publishedPreviewUrl: Optional[str] = None
    sha256: str
    createdAt: str
    active: bool
    rolledBackFrom: Optional[int] = None
    note: str = ""
    # Revisions are numbered and activated per slot.
    assetSlot: AssetSlot = "primary"


class ModelRevisionListResponse(BaseModel):
    partId: str
    activeRevision: Optional[int] = None
    revisions: list[ModelRevision]


class CatalogDeletionRequest(BaseModel):
    model_config = {"extra": "forbid", "strict": True}
    phase: Literal["check", "stage", "commit", "restore"] = "check"
    operationId: str = Field(pattern=r"^[a-f0-9]{32}$")
    wikiTitle: str = Field(min_length=1, max_length=255)
    pageId: int = Field(gt=0)
    expectedRevision: int = Field(gt=0)


class ModelRollbackRequest(BaseModel):
    targetRevision: int = Field(ge=1)
    note: str = Field(default="", max_length=500)
    assetSlot: AssetSlot = "primary"


class ModelRollbackResponse(BaseModel):
    partId: str
    revision: ModelRevision


ModelDeleteSlot = Literal["all", "primary", "radiator"]


class ModelDeleteResponse(BaseModel):
    """A model taken out of the public catalog; its files, revisions, and wiki page are kept."""

    partId: str
    removedSlots: list[AssetSlot]
    # False when an official model that the community model had replaced is served again.
    unlistedFromCatalog: bool
    # The revision each removed slot was serving; None for models without a history.
    previousRevisions: dict[str, Optional[int]]
    note: str = ""


class ModelFinishesUpdateRequest(BaseModel):
    """Custom/two-tone color finishes for a case or part, stored independently of backend code."""

    finishes: list[dict[str, Any]] = Field(default_factory=list, max_length=MAX_CUSTOM_FINISHES)
    fixedParts: list[dict[str, Any]] = Field(default_factory=list, max_length=MAX_CUSTOM_FIXED_PARTS)
    # When true, removes the explicit API override so GLB/wiki finishes take over again.
    clear: bool = False

    @model_validator(mode="after")
    def _validate_entries(self):
        if self.clear:
            return self
        normalize_case_finishes(self.finishes)
        normalize_case_fixed_parts(self.fixedParts)
        return self


class ModelFinishesResponse(BaseModel):
    partId: str
    finishes: list[CaseFinishSpec]
    fixedParts: list[CaseFixedPartSpec] = Field(default_factory=list)
    defaultFinish: str
    source: Literal["seed", "wiki-rules", "wiki-llm", "model"] = "model"


class WikiPageVerification(BaseModel):
    # The adapters' WikiPageIdentity behind this answer; None when the wiki could not be asked.
    _identity: Any = PrivateAttr(default=None)
    # The product's stated dimensions, without any measured from the model; None when there are none.
    _wiki_dimensions: Optional[list[float]] = PrivateAttr(default=None)
    _specs_unavailable: bool = PrivateAttr(default=False)
    exists: bool
    source: str
    wikiTitle: str
    wikiUrl: Optional[str] = None
    createUrl: Optional[str] = None
    reason: Optional[str] = None
    matchedKind: Optional[Literal["case", "part"]] = None
    matchedId: Optional[str] = None
    hasExistingModel: bool = False
    specs: dict[str, Any] = Field(default_factory=dict)
    existingGlbUrl: Optional[str] = None
    existingPreviewUrl: Optional[str] = None
    existingRenderJobId: Optional[str] = None


class WikiSearchItem(BaseModel):
    wikiTitle: str
    wikiUrl: str
    category: Optional[AssetCategory] = None
    kind: Literal["case", "part", "page"]
    matchedId: Optional[str] = None
    brand: str = ""
    hasExistingModel: bool = False
    specs: dict[str, Any] = Field(default_factory=dict)
    existingGlbUrl: Optional[str] = None
    existingPreviewUrl: Optional[str] = None
    source: str


class WikiSearchResponse(BaseModel):
    items: list[WikiSearchItem]


class WikiModelAuditItem(BaseModel):
    id: str
    kind: Literal["case", "part"]
    wikiTitle: Optional[str]
    wikiUrl: Optional[str]
    valid: bool


class WikiModelAuditResponse(BaseModel):
    totalModels: int
    validModels: int
    missingWikiCount: int
    allLinked: bool
    items: list[WikiModelAuditItem]


class SubmissionReview(BaseModel):
    reviewNote: str = Field(default="", max_length=1000, validation_alias=AliasChoices("reviewNote", "note"))
    # Model to publish onto, required when the wiki page could belong to more than one model.
    targetPartId: Optional[str] = Field(default=None, min_length=1, max_length=256)


class GlbOptimization(BaseModel):
    optimized: bool
    method: str
    originalBytes: int
    finalBytes: int


class ModelSubmission(BaseModel):
    id: str
    status: SubmissionStatus = "pending"
    createdAt: str
    reviewedAt: Optional[str] = None
    reviewNote: str = ""
    publishedGlbUrl: Optional[str] = None
    publishedPreviewUrl: Optional[str] = None
    previewUrl: Optional[str] = None
    optimization: Optional[GlbOptimization] = None
    sha256: str
    fileName: str
    fileSizeBytes: int
    category: AssetCategory
    wikiTitle: str
    wikiUrl: str
    # Set by the server; None on older records and while the page does not exist yet.
    wikiPageId: Optional[int] = Field(default=None, ge=1)
    partId: Optional[str] = None
    author: str = Field(default="", max_length=80)
    verifiedAuthor: bool = False
    wikiUserId: Optional[int] = None
    submissionType: SubmissionType = "new"
    sourceChannel: SubmissionSource = "web_upload"
    renderJobId: Optional[str] = Field(default=None, pattern=RENDER_JOB_ID_PATTERN)
    replacedGlbUrl: Optional[str] = Field(default=None, max_length=2048)
    wikiPageMissing: bool = False
    note: str = Field(default="", max_length=2000)
    license: str = Field(default="CC-BY-4.0", max_length=80)
    previewThumbnail: Optional[str] = Field(default=None, max_length=350100)
    suggestedRotDeg: Optional[Vector] = None
    suggestedOffsetMm: Optional[Vector] = None
    validation: GlbValidationResult

    @field_validator("previewThumbnail")
    @classmethod
    def _thumbnail(cls, value):
        if value and value.startswith("data:image/webp;base64,"):
            if len(value) > 350100 or not _THUMBNAIL_RE.fullmatch(value):
                raise ValueError("invalid preview")
            raw = base64.b64decode(value.split(",", 1)[1], validate=True)
            if raw[:4] != b"RIFF" or raw[8:12] != b"WEBP" or len(raw) > 262144:
                raise ValueError("invalid WebP")
            return value
        return SavedBuildPayload._validate_thumbnail(value)


class SubmissionListResponse(BaseModel):
    items: list[ModelSubmission]
    total: int
    limit: int
    offset: int


class SubmissionDiscardResponse(BaseModel):
    deleted: bool
    id: str


ApiTokenScope = Literal["models:read", "models:validate", "models:convert", "models:submit"]
ALL_API_TOKEN_SCOPES: tuple[ApiTokenScope, ...] = (
    "models:read", "models:validate", "models:convert", "models:submit")


class ApiTokenCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=60)
    scopes: list[ApiTokenScope] = Field(min_length=1)
    expiresInDays: Optional[int] = Field(default=None, ge=1, le=365)

    @field_validator("name", mode="before")
    @classmethod
    def _strip_name(cls, value):
        return value.strip() if isinstance(value, str) else value

    @field_validator("scopes")
    @classmethod
    def _dedupe_scopes(cls, value):
        return list(dict.fromkeys(value))


class ApiTokenSummary(BaseModel):
    """Token metadata safe to show its owner; never carries the token or its hash."""

    id: str
    name: str
    prefix: str
    scopes: list[ApiTokenScope]
    createdAt: str
    expiresAt: Optional[str] = None
    lastUsedAt: Optional[str] = None
    revokedAt: Optional[str] = None


class ApiTokenCreateResponse(BaseModel):
    token: str
    record: ApiTokenSummary


class ApiTokenListResponse(BaseModel):
    tokens: list[ApiTokenSummary]


class ApiTokenRevokeResponse(BaseModel):
    revoked: bool
    id: str


class UploadSessionCreateRequest(BaseModel):
    wikiTitle: str = Field(..., min_length=1, max_length=160)
    category: AssetCategory
    ttlMinutes: int = Field(default=15, ge=5, le=60)


class UploadSessionCreateResponse(BaseModel):
    """A short-lived credential for one wiki page and category; the token is only ever shown here."""

    sessionId: str
    token: str
    expiresAt: str
    # The canonical page title: uploads must use exactly this one.
    wikiTitle: str
    category: AssetCategory
    # Root-relative, like every asset URL this API returns.
    validateUrl: str
    convertUrl: str
    submitUrl: str

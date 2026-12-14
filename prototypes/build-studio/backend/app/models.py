"""Pydantic v2 schemas. Field names mirror src/engine/types.ts (camelCase)."""
from __future__ import annotations

import base64
import math
import re
from typing import Any, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

CaseId = Literal["lp-p8", "formd-t1"]
SpineSlotMode = Literal[2.0, 2.25, 2.5, 2.75, 3.0, 3.25]
PartCategory = Literal["mobo", "ram", "gpu", "psu", "cooler", "fan_top", "fan_rear"]
GallerySort = Literal["latest", "popular"]

_THUMBNAIL_RE = re.compile(r"^data:image/(webp|jpeg);base64,([A-Za-z0-9+/]+=*)$")
MAX_THUMBNAIL_CHARS = 36_000


class SpineModeLimits(BaseModel):
    spineSlot: SpineSlotMode
    maxCoolerHeightMm: float
    maxGpuThicknessMm: float
    maxGpuSlots: float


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
    source: Literal["seed", "wiki-rules", "wiki-llm"] = "seed"
    finishes: list[CaseFinishSpec] = Field(default_factory=list)
    fixedParts: list[CaseFixedPartSpec] = Field(default_factory=list)
    defaultLed: Optional[LedProfileSpec] = None
    notes: Optional[str] = None


class CaseSpec(BaseModel):
    id: str
    name: str
    brand: str
    subtitle: str
    layout: Literal["direct", "sandwich"]
    volumeL: float
    dimensionsMm: list[float]
    maxGpuLengthMm: float
    maxGpuSlots: float
    maxCoolerHeightMm: float
    supportedPsuFormFactors: list[str]
    supportedCategories: list[PartCategory]
    defaultFinish: str
    finishes: list[CaseFinishSpec] = Field(default_factory=list)
    fixedParts: list[CaseFixedPartSpec] = Field(default_factory=list)
    defaultLed: Optional[LedProfileSpec] = None
    appearanceSource: Literal["seed", "wiki-rules", "wiki-llm"] = "seed"
    defaultSelection: dict[str, Optional[str]]
    spineModes: Optional[list[SpineModeLimits]] = None
    defaultSpineSlot: Optional[SpineSlotMode] = None
    radSupportMm: list[int] = Field(default_factory=list)
    maxRadiatorStackMm: Optional[float] = None
    glbUrl: Optional[str] = None
    wikiTitle: Optional[str] = None
    wikiAliases: list[str] = Field(default_factory=list)
    wikiUrl: Optional[str] = None


class PartSpecs(BaseModel):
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
    tdpW: Optional[float] = None
    recommendedPsuW: Optional[float] = None
    formFactor: Optional[str] = None
    coolerStyle: Optional[str] = None


class HardwarePartSpec(BaseModel):
    id: str
    category: PartCategory
    brand: str
    name: str
    subtitle: str
    modelTier: Literal["glb", "parametric"]
    source: Literal["seed", "sffwiki"] = "seed"
    socketId: str
    specs: PartSpecs = Field(default_factory=PartSpecs)
    accentColor: Optional[str] = None
    wikiTitle: Optional[str] = None
    wikiAliases: list[str] = Field(default_factory=list)
    wikiUrl: Optional[str] = None
    glbUrl: Optional[str] = None
    glbTransform: Optional[dict[str, Any]] = None
    radiatorGlbUrl: Optional[str] = None
    radiatorGlbTransform: Optional[dict[str, Any]] = None
    defaultLed: Optional[LedProfileSpec] = None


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
    source: Literal["seed", "sffwiki+seed"]
    cases: list[CaseSpec]
    parts: list[HardwarePartSpec]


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


_ALLOWED_PRESETS = frozenset({"white-studio", "black-studio", "warm-desk", "dark-gaming", "product-rim"})
_ALLOWED_QUALITY_TIERS = frozenset({"high", "standard", "mobile"})
_ALLOWED_VIEW_MODES = frozenset({"assemble", "studio", "airflow", "explode"})
_ALLOWED_CABLE_STYLES = frozenset({"carbon-black", "titanium-grey", "black-vermilion"})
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

    @field_validator("studioConfig")
    @classmethod
    def _validate_studio_config(cls, v: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(v, dict):
            raise ValueError("studioConfig must be an object")
        cleaned = dict(v)
        if "preset" in cleaned:
            if not isinstance(cleaned["preset"], str) or cleaned["preset"] not in _ALLOWED_PRESETS:
                raise ValueError(f"invalid studioConfig.preset: {cleaned['preset']!r}")
        if "qualityTier" in cleaned:
            if not isinstance(cleaned["qualityTier"], str) or cleaned["qualityTier"] not in _ALLOWED_QUALITY_TIERS:
                raise ValueError("invalid studioConfig.qualityTier")
        if "viewMode" in cleaned:
            if not isinstance(cleaned["viewMode"], str) or cleaned["viewMode"] not in _ALLOWED_VIEW_MODES:
                raise ValueError("invalid studioConfig.viewMode")
        if "cableStyle" in cleaned:
            if not isinstance(cleaned["cableStyle"], str) or cleaned["cableStyle"] not in _ALLOWED_CABLE_STYLES:
                raise ValueError("invalid studioConfig.cableStyle")
        if "focalLengthMm" in cleaned:
            fl = cleaned["focalLengthMm"]
            if isinstance(fl, bool) or not isinstance(fl, (int, float)) or not math.isfinite(fl) or int(fl) not in _ALLOWED_FOCAL_LENGTHS:
                raise ValueError("invalid studioConfig.focalLengthMm")
            cleaned["focalLengthMm"] = int(fl)
        if "caseFinish" in cleaned:
            cf = cleaned["caseFinish"]
            if not isinstance(cf, str) or not (1 <= len(cf) <= 48):
                raise ValueError("invalid studioConfig.caseFinish")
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

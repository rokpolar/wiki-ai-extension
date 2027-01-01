export type StudioPresetId =
  | 'white-studio'
  | 'dark-gaming'
  | 'daylight-desk';

export const SEED_CASE_IDS = [
  'lp-p8', 'formd-t1', 'ncase-m2-round', 'dan-a4-h2o',
  'fractal-design-terra', 'fractal-design-ridge', 'jonsplus-z20', 'fractal-design-mood', 'deepcool-ch170',
  'fractal-design-meshify-2', 'fractal-design-define-7', 'fractal-design-north', 'fractal-design-north-xl', 'hyte-x50',
  'mcprue-apollo-s-v5',
] as const;
export type CaseId = string;
// Updated in place when the approved catalog arrives, including consumers holding a reference.
export const CASE_IDS: CaseId[] = [...SEED_CASE_IDS];

/** FormD T1 sliding spine position (GPU chamber thickness in slots). LP-P8 ignores it. */
export type SpineSlotMode = 2.0 | 2.25 | 2.5 | 2.75 | 3.0 | 3.25;

export type KnownPartFinishId =
  | 'default'
  | 'matte-black'
  | 'arctic-white'
  | 'anodized-silver'
  | 'copper-edition';

export type PartFinishId = KnownPartFinishId | (string & {});

export type KnownCaseFinishId =
  | 'obsidian'
  | 'silver'
  | 'titanium'
  | 'e-white'
  | 'champagne-dark'
  | 'two-tone';

export type CaseFinishId = KnownCaseFinishId | (string & {});

export interface CaseFinishSpec {
  id: CaseFinishId;
  label: string;
  swatchHex: string;
  albedoHex: string;
  secondaryHex: string;
  railHex: string;
  metalness: number;
  roughness: number;
  isTwoTone?: boolean;
  /** Secondary-zone PBR; the zone shares `metalness` / `roughness` when omitted or null. */
  secondaryMetalness?: number | null;
  secondaryRoughness?: number | null;
}

export type CustomFinishTextureId = 'anodized' | 'powder-coat' | 'cerakote-matte' | 'brushed-metal' | 'satin-gloss';

/** User-defined paint. Overrides the official finish's colors/PBR only when `enabled`. */
export interface CustomCaseFinish {
  enabled: boolean;
  texturePreset?: CustomFinishTextureId;
  primaryHex: string;
  secondaryHex: string;
  railHex: string;
  metalness: number; // 0 .. 1
  roughness: number; // 0.05 .. 0.95
  /** Gives the secondary zone its own surface finish instead of sharing the primary one. */
  twoToneEnabled?: boolean;
  secondaryTexturePreset?: CustomFinishTextureId;
  /** Only used while `twoToneEnabled`; falls back to `metalness` / `roughness`. */
  secondaryMetalness?: number;
  secondaryRoughness?: number;
}

export interface CaseFixedPartSpec {
  role: string;
  label?: string;
  hex: string;
  materialMatch?: string[];
}

export interface LedProfileSpec {
  zone: string;
  hex: string;
  mode: 'fixed' | 'argb' | 'off';
}

export type CameraAngleId =
  | 'hero'
  | 'front'
  | 'side-window'
  | 'rear'
  | 'top-iso'
  | 'interior';

export type FocalLengthMm = 35 | 50 | 85 | 135;

export type QualityTier = 'high' | 'standard' | 'mobile';

export type ViewMode = 'assemble' | 'studio' | 'airflow' | 'explode';

export type CableStyleId =
  | 'carbon-black'
  | 'titanium-grey'
  | 'black-vermilion'
  | 'unsleeved-silicon'
  | 'silver-plated'
  | 'pure-white';

/** off: none · essential: ATX/GPU power + PCIe riser · full: adds CPU EPS, fan/front I/O leads and desk cables */
export type CableDensity = 'off' | 'essential' | 'full';

export interface MountOptions {
  psuPosition: 'front' | 'side' | 'atx-adapter';
  psuFlip: boolean;
  gpuMountMode: 'horizontal' | 'vertical';
  /** Optional explicit GPU socket ID when a case defines multiple `socket_gpu_*` mounting locations. */
  gpuSocketId?: SocketId;
  fanTopDirection: 'exhaust' | 'intake';
  fanRearDirection: 'exhaust' | 'intake';
  fanRailOffsetMm: number;
  aioHoseOrientationDeg: 0 | 90 | 180 | 270;
  coolerOrientationDeg: 0 | 90;
  /** Optional per-socket fan overrides (part, direction, rail offset), keyed by fan socket ID. */
  fanSlots?: Record<SocketId, FanSlotOverride>;
}

export type FanZoneId = 'top' | 'bottom' | 'front' | 'rear' | 'side';

export interface FanSlotOverride {
  /** Explicit part ID mounted in this socket, or `null` to keep this slot empty even if the category has a selection. */
  partId?: string | null;
  /** Individual intake/exhaust direction for this fan socket. */
  direction?: 'intake' | 'exhaust';
  /** Individual slide offset (mm) along the socket's effective rail axis. */
  railOffsetMm?: number;
  /** Individual color finish for this fan socket; top / rear sockets fall back to the category's `partFinishes`. */
  finishId?: PartFinishId;
}

export type RgbZoneId = 'case_exterior' | 'case_interior' | 'ram' | 'cooler' | 'gpu' | 'fans';

export type RgbEffectId = 'static' | 'breathing' | 'rainbow' | 'off';

export interface RgbZoneConfig {
  enabled: boolean;
  color: string;
}

export interface RgbConfig {
  mode: 'sync' | 'individual';
  effect: RgbEffectId;
  syncColor: string;
  /** 0.2 .. 2.0 */
  brightness: number;
  zones: Record<RgbZoneId, RgbZoneConfig>;
}

export const RGB_ZONE_IDS: readonly RgbZoneId[] = [
  'case_exterior',
  'case_interior',
  'ram',
  'cooler',
  'gpu',
  'fans',
];

export interface StudioConfig {
  mountOptions: MountOptions;
  preset: StudioPresetId;
  caseFinish: CaseFinishId;
  exposure: number; // 0.6 .. 1.8
  colorTempK: number; // 3200 .. 7500
  focalLengthMm: FocalLengthMm;
  rgbEnabled: boolean;
  rtLightingEnabled: boolean;
  /** Chassis power. Fans spin up and RGB / the power LED fade with this flag. */
  systemPowerOn: boolean;
  rgbConfig: RgbConfig;
  sidePanelOpen: boolean;
  caseOpacity: number; // 0.15 .. 1.0 (X-ray)
  explodeAmount: number; // 0 .. 1
  qualityTier: QualityTier;
  viewMode: ViewMode;
  /** Legacy on/off flag, kept in step with `cableDensity` (`'off'` <=> `false`). */
  showPowerCables: boolean;
  cableDensity: CableDensity;
  cableStyle: CableStyleId;
  cableStudy?: boolean;
  /** Explicit lengths follow this build. Missing values use the currently installed PSU. */
  cableLengthsMm?: PowerCableLengths;
  caseId: CaseId;
  spineSlotMode: SpineSlotMode;
  /**
   * Selected hardware finish per category, for both real GLB and procedural parts. A missing entry, `'default'`
   * or the part's own default finish keeps its native materials.
   */
  partFinishes: Partial<Record<PartCategory, PartFinishId>>;
  /** Optional user-defined paint layered over `caseFinish` (fixed parts and glass are never repainted). */
  customFinish?: CustomCaseFinish;
}

export interface CameraPose {
  position: [number, number, number];
  target: [number, number, number];
  focalLengthMm: FocalLengthMm;
}

/** Per-position fit limits published by the catalog API and seed. */
export interface CaseSpineModeSpec {
  spineSlot: SpineSlotMode;
  maxGpuThicknessMm: number;
  maxGpuSlots: number;
  maxCoolerHeightMm: number;
}

/** Case fit limits with local UI labels and geometry estimates. */
export interface SpineModeLimits extends Omit<CaseSpineModeSpec, 'spineSlot'> {
  mode: SpineSlotMode;
  label: string;
  /** Spine shift relative to the default 3.0 mode (negative = toward -X / GPU side) */
  deltaXMm: number;
  maxRamHeightMm: number;
}

/** Case-specific limits beyond the common ones; see `specs` in the seed catalog. */
export interface CaseFitLimits {
  maxGpuHeightMm?: number;
  maxAtxPsuLengthMm?: number;
  maxGpuLengthWithAtxMm?: number;
  combinedCoolerGpuMm?: number;
  tallGpuThresholdMm?: number;
  tallGpuPenaltyMm?: number;
}

export interface CaseSpecSummary {
  maxGpuThicknessMm?: number;
  id: CaseId;
  name: string;
  glbUrl: string;
  /** Outer dimensions W x H x D in mm (excluding feet) when known */
  dimensionsMm?: [number, number, number];
  maxGpuLengthMm: number;
  maxGpuSlots: number;
  maxCoolerHeightMm: number;
  radSupportMm?: number[];
  maxRadiatorStackMm?: number;
  psuFormFactors: string[];
  /** Datum v2 `mountInterface`s the case's `socket_psu_*` Empties accept (e.g. `psu.sfx.v1`) */
  psuInterfaces?: string[];
  /** Board form factors the case takes, for choosing default parts. */
  motherboards?: string[];
  layout?: string;
  /** Fan sizes (mm) the top slots take, when stated. */
  topFanSizesMm?: number[];
  limits?: CaseFitLimits;
  supportsSpine: boolean;
  wikiTitle?: string;
}

export interface CasePartInfo {
  uuid: string;
  label: string;
  partGroup: number;
  vents?: number;
  visible: boolean;
  dimensionsMm: [number, number, number];
}

export interface SceneMetrics {
  caseTriangles: number;
  caseMeshes: number;
  hardwareTriangles: number;
  totalTriangles: number;
  loadTimeMs: number;
  glbBytes: number;
  fps: number;
}

/**
 * Mechanical Datum Contract v2: a socket is a `socket_*` Empty node authored inside the parent GLB
 * (case or motherboard). Names are free-form (`socket_fan_top_2`, `socket_dimm_1`, ...); the engine
 * discovers them at runtime instead of consulting any hard-coded table.
 */
export type SocketId = string;

export type PartCategory =
  | 'mobo'
  | 'ram'
  | 'gpu'
  | 'psu'
  | 'cooler'
  | 'fan_top'
  | 'fan_rear';

export const POWER_CONNECTORS = ['atx24', 'eps8', '12v2x6', 'pcie8'] as const;
export type PowerConnector = typeof POWER_CONNECTORS[number];
export type PowerCableLengths = Partial<Record<PowerConnector, number>>;

export type PowerCableResult = { name: string; connector: PowerConnector } & (
  | { status: 'omitted'; targetMm?: number }
  | { status: 'unknown'; routedMm: number }
  | { status: 'matched' | 'overrun' | 'unstored'; routedMm: number; targetMm: number }
);

export interface HardwareCatalogItem {
  id: string;
  category: PartCategory;
  name: string;
  brand: string;
  subtitle: string;
  socketId: SocketId;
  /** Real Meshopt GLB model path under /models/ (falls back to procedural when omitted) */
  glbUrl?: string;
  /** Optional pre-rendered 3D WebP preview URL served by the catalog API / R2 */
  previewUrl?: string | null;
  /**
   * Datum v2 interface this part's `mate_primary` plugs into (e.g. `psu.atx.v1`). Derived from category and
   * form factor when omitted; a socket only accepts parts whose interface it lists.
   */
  mountInterface?: string;
  /** Optional real Meshopt GLB for AIO 240/280/360mm radiator mounted in `socket_rad_top` (`rad.240.v1`) */
  radiatorGlbUrl?: string;
  /** 'glb' = real Meshopt model, 'parametric' = procedural stand-in */
  modelTier?: 'glb' | 'parametric';
  /** 'seed' = curated studio part, 'sffwiki' = live SFFWiki DB part */
  source?: 'seed' | 'sffwiki' | 'community';
  coolerStyle?: 'low-profile' | 'tower' | 'aio';
  formFactor?: string;
  tdpW?: number;
  recommendedPsuW?: number;
  wikiTitle?: string | null;
  wikiAliases?: string[];
  wikiUrl?: string | null;
  /** Generic stand-in model with no SFFWiki article (never link to the wiki). */
  isGeneric?: boolean;
  defaultLed?: LedProfileSpec;
  fanCount?: number;
  specs: {
    lengthMm?: number;
    widthMm?: number;
    heightMm?: number;
    slots?: number;
    wattage?: number;
    fanSizeMm?: number;
    fanThicknessMm?: number;
    airflowCfm?: number;
    radiatorSizeMm?: number;
    radiatorThicknessMm?: number;
    tubeLengthMm?: number;
    /** Nominal stock cable lengths by destination connector, in millimetres. */
    cableLengthsMm?: PowerCableLengths;
    tdpW?: number;
    recommendedPsuW?: number;
    formFactor?: string;
    coolerStyle?: 'low-profile' | 'tower' | 'aio';
    /** CPU socket the motherboard exposes, e.g. `AM5`, `LGA1700`, `LGA1851`. */
    socket?: string;
  };
  accentColor?: string;
  /** Selectable colorways; the UI offers them when there are at least two. */
  finishes?: CaseFinishSpec[];
  /** Finish the model ships with (its native materials); the first of `finishes` when omitted. */
  defaultFinish?: PartFinishId | null;
  /** Zones that keep their own color whichever finish is selected. */
  fixedParts?: CaseFixedPartSpec[];
  /** Where `finishes` / `fixedParts` came from. */
  appearanceSource?: 'seed' | 'wiki-rules' | 'wiki-llm' | 'model' | null;
}

export interface BuildSelection {
  mobo: string | null;
  ram: string | null;
  gpu: string | null;
  psu: string | null;
  cooler: string | null;
  fan_top: string | null;
  fan_rear: string | null;
}

export type AirflowDirection = 'intake' | 'exhaust';

export interface AirflowConfig {
  top: AirflowDirection;
  rear: AirflowDirection;
  showArrows: boolean;
  /** Stage 2: animated streamline particle ribbons */
  showParticles: boolean;
  /** Fan speed (600 .. 2400 RPM) controlling streamline velocity */
  fanRpm: number;
}

export interface CompatibilityNotice {
  level: 'ok' | 'warn' | 'info';
  message: string;
}

export type SnapshotResolution = 'fhd' | 'qhd' | '4k';
export type SnapshotAspect = '16:9' | '4:3' | '1:1';

export type SnapshotQualityMode = 'fast' | 'studio' | 'ultra' | 'pathtrace';
export type PathtraceGpuMode = 'balanced' | 'fast';

export interface SnapshotOptions {
  resolution: SnapshotResolution;
  aspect: SnapshotAspect;
  transparentBg: boolean;
  includeBuildCard: boolean;
  qualityMode: SnapshotQualityMode;
  enableDof: boolean;
  enableOpticalBloom: boolean;
  /** Sample count for GPU path-tracing snapshot mode (default 48) */
  pathtraceSamples?: 24 | 48 | 96;
  /** GPU pacing mode for path tracing: 'balanced' (~55% util, PC-friendly) or 'fast' (~85% util) */
  pathtraceGpuMode?: PathtraceGpuMode;
}

export interface SnapshotProgress {
  phase: 'preparing' | 'rendering' | 'finishing';
  percent: number; // 0 .. 100
  detail: string;
}

/** A clickable `socket_*` pin in the 3D viewport, as exposed to the UI. */
export interface SocketMarkerInfo {
  socketId: SocketId;
  category: PartCategory;
  label: string;
  mountInterface: string;
  compatibleInterfaces: readonly string[];
  occupied: boolean;
  mountedPartId: string | null;
  mountedPartName: string | null;
  isRadiatorSocket: boolean;
  hasRail: boolean;
  /** Rail travel bounds [minMm, maxMm] when `hasRail` is true */
  railRange?: [number, number];
  /** Neighbour-clamped safe slide range [minMm, maxMm] (no overlap with mounted rail peers) */
  railSafeRange?: [number, number];
  /** Rail offset (mm) actually applied to the socket in the current layout */
  railOffsetMm?: number;
  /** Screen-space pixel coordinates relative to the viewport container */
  screenPos: { x: number; y: number };
}
export * from './interactionTypes';

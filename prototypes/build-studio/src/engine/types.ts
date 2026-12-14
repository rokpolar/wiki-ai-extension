export type StudioPresetId =
  | 'white-studio'
  | 'black-studio'
  | 'warm-desk'
  | 'dark-gaming'
  | 'product-rim';

export type CaseId = 'lp-p8' | 'formd-t1';

/** FormD T1 sliding spine position (GPU chamber thickness in slots). LP-P8 ignores it. */
export type SpineSlotMode = 2.0 | 2.25 | 2.5 | 2.75 | 3.0 | 3.25;

export type PartFinishId =
  | 'default'
  | 'matte-black'
  | 'arctic-white'
  | 'anodized-silver'
  | 'copper-edition';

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
  | 'side-mobo'
  | 'rear'
  | 'top-iso'
  | 'interior';

export type FocalLengthMm = 35 | 50 | 85 | 135;

export type QualityTier = 'high' | 'standard' | 'mobile';

export type ViewMode = 'assemble' | 'studio' | 'airflow' | 'explode';

export type CableStyleId = 'carbon-black' | 'titanium-grey' | 'black-vermilion';

export interface StudioConfig {
  preset: StudioPresetId;
  caseFinish: CaseFinishId;
  exposure: number; // 0.6 .. 1.8
  colorTempK: number; // 3200 .. 7500
  focalLengthMm: FocalLengthMm;
  shadowsEnabled: boolean;
  rgbEnabled: boolean;
  sidePanelOpen: boolean;
  caseOpacity: number; // 0.15 .. 1.0 (X-ray)
  explodeAmount: number; // 0 .. 1
  qualityTier: QualityTier;
  viewMode: ViewMode;
  cameraLocked: boolean;
  showMatePoints: boolean;
  showPowerCables: boolean;
  cableStyle: CableStyleId;
  caseId: CaseId;
  spineSlotMode: SpineSlotMode;
  /** Procedural-hardware finish overrides per category (real GLB parts keep their native materials) */
  partFinishes: Partial<Record<PartCategory, PartFinishId>>;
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

export interface CaseSpecSummary {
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

export type SocketId =
  | 'socket_mobo_itx'
  | 'socket_ram_ddr5'
  | 'socket_psu_sfx'
  | 'socket_gpu_pcie'
  | 'socket_cooler_cpu'
  | 'socket_fan_top_1'
  | 'socket_fan_front_1'
  | 'socket_fan_rear_1'
  | 'socket_fan_rear_2';

export type PartCategory =
  | 'mobo'
  | 'ram'
  | 'gpu'
  | 'psu'
  | 'cooler'
  | 'fan_top'
  | 'fan_rear';

export interface GlbMountTransform {
  /** Local offset inside the socket in Three.js meters (added after plug solving) */
  position?: [number, number, number];
  /**
   * Part's own plug connector coordinate in its native GLB space (meters).
   * When set, StudioEngine solves the exact offset so this plug lands directly on the
   * parent socket's mating point (0,0,0).
   */
  plugLocal?: [number, number, number];
  /** Bake Y-mirror + winding fix for GPUs exported with inverted vertical chirality */
  mirrorHorizontalGpuY?: boolean;
  /** Orthonormal rotation basis columns [localXInWorld, localYInWorld, localZInWorld] */
  basis: [
    [number, number, number],
    [number, number, number],
    [number, number, number],
  ];
}

export interface HardwareCatalogItem {
  id: string;
  category: PartCategory;
  name: string;
  brand: string;
  subtitle: string;
  socketId: SocketId;
  /** Real Meshopt GLB model path under /models/ (falls back to procedural when omitted) */
  glbUrl?: string;
  glbTransform?: GlbMountTransform;
  /** Optional real Meshopt GLB for AIO 240/280/360mm radiator+fans mounted in socket_fan_top_1 */
  radiatorGlbUrl?: string;
  radiatorGlbTransform?: GlbMountTransform;
  /** 'glb' = real Meshopt model, 'parametric' = procedural stand-in */
  modelTier?: 'glb' | 'parametric';
  /** 'seed' = curated studio part, 'sffwiki' = live SFFWiki DB part */
  source?: 'seed' | 'sffwiki';
  coolerStyle?: 'low-profile' | 'tower' | 'aio';
  formFactor?: string;
  tdpW?: number;
  recommendedPsuW?: number;
  wikiTitle?: string;
  wikiAliases?: string[];
  wikiUrl?: string;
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
    tdpW?: number;
    recommendedPsuW?: number;
    formFactor?: string;
    coolerStyle?: 'low-profile' | 'tower' | 'aio';
  };
  accentColor?: string;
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

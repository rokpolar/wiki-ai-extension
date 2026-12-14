import { CASE_FINISHES, LP_P8_SOCKETS, type SocketFallbackDef } from './presets';
import type {
  BuildSelection,
  CaseFinishId,
  CaseFinishSpec,
  CaseFixedPartSpec,
  CaseId,
  CaseSpecSummary,
  LedProfileSpec,
  PartCategory,
  SocketId,
  SpineModeLimits,
  SpineSlotMode,
} from './types';

/** LP-P8 spec limits from parameters.json & build.py review (single fixed envelope) */
export const LP_P8_LIMITS = {
  maxGpuLengthMm: 310,
  maxGpuSlots: 2.5,
  maxCoolerHeightMm: 137,
  psuFormFactor: 'SFX',
};

/**
 * FormD T1 envelope (Three.js meters / mm as noted). Values come from the verified T1.glb bounds;
 * everything marked "estimate" is derived geometry, not an official FormD spec.
 */
export const FORMD_T1_LIMITS = {
  /** P03 (GPU side) inner face X, mm */
  gpuSideInnerXMm: -65.7,
  /** P04 (mobo side) inner face X, mm */
  moboSideInnerXMm: 65.7,
  /** C05 spine plate front face at the 2.0-slot position, mm */
  spineFrontAt2SlotXMm: -22,
  /** 1 slot ~= 20mm of GPU thickness (RTX 5090 FE: 40mm = 2.0 slot) */
  mmPerSlot: 20,
  /** Spine travel per 1/4 slot, meters (4 quarters = 1 slot = 20mm) */
  stepMetersPerQuarterSlot: 0.005,
  defaultSpineMode: 3.0 as SpineSlotMode,
  /** estimate: Z span 335mm minus front/rear panel thickness, from the 5090 FE fit */
  maxGpuLengthMm: 325,
  /** estimate: card height available between E02 riser (Y~62) and the top panel */
  maxGpuHeightMm: 150,
  maxTopFanThicknessMm: 25,
  maxTopFanSizeMm: 120,
  /** Cooler socket / DIMM seat X at the default 3.0 spine (derived from B850-I mates), mm */
  coolerBaseXAtDefaultMm: 23.3,
  ramBaseXAtDefaultMm: 19.8,
  safetyMarginMm: 1.0,
};

export interface CaseGroupTravel {
  group: number;
  /** -1 = slides toward -X, +1 = slides toward +X when the side panels open */
  dirX: -1 | 1;
}

export interface CaseDefinition {
  id: CaseId;
  name: string;
  glbUrl: string;
  sockets: Partial<Record<SocketId, SocketFallbackDef>>;
  /** Sockets whose position is derived from the motherboard's mating points */
  derivedSockets: SocketId[];
  /** Case-level explode vectors (Three.js axes, mm) used when a node has no `userData.travel` */
  fallbackGroupTravelMm?: Record<number, [number, number, number]>;
  sidePanelGroups: CaseGroupTravel[];
  sidePanelTravelM: number;
  /** Case parts (label prefixes) that ride with the spine when the slot mode changes */
  spine?: {
    defaultMode: SpineSlotMode;
    stepMetersPerQuarterSlot: number;
    partPrefixes: string[];
  };
  cameraTarget?: [number, number, number];
  cameraInteriorTarget?: [number, number, number];
  cameraDistanceScale: number;
  defaultFinish: CaseFinishId;
  /** Official retail colorways available for this case */
  finishes: CaseFinishSpec[];
  /** Case parts whose color/material stays fixed regardless of finish selection (e.g. T1 black side mesh) */
  fixedParts: CaseFixedPartSpec[];
  defaultLed?: LedProfileSpec;
  supportedCategories: PartCategory[];
  defaultSelection: BuildSelection;
  summary: CaseSpecSummary;
}

const SQRT1_2 = Math.SQRT1_2;

/**
 * FormD T1 mount sockets (Three.js meters, 3.0-slot default). Quaternions are [x, y, z, w]:
 *  - RotZ(pi)   = [0, 0, 1, 0]            det=+1 (board front -> +X, PCIe -> +Y)
 *  - RotZ(-90)  = [0, 0, -sqrt1/2, sqrt1/2] det=+1 (GPU fans -> -X, PCIe edge -> -Y)
 *  - RotY(pi)   = [0, 1, 0, 0]            det=+1 (PSU grille -> +X)
 */
export const FORMD_T1_SOCKETS: Partial<Record<SocketId, SocketFallbackDef>> = {
  socket_mobo_itx: {
    id: 'socket_mobo_itx',
    position: [0.0153, 0.1305, -0.07],
    quaternion: [0, 0, 1, 0],
    followPartPrefix: 'C05',
    extraTravel: [0.06, 0, 0],
    spineFactor: 1,
  },
  // ram/cooler: fallback = B850-I mate points under RotZ(pi); engine re-derives them from the mobo socket
  socket_ram_ddr5: {
    id: 'socket_ram_ddr5',
    position: [0.0198, 0.12, -0.014],
    quaternion: [0, 0, 1, 0],
    followPartPrefix: 'C05',
    extraTravel: [0.085, 0, 0],
    spineFactor: 1,
  },
  socket_cooler_cpu: {
    id: 'socket_cooler_cpu',
    position: [0.0233, 0.1175, -0.067],
    quaternion: [0, 0, 1, 0],
    followPartPrefix: 'C05',
    extraTravel: [0.115, 0, 0],
    spineFactor: 1,
  },
  socket_gpu_pcie: {
    id: 'socket_gpu_pcie',
    // Seated on E02 riser at Y=68.5mm: bottom shroud clears E03/E04/R07 while leaving headroom under P01 (212mm) for 12V-2x6
    position: [-0.032, 0.0685, -0.0765],
    quaternion: [0, 0, -SQRT1_2, SQRT1_2],
    followPartPrefix: 'E02',
    extraTravel: [-0.09, 0, 0],
    spineFactor: 0,
    plugExtraOverride: [0, 0, 0],
  },
  socket_psu_sfx: {
    id: 'socket_psu_sfx',
    // X=2.0mm clears P04 side panel rails (+65.7mm) with PSU span [+2.0, +65.5]mm
    position: [0.002, 0.132, 0.085],
    quaternion: [0, 1, 0, 0],
    followPartPrefix: 'S01',
    extraTravel: [0.05, 0.04, 0.04],
    spineFactor: 0,
  },
  socket_fan_top_1: {
    id: 'socket_fan_top_1',
    position: [0, 0.036, -0.004],
    quaternion: [0, 0, 0, 1],
    followPartPrefix: 'A01',
    extraTravel: [0, -0.055, 0],
    spineFactor: 0,
    dualFanOffsetZ: 0.064,
  },
};

/**
 * Official FormD T1 V2.1 DB spec spine envelope per slot mode (matching backend sffwiki_seed.json 1:1).
 */
const OFFICIAL_T1_SPECS: Record<
  SpineSlotMode,
  { coolerMm: number; gpuMm: number; ramMm: number }
> = {
  2.0: { coolerMm: 73, gpuMm: 40, ramMm: 62 },
  2.25: { coolerMm: 68, gpuMm: 45, ramMm: 57 },
  2.5: { coolerMm: 63, gpuMm: 50, ramMm: 52 },
  2.75: { coolerMm: 58, gpuMm: 55, ramMm: 47 },
  3.0: { coolerMm: 53, gpuMm: 60, ramMm: 44 },
  3.25: { coolerMm: 48, gpuMm: 65, ramMm: 42 },
};

export const SPINE_MODES: SpineModeLimits[] = ([2.0, 2.25, 2.5, 2.75, 3.0, 3.25] as SpineSlotMode[]).map(
  (mode) => {
    const L = FORMD_T1_LIMITS;
    const spec = OFFICIAL_T1_SPECS[mode];
    const deltaMm = (mode - L.defaultSpineMode) * 4 * L.stepMetersPerQuarterSlot * 1000;
    return {
      mode,
      label: `${mode.toFixed(2).replace(/0$/, '')}슬롯`,
      deltaXMm: deltaMm,
      maxGpuThicknessMm: spec.gpuMm,
      maxGpuSlots: mode,
      maxCoolerHeightMm: spec.coolerMm,
      maxRamHeightMm: spec.ramMm,
    };
  }
);

export const CASE_REGISTRY: Record<CaseId, CaseDefinition> = {
  'lp-p8': {
    id: 'lp-p8',
    name: 'LAOPENG LP-P8',
    glbUrl: '/models/LP-P8.glb',
    sockets: LP_P8_SOCKETS,
    derivedSockets: ['socket_cooler_cpu', 'socket_ram_ddr5', 'socket_gpu_pcie'],
    sidePanelGroups: [{ group: 4, dirX: -1 }],
    sidePanelTravelM: 0.145,
    cameraDistanceScale: 1,
    defaultFinish: 'obsidian',
    finishes: [
      {
        id: 'obsidian',
        label: 'Anodized Black',
        swatchHex: '#252932',
        albedoHex: '#2a2f38',
        secondaryHex: '#20242b',
        railHex: '#3f4550',
        metalness: 0.76,
        roughness: 0.31,
      },
      {
        id: 'silver',
        label: 'Anodized Silver',
        swatchHex: '#c9cfd8',
        albedoHex: '#cfd5de',
        secondaryHex: '#b9c0ca',
        railHex: '#a5adb8',
        metalness: 0.84,
        roughness: 0.26,
      },
    ],
    fixedParts: [],
    defaultLed: { zone: 'power', hex: '#ff5a2a', mode: 'fixed' },
    supportedCategories: ['mobo', 'ram', 'gpu', 'psu', 'cooler', 'fan_top', 'fan_rear'],
    defaultSelection: {
      mobo: 'rog-b850i',
      ram: 'trident-z5-rgb',
      gpu: 'rtx-5090-fe',
      psu: 'sf1000',
      cooler: 'pa120-mini',
      fan_top: 'nf-a12x25-black',
      fan_rear: 'nf-a9x14-black',
    },
    summary: {
      id: 'lp-p8',
      name: 'LAOPENG LP-P8',
      glbUrl: '/models/LP-P8.glb',
      dimensionsMm: [170, 330, 262],
      maxGpuLengthMm: LP_P8_LIMITS.maxGpuLengthMm,
      maxGpuSlots: LP_P8_LIMITS.maxGpuSlots,
      maxCoolerHeightMm: LP_P8_LIMITS.maxCoolerHeightMm,
      radSupportMm: [120],
      maxRadiatorStackMm: 52,
      psuFormFactors: ['SFX'],
      supportsSpine: false,
    },
  },
  'formd-t1': {
    id: 'formd-t1',
    name: 'FormD T1 V2.1 TwoTone',
    glbUrl: '/models/T1.glb',
    sockets: FORMD_T1_SOCKETS,
    // GPU socket is fixed in the outer chamber (never derived from the mobo)
    derivedSockets: ['socket_cooler_cpu', 'socket_ram_ddr5'],
    fallbackGroupTravelMm: {
      1: [0, 0, 90],
      2: [0, 115, 0],
      3: [0, -85, 0],
      4: [-145, 0, 0],
      5: [145, 0, 0],
      6: [0, 0, -70],
    },
    sidePanelGroups: [
      { group: 4, dirX: -1 },
      { group: 5, dirX: 1 },
    ],
    sidePanelTravelM: 0.145,
    spine: {
      defaultMode: FORMD_T1_LIMITS.defaultSpineMode,
      stepMetersPerQuarterSlot: FORMD_T1_LIMITS.stepMetersPerQuarterSlot,
      // C04..C09 + R03 carry the mobo; E01 stays anchored at E02 so 2.0-slot never clips GPU backplate
      partPrefixes: ['C04', 'C05', 'C06', 'C07', 'C08', 'C09', 'R03'],
    },
    cameraTarget: [0, 0.11, 0],
    cameraInteriorTarget: [0, 0.115, -0.03],
    cameraDistanceScale: 1.22,
    defaultFinish: 'two-tone',
    finishes: [
      {
        id: 'obsidian',
        label: 'Black',
        swatchHex: '#232730',
        albedoHex: '#282d36',
        secondaryHex: '#1e2229',
        railHex: '#383e48',
        metalness: 0.78,
        roughness: 0.31,
      },
      {
        id: 'silver',
        label: 'Silver',
        swatchHex: '#cfd4dc',
        albedoHex: '#d3d8e0',
        secondaryHex: '#bcc3cd',
        railHex: '#9fa8b5',
        metalness: 0.85,
        roughness: 0.26,
      },
      {
        id: 'titanium',
        label: 'Titanium',
        swatchHex: '#7d828c',
        albedoHex: '#828791',
        secondaryHex: '#6d727c',
        railHex: '#595f6a',
        metalness: 0.83,
        roughness: 0.29,
      },
      {
        id: 'e-white',
        label: 'E-White',
        swatchHex: '#eceef2',
        albedoHex: '#e7eaef',
        secondaryHex: '#d7dce3',
        railHex: '#b7bec8',
        metalness: 0.14,
        roughness: 0.36,
      },
      {
        id: 'two-tone',
        label: 'Two-Tone (Silver/Black)',
        swatchHex: '#dfe4eb',
        albedoHex: '#dfe4eb',
        secondaryHex: '#242931',
        railHex: '#373d47',
        metalness: 0.8,
        roughness: 0.29,
        isTwoTone: true,
      },
    ],
    fixedParts: [
      {
        role: 'side_mesh',
        label: '측면 블랙 메쉬 패널 (전 색상 고정)',
        hex: '#181b20',
        materialMatch: ['T1 Perf Side', 'SFF_Case_Fixed_Mesh'],
      },
    ],
    supportedCategories: ['mobo', 'ram', 'gpu', 'psu', 'cooler', 'fan_top'],
    defaultSelection: {
      mobo: 'rog-b850i',
      ram: 'trident-z5-rgb',
      gpu: 'rtx-5090-fe',
      psu: 'sf1000',
      cooler: 'nh-l9a-am5',
      fan_top: 'nf-a12x25-black',
      fan_rear: null,
    },
    summary: {
      id: 'formd-t1',
      name: 'FormD T1 V2.1 TwoTone',
      glbUrl: '/models/T1.glb',
      dimensionsMm: [135, 335, 220],
      maxGpuLengthMm: FORMD_T1_LIMITS.maxGpuLengthMm,
      maxGpuSlots: 3.25,
      maxCoolerHeightMm: 73,
      radSupportMm: [240],
      maxRadiatorStackMm: 46,
      psuFormFactors: ['SFX', 'SFX-L'],
      supportsSpine: true,
    },
  },
};

const runtimeCaseFinishes = new Map<CaseId, CaseFinishSpec[]>();
const runtimeCaseFixedParts = new Map<CaseId, CaseFixedPartSpec[]>();

/** Apply backend-provided (Wiki/LLM-extracted) official finishes & fixed parts for a case */
export function setRuntimeCaseAppearance(
  caseId: CaseId,
  finishes?: CaseFinishSpec[] | null,
  fixedParts?: CaseFixedPartSpec[] | null
): void {
  if (finishes && finishes.length > 0) {
    runtimeCaseFinishes.set(caseId, finishes);
  }
  if (fixedParts) {
    runtimeCaseFixedParts.set(caseId, fixedParts);
  }
}

export function getCaseFinishes(id: CaseId): CaseFinishSpec[] {
  return runtimeCaseFinishes.get(id) ?? getCaseDefinition(id).finishes;
}

export function getCaseFixedParts(id: CaseId): CaseFixedPartSpec[] {
  return runtimeCaseFixedParts.get(id) ?? getCaseDefinition(id).fixedParts;
}

export function resolveCaseFinish(id: CaseId, finishId: CaseFinishId): CaseFinishSpec {
  const list = getCaseFinishes(id);
  const found = list.find((f) => f.id === finishId);
  if (found) return found;
  const fallbackPreset = CASE_FINISHES[finishId];
  if (fallbackPreset) return fallbackPreset;
  return list[0] ?? CASE_FINISHES.obsidian;
}

export function getCaseDefinition(id: CaseId): CaseDefinition {
  return CASE_REGISTRY[id] ?? CASE_REGISTRY['lp-p8'];
}

/** Spine delta in meters relative to the case's default mode (0 for cases without a spine) */
export function getSpineDeltaX(id: CaseId, mode: SpineSlotMode): number {
  const spine = getCaseDefinition(id).spine;
  if (!spine) return 0;
  return (mode - spine.defaultMode) * 4 * spine.stepMetersPerQuarterSlot;
}

/** Envelope for a case at a given spine mode. LP-P8 has no spine: one fixed envelope. */
export function getCaseSpineLimits(id: CaseId, mode: SpineSlotMode): SpineModeLimits {
  if (id === 'formd-t1') {
    return SPINE_MODES.find((m) => m.mode === mode) ?? SPINE_MODES.find((m) => m.mode === 3.0)!;
  }
  return {
    mode,
    label: 'fixed',
    deltaXMm: 0,
    maxGpuThicknessMm: LP_P8_LIMITS.maxGpuSlots * FORMD_T1_LIMITS.mmPerSlot,
    maxGpuSlots: LP_P8_LIMITS.maxGpuSlots,
    maxCoolerHeightMm: LP_P8_LIMITS.maxCoolerHeightMm,
    maxRamHeightMm: 60,
  };
}

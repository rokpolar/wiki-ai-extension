import { cases as seedCases } from '../../backend/data/sffwiki_seed.json';
import { CASE_FINISHES, LP_P8_SOCKETS, type SocketFallbackDef } from './presets';
import type {
  BuildSelection,
  CaseFinishId,
  CaseFinishSpec,
  CaseFixedPartSpec,
  CaseId,
  CaseSpecSummary,
  CaseSpineModeSpec,
  LedProfileSpec,
  PartCategory,
  SocketId,
  SpineModeLimits,
  SpineSlotMode,
} from './types';

function getSeedCase(id: CaseId) {
  const seedCase = seedCases.find((entry) => entry.id === id);
  if (!seedCase) throw new Error(`Missing Build Studio seed case: ${id}`);
  return seedCase;
}

const lpP8Seed = getSeedCase('lp-p8');
const formdT1Seed = getSeedCase('formd-t1');

/** LP-P8 spec limits from parameters.json & build.py review (single fixed envelope) */
export const LP_P8_LIMITS = {
  maxGpuLengthMm: lpP8Seed.maxGpuLengthMm,
  maxGpuSlots: lpP8Seed.maxGpuSlots,
  maxCoolerHeightMm: lpP8Seed.maxCoolerHeightMm,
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
  defaultSpineMode: formdT1Seed.defaultSpineSlot as SpineSlotMode,
  /** estimate: Z span 335mm minus front/rear panel thickness, from the 5090 FE fit */
  maxGpuLengthMm: formdT1Seed.maxGpuLengthMm,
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

// RAM clearance is a local geometry estimate. The seed/API publish GPU and CPU limits.
const T1_RAM_CLEARANCE_MM: Record<SpineSlotMode, number> = {
  2.0: 62,
  2.25: 57,
  2.5: 52,
  2.75: 47,
  3.0: 44,
  3.25: 42,
};

function toSpineModeLimits(caseId: CaseId, spec: CaseSpineModeSpec): SpineModeLimits {
  const { spineSlot: mode, ...limits } = spec;
  return {
    ...limits,
    mode,
    label: `${mode.toFixed(2).replace(/0$/, '')}슬롯`,
    deltaXMm: getSpineDeltaX(caseId, mode) * 1000,
    maxRamHeightMm: caseId === 'formd-t1' ? T1_RAM_CLEARANCE_MM[mode] : 60,
  };
}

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
    defaultFinish: lpP8Seed.defaultFinish,
    finishes: lpP8Seed.finishes,
    fixedParts: lpP8Seed.fixedParts,
    defaultLed: (lpP8Seed.defaultLed ?? undefined) as LedProfileSpec | undefined,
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
      dimensionsMm: lpP8Seed.dimensionsMm as [number, number, number],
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
    defaultFinish: formdT1Seed.defaultFinish,
    finishes: formdT1Seed.finishes,
    fixedParts: formdT1Seed.fixedParts,
    defaultLed: (formdT1Seed.defaultLed ?? undefined) as LedProfileSpec | undefined,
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
      dimensionsMm: formdT1Seed.dimensionsMm as [number, number, number],
      maxGpuLengthMm: FORMD_T1_LIMITS.maxGpuLengthMm,
      maxGpuSlots: formdT1Seed.maxGpuSlots,
      maxCoolerHeightMm: formdT1Seed.maxCoolerHeightMm,
      radSupportMm: [240],
      maxRadiatorStackMm: 46,
      psuFormFactors: ['SFX', 'SFX-L'],
      supportsSpine: true,
    },
  },
};

export const SPINE_MODES: SpineModeLimits[] = (formdT1Seed.spineModes ?? []).map(
  (spec) => toSpineModeLimits('formd-t1', { ...spec, spineSlot: spec.spineSlot as SpineSlotMode })
);

const runtimeCaseSpines = new Map<CaseId, { modes: SpineModeLimits[]; defaultMode?: SpineSlotMode }>();

export function setRuntimeCaseSpineModes(
  caseId: CaseId,
  spineModes?: readonly CaseSpineModeSpec[] | null,
  defaultMode?: SpineSlotMode | null
): void {
  if (!spineModes) {
    runtimeCaseSpines.delete(caseId);
    return;
  }
  const modes = spineModes.map((spec) => toSpineModeLimits(caseId, spec))
    .sort((a, b) => a.mode - b.mode);
  runtimeCaseSpines.set(caseId, { modes, defaultMode: defaultMode ?? undefined });
}

export function getCaseSpineModes(id: CaseId): readonly SpineModeLimits[] {
  return runtimeCaseSpines.get(id)?.modes ?? (id === 'formd-t1' ? SPINE_MODES : []);
}

export function getCaseDefaultSpineMode(id: CaseId): SpineSlotMode | undefined {
  const modes = getCaseSpineModes(id);
  const defaultMode = runtimeCaseSpines.get(id)?.defaultMode ?? getCaseDefinition(id).spine?.defaultMode;
  return modes.find((limits) => limits.mode === defaultMode)?.mode ?? modes[0]?.mode;
}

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
  } else if (finishes) {
    runtimeCaseFinishes.delete(caseId);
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
  const modes = getCaseSpineModes(id);
  const defaultMode = getCaseDefaultSpineMode(id);
  const limits = modes.find((entry) => entry.mode === mode)
    ?? modes.find((entry) => entry.mode === defaultMode);
  if (limits) return limits;
  const summary = getCaseDefinition(id).summary;
  return {
    mode,
    label: 'fixed',
    deltaXMm: 0,
    maxGpuThicknessMm: summary.maxGpuSlots * FORMD_T1_LIMITS.mmPerSlot,
    maxGpuSlots: summary.maxGpuSlots,
    maxCoolerHeightMm: summary.maxCoolerHeightMm,
    maxRamHeightMm: 60,
  };
}

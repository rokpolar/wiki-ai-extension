import { cases as seedCases } from '../../../backend/data/sffwiki_seed.json';
import type { RemoteCaseSpec } from '../../api/catalogApi';
import { CASE_IDS, SEED_CASE_IDS } from './types';
import { assetUrl } from '../core/assetUrl';
import { getCaseProfile } from './caseProfiles';
import { resolveCaseDefaultSelection } from './defaultBuildSelection';
import { CASE_FINISHES } from './presets';
import type {
  BuildSelection,
  CaseFitLimits,
  CaseFinishId,
  CaseFinishSpec,
  CaseFixedPartSpec,
  CaseId,
  CaseSpecSummary,
  CaseSpineModeSpec,
  HardwareCatalogItem,
  LedProfileSpec,
  PartCategory,
  SpineModeLimits,
  SpineSlotMode,
} from './types';

function bundledCase(id: CaseId) {
  const seedCase = seedCases.find((entry) => entry.id === id);
  if (!seedCase) throw new Error(`Missing Build Studio seed case: ${id}`);
  return seedCase;
}

type CatalogCase = RemoteCaseSpec & {
  glbUrl: string;
  supportedMotherboards: string[];
  specs?: undefined;
};
const approvedCases = new Map<CaseId, CatalogCase>();

export function getSeedCase(id: CaseId) {
  return approvedCases.get(id) ?? bundledCase(id);
}

const dan = bundledCase('dan-a4-h2o');
const m2 = bundledCase('ncase-m2-round');
const lpP8Seed = bundledCase('lp-p8');
const formdT1Seed = bundledCase('formd-t1');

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
  coolerBaseXAtDefaultMm: 21.14,
  ramBaseXAtDefaultMm: 17.64,
  safetyMarginMm: 1.0,
};

export interface CaseGroupTravel {
  group: number;
  /** -1 = slides toward -X, +1 = slides toward +X when the side panels open */
  dirX: -1 | 1;
}

export interface CaseDefinition {
  supportsPowerCables?: boolean;
  id: CaseId;
  name: string;
  glbUrl: string;
  /** Case-level explode vectors (Three.js axes, mm) used when a node has no `userData.travel` */
  fallbackGroupTravelMm?: Record<number, [number, number, number]>;
  sidePanelGroups: CaseGroupTravel[];
  liftOffShell?: boolean;
  sidePanelTravelM: number;
  /** Human-readable Korean label for the side panel toggle button (e.g. '강화유리 측판', '양측 메쉬') */
  sidePanelLabel?: string;
  /** True only when the chassis actually provides a vertical GPU riser socket */
  supportsVerticalGpu?: boolean;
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

// Socket frames are NOT listed here (Mechanical Datum Contract v2): each case GLB carries its own 6-DoF
// `socket_*` Empties and the board GLB carries the CPU / DIMM / PCIe sockets (see matingSystem.ts).

function toSpineModeLimits(caseId: CaseId, spec: CaseSpineModeSpec): SpineModeLimits {
  const { spineSlot: mode, ...limits } = spec;
  return {
    ...limits,
    mode,
    label: `${mode.toFixed(2).replace(/0$/, '')}슬롯`,
    deltaXMm: getSpineDeltaX(caseId, mode) * 1000,
    maxRamHeightMm: getCaseProfile(caseId).getRamClearanceMm(mode),
  };
}

/** The facts about a case that only matter when choosing its default parts. */
function fitFacts(
  c: ReturnType<typeof bundledCase> | CatalogCase,
): Pick<CaseSpecSummary, 'motherboards' | 'layout' | 'topFanSizesMm' | 'limits'> {
  const topFans: ReadonlyArray<number | number[]> = c.fanSupport?.top ?? [];
  return {
    motherboards: c.supportedMotherboards,
    layout: c.layout,
    topFanSizesMm: topFans.flat(),
    limits: (c.specs ?? undefined) as CaseFitLimits | undefined,
  };
}

const CASE_SIDE_PANEL_LABELS: Partial<Record<CaseId, string>> = {
  'lp-p8': '양측 패널',
  'jonsplus-z20': '강화유리 측판',
  'fractal-design-meshify-2': '강화유리 측판',
  'fractal-design-define-7': '좌측 강판',
  'fractal-design-north': '양측 패널',
  'fractal-design-north-xl': '강화유리 측판',
  'fractal-design-mood': '패브릭 쉘',
  'deepcool-ch170': '측면 메쉬',
  'fractal-design-terra': '양측 패널',
  'fractal-design-ridge': '양측 패널',
  'formd-t1': '양측 메쉬',
  'ncase-m2-round': '양측 메쉬',
  'dan-a4-h2o': '양측 메쉬',
};

function fixedCase(id: CaseId, c: ReturnType<typeof bundledCase> | CatalogCase = bundledCase(id)): CaseDefinition {
  const [wMm, dMm, hMm] = c.dimensionsMm;
  const centerY = Number(((hMm * 0.5) / 1000).toFixed(3));
  const interiorY = Number(((hMm * 0.54) / 1000).toFixed(3));
  const cameraDistanceScale = Number(Math.max(1, Math.hypot(wMm, dMm, hMm) / 455, hMm / 275).toFixed(2));
  return {
    id, name: c.name, glbUrl: c.glbUrl,
    sidePanelGroups: [{ group: 4, dirX: -1 }, { group: 5, dirX: 1 }],
    sidePanelTravelM: 0.16,
    sidePanelLabel: CASE_SIDE_PANEL_LABELS[id] ?? '양측 패널',
    supportsVerticalGpu: false,
    cameraTarget: [0, centerY, 0],
    cameraInteriorTarget: [0, interiorY, 0],
    cameraDistanceScale,
    defaultFinish: c.defaultFinish,
    finishes: c.finishes ?? [],
    fixedParts: c.fixedParts ?? [],
    supportedCategories: c.supportedCategories as PartCategory[],
    defaultSelection: c.defaultSelection,
    summary: {
      id, name: c.name, glbUrl: c.glbUrl, wikiTitle: c.wikiTitle,
      dimensionsMm: c.dimensionsMm as [number, number, number],
      maxGpuLengthMm: c.maxGpuLengthMm, maxGpuSlots: c.maxGpuSlots,
      maxGpuThicknessMm: c.maxGpuThicknessMm ?? undefined, maxCoolerHeightMm: c.maxCoolerHeightMm,
      radSupportMm: c.radSupportMm, maxRadiatorStackMm: c.maxRadiatorStackMm ?? undefined,
      psuFormFactors: c.supportedPsuFormFactors, psuInterfaces: c.supportedPsuInterfaces,
      ...fitFacts(c),
      supportsSpine: false,
    },
  };
}

export const CASE_REGISTRY: Record<CaseId, CaseDefinition> = {
  'fractal-design-terra': fixedCase('fractal-design-terra'),
  'fractal-design-ridge': fixedCase('fractal-design-ridge'),
  'jonsplus-z20': fixedCase('jonsplus-z20'),
  'fractal-design-mood': { ...fixedCase('fractal-design-mood'), supportsPowerCables: false },
  'fractal-design-meshify-2': fixedCase('fractal-design-meshify-2'),
  'fractal-design-define-7': fixedCase('fractal-design-define-7'),
  'fractal-design-north': { ...fixedCase('fractal-design-north'), supportsPowerCables: false },
  'mcprue-apollo-s-v5': {
    ...fixedCase('mcprue-apollo-s-v5'),
    sidePanelGroups: [{ group: 2, dirX: 1 }, { group: 3, dirX: -1 }],
    sidePanelLabel: '양측 타공 패널',
    supportsPowerCables: false,
  },
  'hyte-x50': { ...fixedCase('hyte-x50'), sidePanelLabel: '접합유리 측판', supportsPowerCables: false },
  'fractal-design-north-xl': fixedCase('fractal-design-north-xl'),
  'deepcool-ch170': fixedCase('deepcool-ch170'),
  'lp-p8': {
    id: 'lp-p8',
    name: 'LAOPENG LP-P8',
    glbUrl: '/models/LP-P8.glb',
    sidePanelGroups: [{ group: 4, dirX: -1 }, { group: 5, dirX: 1 }],
    sidePanelTravelM: 0.145,
    sidePanelLabel: '양측 패널',
    supportsVerticalGpu: true,
    cameraDistanceScale: 1,
    defaultFinish: lpP8Seed.defaultFinish,
    finishes: lpP8Seed.finishes,
    fixedParts: lpP8Seed.fixedParts,
    defaultLed: (lpP8Seed.defaultLed ?? undefined) as LedProfileSpec | undefined,
    supportedCategories: ['mobo', 'ram', 'gpu', 'psu', 'cooler', 'fan_top', 'fan_rear'],
    defaultSelection: lpP8Seed.defaultSelection,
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
      psuInterfaces: lpP8Seed.supportedPsuInterfaces,
      ...fitFacts(lpP8Seed),
      supportsSpine: false,
    },
  },
  'ncase-m2-round': {
    id: 'ncase-m2-round',
    name: m2.name,
    glbUrl: m2.glbUrl,
    fallbackGroupTravelMm: {
      1: [0, 0, 95], 2: [0, 105, 0], 3: [0, -85, 0],
      4: [-145, 0, 0], 5: [145, 0, 0], 6: [0, 0, -80], 8: [0, 0, 45],
    },
    sidePanelGroups: [{ group: 4, dirX: -1 }, { group: 5, dirX: 1 }],
    sidePanelTravelM: 0.145,
    sidePanelLabel: '양측 메쉬',
    supportsVerticalGpu: true,
    cameraTarget: [0, 0.133, 0],
    cameraDistanceScale: 1.1,
    defaultFinish: m2.defaultFinish,
    finishes: m2.finishes,
    fixedParts: m2.fixedParts,
    supportedCategories: m2.supportedCategories as PartCategory[],
    defaultSelection: m2.defaultSelection,
    summary: {
      id: 'ncase-m2-round',
      name: m2.name,
      glbUrl: m2.glbUrl,
      dimensionsMm: m2.dimensionsMm as [number, number, number],
      maxGpuLengthMm: m2.maxGpuLengthMm,
      maxGpuSlots: m2.maxGpuSlots,
      maxCoolerHeightMm: m2.maxCoolerHeightMm,
      radSupportMm: m2.radSupportMm,
      psuFormFactors: m2.supportedPsuFormFactors,
      psuInterfaces: m2.supportedPsuInterfaces,
      ...fitFacts(m2),
      supportsSpine: false,
    },
  },
  'dan-a4-h2o': {
    id: 'dan-a4-h2o',
    name: dan.name,
    glbUrl: dan.glbUrl,
    fallbackGroupTravelMm: {
      1: [0, 0, 95], 2: [0, 105, 0], 3: [0, -85, 0],
      4: [-145, 0, 0], 5: [145, 0, 0], 6: [0, 0, -80], 8: [0, 0, 45],
    },
    sidePanelGroups: [{ group: 4, dirX: -1 }, { group: 5, dirX: 1 }],
    sidePanelTravelM: 0.145,
    cameraTarget: [0, 0.122, 0],
    cameraDistanceScale: 1.1,
    defaultFinish: dan.defaultFinish,
    finishes: dan.finishes,
    fixedParts: dan.fixedParts,
    supportedCategories: dan.supportedCategories as PartCategory[],
    defaultSelection: dan.defaultSelection,
    summary: {
      id: 'dan-a4-h2o',
      name: dan.name,
      glbUrl: dan.glbUrl,
      dimensionsMm: dan.dimensionsMm as [number, number, number],
      maxGpuLengthMm: dan.maxGpuLengthMm,
      maxGpuSlots: dan.maxGpuSlots,
      maxCoolerHeightMm: dan.maxCoolerHeightMm,
      radSupportMm: dan.radSupportMm,
      psuFormFactors: dan.supportedPsuFormFactors,
      psuInterfaces: dan.supportedPsuInterfaces,
      ...fitFacts(dan),
      maxRadiatorStackMm: dan.maxRadiatorStackMm ?? undefined,
      supportsSpine: false,
    },
  },
  'formd-t1': {
    id: 'formd-t1',
    name: 'FormD T1 V2.1 TwoTone',
    glbUrl: '/models/T1.glb',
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
    defaultSelection: formdT1Seed.defaultSelection,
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
      psuInterfaces: formdT1Seed.supportedPsuInterfaces,
      ...fitFacts(formdT1Seed),
      supportsSpine: true,
    },
  },
};

/** Reconcile the selectable chassis with the server's active revisions. Seed profiles own
 * their special mechanics. Community models provide their own datum sockets in the GLB.
 * With `catalogParts`, slots a community case's default build leaves out are filled from them. */
export function syncApprovedCases(
  cases: readonly RemoteCaseSpec[],
  catalogParts: readonly HardwareCatalogItem[] = [],
): void {
  const retained = new Set<string>();
  for (const item of cases) {
    const { id, glbUrl, dimensionsMm } = item;
    if (!id || Object.hasOwn(Object.prototype, id) || SEED_CASE_IDS.some(key => key === id)) continue;
    if (!glbUrl || !item.finishes?.length || dimensionsMm?.length !== 3 ||
        !dimensionsMm.every(n => Number.isFinite(n) && n > 0)) continue;
    try { assetUrl(glbUrl); } catch { continue; }
    const record = { ...item, glbUrl, supportedMotherboards: item.supportedMotherboards ?? ['Mini-ITX'] };
    const def = fixedCase(id, record);
    def.supportsPowerCables = false;
    def.sidePanelGroups = [];
    def.defaultSelection = resolveCaseDefaultSelection(def, catalogParts, item.defaultSelection);
    approvedCases.set(id, record);
    CASE_REGISTRY[id] = def;
    retained.add(id);
  }
  for (const id of approvedCases.keys()) {
    if (retained.has(id)) continue;
    approvedCases.delete(id);
    runtimeCaseFinishes.delete(id);
    runtimeCaseFixedParts.delete(id);
    runtimeCaseSpines.delete(id);
    delete CASE_REGISTRY[id];
  }
  CASE_IDS.splice(0, CASE_IDS.length, ...SEED_CASE_IDS, ...approvedCases.keys());
}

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
  return Object.hasOwn(CASE_REGISTRY, id) ? CASE_REGISTRY[id] : CASE_REGISTRY['lp-p8'];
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
    maxGpuThicknessMm: summary.maxGpuThicknessMm ?? summary.maxGpuSlots * FORMD_T1_LIMITS.mmPerSlot,
    maxGpuSlots: summary.maxGpuSlots,
    maxCoolerHeightMm: summary.maxCoolerHeightMm,
    maxRamHeightMm: 60,
  };
}

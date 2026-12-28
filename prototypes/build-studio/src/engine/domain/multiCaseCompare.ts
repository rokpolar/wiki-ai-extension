import { CASE_IDS } from './types';
import { getCaseDefinition, getCaseDefaultSpineMode } from './caseRegistry';
import { resolveCaseDefaultSelection } from './defaultBuildSelection';
import { getCatalogItems } from './hardwareCatalog';
import { DEFAULT_STUDIO_CONFIG } from './presets';
import type { CaseId, BuildSelection, HardwareCatalogItem, StudioConfig } from './types';

export const compareIds: readonly CaseId[] = CASE_IDS;
export type CompareSlot = Pick<StudioConfig, 'caseId' | 'caseFinish' | 'spineSlotMode' | 'mountOptions' | 'partFinishes'> & {
  customFinish?: StudioConfig['customFinish'];
  selection: BuildSelection;
};

/** Raw non-empty `?compare=` case IDs from the URL, before live catalog registration filters them. */
export function parseRawCompare(search: string): string[] {
  return new URLSearchParams(search).get('compare')?.split(',')
    .map(id => id.trim()).filter(Boolean) ?? [];
}

/** Filters raw compare IDs against currently registered cases, capped at four (empty when fewer than two match). */
export function resolveCompareIds(rawIds: readonly string[]): CaseId[] {
  const ids = rawIds.filter((id): id is CaseId => compareIds.some(key => key === id)).slice(0, 4);
  return ids.length >= 2 ? ids : [];
}

/** The only registered case a comparison link still names, when the others are gone. */
export function survivingCompareId(rawIds: readonly string[]): CaseId | undefined {
  const ids = rawIds.filter((id): id is CaseId => compareIds.some((key) => key === id));
  return rawIds.length >= 2 && ids.length === 1 ? ids[0] : undefined;
}

/** Whether a comparison link names a case that is not registered (yet). */
export function hasUnknownCompareId(rawIds: readonly string[]): boolean {
  return rawIds.length >= 2 && rawIds.some((id) => !compareIds.some((key) => key === id));
}

export function parseCompare(search: string): CaseId[] {
  return resolveCompareIds(parseRawCompare(search));
}

export function makeSlot(
  caseId: CaseId,
  catalogParts: readonly HardwareCatalogItem[] = getCatalogItems(),
  remoteDefaultSelection?: Partial<BuildSelection> | null,
): CompareSlot {
  const def = getCaseDefinition(caseId);
  return { caseId, caseFinish: def.defaultFinish, customFinish: undefined,
    selection: resolveCaseDefaultSelection(def, catalogParts, remoteDefaultSelection),
    spineSlotMode: getCaseDefaultSpineMode(caseId) ?? 3, partFinishes: {},
    mountOptions: structuredClone(DEFAULT_STUDIO_CONFIG.mountOptions) };
}

type ServerDefaults = Partial<BuildSelection> | null;

export function addSlot(slots: CompareSlot[], cloneIndex?: number, caseId?: CaseId, remoteDefaultSelection?: ServerDefaults) {
  if (slots.length >= 4) return slots;
  if (cloneIndex !== undefined) {
    return [...slots, structuredClone(slots[cloneIndex])];
  }
  const id = caseId ?? compareIds.find(item => !slots.some(slot => slot.caseId === item)) ?? compareIds[0];
  return [...slots, makeSlot(id, undefined, remoteDefaultSelection)];
}

export function replaceSlotCase(slots: CompareSlot[], index: number, caseId: CaseId, remoteDefaultSelection?: ServerDefaults) {
  if (index < 0 || index >= slots.length) return slots;
  return slots.map((slot, i) => (i === index ? makeSlot(caseId, undefined, remoteDefaultSelection) : slot));
}

export function removeSlot(slots: CompareSlot[], index: number, minSlots = 2) {
  return slots.length <= minSlots ? slots : slots.filter((_, i) => i !== index);
}

export function dimensions(id: CaseId): [number, number, number] {
  const [w, d, h] = getCaseDefinition(id).summary.dimensionsMm!;
  // A4-H2O is stored as W/H/D. The other seed records use W/D/H.
  return id === 'dan-a4-h2o' ? [w, h, d] : [w, d, h];
}

export function compareSize(id: CaseId, baseline: CaseId) {
  const mm = dimensions(id);
  const base = dimensions(baseline);
  const liters = ([w,d,h]: number[]) => w*d*h / 1e6;
  const volume = liters(mm);
  const delta = volume - liters(base);
  return { mm, diff: mm.map((n,i) => n - base[i]), volume, delta, percent: delta / liters(base) * 100 };
}

// All coordinates in mm. +Z faces the viewer.
export function layoutCases(ids: CaseId[], gap = 90) {
  const sizes = ids.map(dimensions);
  const width = sizes.reduce((sum, [w]) => sum + w, gap * (ids.length - 1));
  const front = Math.max(...sizes.map(size => size[1])) / 2;
  let left = -width / 2;
  return sizes.map(([w,d,h]) => {
    const position = { x: left + w/2, y: 0, z: front - d/2, w, d, h };
    left += w + gap;
    return position;
  });
}

import { CASE_IDS } from './types';
import { getCaseDefinition, getCaseDefaultSpineMode } from './caseRegistry';
import { resolveCaseDefaultSelection } from './defaultBuildSelection';
import { getCatalogItems } from './hardwareCatalog';
import { DEFAULT_STUDIO_CONFIG } from './presets';
import type { CaseId, BuildSelection, StudioConfig } from './types';

export const compareIds: readonly CaseId[] = CASE_IDS;
export type CompareSlot = Pick<StudioConfig, 'caseId' | 'caseFinish' | 'spineSlotMode' | 'mountOptions' | 'partFinishes'> & {
  customFinish?: StudioConfig['customFinish'];
  selection: BuildSelection;
};

export function parseCompare(search: string): CaseId[] {
  const ids = new URLSearchParams(search).get('compare')?.split(',')
    .map(id => id.trim()).filter((id): id is CaseId => compareIds.some(key => key === id)).slice(0, 4) ?? [];
  return ids.length >= 2 ? ids : [];
}

export function makeSlot(caseId: CaseId): CompareSlot {
  const def = getCaseDefinition(caseId);
  return { caseId, caseFinish: def.defaultFinish, customFinish: undefined, selection: resolveCaseDefaultSelection(def, getCatalogItems()),
    spineSlotMode: getCaseDefaultSpineMode(caseId) ?? 3, partFinishes: {},
    mountOptions: structuredClone(DEFAULT_STUDIO_CONFIG.mountOptions) };
}

export function addSlot(slots: CompareSlot[], cloneIndex?: number, caseId?: CaseId) {
  if (slots.length >= 4) return slots;
  if (cloneIndex !== undefined) {
    return [...slots, structuredClone(slots[cloneIndex])];
  }
  const id = caseId ?? compareIds.find(item => !slots.some(slot => slot.caseId === item)) ?? compareIds[0];
  return [...slots, makeSlot(id)];
}

export function replaceSlotCase(slots: CompareSlot[], index: number, caseId: CaseId) {
  if (index < 0 || index >= slots.length) return slots;
  return slots.map((slot, i) => (i === index ? makeSlot(caseId) : slot));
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

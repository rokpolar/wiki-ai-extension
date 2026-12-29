import { ALL_PART_CATEGORIES } from './defaultBuildSelection';
import type { CaseFinishSpec, HardwareCatalogItem, PartCategory, PartFinishId } from './types';

export const PART_FINISH_ID_RE = /^[a-z0-9][a-z0-9_-]{0,47}$/;

/** Colors every system fan and CPU cooler offers without its own metadata; `default` keeps the native GLB look. */
export const UNIVERSAL_FAN_COOLER_FINISHES: readonly CaseFinishSpec[] = [
  {
    id: 'default', label: '기본', swatchHex: '#64748b', albedoHex: '#64748b', secondaryHex: '#475569',
    railHex: '#475569', metalness: 0.25, roughness: 0.48, isTwoTone: false,
  },
  {
    id: 'matte-black', label: 'Matte Black', swatchHex: '#1f232a', albedoHex: '#20242b', secondaryHex: '#1a1e24',
    railHex: '#2e343e', metalness: 0.14, roughness: 0.56, isTwoTone: false,
  },
  {
    id: 'arctic-white', label: 'Arctic White', swatchHex: '#eceff3', albedoHex: '#e8ecf1', secondaryHex: '#d5dbe3',
    railHex: '#c2c9d4', metalness: 0.1, roughness: 0.44, isTwoTone: false,
  },
  {
    id: 'anodized-silver', label: 'Silver', swatchHex: '#c6cdd7', albedoHex: '#c8cfd9', secondaryHex: '#aeb7c4',
    railHex: '#939dac', metalness: 0.82, roughness: 0.28, isTwoTone: false,
  },
];

/** No longer offered, but older saved builds still reference it. */
const LEGACY_COPPER_FINISH: CaseFinishSpec = {
  id: 'copper-edition', label: 'Copper', swatchHex: '#b8683c', albedoHex: '#b8683c', secondaryHex: '#d17c4c',
  railHex: '#d17c4c', metalness: 0.88, roughness: 0.28, isTwoTone: false,
};

const FALLBACK_FINISHES: readonly CaseFinishSpec[] = [...UNIVERSAL_FAN_COOLER_FINISHES, LEGACY_COPPER_FINISH];

/** Finishes the UI offers for a part; empty when there is nothing to choose. */
export function getPartFinishes(item: HardwareCatalogItem | null | undefined): readonly CaseFinishSpec[] {
  if (!item) return [];
  if (item.finishes && item.finishes.length >= 2) return item.finishes;
  if (item.category === 'cooler' || item.category === 'fan_top' || item.category === 'fan_rear') {
    // `default` already stands for the one finish the part ships with.
    const ownId = item.finishes?.[0]?.id;
    return ownId && ownId !== 'default'
      ? UNIVERSAL_FAN_COOLER_FINISHES.filter((finish) => finish.id !== ownId)
      : UNIVERSAL_FAN_COOLER_FINISHES;
  }
  return [];
}

export function getDefaultPartFinishId(item: HardwareCatalogItem | null | undefined): PartFinishId {
  return item?.defaultFinish ?? (item?.finishes && item.finishes.length > 0 ? item.finishes[0].id : 'default');
}

/** True when the selection means "leave the model's own materials alone". */
export function isNativePartFinish(
  item: HardwareCatalogItem | null | undefined, finishId: PartFinishId | undefined,
): boolean {
  if (!finishId || finishId === 'default') return true;
  return Boolean(item?.finishes?.length) && finishId === getDefaultPartFinishId(item);
}

/** Finish to paint onto a part, or null to keep its native materials (including for unknown ids). */
export function resolvePartFinish(
  item: HardwareCatalogItem | null | undefined, finishId: PartFinishId | undefined,
): CaseFinishSpec | null {
  if (isNativePartFinish(item, finishId)) return null;
  const matches = (finish: CaseFinishSpec) => finish.id === finishId;
  return getPartFinishes(item).find(matches) ?? FALLBACK_FINISHES.find(matches) ?? null;
}

/** Keeps known categories with well-formed finish ids. Only own keys are read, so prototype keys never match. */
export function sanitizePartFinishes(raw: unknown): Partial<Record<PartCategory, PartFinishId>> {
  const out: Partial<Record<PartCategory, PartFinishId>> = {};
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return out;
  for (const category of ALL_PART_CATEGORIES) {
    if (!Object.hasOwn(raw, category)) continue;
    const finishId = (raw as Record<string, unknown>)[category];
    if (typeof finishId === 'string' && PART_FINISH_ID_RE.test(finishId)) out[category] = finishId;
  }
  return out;
}

import type { BuildSelection, CaseSpecSummary, HardwareCatalogItem, PartCategory } from './types';

const CORE_SLOTS = ['mobo', 'ram', 'psu', 'gpu', 'cooler'] as const;
type CoreSlot = typeof CORE_SLOTS[number];

export interface DefaultSelectionCase {
  defaultSelection: Partial<BuildSelection>;
  supportedCategories: readonly PartCategory[];
  summary: CaseSpecSummary;
}

/** Same preference order as `case_derivation.py`, which derives these defaults on the server. */
const PREFERRED = {
  mobo: ['atx-x870e', 'matx-b850m', 'rog-b850i'],
  ram: ['trident-z5-rgb', 'tcreate-expert-black', 'tcreate-expert-white', 'trident-z5-royal-silver'],
  psu: ['sf1000', 'seasonic-focus-gx-1000', 'seasonic-focus-gx-850', 'seasonic-focus-gx-750',
    'enhance-enp-7660l', 'tfx-500w', 'loki-1000-sfxl'],
  gpu: ['rtx-5090-fe', 'msi-rtx-5080-inspire-3x-oc', 'proart-4080s', 'msi-rtx-5060-ventus-2x-oc',
    'sapphire-rx-9060-xt-pulse-oc', 'emtek-rtx-3050-storm-x-nano', 'rtx-4000-sff-ada', 'radeon-pro-w7500',
    'gainward-rtx-5070-ti-phoenix-s', 'sapphire-rx-9070-xt-pulse', 'rog-astral-5090'],
  tower: ['pa120-mini', 'nh-u12a-chromax-black', 'nh-d12l', 'axp90-x47-cu', 'nh-l12s', 'axp120-x67',
    'is-55-black', 'axp90-x53-black', 'nh-l9a-am5'],
  compact: ['axp90-x47-cu', 'nh-l9a-am5', 'axp90-x53-black', 'is-55-black', 'axp120-x67', 'nh-l12s',
    'pa120-mini', 'nh-u12a-chromax-black'],
  aio: ['cm-atmos-240', 'cm-atmos-240-white', 'krakencore240'],
  fan: ['nf-a12x25-brown', 'nf-a14x25', 'nf-a12x15-slim', 'phanteks-t30'],
} as const;
const BOARD_ORDER = ['ATX', 'Micro-ATX', 'Mini-DTX', 'Mini-ITX'];

const formFactorOf = (item?: HardwareCatalogItem) => item?.formFactor ?? item?.specs.formFactor;
const isAio = (item?: HardwareCatalogItem) => (item?.coolerStyle ?? item?.specs.coolerStyle) === 'aio';
const isFanSlot = (slot: PartCategory) => slot === 'fan_top' || slot === 'fan_rear';
const rank = (order: readonly string[], value = '') => {
  const index = order.indexOf(value);
  return index < 0 ? order.length : index;
};

/** Whether `id` is a currently selectable (3D-modelled) part of `category` in `catalog`. */
export function isRestorablePart(
  catalog: readonly HardwareCatalogItem[],
  category: PartCategory,
  id: string,
): boolean {
  return catalog.some(
    (item) =>
      item.id === id &&
      (isFanSlot(category) ? isFanSlot(item.category) : item.category === category) &&
      (Boolean(item.glbUrl) || category === 'fan_rear'),
  );
}

/** First by `keys` in turn (lower wins), then by id so the outcome never depends on catalog order. */
function best(
  items: readonly HardwareCatalogItem[],
  ...keys: Array<(item: HardwareCatalogItem) => number>
): HardwareCatalogItem | undefined {
  return [...items].sort((a, b) => {
    for (const key of keys) if (key(a) !== key(b)) return key(a) - key(b);
    return a.id < b.id ? -1 : 1;
  })[0];
}

type Chosen = Partial<Record<CoreSlot, HardwareCatalogItem>>;

function pickCore(
  slot: CoreSlot,
  summary: CaseSpecSummary,
  items: readonly HardwareCatalogItem[],
  chosen: Chosen,
): HardwareCatalogItem | undefined {
  const { mobo, psu, gpu } = chosen;
  const extra = summary.limits ?? {};
  const byPreference = (order: readonly string[]) => (item: HardwareCatalogItem) => rank(order, item.id);
  switch (slot) {
    case 'mobo': {
      const boards = summary.motherboards ?? ['Mini-ITX'];
      return best(items.filter((p) => !formFactorOf(p) || boards.includes(formFactorOf(p)!)),
        (p) => rank(BOARD_ORDER, formFactorOf(p)), byPreference(PREFERRED.mobo));
    }
    case 'ram':
      return mobo && best(items, byPreference(PREFERRED.ram));
    case 'psu': {
      const order = formFactorOf(mobo) === 'ATX'
        ? ['ATX', 'SFX', 'Flex ATX', 'TFX', 'SFX-L'] : ['SFX', 'ATX', 'Flex ATX', 'TFX', 'SFX-L'];
      const fitting = items.filter((p) => {
        const ff = formFactorOf(p);
        return (!summary.psuInterfaces?.length || !p.mountInterface || summary.psuInterfaces.includes(p.mountInterface))
          && (!summary.psuFormFactors.length || !ff || summary.psuFormFactors.includes(ff))
          && !(ff === 'ATX' && (p.specs.lengthMm ?? 0) > (extra.maxAtxPsuLengthMm ?? Infinity));
      });
      // A card that is already chosen needs its power, and the length an ATX unit may take from it.
      const power = gpu?.recommendedPsuW ?? gpu?.specs.recommendedPsuW ?? 0;
      const tooLong = (gpu?.specs.lengthMm ?? 0) > (extra.maxGpuLengthWithAtxMm ?? Infinity);
      const forCard = fitting.filter((p) => (p.specs.wattage ?? power) >= power
        && !(tooLong && formFactorOf(p) === 'ATX'));
      return best(forCard.length ? forCard : fitting, (p) => rank(order, formFactorOf(p)), byPreference(PREFERRED.psu), (p) => -(p.specs.wattage ?? 0));
    }
    case 'gpu': {
      const atxLimit = formFactorOf(psu) === 'ATX' ? extra.maxGpuLengthWithAtxMm : undefined;
      const maxLength = (atxLimit ?? summary.maxGpuLengthMm)
        || Math.max(0, ...(summary.dimensionsMm ?? [])) - 10;
      const watts = psu?.specs.wattage;
      const coolerHeight = chosen.cooler?.specs.heightMm ?? 0;
      return best(items.filter(({ specs, recommendedPsuW }) => {
        const penalty = (specs.widthMm ?? 0) >= (extra.tallGpuThresholdMm ?? Infinity) ? extra.tallGpuPenaltyMm ?? 0 : 0;
        const maxThickness = Math.min(summary.maxGpuThicknessMm ?? Infinity,
          (extra.combinedCoolerGpuMm ?? Infinity) - coolerHeight - penalty);
        return !(maxLength > 0 && (specs.lengthMm ?? 0) > maxLength)
          && !(summary.maxGpuSlots > 0 && (specs.slots ?? 0) > summary.maxGpuSlots)
          && (specs.heightMm ?? 0) <= maxThickness
          && (specs.widthMm ?? 0) <= (extra.maxGpuHeightMm ?? Infinity)
          && !(watts && (recommendedPsuW ?? specs.recommendedPsuW ?? 0) > watts);
      }), byPreference(PREFERRED.gpu), (p) => p.specs.lengthMm ?? 999);
    }
    case 'cooler': {
      if (!mobo) return undefined;
      const shared = extra.combinedCoolerGpuMm != null && gpu?.specs.heightMm
        ? extra.combinedCoolerGpuMm - gpu.specs.heightMm : Infinity;
      const maxHeight = Math.min(summary.maxCoolerHeightMm || Infinity, shared);
      const known = Number.isFinite(maxHeight);
      const width = summary.dimensionsMm?.[0] ?? Infinity;
      const compact = !known && (summary.layout === 'sandwich' || width < 155);
      const atx = formFactorOf(mobo) === 'ATX';
      const air = best(items.filter((p) => !isAio(p) && (!known || (p.specs.heightMm ?? Infinity) <= maxHeight)),
        // Tall ATX towers get the larger air cooler first.
        (p) => (atx && !compact && p.id === 'nh-u12a-chromax-black' ? -1 : 0),
        byPreference(compact ? PREFERRED.compact : PREFERRED.tower));
      if (air || !summary.radSupportMm?.length) return air;
      return best(items.filter((p) => isAio(p) && p.radiatorGlbUrl
        && (p.specs.heightMm ?? 0) <= maxHeight
        && summary.radSupportMm!.includes(Math.round(p.specs.radiatorSizeMm ?? 0))
        && (p.specs.radiatorThicknessMm ?? 27) + (p.specs.fanThicknessMm ?? 25) <= (summary.maxRadiatorStackMm ?? Infinity)),
      byPreference(PREFERRED.aio));
    }
  }
}

function pickTopFan(summary: CaseSpecSummary, items: readonly HardwareCatalogItem[]): HardwareCatalogItem | undefined {
  // Without a stated size the slots are the usual 120 mm ones.
  const sizes = summary.topFanSizesMm?.length ? summary.topFanSizesMm : [120];
  return best(items.filter((p) => sizes.includes(Math.round(p.specs.fanSizeMm ?? p.specs.widthMm ?? 120))),
    (p) => rank(PREFERRED.fan, p.id));
}

export const ALL_PART_CATEGORIES: readonly PartCategory[] = [
  'mobo', 'ram', 'gpu', 'psu', 'cooler', 'fan_top', 'fan_rear',
];

/**
 * Reconciles a selection against live catalog defaults for `caseDef`, updating ONLY slots that
 * are still untouched initial defaults. User-edited slots (including explicit `null`) and
 * saved-build selections are preserved verbatim.
 */
export function reconcileUntouchedDefaultSelection(
  current: BuildSelection,
  untouchedSlots: ReadonlySet<PartCategory>,
  caseDef: DefaultSelectionCase,
  catalogParts: readonly HardwareCatalogItem[],
  remoteDefaultSelection?: Partial<BuildSelection> | null,
): BuildSelection {
  if (untouchedSlots.size === 0 || catalogParts.length === 0) return current;
  const serverDefaults = resolveCaseDefaultSelection(caseDef, catalogParts, remoteDefaultSelection);
  let changed = false;
  const next: BuildSelection = { ...current };
  for (const slot of ALL_PART_CATEGORIES) {
    if (!untouchedSlots.has(slot)) continue;
    if (next[slot] !== serverDefaults[slot]) {
      next[slot] = serverDefaults[slot];
      changed = true;
    }
  }
  return changed ? next : current;
}

/**
 * The build a case opens with. Curated parts stay as long as they can be shown (the server's choice first, then
 * the bundled one), and every other core slot gets a modelled part that fits.
 * A slot the server sends as `null` stays empty: it knows the sockets of the current model and fills every slot it
 * has a fitting part for. Only slots it leaves out are filled here.
 * An empty catalog says nothing about availability, so the curated parts are then returned as they are.
 */
export function resolveCaseDefaultSelection(
  caseDef: DefaultSelectionCase,
  catalogParts: readonly HardwareCatalogItem[],
  remoteDefaultSelection?: Partial<BuildSelection> | null,
): BuildSelection {
  const selection: BuildSelection = {
    mobo: null, ram: null, gpu: null, psu: null, cooler: null, fan_top: null, fan_rear: null,
  };
  const isCleared = (slot: PartCategory) => remoteDefaultSelection?.[slot] === null;
  for (const slot of Object.keys(selection) as PartCategory[]) {
    if (isCleared(slot)) continue;
    const curated = [remoteDefaultSelection?.[slot], caseDef.defaultSelection[slot]];
    selection[slot] = curated.find((id) => id && (!catalogParts.length || isRestorablePart(catalogParts, slot, id))) ?? null;
  }
  if (!catalogParts.length) return selection;

  const hadCore = CORE_SLOTS.some((slot) => selection[slot]);
  const modeled = catalogParts.filter((item) => item.glbUrl);
  const chosen: Chosen = {};
  for (const slot of CORE_SLOTS) chosen[slot] = modeled.find((item) => item.id === selection[slot]);
  for (const slot of CORE_SLOTS) {
    if (chosen[slot] || isCleared(slot) || !caseDef.supportedCategories.includes(slot)) continue;
    chosen[slot] = pickCore(slot, caseDef.summary, modeled.filter((item) => item.category === slot), chosen);
    selection[slot] = chosen[slot]?.id ?? null;
  }
  if (!hadCore && !selection.fan_top && !isCleared('fan_top') && !isAio(chosen.cooler) && caseDef.supportedCategories.includes('fan_top')) {
    selection.fan_top = pickTopFan(caseDef.summary, modeled.filter((item) => item.category === 'fan_top'))?.id ?? null;
  }
  return selection;
}

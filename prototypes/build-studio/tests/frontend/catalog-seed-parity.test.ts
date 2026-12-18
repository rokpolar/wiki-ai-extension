import { describe, expect, it } from 'vitest';
import { cases as seedCases, parts as seedParts } from '../../backend/data/sffwiki_seed.json';
import { DEFAULT_BUILD_SELECTION } from '../../src/engine/domain/presets';
import { CASE_REGISTRY } from '../../src/engine/domain/caseRegistry';
import { HARDWARE_CATALOG, getCatalogItems, getItemsByCategory, setRuntimeCatalog } from '../../src/engine/domain/hardwareCatalog';
import { DEV_PARTS, installDevParts, restoreCatalog } from './fixtures_dev_parts';

const REMOVED_DEV_IDS = [
  'asrock-b850i', 'msi-b650i-edge', 'gigabyte-b850i-aorus', 'ripjaws-s5-lp', 'vengeance-ddr5-white',
  'rtx-5080-fe', 'inno3d-5070ti-x3', 'custom-5080-320', 'sf850', 'sf750-silver',
  'phanteks-glacier-240', 'arctic-lf3-240', 'ek-nucleus-120', 'nf-a12x25-black', 'nf-a9x14-black', 'dual-nf-a9x25',
];

describe('fallback catalog === sffwiki_seed.json (SSOT)', () => {
  it('registers all 13 chassis with their seed finishes and defaults', () => {
    expect(seedCases).toHaveLength(13);
    expect(Object.keys(CASE_REGISTRY).sort()).toEqual(seedCases.map(c => c.id).sort());
    for (const def of Object.values(CASE_REGISTRY)) {
      const seed = seedCases.find(c => c.id === def.id)!;
      expect(def.finishes.map(f => f.id)).toContain(seed.defaultFinish);
      expect(def.defaultSelection).toEqual(seed.defaultSelection);
    }
  });

  it('has exactly the seed parts: 38 commercial + 3 generic, 0 dev parts', () => {
    expect(HARDWARE_CATALOG.map((p) => p.id)).toEqual(seedParts.map((p) => p.id));
    expect(HARDWARE_CATALOG.filter((p) => p.isGeneric).map((p) => p.id).sort())
      .toEqual(['atx-x870e', 'matx-b850m', 'tfx-500w']);
    expect(HARDWARE_CATALOG.filter((p) => !p.isGeneric)).toHaveLength(38);
    expect(HARDWARE_CATALOG.filter((p) => !p.isGeneric).every((p) => p.wikiTitle && p.glbUrl)).toBe(true);
    for (const id of REMOVED_DEV_IDS) expect(HARDWARE_CATALOG.some((p) => p.id === id), id).toBe(false);
    expect(HARDWARE_CATALOG.some((p) => p.modelTier === 'parametric')).toBe(false);
  });

  it.each(seedParts.map((p) => [p.id, p] as const))('%s mirrors every seed field', (_id, seed) => {
    const item = HARDWARE_CATALOG.find((p) => p.id === seed.id)!;
    for (const key of ['category', 'brand', 'name', 'subtitle', 'socketId', 'glbUrl', 'radiatorGlbUrl', 'modelTier',
      'mountInterface', 'wikiTitle', 'wikiAliases', 'isGeneric', 'accentColor', 'defaultLed', 'specs'] as const) {
      expect((item as Record<string, unknown>)[key], key).toEqual((seed as Record<string, unknown>)[key]);
    }
    expect(item.formFactor).toBe((seed.specs as { formFactor?: string }).formFactor);
    expect(item.wikiUrl ?? undefined).toBe((seed as { wikiUrl?: string }).wikiUrl);
    if (seed.isGeneric) expect(seed.wikiTitle ?? null).toBeNull();
  });

  it('keeps every case default and the global preset selectable (fan_rear may be empty)', () => {
    const selections = [DEFAULT_BUILD_SELECTION, ...Object.values(CASE_REGISTRY).map((c) => c.defaultSelection)];
    for (const selection of selections) {
      for (const [category, id] of Object.entries(selection)) {
        if (id) expect(HARDWARE_CATALOG.some((p) => p.id === id && p.category === category), `${category}:${id}`).toBe(true);
      }
    }
    expect(DEFAULT_BUILD_SELECTION.fan_rear).toBeNull();
    expect(getItemsByCategory('fan_rear')).toEqual([]);
  });

  it('test fixtures inject dev parts only temporarily', () => {
    installDevParts();
    expect(getCatalogItems()).toHaveLength(HARDWARE_CATALOG.length + DEV_PARTS.length);
    restoreCatalog();
    expect(getCatalogItems()).toBe(HARDWARE_CATALOG);
    setRuntimeCatalog([]);
    expect(getCatalogItems()).toBe(HARDWARE_CATALOG);
  });
});

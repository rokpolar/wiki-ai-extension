import { afterEach, expect, it } from 'vitest';
import type { RemoteCaseSpec } from '../../src/api/catalogApi';
import { CASE_REGISTRY, getCaseDefinition, getCaseFinishes, getSeedCase, syncApprovedCases } from '../../src/engine/domain/caseRegistry';
import { compareIds } from '../../src/engine/domain/multiCaseCompare';
import { evaluateCompatibility, HARDWARE_CATALOG } from '../../src/engine/domain/hardwareCatalog';
import {
  ALL_PART_CATEGORIES, reconcileUntouchedDefaultSelection, resolveCaseDefaultSelection,
} from '../../src/engine/domain/defaultBuildSelection';
import { makeSlot } from '../../src/engine/domain/multiCaseCompare';
import { parseInitialStateFromUrl } from '../../src/utils/studioConfig';
import { resolveStudioQuery } from '../../src/utils/filterDeepLink';
import type { BuildSelection } from '../../src/engine/domain/types';
import { mountBuild } from './datum-scene';

const id = 'new-chassis';
const base = getCaseDefinition('mcprue-apollo-s-v5');
const remote: RemoteCaseSpec = {
  id, name: 'New Chassis', brand: 'New', subtitle: 'Community', layout: 'direct',
  wikiTitle: 'New Chassis', dimensionsMm: [195, 392, 278], volumeL: 21.25,
  maxGpuLengthMm: 0, maxGpuSlots: 0, maxCoolerHeightMm: 0, supportedPsuFormFactors: ['SFX'],
  supportedCategories: ['mobo', 'ram', 'cooler', 'gpu', 'psu'],
  // A server that has derived no defaults, so the slots are left out rather than `null`.
  defaultSelection: {} as BuildSelection,
  glbUrl: base.glbUrl, finishes: base.finishes, defaultFinish: 'obsidian',
};

afterEach(() => syncApprovedCases([]));

it('selects an approved GLB by URL, title, or comparison without a front-end case entry', async () => {
  expect(CASE_REGISTRY[id]).toBeUndefined();
  syncApprovedCases([remote]);
  expect(getSeedCase(id).dimensionsMm).toEqual(remote.dimensionsMm);
  expect(getCaseFinishes(id)).toEqual(remote.finishes);
  const state = parseInitialStateFromUrl('?case=new-chassis&finish=silver', () => false);
  expect(state.config).toMatchObject({ caseId: id, caseFinish: 'silver' });
  expect(state.selection).toEqual({ mobo: 'rog-b850i', ram: 'trident-z5-rgb', gpu: 'rtx-5090-fe', psu: 'sf1000',
    cooler: 'pa120-mini', fan_top: null, fan_rear: null });
  expect((await resolveStudioQuery('?wiki=New+Chassis', [], [remote])).caseId).toBe(id);
  const { unmounted, byCategory } = await mountBuild(id, base.defaultSelection);
  expect(unmounted).toEqual([]);
  expect(byCategory.has('mobo')).toBe(true);
  syncApprovedCases([{ ...remote, glbUrl: '/api/studio/assets/community/updated.glb' }]);
  expect(getCaseDefinition(id).glbUrl).toContain('updated.glb');
  expect(compareIds.filter(key => key === id)).toHaveLength(1);
  syncApprovedCases([]);
  expect(compareIds).not.toContain(id);
  expect(Object.hasOwn(CASE_REGISTRY, id)).toBe(false);
});

it('keeps special case profiles and ignores untrusted assets and reserved keys', () => {
  syncApprovedCases([{ ...remote, id: base.id }, { ...remote, id: '__proto__' },
    { ...remote, glbUrl: 'https://invalid.example/model.glb' }]);
  expect(getCaseDefinition(base.id)).toBe(base);
  expect(CASE_REGISTRY[id]).toBeUndefined();
  expect(compareIds).not.toContain('__proto__');
});

const warnings = (caseId: string) => evaluateCompatibility(getCaseDefinition(caseId).defaultSelection, caseId)
  .filter(n => n.level === 'warn').map(n => n.message);

it.each([
  ['ATX', { supportedMotherboards: ['ATX'], supportedPsuFormFactors: ['ATX'], supportedPsuInterfaces: ['psu.atx.v1'] },
    { mobo: 'atx-x870e', psu: 'seasonic-focus-gx-1000', cooler: 'nh-u12a-chromax-black' }],
  ['Micro-ATX', { supportedMotherboards: ['Micro-ATX'], supportedPsuInterfaces: ['psu.sfx.v1'] },
    { mobo: 'matx-b850m', psu: 'sf1000', cooler: 'pa120-mini' }],
  ['tight Flex ATX', { supportedMotherboards: ['Mini-ITX'], supportedPsuFormFactors: ['Flex ATX'],
    supportedPsuInterfaces: ['psu.flex_atx.v1'], maxGpuLengthMm: 175, maxCoolerHeightMm: 37 },
    { mobo: 'rog-b850i', psu: 'enhance-enp-7660l', cooler: 'nh-l9a-am5', gpu: 'emtek-rtx-3050-storm-x-nano' }],
  ['radiator-only', { supportedMotherboards: ['Mini-ITX'], maxCoolerHeightMm: 53.5, radSupportMm: [240],
    supportedPsuInterfaces: ['psu.sfx.v1'] }, { cooler: 'axp90-x47-cu' }],
] as const)('fills an empty %s community case with parts that fit', (_label, fields, expected) => {
  syncApprovedCases([{ ...remote, ...fields, supportedPsuFormFactors: ['SFX'], ...fields } as unknown as RemoteCaseSpec],
    HARDWARE_CATALOG);
  const { defaultSelection } = getCaseDefinition(id);
  expect(defaultSelection).toMatchObject(expected);
  for (const slot of ['mobo', 'ram', 'gpu', 'psu', 'cooler'] as const) expect(defaultSelection[slot], slot).toBeTruthy();
  expect(warnings(id)).toEqual([]);
  expect(makeSlot(id).selection).toEqual(defaultSelection);
});

it('keeps curated parts the server leaves out and replaces only what has no model', () => {
  const def = getCaseDefinition('lp-p8');
  const nothing = {};
  expect(resolveCaseDefaultSelection(def, HARDWARE_CATALOG, nothing)).toEqual(def.defaultSelection);
  expect(resolveCaseDefaultSelection(def, HARDWARE_CATALOG, { ...nothing, cooler: 'nh-d12l' }).cooler).toBe('nh-d12l');
  expect(resolveCaseDefaultSelection(def, HARDWARE_CATALOG, { ...nothing, cooler: 'gone' }).cooler).toBe('pa120-mini');
  const withoutGpu = HARDWARE_CATALOG.map(p => p.id === 'rtx-5090-fe' ? { ...p, glbUrl: undefined } : p);
  const filled = resolveCaseDefaultSelection(def, withoutGpu);
  expect(filled).toEqual({ ...def.defaultSelection, gpu: filled.gpu });
  expect(filled.gpu).toBeTruthy();
  expect(filled.gpu).not.toBe('rtx-5090-fe');
  // An empty fan slot of a curated build is a choice; an empty case gets a fan too.
  expect(resolveCaseDefaultSelection({ ...def, defaultSelection: { ...def.defaultSelection, fan_top: null } },
    HARDWARE_CATALOG).fan_top).toBeNull();
  expect(resolveCaseDefaultSelection({ ...def, defaultSelection: nothing }, HARDWARE_CATALOG).fan_top)
    .toBe('nf-a12x25-brown');
  expect(resolveCaseDefaultSelection(def, [], nothing)).toEqual(def.defaultSelection);
});

it('leaves room for the kept cooler when it replaces a card, and falls back to an AIO', () => {
  const terra = getCaseDefinition('fractal-design-terra');
  const gpu = resolveCaseDefaultSelection(terra, HARDWARE_CATALOG.filter(p => p.id !== 'rtx-5090-fe'));
  expect(evaluateCompatibility(gpu, terra.id).filter(n => n.level === 'warn')).toEqual([]);
  const ch170 = getCaseDefinition('deepcool-ch170');
  expect(resolveCaseDefaultSelection(ch170, HARDWARE_CATALOG.filter(p => p.id !== 'sf1000')).psu).toBe('loki-1000-sfxl');
  const h2o = getCaseDefinition('dan-a4-h2o');
  const aioOnly = HARDWARE_CATALOG.filter(p => p.category !== 'cooler' || p.radiatorGlbUrl);
  const cooled = resolveCaseDefaultSelection({ ...h2o, defaultSelection: remote.defaultSelection }, aioOnly);
  expect(cooled).toMatchObject({ cooler: 'cm-atmos-240', fan_top: null });
});

it('lets the server fill a deep-linked seed case', async () => {
  const link = await resolveStudioQuery('?case=lp-p8', HARDWARE_CATALOG,
    [{ id: 'lp-p8', name: 'LP-P8', defaultSelection: { cooler: 'nh-d12l', psu: null } }]);
  expect(link.selection).toMatchObject({ cooler: 'nh-d12l', gpu: 'rtx-5090-fe', psu: null });
});

const cleared = { mobo: null, ram: null, cooler: null };
const withoutMatx = HARDWARE_CATALOG.filter(p => p.id !== 'matx-b850m');

it('never brings back parts the server cleared because the revised sockets rule them out', () => {
  // Terra revised to take Micro-ATX boards only, while the catalog has none.
  const terra = getCaseDefinition('fractal-design-terra');
  expect(terra.defaultSelection).toMatchObject({ mobo: 'rog-b850i', ram: 'trident-z5-rgb', cooler: 'axp90-x47-cu' });
  const served = { ...terra.defaultSelection, ...cleared };
  expect(resolveCaseDefaultSelection(terra, withoutMatx, served)).toEqual(served);
  expect(resolveCaseDefaultSelection(terra, [], served)).toEqual(served);
  expect(resolveCaseDefaultSelection(terra, withoutMatx, cleared)).toMatchObject({ ...cleared, psu: 'sf1000' });
  const untouched = new Set(ALL_PART_CATEGORIES);
  expect(reconcileUntouchedDefaultSelection(terra.defaultSelection, untouched, terra, withoutMatx, served)).toEqual(served);
});

it('keeps the cleared slots of a community case empty, although its profile lists Mini-ITX', () => {
  const selection = { ...getCaseDefinition('fractal-design-terra').defaultSelection, ...cleared };
  syncApprovedCases([{ ...remote, supportedMotherboards: ['Mini-ITX', 'Micro-ATX'], defaultSelection: selection }], withoutMatx);
  expect(getCaseDefinition(id).defaultSelection).toEqual(selection);
  expect(makeSlot(id, withoutMatx, selection).selection).toEqual(selection);
});

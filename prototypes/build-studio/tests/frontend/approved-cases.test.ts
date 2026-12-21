import { afterEach, expect, it } from 'vitest';
import type { RemoteCaseSpec } from '../../src/api/catalogApi';
import { CASE_REGISTRY, getCaseDefinition, getCaseFinishes, getSeedCase, syncApprovedCases } from '../../src/engine/domain/caseRegistry';
import { compareIds } from '../../src/engine/domain/multiCaseCompare';
import { parseInitialStateFromUrl } from '../../src/utils/studioConfig';
import { resolveStudioQuery } from '../../src/utils/filterDeepLink';
import { mountBuild } from './datum-scene';

const id = 'new-chassis';
const base = getCaseDefinition('mcprue-apollo-s-v5');
const remote: RemoteCaseSpec = {
  id, name: 'New Chassis', brand: 'New', subtitle: 'Community', layout: 'direct',
  wikiTitle: 'New Chassis', dimensionsMm: [195, 392, 278], volumeL: 21.25,
  maxGpuLengthMm: 0, maxGpuSlots: 0, maxCoolerHeightMm: 0, supportedPsuFormFactors: ['SFX'],
  supportedCategories: ['mobo', 'ram', 'cooler', 'gpu', 'psu'],
  defaultSelection: { mobo: null, gpu: null, cooler: null, ram: null, psu: null, fan_top: null, fan_rear: null },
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
  expect(state.selection).toEqual(remote.defaultSelection);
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

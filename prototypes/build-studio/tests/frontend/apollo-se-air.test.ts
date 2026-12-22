import { afterEach, expect, it } from 'vitest';
import { getCaseDefinition, syncApprovedCases } from '../../src/engine/domain/caseRegistry';
import { mountBuild, worldBoxMm } from './datum-scene';

const id = 'mcprue-apollo-se-air';
afterEach(() => syncApprovedCases([]));

it('mounts the SE Air inverted ITX layout with a side radiator or top fans', async () => {
  const base = getCaseDefinition('mcprue-apollo-s-v5');
  syncApprovedCases([{
    id, name: 'MCPRUE Apollo SE Air', brand: 'MCPRUE', layout: 'direct', subtitle: '15.6L',
    wikiTitle: 'MCPRUE Apollo SE Air', dimensionsMm: [171.8, 357.6, 252.7], volumeL: 15.6,
    maxGpuLengthMm: 330, maxGpuSlots: 0, maxCoolerHeightMm: 148, supportedPsuFormFactors: ['SFX', 'SFX-L'],
    supportedCategories: ['mobo', 'ram', 'gpu', 'cooler', 'psu', 'fan_top', 'fan_rear'],
    glbUrl: '/models/MCPRUE-Apollo-SE-Air.glb', finishes: base.finishes, defaultFinish: 'obsidian',
    defaultSelection: base.defaultSelection,
  }]);
  const air = await mountBuild(id, { ...base.defaultSelection, fan_top: 'nf-a12x25-brown' });
  expect(air.unmounted).toEqual([]);
  const chassis = worldBoxMm(air.caseRoot);
  expect(chassis.max.x - chassis.min.x).toBeCloseTo(171.8, 1);
  expect(chassis.max.z - chassis.min.z).toBeCloseTo(357.6, 1);
  expect(air.mounted.has('socket_fan_top_2')).toBe(true);
  expect(worldBoxMm(air.byCategory.get('gpu')!).min.y).toBeGreaterThan(worldBoxMm(air.byCategory.get('psu')!).max.y);
  const water = await mountBuild(id, { mobo: 'rog-b850i', cooler: 'cm-atmos-240' });
  expect(water.unmounted).toEqual([]);
  const rad = worldBoxMm(water.mounted.get('socket_rad_top')!);
  expect(rad.max.x).toBeLessThanOrEqual(86);
  expect(rad.min.x).toBeGreaterThan(0);
});

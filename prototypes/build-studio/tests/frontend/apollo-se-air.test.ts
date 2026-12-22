import { Raycaster, Vector3 } from 'three';
import { afterEach, expect, it } from 'vitest';
import { getCaseDefinition, syncApprovedCases } from '../../src/engine/domain/caseRegistry';
import { loadModel, mountBuild, worldBoxMm } from './datum-scene';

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

it('keeps the panel faces flush and both Type-C ports open after GLB packing', async () => {
  const model = await loadModel('/models/MCPRUE-Apollo-SE-Air.glb');
  model.updateMatrixWorld(true);
  function firstHit(x: number, y: number, z: number, dx: number, dy: number, dz: number) {
    const ray = new Raycaster(new Vector3(x, y, z).multiplyScalar(.001), new Vector3(dx, dy, dz));
    return ray.intersectObject(model, true)[0].point.clone().multiplyScalar(1000);
  }
  const top = (x: number, z: number) => firstHit(x, 270, z, 0, -1, 0).y;
  for (const z of [-174, -161, 151, 173]) {
    expect(top(0, z)).toBeCloseTo(261.7, 1);
    expect(firstHit(95, 245, z, -1, 0, 0).x).toBeCloseTo(85.9, 1);
  }
  for (const x of [-39, -20]) {
    expect(top(x, 151)).toBeCloseTo(260.28, 1);
    for (const z of [150, 152]) expect(top(x, z)).toBeCloseTo(254.55, 1);
  }
  expect(top(38, 151)).toBeCloseTo(261.61, 1);
  expect(firstHit(-12, 29, -185, 0, 0, 1).z).toBeCloseTo(-162.1, 1);
});

import { describe, expect, it } from 'vitest';
import type { CableDensity, CaseId, SpineSlotMode } from '../../src/engine/domain/types';
import { cableScene, routeLeads, triangleHits, type CableScene } from './cable-scene';

/** Exact triangle test of every finished lead (strands, housings, combs, plugs) against the real chassis meshes. */
function expectNoHits(scene: CableScene, density: CableDensity, required: string[]) {
  const { built, swaps } = routeLeads(scene, density);
  const names = built.children.map(lead => lead.name);
  expect(names).toEqual(expect.arrayContaining(required));
  for (const lead of built.children) expect(triangleHits(lead, scene.caseParts, swaps), lead.name).toEqual([]);
  return names;
}

const POWER = ['cable_atx_24pin', 'cable_gpu_12v2x6', 'cable_eps_8pin'];

describe('cables against real chassis triangles', () => {
  // Same meshes without chassis awareness do collide, so the check itself is known to bite.
  it('detects the intersection when routing ignores the chassis', async () => {
    const scene = await cableScene('formd-t1');
    const { built } = routeLeads({ ...scene, caseParts: [] }, 'essential');
    expect(built.children.flatMap(lead => triangleHits(lead, scene.caseParts))).not.toEqual([]);
  }, 30_000);

  it.each([2, 2.25, 2.5, 2.75, 3, 3.25] as SpineSlotMode[])('FormD T1, spine %s: ATX, GPU and EPS stay clear', async spine => {
    expectNoHits(await cableScene('formd-t1', { spine }), 'full', POWER);
  }, 30_000);

  it('DAN A4-H2O: GPU lead clears the spine and the riser overlaps nothing', async () => {
    expectNoHits(await cableScene('dan-a4-h2o'), 'full', ['cable_pcie_riser', ...POWER]);
  }, 30_000);

  it.each([
    ['lp-p8', { gpu: 'msi-rtx-5080-inspire-3x-oc' }], ['ncase-m2-round', { gpu: 'msi-rtx-5080-inspire-3x-oc' }],
    ['jonsplus-z20', {}], ['fractal-design-ridge', {}], ['deepcool-ch170', {}],
  ] as [CaseId, object][])('%s keeps all three power leads', async (caseId, selection) => {
    expectNoHits(await cableScene(caseId, { selection }), 'full', POWER);
  }, 30_000);

  it('Terra: keeps ATX and GPU, and omits EPS whose header sits against the rear frame', async () => {
    const names = expectNoHits(await cableScene('fractal-design-terra'), 'full', ['cable_atx_24pin', 'cable_gpu_12v2x6']);
    expect(names).not.toContain('cable_eps_8pin');
  }, 30_000);

  // The shroud of these chassis models is a closed sheet: there is no opening an ATX bundle could use.
  it.each(['fractal-design-meshify-2', 'fractal-design-define-7', 'fractal-design-north-xl'] as CaseId[])(
    '%s: omits ATX instead of piercing the PSU shroud', async caseId => {
      expect(expectNoHits(await cableScene(caseId), 'full', ['aux_fan_top_1'])).not.toContain('cable_atx_24pin');
    }, 30_000);
});

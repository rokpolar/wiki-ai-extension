import { Raycaster, Vector3 } from 'three';
import { expect, it } from 'vitest';
import { getCaseDefinition } from '../../src/engine/domain/caseRegistry';
import { parseInitialStateFromUrl } from '../../src/utils/studioConfig';
import { loadModel, mountBuild, worldBoxMm } from './datum-scene';

const id = 'mcprue-apollo-s-v5';
const apollo = getCaseDefinition(id);

it('opens the Apollo in both finishes and mounts its inverted ITX build', async () => {
  for (const finish of ['obsidian', 'silver']) {
    const { config } = parseInitialStateFromUrl('?case=' + id + '&finish=' + finish, () => false);
    expect([config.caseId, config.caseFinish]).toEqual([id, finish]);
  }
  const { byCategory, unmounted, caseRoot } = await mountBuild(id, apollo.defaultSelection);
  expect(unmounted).toEqual([]);
  for (const { group, dirX } of apollo.sidePanelGroups) {
    const panel = caseRoot.children.find(node => node.userData.part === group)!;
    expect(Math.sign(worldBoxMm(panel).min.x)).toBe(dirX);
  }
  const bounds = (part: string) => worldBoxMm(byCategory.get(part)!);
  expect(bounds('gpu').min.y).toBeGreaterThan(bounds('psu').max.y);
  expect(bounds('gpu').min.y).toBeGreaterThan(bounds('cooler').max.y);
  expect(bounds('psu').min.z).toBeGreaterThan(bounds('mobo').max.z);
});

it('aligns the S v5 shell and preserves recessed sockets in the packed mesh', async () => {
  const model = await loadModel(apollo.glbUrl);
  model.updateMatrixWorld(true);
  function hit(x: number, y: number, z: number, dx: number, dy: number, dz: number) {
    const ray = new Raycaster(new Vector3(x, y, z).multiplyScalar(.001), new Vector3(dx, dy, dz));
    return ray.intersectObject(model, true)[0].point.clone().multiplyScalar(1000);
  }
  const top = (x: number, z: number) => hit(x, 300, z, 0, -1, 0).y;
  for (const z of [-191, -170, 159, 191]) expect(top(0, z)).toBeCloseTo(292.1, 1);
  for (const sign of [-1, 1]) {
    for (const z of [-180.6, -177, 0, 156, 163, 180]) {
      expect(hit(sign * 104, 286, z, -sign, 0, 0).x).toBeCloseTo(sign * 97.5, 1);
    }
  }
  for (const z of [156.86, 159, 161.14]) expect(top(-29.5, z)).toBeCloseTo(292.1, 1);
  for (const x of [-39, -20]) {
    expect(top(x, 159)).toBeCloseTo(290.68, 1);
    for (const z of [158, 160]) expect(top(x, z)).toBeCloseTo(284.95, 1);
  }
  expect(top(38, 159)).toBeCloseTo(292.01, 1);
  expect(hit(-17, 40.5, -200, 0, 0, 1).z).toBeCloseTo(-177.1, 1);
});

import { expect, test } from 'vitest';
import * as THREE from 'three';
import { dressBundle, supportRails } from '../../src/engine/assembly/cableDressing';
import { routeCableAvoidingObstacles } from '../../src/engine/assembly/cableRouter3D';
import { cableScene, routeLeads } from './cable-scene';
import { CableCombGeometry } from '../../src/engine/assembly/cableConnectors';

const v = (x: number, y: number, z = 0) => new THREE.Vector3(x, y, z);
const bounds = new THREE.Box3(v(-.2,-.1,-.1), v(.2,.1,.1));
const lead = (y: number) => routeCableAvoidingObstacles([
  { host: 'a', position: v(-.12,y), normal: v(1,0) },
  { host: 'b', position: v(.12,y), normal: v(-1,0) },
], bounds, [], .005)!;

test('gathers parallel spans without changing the plug exits or touching the other lead', () => {
  const route = lead(0);
  const other = lead(.022);
  const clear = (a: THREE.Vector3, b: THREE.Vector3) => Math.max(a.y,b.y) < .011;
  const dressed = dressBundle(route, [], [other], clear)!;
  expect(dressed.curve.getPointAt(.5).y).toBeGreaterThan(.003);
  expect(dressed.samples.every(p => p.y < .011)).toBe(true);
  for (const t of [0, 1]) {
    expect(dressed.curve.getPointAt(t).distanceTo(route.curve.getPointAt(t))).toBeLessThan(1e-6);
    expect(dressed.curve.getTangentAt(t).dot(route.curve.getTangentAt(t))).toBeGreaterThan(.999);
  }
  expect(dressBundle(route, [], [other], () => false)).toBeUndefined();
});

test('only structural edges attract the harness', () => {
  const box = new THREE.Box3(v(-.06,.02,0), v(.06,.05,.04));
  const rails = supportRails([{key:'psu', box}], bounds);
  expect(rails).toHaveLength(4);
  expect(supportRails([{key:'fan_top', box}], bounds)).toHaveLength(0);
  expect(dressBundle(lead(0), rails, [], () => true)!.curve.getPointAt(.5).y).toBeGreaterThan(.003);
});

test('a silicone harness has no rigid combs and uses the short ATX passage', async () => {
  const scene = await cableScene('formd-t1', { selection: {gpu:'msi-rtx-5080-inspire-3x-oc'} });
  const {built} = routeLeads(scene, 'essential', 'unsleeved-silicon');
  const atx = built.getObjectByName('cable_atx_24pin')!;
  expect(atx.userData.route.curve.getLength()).toBeLessThan(.24);
  atx.traverse(node => {
    if (node instanceof THREE.Mesh) expect(node.geometry).not.toBeInstanceOf(CableCombGeometry);
  });
}, 30000);

test('parallel leads converge towards a common channel while preserving the separation of both jackets', () => {
  const other = lead(.036);
  const route = lead(0);
  const near = dressBundle(route, [], [other], () => true, true)!;
  const old = dressBundle(route, [], [other], () => true)!;
  expect(near.curve.getPointAt(.5).y).toBeGreaterThan(old.curve.getPointAt(.5).y + .005);
  expect(near.samples.every(p => p.y < .036 - other.radius - route.radius)).toBe(true);
});

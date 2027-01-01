import * as THREE from 'three';
import { expect, test } from 'vitest';
import { cableScene, routeLeads, triangleHits, type CableScene } from './cable-scene';
import { tightenRoute } from '../../src/engine/assembly/cableTension';
import { compressAtPanel } from '../../src/engine/assembly/cableContact';
import { outletFold, spanFold, storageFold } from '../../src/engine/assembly/cableStorage';
import { SAMPLE_STEP, type CableRoute } from '../../src/engine/assembly/cableRouter3D';

function expectClear(scene: CableScene, direct: THREE.Group, { built, swaps }: ReturnType<typeof routeLeads>) {
  expect(built.children.map(c => c.name)).toEqual(direct.children.map(c => c.name));
  const previous: THREE.Object3D[] = [];
  for (const lead of built.children) {
    const before = direct.getObjectByName(lead.name)!;
    for (const end of [0, 1]) {
      const host = lead.userData.route.ports[end].host;
      expect(host).toBe(before.userData.route.ports[end].host);
      // Fans and panel harnesses have several inferred frame exits, not
      // authored pins. Keep the board header and both power plugs fixed.
      if (lead.userData.inferredExit && host !== 'mobo') continue;
      const point = lead.userData.route.curve.getPointAt(end);
      expect(point.distanceTo(before.userData.route.curve.getPointAt(end)), lead.name).toBeLessThan(1e-6);
    }
    expect(triangleHits(lead, scene.caseParts, swaps), lead.name).toEqual([]);
    expect(triangleHits(lead, previous), lead.name).toEqual([]);
    previous.push(lead);
    const tie = lead.getObjectByName('cable_tie');
    if (!tie) continue;
    const strands = tie.parent!.children.filter(c => c instanceof THREE.Mesh && c.geometry instanceof THREE.TubeGeometry);
    expect(triangleHits(tie, strands), lead.name).toEqual([]);
    expect(triangleHits(tie, [...scene.context.mountedHardware.values()]), lead.name).toEqual([]);
  }
}

test('a stock ATX fold and strap clear the chassis and preserve connectors and neighbouring leads', async () => {
  const scene = await cableScene('formd-t1', { selection: { gpu: 'msi-rtx-5080-inspire-3x-oc', psu: 'sf1000' } });
  scene.context.cableStudy = false;
  const direct = routeLeads(scene, 'full');
  const base = direct.built.getObjectByName('cable_atx_24pin')!;
  const short: CableRoute = base.userData.route;
  expect(short.curve.getLength()).toBeLessThan(.16);
  expect(base.getObjectByName('cable_tie')).toBeUndefined();
  const psu = new THREE.Box3().setFromObject(scene.context.mountedHardware.get('psu')!, true);
  expect(storageFold(short, psu, scene.context.caseBox, .3, () => false)).toBeUndefined();
  expect(storageFold(short, psu, scene.context.caseBox, .1, () => true)).toBeUndefined();
  expect(outletFold(short, psu, scene.context.caseBox, .3, () => false)).toBeUndefined();
  expect(outletFold(short, psu, scene.context.caseBox, .1, () => true)).toBeUndefined();

  scene.context.cableStudy = true;
  const result = routeLeads(scene, 'full');
  const { built } = result;
  expectClear(scene, direct.built, result);
  expect(result.powerReport).toContainEqual(expect.objectContaining({ connector: 'eps8', status: 'omitted' }));
  const lead = built.getObjectByName('cable_atx_24pin')!;
  const folded = lead.userData.route as CableRoute;
  expect(lead.userData.folded).toBe(true);
  expect(built.getObjectByName('cable_gpu_12v2x6')?.userData.lengthReport)
    .toMatchObject({ targetMm: 400, status: 'matched' });
  expect(lead.getObjectByName('cable_tie')?.userData.paired).toBe(true);
  expect(folded.curve.getLength()).toBeCloseTo(.300, 2);
  for (const t of [0, 1]) {
    expect(short.curve.getPointAt(t).distanceTo(folded.curve.getPointAt(t))).toBeLessThan(1e-6);
  }
  expect(built.getObjectByName('cable_gpu_12v2x6')?.getObjectByName('cable_tie')?.userData.paired).toBe(false);
}, 40000);

test.each(['dan-a4-h2o', 'lp-p8', 'ncase-m2-round', 'fractal-design-terra', 'deepcool-ch170', 'jonsplus-z20'] as const)(
  'preserves lead coverage and the closed chassis in %s', async caseId => {
    const scene = await cableScene(caseId, { selection: { gpu: 'msi-rtx-5080-inspire-3x-oc', psu: 'sf1000' } });
    scene.context.cableStudy = false;
    const direct = routeLeads(scene, 'full');
    scene.context.cableStudy = true;
    const result = routeLeads(scene, 'full');
    const { built } = result;
    expectClear(scene, direct.built, result);
    const lead = built.getObjectByName('cable_atx_24pin')!;
    const base = direct.built.getObjectByName('cable_atx_24pin')!;
    expect(base.userData.storage).toBeUndefined();
    expect(base.userData.lengthReport).toBeUndefined();
    for (const wire of built.children.filter(c => c.userData.lengthReport)) {
      const { targetMm, routedMm, status } = wire.userData.lengthReport;
      expect(routedMm).toBe(Math.round(wire.userData.route.curve.getLength() * 1000));
      expect(targetMm).toBe(wire === lead ? 300 : 400);
      expect(status, wire.name).toBe('matched');
    }
    expect(lead.userData.folded).toBe(true);
    expect(['back', 'edge', 'serpentine', 'return', 'pocket']).toContain(lead.userData.storage);
    expect(lead.userData.route.curve.getLength()).toBeCloseTo(.300, 2);
    expect(built.getObjectByName('cable_tie')).toBeDefined();
  }, 40000);

test('panel contact only flattens the wall-facing side and rolls back a blocked change', () => {
  const curve = new THREE.CurvePath<THREE.Vector3>();
  curve.add(new THREE.LineCurve3(new THREE.Vector3(), new THREE.Vector3(.16, 0, 0)));
  const tube = new THREE.TubeGeometry(curve, 160, .004, 12, false);
  const group = new THREE.Group().add(new THREE.Mesh(tube));
  const route = { curve, samples: curve.getSpacedPoints(400), radius: .004, ports: [] } as unknown as CableRoute;
  const wall = { nearest(p: THREE.Vector3, _limit: number, out: THREE.Vector3) {
    out.copy(p).y = -.0042;
    return true;
  } };
  const old = tube.attributes.position;
  expect(compressAtPanel(group, route, wall, () => false)).toBe(0);
  expect(tube.attributes.position).toBe(old);
  expect(compressAtPanel(group, route, wall, () => true)).toBeGreaterThan(0);
  for (let i = 0; i < old.count; i++) {
    const y = tube.attributes.position.getY(i);
    if (old.getX(i) < .03 || old.getY(i) >= 0) expect(y).toBe(old.getY(i));
    if (old.getX(i) > .05 && old.getX(i) < .11 && old.getY(i) < -.0039) expect(y).toBeGreaterThan(old.getY(i));
  }
});

test.each([
  ['loki-1000-sfxl', 450, 450, 550],
  ['seasonic-focus-gx-850', 610, 700, 700],
] as const)('uses %s catalog lengths on the same chassis without moving the plugs', async (psu, atx, gpu, eps) => {
  const scene = await cableScene('jonsplus-z20', { selection: { psu, gpu: 'msi-rtx-5080-inspire-3x-oc' } });
  scene.context.cableStudy = false;
  const direct = routeLeads(scene, 'full').built;
  scene.context.cableStudy = true;
  const result = routeLeads(scene, 'full');
  const { built } = result;
  expectClear(scene, direct, result);
  const targets = { cable_atx_24pin: atx, cable_gpu_12v2x6: gpu, cable_eps_8pin: eps };
  for (const [name, targetMm] of Object.entries(targets)) {
    const wire = built.getObjectByName(name)!;
    const report = wire.userData.lengthReport;
    expect(report.targetMm).toBe(targetMm);
    expect(report.status, name).toBe('matched');
    expect(Math.abs(report.routedMm - targetMm)).toBeLessThanOrEqual(3);
  }
  if (psu === 'seasonic-focus-gx-850') {
    expect(built.getObjectByName('cable_gpu_12v2x6')!.getObjectByName('cable_tie')?.userData.paired).toBe(true);
  }
}, 40000);

test('a low-profile strip clears the T1 panel before gathering beside the 5090 FE', async () => {
  const scene = await cableScene('formd-t1', { selection: { gpu: 'rtx-5090-fe', psu: 'sf1000' } });
  scene.context.cableStudy = false;
  const direct = routeLeads(scene, 'full');
  scene.context.cableStudy = true;
  const result = routeLeads(scene, 'full');
  expectClear(scene, direct.built, result);
  expect(result.powerReport.map(r => r.status)).toEqual(['matched', 'matched', 'matched']);
  const atx = result.built.getObjectByName('cable_atx_24pin')!;
  expect(atx.getObjectByName('cable_tie')?.userData.paired).toBe(true);
  const gpu: CableRoute = result.built.getObjectByName('cable_gpu_12v2x6')!.userData.route;
  expect(gpu.radiusAt!(gpu.samples[0])).toBeCloseTo(gpu.radius);
  expect(gpu.radiusAt!(gpu.samples.at(-1)!)).toBeLessThan(gpu.radius);
}, 40_000);

test('two 8-pin GPU plugs receive separate routes without losing CPU power', async () => {
  const scene = await cableScene('jonsplus-z20', { selection: { gpu: 'sapphire-rx-9070-xt-pulse', psu: 'sf1000' } });
  scene.context.cableStudy = false;
  const direct = routeLeads(scene, 'full');
  scene.context.cableStudy = true;
  const result = routeLeads(scene, 'full');
  expectClear(scene, direct.built, result);
  expect(result.powerReport.map(r => r.connector)).toEqual(['atx24', 'pcie8', 'pcie8', 'eps8']);
  expect(result.powerReport.every(r => r.status === 'matched')).toBe(true);
  const [a, b] = result.powerReport.filter(r => r.connector === 'pcie8')
    .map(r => result.built.getObjectByName(r.name)!.userData.route as CableRoute);
  for (const end of [0, 1]) {
    expect(a.ports[end].position.distanceTo(b.ports[end].position)).toBeGreaterThan(.015);
  }
}, 40_000);

test('a nearer shared PSU socket leaves room for a full EPS lead in a vertical case', async () => {
  const scene = await cableScene('fractal-design-mood', {
    selection: { gpu: 'msi-rtx-5080-inspire-3x-oc', psu: 'sf1000' },
  });
  scene.context.cableStudy = false;
  const direct = routeLeads(scene, 'full');
  scene.context.cableStudy = true;
  const result = routeLeads(scene, 'full');
  expectClear(scene, direct.built, result);
  expect(result.powerReport).toContainEqual(expect.objectContaining({ connector: 'eps8', targetMm: 400, status: 'matched' }));
}, 40_000);

test.each([.015, .160])('fits %sm of slack in an arbitrarily rotated span with fixed takeoffs', slack => {
  const start = new THREE.Vector3(.09, -.1, .03);
  const axis = new THREE.Vector3(1, 2, -3).normalize();
  const end = start.clone().addScaledVector(axis, .23);
  const curve = new THREE.CurvePath<THREE.Vector3>();
  curve.add(new THREE.LineCurve3(start, end));
  const route: CableRoute = {
    curve, samples: curve.getSpacedPoints(Math.ceil(curve.getLength() / SAMPLE_STEP)), radius: .005,
    ports: [{ host: 'gpu', normal: axis, position: start },
      { host: 'psu', normal: axis.clone().negate(), position: end }],
  };
  const target = curve.getLength() + slack;
  expect(spanFold(route, target, () => false)).toBeUndefined();
  expect(spanFold(route, NaN, () => true)).toBeUndefined();
  const fit = spanFold(route, target, () => true)!;
  expect(Math.abs(fit.curve.getLength() - target)).toBeLessThan(.001);
  for (const t of [0, 1]) {
    expect(fit.curve.getPointAt(t).distanceTo(curve.getPointAt(t))).toBeLessThan(1e-6);
    expect(fit.curve.getTangentAt(t).dot(axis)).toBeGreaterThan(.999);
  }
});

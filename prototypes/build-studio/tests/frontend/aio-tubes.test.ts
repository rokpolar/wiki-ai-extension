import * as THREE from 'three';
import { expect, test } from 'vitest';
import { buildAioCoolantTubes, defaultAioTubeLengthMm, resolveAioTubeLengthMm } from '../../src/engine/assembly/aioBuilder';
import { collectCableObstacles, minBendRadiusOk, type CableRoute, type PowerCableSceneContext } from '../../src/engine/assembly/cableRouter3D';
import { buildProceduralPart } from '../../src/engine/assembly/proceduralHardware';
import { getCatalogItem } from '../../src/engine/domain/hardwareCatalog';
import { mountToSocket } from '../../src/engine/assembly/matingSystem';
import { mountBuild } from './datum-scene';

function check(context: PowerCableSceneContext, label: string) {
  const root = buildAioCoolantTubes(context);
  const obstacles = collectCableObstacles(context);
  const routes: CableRoute[] = root.children.filter(child => child.userData.route).map(child => child.userData.route);
  expect(routes).toHaveLength(2);
  const fittings = root.children.filter(node => node.name === 'compression_fitting');
  expect(fittings).toHaveLength(4);
  for (const fitting of fittings) for (const ring of fitting.children as THREE.Mesh<THREE.CylinderGeometry>[]) {
    expect(ring.geometry.parameters.radiusTop).toBeGreaterThanOrEqual(.0042);
    expect(ring.geometry.parameters.radiusBottom).toBeGreaterThanOrEqual(.0042);
  }
  for (const part of context.mountedHardware.values()) part.traverse(marker => {
    if (!/^(port_(tube|rad)|aio_port_(block|rad))_[12]$/.test(marker.name)) return;
    const point = context.caseRoot.worldToLocal(marker.getWorldPosition(new THREE.Vector3()));
    expect(Math.min(...fittings.map(node => node.position.distanceTo(point)))).toBeLessThan(.0005);
    expect(Math.min(...routes.flatMap(route => [0,1].map(t => route.curve.getPointAt(t).distanceTo(point))))).toBeLessThan(.0005);
  });
  let wall = Infinity, hardware = Infinity, separation = Infinity;
  const bounds = context.caseBox;
  const delta = new THREE.Vector3();
  for (const route of routes) {
    expect(route.radius).toBeGreaterThanOrEqual(.0055);
    for (const p of route.curve.getSpacedPoints(Math.ceil(route.curve.getLength() / .0002))) {
      const radius = route.radiusAt?.(p) ?? route.radius;
      delta.subVectors(p, bounds.min).min(bounds.max.clone().sub(p));
      wall = Math.min(wall, Math.min(delta.x,delta.y,delta.z) - radius);
      for (const {key,box} of obstacles) {
        if (route.ports.some(port => port.host === key && p.distanceTo(port.position) < .012)) continue;
        hardware = Math.min(hardware, box.distanceToPoint(p) - radius);
      }
    }
  }
  const profiles = routes.map(route => route.samples.map(p => ({ p, r: route.radiusAt?.(p) ?? route.radius })));
  for (const profile of profiles) {
    const reduced = profile.filter(({r})=>r<.0056);

    let travelled = 0;
    for (let i=1;i<profile.length;i++) {
      travelled += profile[i].p.distanceTo(profile[i-1].p);
      if (travelled > .020 && profile[i].r < .0056) {
        const remaining = profile.slice(i+1).reduce((sum,next,j)=>sum+next.p.distanceTo(profile[i+j].p),0);
        expect(remaining).toBeLessThanOrEqual(.020);
      }
    }
    expect(reduced.every(({p}) => Math.min(p.distanceTo(profile[0].p),p.distanceTo(profile.at(-1)!.p))<=.020)).toBe(true);
    expect(Math.max(...profile.map(point => point.r))).toBeCloseTo(.0056, 6);
    expect(Math.min(...profile.map(point => point.r))).toBeGreaterThanOrEqual(.0042);
  }
  for (const a of profiles[0]) for (const b of profiles[1]) {
    separation = Math.min(separation, a.p.distanceTo(b.p) - a.r - b.r);
  }
  console.log(label, 'hose wall/hardware/separation mm', [wall,hardware,separation].map(n => (1000*n).toFixed(2)));
  expect(Math.min(wall, hardware, separation)).toBeGreaterThan(0);
  root.updateMatrixWorld();
  let meshGap = Infinity;
  const gaps = { ram: Infinity, gpu: Infinity, psu: Infinity, wall: Infinity };
  const populated = label.startsWith('populated');
  const components = obstacles.map(({key,box}) => ({
    key, box, part: key.includes('dimm') ? 'ram' : key.includes('gpu') ? 'gpu' : key.includes('psu') ? 'psu' : undefined,
  } as const));
  root.traverse(node => {
    if (!(node instanceof THREE.Mesh)) return;
    const positions = node.geometry.getAttribute('position');
    if (node.userData.route) {
      const route: CableRoute = node.userData.route;
      const vertex = new THREE.Vector3();
      let radiusError = 0;
      for (let i = 0; i < route.samples.length; i++) {
        const center = route.samples[i];
        const expected = route.radiusAt?.(center) ?? route.radius;
        for (let j = 0; j < 16; j++) {
          vertex.fromBufferAttribute(positions, i * 17 + j);
          radiusError = Math.max(radiusError, Math.abs(vertex.distanceTo(center) - expected));
        }
      }
      expect(radiusError).toBeLessThan(.00001);
    }
    const p = new THREE.Vector3();
    for (let i = 0; i < positions.count; i++) {
      p.fromBufferAttribute(positions, i).applyMatrix4(node.matrixWorld);
      gaps.wall = Math.min(gaps.wall, p.x - bounds.min.x, p.y - bounds.min.y, p.z - bounds.min.z,
        bounds.max.x - p.x, bounds.max.y - p.y, bounds.max.z - p.z);
      for (const {key,box,part} of components) {
        if (part && populated) gaps[part] = Math.min(gaps[part], box.distanceToPoint(p));
        if (routes.some(route => route.ports.some(port => port.host === key && p.distanceTo(port.position) < .012))) continue;
        meshGap = Math.min(meshGap,box.distanceToPoint(p));
      }
    }
  });
  expect(Math.min(meshGap,gaps.wall)).toBeGreaterThan(0);
  if (label.startsWith('populated')) {
    expect(Object.values(gaps).every(gap => Number.isFinite(gap) && gap > 0)).toBe(true);
    console.log(label, 'min component mm', (1000*meshGap).toFixed(3),
      'min hose diameter mm',Math.min(...profiles.flat().map(({r})=>r))*2000);
    console.log(label, 'vertices RAM/GPU/PSU/wall mm', Object.values(gaps).map(gap => (gap * 1000).toFixed(3)));
  }
}

const cases = ['lp-p8','formd-t1','ncase-m2-round','dan-a4-h2o'] as const;
for (const cooler of ['cm-atmos-240','cm-atmos-240-white','procedural']) {
  test.each(cases)(cooler + ' in %s', async caseId => {
    const procedural = cooler === 'procedural';
    const id = procedural ? 'cm-atmos-240' : cooler;
    const build = await mountBuild(caseId, {
      mobo: 'rog-b850i', cooler: id, gpu: 'msi-rtx-5080-inspire-3x-oc',
      ram: procedural ? 'tcreate-expert-black' : null,
      psu: caseId === 'formd-t1' ? 'sf1000' : null,
    });
    if (procedural) {
      for (const [key,part] of build.mounted) {
        if (part !== build.byCategory.get('cooler') && !key.startsWith('socket_rad')) continue;
        const group = buildProceduralPart(key.startsWith('socket_rad') ? 'aio_radiator' : 'cooler', getCatalogItem(id)!, false);
        const anchor = part.parent!;
        part.removeFromParent();
        mountToSocket(anchor, group);
        build.mounted.set(key, group);
      }
    }
    check({ ...build, mountedHardware: build.mounted }, caseId + ' ' + cooler);
  }, 30000);
}

for (const cooler of ['cm-atmos-240', 'cm-atmos-240-white']) {
  test.each(cases)('populated ' + cooler + ' in %s', async caseId => {
    const build = await mountBuild(caseId, {
      mobo: 'rog-b850i', ram: 'trident-z5-rgb', psu: 'sf1000', cooler, gpu: 'msi-rtx-5080-inspire-3x-oc',
    });
    expect(build.unmounted).toEqual([]);
    const rad = build.mounted.get('socket_rad_top')!;
    const mount = rad.position.clone();
    const context = { ...build, mountedHardware: build.mounted };
    check(context, 'populated ' + caseId + ' ' + cooler);
    expect(rad.position.y).toBeCloseTo(mount.y, 8);
    expect(rad.position.distanceTo(mount)).toBeLessThan(1e-8);
    if (cooler === 'cm-atmos-240') {
      const settled = rad.matrix.clone();
      expect(buildAioCoolantTubes(context).children.filter(node => node.userData.route)).toHaveLength(2);
      expect(rad.matrix.equals(settled)).toBe(true);
    }
  }, 30000);
}

test('rotated community assembly with reversed radiator numbering', () => {
  const caseRoot = new THREE.Group();
  caseRoot.position.set(1,2,3);
  caseRoot.rotation.set(.3,.8,.1);
  const mountedHardware = new Map<string, THREE.Object3D>();
  for (const sign of [-1,1]) {
    const body = new THREE.Mesh(new THREE.BoxGeometry(.04,.08,.02));
    body.position.set(.01,0,.1*sign);
    body.rotation.y = sign === 1 ? Math.PI : 0;
    body.rotation.z = .3;
    for (const index of [1,2]) {
      const marker = new THREE.Object3D();
      marker.name = (sign < 0 ? 'port_tube_' : 'port_rad_') + index;
      marker.position.set(0,(index-1.5)*.032*sign,.01);
      body.add(marker);
    }
    caseRoot.add(body);
    mountedHardware.set(String(sign),body);
  }
  for (const sign of [-1, 1]) {
    const obstacle = new THREE.Mesh(new THREE.BoxGeometry(.04,.07,.07));
    obstacle.position.set(.08 * sign, .02, -.025);
    caseRoot.add(obstacle);
    mountedHardware.set(sign > 0 ? 'psu' : 'gpu', obstacle);
  }
  const ram = new THREE.Mesh(new THREE.BoxGeometry(.04,.09,.02));
  caseRoot.add(ram);
  mountedHardware.set('ram',ram);
  const caseBox = new THREE.Box3(new THREE.Vector3(-.12,-.12,-.15),new THREE.Vector3(.12,.12,.15));
  check({ caseRoot, mountedHardware, caseBox }, 'custom');
});

test('a solid partition across the cavity prevents both hoses', () => {
  const caseRoot = new THREE.Group();
  const caseBox = new THREE.Box3(new THREE.Vector3(-.05,-.05,-.1), new THREE.Vector3(.05,.05,.1));
  const mountedHardware = new Map<string, THREE.Object3D>();
  for (const sign of [-1,1]) {
    const group = new THREE.Group();
    for (const index of [1,2]) {
      const port = new THREE.Object3D();
      port.name = (sign < 0 ? 'port_tube_' : 'port_rad_') + index;
      port.position.set((index - 1.5) * .024, 0, sign * .08);
      if (sign > 0) port.rotation.y = Math.PI;
      group.add(port);
    }
    caseRoot.add(group);
    mountedHardware.set(String(sign), group);
  }
  const wall = new THREE.Mesh(new THREE.BoxGeometry(.1,.1,.01));
  caseRoot.add(wall);
  mountedHardware.set('partition', wall);
  expect(buildAioCoolantTubes({ caseRoot, caseBox, mountedHardware }).children).toHaveLength(0);
});

test('vertical-exit block fittings route as smooth paired organic Bezier arcs', () => {
  const caseRoot = new THREE.Group();
  const caseBox = new THREE.Box3(new THREE.Vector3(-.12, 0, -.22), new THREE.Vector3(.12, .45, .22));
  const mountedHardware = new Map<string, THREE.Object3D>();

  // Block mounted on motherboard tray facing -X, with unrotated ports on local +Y top face (like Liquid Freezer III)
  const block = new THREE.Group();
  block.position.set(.05, .28, -.05);
  block.rotation.z = Math.PI / 2; // local +Y -> case -X (toward window)
  const blockBody = new THREE.Mesh(new THREE.BoxGeometry(.091, .0685, .1085));
  blockBody.position.set(0, .03425, .00875);
  block.add(blockBody);
  for (const [idx, xOff] of [[1, -.0195], [2, .0045]] as const) {
    const m = new THREE.Object3D();
    m.name = `port_tube_${idx}`;
    m.position.set(xOff, .0673, .0537);
    block.add(m);
  }
  caseRoot.add(block);
  mountedHardware.set('cooler', block);

  // Top radiator with downward (-Y) ports toward front end-tank
  const rad = new THREE.Group();
  rad.position.set(0, .42, 0);
  const radBody = new THREE.Mesh(new THREE.BoxGeometry(.12, .038, .36));
  radBody.position.set(0, .019, 0);
  rad.add(radBody);
  for (const [idx, xOff] of [[1, -.016], [2, .016]] as const) {
    const m = new THREE.Object3D();
    m.name = `port_rad_${idx}`;
    m.position.set(xOff, 0, .14);
    m.rotation.x = Math.PI / 2; // local +Z -> case -Y
    rad.add(m);
  }
  caseRoot.add(rad);
  mountedHardware.set('socket_rad_top', rad);

  const context: PowerCableSceneContext = { caseRoot, caseBox, mountedHardware };
  check(context, 'organic-vertical-block');

  const root = buildAioCoolantTubes(context);
  const routes: CableRoute[] = root.children.filter(c => c.userData.route).map(c => c.userData.route);
  for (const route of routes) {
    // Block port normal should face -X (snapped from local +Y), not sideways +Z
    expect(route.ports[0].normal.x).toBeLessThan(-0.95);
    const interior = route.curve.curves.slice(1, -1);
    expect(interior.length).toBeGreaterThanOrEqual(1);
    expect(interior.every(c => c.type === 'CubicBezierCurve3')).toBe(true);
  }

  // Longer target tube length (e.g. 450mm spec vs 260mm) produces deeper natural drape in open space
  const shortRoot = buildAioCoolantTubes(context, 'carbon-black', undefined, false, 0.26);
  const longRoot = buildAioCoolantTubes(context, 'carbon-black', undefined, false, 0.45);
  const avgLen = (r: THREE.Group) => {
    const rs = r.children.filter(c => c.userData.route).map(c => c.userData.route as CableRoute);
    expect(rs).toHaveLength(2);
    for (const route of rs) expect(minBendRadiusOk(route.samples, 0.015)).toBe(true);
    return (rs[0].curve.getLength() + rs[1].curve.getLength()) / 2;
  };
  expect(avgLen(longRoot)).toBeGreaterThan(avgLen(shortRoot) + 0.06);

  // Flag tubeTooShort when port span exceeds target tube length
  const tooShortRoot = buildAioCoolantTubes(context, 'carbon-black', undefined, false, 0.16);
  const tooShortMeshes = tooShortRoot.children.filter(c => c.userData.route);
  expect(tooShortMeshes.length).toBe(2);
  expect(tooShortMeshes.every(m => m.userData.tubeTooShort === true)).toBe(true);
});

test('nested rotated sub-node markers preserve accurate exit normal without corrupting frame', () => {
  const caseRoot = new THREE.Group();
  const caseBox = new THREE.Box3(new THREE.Vector3(-.12, 0, -.22), new THREE.Vector3(.12, .45, .22));
  const mountedHardware = new Map<string, THREE.Object3D>();

  const block = new THREE.Group();
  block.position.set(.05, .28, -.05);
  block.rotation.z = Math.PI / 2; // local +Y -> case -X
  const blockBody = new THREE.Mesh(new THREE.BoxGeometry(.091, .0685, .1085));
  blockBody.position.set(0, .03425, .00875);
  block.add(blockBody);

  // Sub-node explicitly rotated -90 deg around X so its local +Z points along block local +Y (case -X)
  const rotatedParent = new THREE.Group();
  rotatedParent.rotation.x = -Math.PI / 2;
  block.add(rotatedParent);
  for (const [idx, xOff] of [[1, -.0195], [2, .0045]] as const) {
    const m = new THREE.Object3D();
    m.name = `port_tube_${idx}`;
    m.position.set(xOff, -.0537, .0673);
    rotatedParent.add(m);
  }
  caseRoot.add(block);
  mountedHardware.set('cooler', block);

  const rad = new THREE.Group();
  rad.position.set(0, .42, 0);
  const radBody = new THREE.Mesh(new THREE.BoxGeometry(.12, .038, .36));
  radBody.position.set(0, .019, 0);
  rad.add(radBody);
  for (const [idx, xOff] of [[1, -.016], [2, .016]] as const) {
    const m = new THREE.Object3D();
    m.name = `port_rad_${idx}`;
    m.position.set(xOff, 0, .14);
    m.rotation.x = Math.PI / 2;
    rad.add(m);
  }
  caseRoot.add(rad);
  mountedHardware.set('socket_rad_top', rad);

  const root = buildAioCoolantTubes({ caseRoot, caseBox, mountedHardware });
  const routes: CableRoute[] = root.children.filter(c => c.userData.route).map(c => c.userData.route);
  expect(routes).toHaveLength(2);
  for (const route of routes) {
    expect(route.ports[0].normal.x).toBeLessThan(-0.95);
    expect(minBendRadiusOk(route.samples, 0.015)).toBe(true);
  }
});

test('Kraken Core 240 block snaps side ports outward and routes cleanly in ncase-m2-round', async () => {
  const build = await mountBuild('ncase-m2-round', {
    mobo: 'rog-b850i', ram: 'trident-z5-rgb', psu: 'sf1000', cooler: 'krakencore240', gpu: 'msi-rtx-5080-inspire-3x-oc',
  });
  expect(build.unmounted).toEqual([]);
  // Replace merged-mesh KrakenCore240-Rad with procedural rad so we directly validate KrakenCore240-Block port snap
  const oldRad = build.mounted.get('socket_rad_top')!;
  const radAnchor = oldRad.parent!;
  oldRad.removeFromParent();
  const procRad = buildProceduralPart('aio_radiator', getCatalogItem('krakencore240')!, false);
  mountToSocket(radAnchor, procRad);
  build.mounted.set('socket_rad_top', procRad);
  build.caseRoot.updateMatrixWorld(true);

  const context: PowerCableSceneContext = { ...build, mountedHardware: build.mounted };
  check(context, 'populated ncase-m2-round krakencore240-block');

  const root = buildAioCoolantTubes(context);
  const routes: CableRoute[] = root.children.filter(c => c.userData.route).map(c => c.userData.route);
  expect(routes).toHaveLength(2);
  for (const route of routes) {
    // KrakenCore240-Block ports sit flush on local +X -> case +Y in ncase-m2-round
    expect(Math.abs(route.ports[0].normal.y)).toBeGreaterThan(0.95);
  }
}, 30000);

test('populated ncase-m2-round Atmos 240 responds to target tube length in Stage 2', async () => {
  const build = await mountBuild('ncase-m2-round', {
    mobo: 'rog-b850i', ram: 'trident-z5-rgb', psu: 'sf1000', cooler: 'cm-atmos-240', gpu: 'msi-rtx-5080-inspire-3x-oc',
  });
  const context: PowerCableSceneContext = { ...build, mountedHardware: build.mounted };
  const shortRoot = buildAioCoolantTubes(context, 'carbon-black', undefined, false, 0.28);
  const longRoot = buildAioCoolantTubes(context, 'carbon-black', undefined, false, 0.45);
  const totalLen = (g: THREE.Group) => {
    const rs = g.children.filter(c => c.userData.route).map(c => c.userData.route as CableRoute);
    expect(rs).toHaveLength(2);
    return rs[0].curve.getLength() + rs[1].curve.getLength();
  };
  expect(totalLen(longRoot)).toBeGreaterThan(totalLen(shortRoot) + 0.01);
}, 30000);

test('resolves AIO tube length from spec override or radiator-size defaults', () => {
  expect(defaultAioTubeLengthMm(120)).toBe(350);
  expect(defaultAioTubeLengthMm(140)).toBe(350);
  expect(defaultAioTubeLengthMm(240)).toBe(400);
  expect(defaultAioTubeLengthMm(280)).toBe(400);
  expect(defaultAioTubeLengthMm(360)).toBe(430);
  expect(defaultAioTubeLengthMm(420)).toBe(450);
  expect(defaultAioTubeLengthMm(undefined)).toBe(400);

  const base = getCatalogItem('cm-atmos-240')!;
  expect(resolveAioTubeLengthMm({ ...base, specs: { ...base.specs, radiatorSizeMm: 360, tubeLengthMm: undefined } })).toBe(430);
  expect(resolveAioTubeLengthMm({ ...base, specs: { ...base.specs, radiatorSizeMm: 360, tubeLengthMm: 450 } })).toBe(450);
  expect(resolveAioTubeLengthMm({ ...base, specs: { ...base.specs, radiatorSizeMm: 240, tubeLengthMm: 380 } })).toBe(380);
  expect(resolveAioTubeLengthMm({ ...base, specs: { ...base.specs, radiatorSizeMm: 240, tubeLengthMm: 50 } })).toBe(150);
  expect(resolveAioTubeLengthMm({ ...base, specs: { ...base.specs, radiatorSizeMm: 240, tubeLengthMm: 2000 } })).toBe(800);
  expect(resolveAioTubeLengthMm({ ...base, specs: { ...base.specs, radiatorSizeMm: 240, tubeLengthMm: Number.NaN } })).toBe(400);
});

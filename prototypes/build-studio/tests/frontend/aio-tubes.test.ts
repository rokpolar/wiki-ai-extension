import * as THREE from 'three';
import { expect, test } from 'vitest';
import { buildAioCoolantTubes } from '../../src/engine/assembly/aioBuilder';
import { collectCableObstacles, type CableRoute, type PowerCableSceneContext } from '../../src/engine/assembly/cableRouter3D';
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

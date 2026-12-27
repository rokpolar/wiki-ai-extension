import * as THREE from 'three';
import { expect, test } from 'vitest';
import { RouteEffort, collectCableObstacles, routeCableAvoidingObstacles, type CablePort } from '../../src/engine/assembly/cableRouter3D';

const v = (x: number,y: number,z: number) => new THREE.Vector3(x,y,z);
const bounds = new THREE.Box3(v(-.16,-.085,-.07),v(.16,.085,.07));
const ports: [CablePort,CablePort] = [
  {host:'source', position:v(-.13,0,0),normal:v(1,0,0)},
  {host:'sink', position:v(.13,0,0),normal:v(-1,0,0)},
];

test('swept path clears a divider, stays inside and preserves tangents', () => {
  const box = new THREE.Box3(v(-.02,-.085,-.07),v(.02,.035,.07));
  const route = routeCableAvoidingObstacles(ports,bounds,[{ key:'divider',box }],.006,[],.021)!;
  expect(route.curve.getTangentAt(0).dot(ports[0].normal)).toBeCloseTo(1);
  expect(route.curve.getTangentAt(1).dot(ports[1].normal)).toBeCloseTo(-1);
  const interior = bounds.clone().expandByScalar(-route.radius);
  const samples = route.curve.getSpacedPoints(3000);
  expect(samples.every(p => interior.containsPoint(p) && box.distanceToPoint(p) > route.radius)).toBe(true);
  const arcs = route.curve.curves.filter(c => c instanceof THREE.CubicBezierCurve3);
  expect(arcs.length).toBeGreaterThan(0);
  for (const arc of arcs) {
    const pts = arc.getPoints(48);
    for (let i = 2; i < pts.length; i++) {
      const a = pts[i - 1].clone().sub(pts[i - 2]);
      const b = pts[i].clone().sub(pts[i - 1]);
      const radius = pts[i].distanceTo(pts[i - 2]) / (2 * Math.sin(a.angleTo(b)));
      expect(radius).toBeGreaterThan(.018);
    }
  }
});

test('a crossing lead detours around an existing swept route', () => {
  const first = routeCableAvoidingObstacles(ports,bounds,[],.006)!;
  const second = routeCableAvoidingObstacles([
    {host:'a', position:v(0,-.07,0),normal:v(0,1,0)},
    {host:'b', position:v(0,.07,0),normal:v(0,-1,0)},
  ],bounds,[],.006,[first])!;
  expect(second.samples.every(p => Math.hypot(p.y,p.z) > .012)).toBe(true);
});

test('case-local mesh collection keeps an L-shaped assembly open under a rotated parent', () => {
  const caseRoot = new THREE.Group();
  caseRoot.rotation.set(.7,.1,.25);
  caseRoot.position.set(3,4,5);
  const part = new THREE.Group();
  caseRoot.add(part);
  for (const x of [-.05,.05]) {
    const mesh = new THREE.Mesh(new THREE.BoxGeometry(.01,.04,.02));
    mesh.position.x = x;
    part.add(mesh);
  }
  const boxes = collectCableObstacles({caseRoot, caseBox:bounds, mountedHardware:new Map([['custom',part]])});
  expect(boxes).toHaveLength(2);
  expect(boxes.every(o => o.box.distanceToPoint(v(0,0,0)) > .044)).toBe(true);
});

test('an exterior port cannot escape the interior envelope', () => {
  expect(routeCableAvoidingObstacles(ports,bounds.clone().expandByScalar(-.03),[],.006)).toBeUndefined();
});

test('a port sealed in a small pocket is given up without searching the whole case', () => {
  const [source, sink] = ports;
  const plates = (['x','y','z'] as const).flatMap(axis => [-.022,.022].map(offset => {
    const box = new THREE.Box3().setFromCenterAndSize(sink.position, v(.05,.05,.05));
    box.min[axis] = sink.position[axis] + offset - .001;
    box.max[axis] = sink.position[axis] + offset + .001;
    return { key:'plate', box };
  }));
  const sealed = new RouteEffort(1e6);
  expect(routeCableAvoidingObstacles([source,sink],bounds,plates,.006,[],.012,false,undefined,undefined,false,sealed)).toBeUndefined();
  expect(sealed.spent).toBe(false);
});

test('a route is given up once its effort is spent, and is the same as without a limit before that', () => {
  const divider = [{ key:'divider', box:new THREE.Box3(v(-.02,-.085,-.07),v(.02,.035,.07)) }];
  const route = (effort?: RouteEffort) =>
    routeCableAvoidingObstacles(ports,bounds,divider,.006,[],.021,false,undefined,undefined,false,effort);
  const small = new RouteEffort(1e4);
  expect(route(small)).toBeUndefined();
  expect(small.spent).toBe(true);
  expect(route(new RouteEffort(1e9))!.samples).toEqual(route()!.samples);
});

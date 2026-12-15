import * as THREE from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { MeshoptDecoder } from 'three/addons/libs/meshopt_decoder.module.js';
import { expect, test, vi } from 'vitest';
import { buildPowerCables, gpuPowerPlan, collectCableObstacles, resolveCablePorts, routeCableAvoidingObstacles, type CableRoute, type PowerCableSceneContext } from '../../src/engine/powerCables';
import { CASE_REGISTRY } from '../../src/engine/caseRegistry';
import { makeGlb } from './glb-fixture';
import { mountBuild } from './datum-scene';
import type { CaseId, SpineSlotMode } from '../../src/engine/types';

vi.stubGlobal('self', globalThis);
vi.stubGlobal('createImageBitmap', async () => ({ width: 1, height: 1 }));
if (!globalThis.ProgressEvent) vi.stubGlobal('ProgressEvent', class {});

const loader = new GLTFLoader().setMeshoptDecoder(MeshoptDecoder);

/** Datum v2: sockets come from the GLBs; every part is mounted with the single mountToSocket() rule. */
async function mount(caseId: CaseId, psu: string, cooler: string, spine: SpineSlotMode, gpu = 'rtx-5090-fe') {
  const { caseRoot, caseBox, byCategory, mounted } = await mountBuild(caseId, {
    mobo: 'rog-b850i', ram: 'trident-z5-rgb', gpu, psu, cooler,
  }, spine);
  const mountedHardware = new Map<string, THREE.Object3D>(byCategory);
  for (const [socket,part] of mounted) if (![...byCategory.values()].includes(part)) mountedHardware.set(socket,part);
  return { caseRoot, caseBox, mountedHardware };
}

// Unified datum GPUs sit with their PCB edge 2.7mm past the slot origin, so the 144mm 5090 FE overhangs the narrow
// LP-P8 / M2 interior; those two cases route the shorter 12V-2x6 MSI Inspire instead (FE stays on the roomier T1).
const combinations = [
  ['lp-p8', 'sf1000', 'pa120-mini', 3, 'msi-rtx-5080-inspire-3x-oc'],
  ['lp-p8', 'loki-1000-sfxl', 'pa120-mini', 3, 'msi-rtx-5080-inspire-3x-oc'],
  ...([2, 2.5, 3, 3.25] as const).map(spine => ['formd-t1', 'sf1000', 'axp90-x47-cu', spine, 'rtx-5090-fe'] as const),
  ['ncase-m2-round', 'seasonic-focus-gx-750', 'pa120-mini', 3, 'msi-rtx-5080-inspire-3x-oc'],
  ['ncase-m2-round', 'sf1000', 'pa120-mini', 3, 'msi-rtx-5080-inspire-3x-oc'],
  ['ncase-m2-round', 'loki-1000-sfxl', 'axp90-x47-cu', 3, 'msi-rtx-5080-inspire-3x-oc'],
] as const;

function verifyClearance(context: PowerCableSceneContext, label: string) {
  const obstacles = collectCableObstacles(context);
  const root = buildPowerCables(CASE_REGISTRY['lp-p8'].defaultSelection, 'carbon-black', undefined, undefined, 0,
    { ...context, obstacles });
  expect(root.children.map(child => child.name)).toEqual(['cable_atx_24pin', 'cable_gpu_12v2x6']);
  root.children.forEach((group, index) => {
    const strands = group.children.at(-1)!.children.filter(node => node instanceof THREE.Mesh && node.geometry instanceof THREE.TubeGeometry);
    expect(strands).toHaveLength(index === 0 ? 24 : 12);
    const housing = (group.children[0] as THREE.Mesh<THREE.BoxGeometry>).geometry.parameters;
    expect(housing.width).toBeGreaterThanOrEqual(index === 0 ? .0108 : .0072);
    console.log(label, group.name, 'section mm', (housing.width * 1000).toFixed(1), (housing.height * 1000).toFixed(1));
    for (const strand of strands) expect((strand as THREE.Mesh<THREE.TubeGeometry>).geometry.parameters.radius).toBeGreaterThanOrEqual(.00087);
    expect(group.children.at(-1)!.children.length).toBe(strands.length + 2);
  });
  const routes = root.children.map(group => group.userData.route as CableRoute);
  const hardwareGap = [Infinity, Infinity];
  let wallGap = Infinity;
  let centerlineGap = Infinity;
  const nearest = new THREE.Vector3();
  const edge = new THREE.Line3();

  routes.forEach((route, index) => {
    const wallDistance = (p: THREE.Vector3) => Math.min(
      p.x - context.caseBox.min.x, context.caseBox.max.x - p.x,
      p.y - context.caseBox.min.y, context.caseBox.max.y - p.y,
      p.z - context.caseBox.min.z, context.caseBox.max.z - p.z,
    );
    const hardwareDistance = (p: THREE.Vector3) => {
      let distance = Infinity;
      for (const obstacle of obstacles) {
        if (route.ports.some(port => port.host === obstacle.key && port.position.distanceTo(p) < 0.012)) continue;
        distance = Math.min(distance, obstacle.box.distanceToPoint(p));
      }
      return distance;
    };
    // Sample independently of the router, including both connector approaches.
    for (const p of route.curve.getSpacedPoints(Math.ceil(route.curve.getLength() / 0.0002))) {
      wallGap = Math.min(wallGap, wallDistance(p) - route.radius);
      hardwareGap[index] = Math.min(hardwareGap[index], hardwareDistance(p) - route.radius);
    }
    root.updateMatrixWorld(true);
    const p = new THREE.Vector3();
    let meshWall = Infinity;
    let meshHardware = Infinity;
    root.children[index].traverse(node => {
      if (!(node instanceof THREE.Mesh)) return;
      const positions = node.geometry.getAttribute('position');
      for (let vertex = 0; vertex < positions.count; vertex++) {
        p.fromBufferAttribute(positions, vertex).applyMatrix4(node.matrixWorld);
        meshWall = Math.min(meshWall, wallDistance(p));
        meshHardware = Math.min(meshHardware, hardwareDistance(p));
      }
    });
    expect(meshWall, label + ' rendered wall gap').toBeGreaterThan(0);
    expect(meshHardware, label + ' rendered hardware gap').toBeGreaterThan(0);
  });
  const [atx, gpu] = routes;
  for (const point of atx.curve.getSpacedPoints(Math.ceil(atx.curve.getLength() / 0.0002))) {
    for (let i = 1; i < gpu.samples.length; i++) {
      edge.set(gpu.samples[i - 1], gpu.samples[i]);
      centerlineGap = Math.min(centerlineGap, edge.closestPointToPoint(point, true, nearest).distanceTo(point));
    }
  }
  expect(wallGap, label + ' wall gap').toBeGreaterThan(0);
  expect(Math.min(...hardwareGap), label + ' hardware gap').toBeGreaterThan(0);
  expect(centerlineGap, label + ' inter-cable spacing').toBeGreaterThan(atx.radius + gpu.radius);
  const mm = (distance: number) => (distance * 1000).toFixed(2);
  console.log(label, 'mm | wall', mm(wallGap), '| ATX/GPU hardware', hardwareGap.map(mm).join('/'),
    '| centerlines', mm(centerlineGap));
}

test.each(combinations)('%s / %s / %s / %s / %s', async (caseId, psu, cooler, spine, gpu) => {
  const context = await mount(caseId, psu, cooler, spine, gpu);
  verifyClearance(context, [caseId, psu, spine].join(' / '));
}, 30000);

test('routes to community GLB Empties under a transformed case root', async () => {
  const caseRoot = new THREE.Group();
  caseRoot.rotation.set(0.2, 0.5, 0.1);
  caseRoot.position.set(1, 2, 3);
  const mountedHardware = new Map<string, THREE.Object3D>();
  const makePart = async (key: string, position: number[], nodes: Record<string, unknown>[]) => {
    const { scene } = await loader.parseAsync(makeGlb({
      min: [-0.02, -0.02, -0.02], max: [0.02, 0.02, 0.02], nodes,
    }), '');
    scene.position.fromArray(position);
    caseRoot.add(scene);
    mountedHardware.set(key, scene);
  };
  await makePart('mobo', [-0.09, 0, -0.07], [{ name: 'port_atx24', translation: [0, 0, 0.02] }]);
  await makePart('gpu', [0.09, 0, -0.07], [{ name: 'port_12v2x6', translation: [0, 0, 0.02] }]);
  await makePart('psu', [0, 0, 0.09], [
    { name: 'port_atx24', translation: [-0.013, 0, -0.02] },
    { name: 'port_gpu_pwr', translation: [0.013, 0, -0.02] },
  ]);
  await makePart('cooler', [-0.06, 0, 0.01], []);
  await makePart('ram', [0.06, 0, 0.01], []);
  const context = {
    caseRoot, mountedHardware,
    caseBox: new THREE.Box3(new THREE.Vector3(-0.15, -0.09, -0.13), new THREE.Vector3(0.15, 0.09, 0.13)),
  };
  const ports = resolveCablePorts(context);
  expect(ports.atx?.[0].position.distanceTo(new THREE.Vector3(-0.09, 0, -0.05))).toBeLessThan(1e-9);
  expect(ports.gpu?.[1].normal.distanceTo(new THREE.Vector3(0, 0, -1))).toBeLessThan(1e-9);
  verifyClearance(context, 'community GLBs');

  const psu = mountedHardware.get('psu')!;
  psu.getObjectByName('port_atx24')!.removeFromParent();
  psu.getObjectByName('port_gpu_pwr')!.removeFromParent();
  const fallback = resolveCablePorts(context);
  expect(fallback.atx?.[1].normal.toArray()).toEqual([0, -1, 0]);
  expect(fallback.atx![1].position.distanceTo(fallback.gpu![1].position)).toBeGreaterThan(0.01);
  verifyClearance(context, 'community PSU without connector markers');
});

test('omits a route when a non-host obstacle seals the chamber', () => {
  const box = new THREE.Box3(new THREE.Vector3(-0.05, -0.03, -0.03), new THREE.Vector3(0.05, 0.03, 0.03));
  const partition = box.clone();
  partition.min.x = -0.004;
  partition.max.x = 0.004;
  const route = routeCableAvoidingObstacles([
    { position: new THREE.Vector3(-0.04, 0, 0), normal: new THREE.Vector3(1, 0, 0), host: 'mobo' },
    { position: new THREE.Vector3(0.04, 0, 0), normal: new THREE.Vector3(-1, 0, 0), host: 'psu' },
  ], box, [{ key: 'cooler', box: partition }], 0.002);
  expect(route).toBeUndefined();
});

test.each([[70,0], [75,1], [150,1], [151,2], [300,2], [301,3]])('PCIe demand at %i W', (tdpW,count) => {
  expect(gpuPowerPlan(new THREE.Group(), { specs: { tdpW } })).toEqual({ type: 'pcie8', count });
});

test('GPU markers and high-power names select the connector', () => {
  const gpu = new THREE.Group();
  expect(gpuPowerPlan(gpu,{ name: 'RTX 4090' })).toEqual({ type: '12v2x6', count: 1 });
  const port = new THREE.Object3D();
  gpu.add(port);
  port.name = 'port_pcie8';
  expect(gpuPowerPlan(gpu,{tdpW:320})).toEqual({ type:'pcie8', count:3 });
  port.name = 'port_12v2x6';
  expect(gpuPowerPlan(gpu,{tdpW:320})).toEqual({ type:'12v2x6', count:1 });
});

test('routes three distinct 8-pin leads to numbered GPU and PSU connectors', () => {
  const caseRoot = new THREE.Group();
  const mountedHardware = new Map<string, THREE.Object3D>();
  for (const host of ['gpu','psu']) {
    const body = new THREE.Mesh(new THREE.BoxGeometry(.12,.04,.02));
    body.position.z = host === 'gpu' ? -.09 : .09;
    if (host === 'psu') {
      const other = new THREE.Object3D();
      other.name = 'port_12v2x6';
      other.position.set(.04,0,-.01);
      body.add(other);
    }
    for (let i=1; i<=3; i++) {
      const marker = new THREE.Object3D();
      marker.name = 'port_pcie8_' + i;
      marker.position.set((i-2)*.025,0,host === 'gpu' ? .01 : -.01);
      if (host === 'psu') marker.rotation.y = Math.PI;
      body.add(marker);
    }
    mountedHardware.set(host,body);
    caseRoot.add(body);
  }
  const caseBox = new THREE.Box3(new THREE.Vector3(-.12,-.1,-.14),new THREE.Vector3(.12,.1,.14));
  const root = buildPowerCables({ ...CASE_REGISTRY['lp-p8'].defaultSelection, gpu: null }, 'carbon-black',
    undefined, undefined, 0, { caseRoot, mountedHardware, caseBox });
  expect(root.children).toHaveLength(3);
  for (const lead of root.children) {
    const route: CableRoute = lead.userData.route;
    expect(route.ports[0].position.x).toBeCloseTo(route.ports[1].position.x);
    const strands = lead.children.at(-1)!.children.filter(o => (o as THREE.Mesh).geometry instanceof THREE.TubeGeometry);
    expect(strands).toHaveLength(8);
    expect((strands[0] as THREE.Mesh<THREE.TubeGeometry>).geometry.parameters.radius).toBeGreaterThan(.0017);
  }
});

test.each(['rtx-4000-sff-ada','radeon-pro-w7500'])('%s draws slot power only', async gpu => {
  const context = await mount('lp-p8','sf1000','pa120-mini',3,gpu);
  expect(context.mountedHardware.has('gpu')).toBe(true);
  const root = buildPowerCables({ ...CASE_REGISTRY['lp-p8'].defaultSelection, gpu }, 'carbon-black',
    undefined, undefined, 0, context);
  expect(root.children.map(group => group.name)).toEqual(['cable_atx_24pin']);
});

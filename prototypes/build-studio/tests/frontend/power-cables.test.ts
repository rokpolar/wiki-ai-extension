import * as THREE from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { MeshoptDecoder } from 'three/addons/libs/meshopt_decoder.module.js';
import { expect, test, vi } from 'vitest';
import { buildPowerCables, gpuPowerPlan, collectCableObstacles, resolveCablePorts, routeCableAvoidingObstacles, type CableRoute, type PowerCableSceneContext } from '../../src/engine/assembly/powerCables';
import { buildAioCoolantTubes } from '../../src/engine/assembly/aioBuilder';
import { CASE_REGISTRY } from '../../src/engine/domain/caseRegistry';
import { makeGlb } from './glb-fixture';
import { loadModel, mountBuild } from './datum-scene';
import type { CaseId, SpineSlotMode } from '../../src/engine/domain/types';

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
  ['dan-a4-h2o','sf1000','axp90-x47-cu',3,'msi-rtx-5080-inspire-3x-oc'],
  ...['cm-atmos-240','cm-atmos-240-white'].flatMap(cooler =>
    (['lp-p8','formd-t1','dan-a4-h2o','ncase-m2-round'] as const).map(id =>
      [id,'sf1000',cooler,3,'msi-rtx-5080-inspire-3x-oc'] as const)),
  ['lp-p8', 'sf1000', 'pa120-mini', 3, 'msi-rtx-5080-inspire-3x-oc'],
  ['lp-p8', 'loki-1000-sfxl', 'pa120-mini', 3, 'msi-rtx-5080-inspire-3x-oc'],
  ...([2, 2.5, 3, 3.25] as const).map(spine => ['formd-t1', 'sf1000', 'axp90-x47-cu', spine, 'rtx-5090-fe'] as const),
  ['ncase-m2-round', 'seasonic-focus-gx-750', 'pa120-mini', 3, 'msi-rtx-5080-inspire-3x-oc'],
  ['ncase-m2-round', 'sf1000', 'pa120-mini', 3, 'msi-rtx-5080-inspire-3x-oc'],
  ['ncase-m2-round', 'loki-1000-sfxl', 'axp90-x47-cu', 3, 'msi-rtx-5080-inspire-3x-oc'],
] as const;

function verifyClearance(context: PowerCableSceneContext, label: string) {
  const obstacles = collectCableObstacles(context);
  const style = label.includes('white') ? 'titanium-grey' : 'carbon-black';
  const root = buildPowerCables(CASE_REGISTRY['lp-p8'].defaultSelection, style, undefined, undefined, 0,
    { ...context, obstacles });
  root.updateMatrixWorld(true);
  expect(root.children.map(child => child.name)).toEqual(['cable_atx_24pin', 'cable_gpu_12v2x6']);
  root.children.forEach((group, index) => {
    const strands = group.children.at(-1)!.children.filter(node => node instanceof THREE.Mesh && node.geometry instanceof THREE.TubeGeometry);
    expect(strands).toHaveLength(index === 0 ? 24 : 12);
    const plugs = group.children.slice(0,-1) as THREE.Mesh<THREE.BoxGeometry>[];
    const route: CableRoute = group.userData.route;
    const [width,height] = [[.0516,.0102],[.0189,.0076]][index];
    const marker = context.mountedHardware.get(route.ports[0].host)!.getObjectByName(['port_atx24','port_12v2x6'][index])!;
    const frame = context.caseRoot.matrixWorld.clone().invert().multiply(marker.matrixWorld);
    const across = new THREE.Vector3(1,0,0).transformDirection(frame);
    const normal = new THREE.Vector3(0,0,1).transformDirection(frame);
    const plug = plugs[0];
    expect(plug.geometry.parameters).toMatchObject({width,height});
    expect(new THREE.Vector3(1,0,0).applyQuaternion(plug.quaternion).dot(across)).toBeCloseTo(1,8);
    expect(new THREE.Vector3(0,0,1).applyQuaternion(plug.quaternion).dot(normal)).toBeCloseTo(1,8);
    const seat = (mesh: THREE.Mesh<THREE.BoxGeometry>) => new THREE.Vector3(0,0,-mesh.geometry.parameters.depth/2).applyMatrix4(mesh.matrix);
    expect(seat(plug).distanceTo(new THREE.Vector3().setFromMatrixPosition(frame))).toBeLessThan(.00002);
    expect(new Set(strands.map(s=>(s as THREE.Mesh<THREE.TubeGeometry,THREE.MeshStandardMaterial>).material.color.getHex())).size).toBe(1);
    if (index === 0) {
      expect(plug.geometry.parameters.depth).toBeCloseTo(.013,6);
      const pins = strands.map(node => plug.worldToLocal((node as THREE.Mesh<THREE.TubeGeometry>).geometry.parameters.path.getPoint(0)));
      expect([...new Set(pins.map(p=>Math.round(p.x*1e6)))].sort((a,b)=>a-b)).toEqual(Array.from({length:12},(_,i)=>4200*i-23100));
      expect(new Set(pins.map(p=>Math.round(p.y*1e6)))).toEqual(new Set([-2100,2100]));
      expect(new Set(pins.map(p=>[p.x,p.y].map(x=>Math.round(x*1e6)).join())).size).toBe(24);
      if (label.includes('sf1000')) {
        expect(plugs).toHaveLength(3);
        for (const [i,name] of ['D10_ATX_18P','D11_ATX_10P'].entries()) {
          const socket = context.mountedHardware.get('psu')!.getObjectByName(name)!;
          const mesh = plugs[i+1];
          expect(mesh.geometry.parameters.width).toBeCloseTo([.03065,.01865][i],6);
          expect(mesh.geometry.parameters.height).toBe(.0102);
          const axis = new THREE.Vector3(1,0,0).transformDirection(socket.matrixWorld);
          expect(Math.abs(axis.dot(new THREE.Vector3(1,0,0).applyQuaternion(mesh.quaternion)))).toBeCloseTo(1,8);
          const delta = seat(mesh).sub(socket.getWorldPosition(new THREE.Vector3()));
          expect(Math.abs(delta.dot(axis))).toBeLessThan(.00001);
          expect(delta.length()).toBeLessThan(.0065);
          const ends = strands.map(node => mesh.worldToLocal((node as THREE.Mesh<THREE.TubeGeometry>).geometry.parameters.path.getPoint(1)));
          expect(ends.filter(p=>Math.abs(p.x)<mesh.geometry.parameters.width/2 && Math.abs(p.y)<.0051)).toHaveLength(i ? 8 : 16);
        }
      }
    } else if (index === 1) {
      if (label.startsWith('formd-t1') && !label.includes('cm-atmos')) {
        console.log('FE depth mm',plug.geometry.parameters.depth*1000);
        expect(THREE.MathUtils.radToDeg(normal.angleTo(new THREE.Vector3(0,1,0)))).toBeCloseTo(24,4);
      }
      const sense = plug.children.filter(c=>c.name==='sense_pin') as THREE.Mesh<THREE.BoxGeometry>[];
      expect(sense).toHaveLength(4);
      for (const pin of sense) expect(pin.position.y+pin.geometry.parameters.height/2).toBeLessThanOrEqual(height/2);
    }
    for (const comb of group.children.at(-1)!.children.slice(strands.length) as THREE.Mesh<THREE.BoxGeometry>[]) {
      const {width:w,height:h,depth} = comb.geometry.parameters;
      expect(depth).toBeGreaterThanOrEqual(.0035);
      const inverse = comb.matrix.clone().invert();
      const p = new THREE.Vector3();
      let gap = Infinity;
      for (const strand of strands as THREE.Mesh<THREE.TubeGeometry>[]) {
        const positions = strand.geometry.attributes.position;
        let nearest = Infinity;
        for (let i=0;i<positions.count;i++) {
          p.fromBufferAttribute(positions,i).applyMatrix4(inverse);
          if (Math.abs(p.z)>depth/2) continue;
          nearest = Math.min(nearest, p.length());
          if (p.length() < Math.hypot(w,h,depth)*.6) gap = Math.min(gap,w/2-Math.abs(p.x),h/2-Math.abs(p.y));
        }
        expect(nearest).toBeLessThan(Math.hypot(w,h)/2);
      }
      expect(gap,label+' '+group.name+' comb').toBeGreaterThan(0);
    }
    for (const strand of strands) expect((strand as THREE.Mesh<THREE.TubeGeometry>).geometry.parameters.radius).toBeGreaterThanOrEqual(.00087);
    expect(group.children.at(-1)!.children.length).toBe(strands.length + 2);
  });
  const routes = root.children.map(group => group.userData.route as CableRoute);
  const hardwareGap = routes.map(() => Infinity);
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
  for (const [index,a] of routes.entries()) {
    for (const b of routes.slice(index+1)) {
      let gap = Infinity;
      for (const point of a.curve.getSpacedPoints(Math.ceil(a.curve.getLength() / .0002))) {
        for (let i = 1; i < b.samples.length; i++) {
          edge.set(b.samples[i - 1], b.samples[i]);
          gap = Math.min(gap, edge.closestPointToPoint(point,true,nearest).distanceTo(point));
        }
      }
      expect(gap,label+' inter-cable spacing').toBeGreaterThan(a.radius+b.radius);
      centerlineGap = Math.min(centerlineGap,gap);
    }
  }
  expect(wallGap, label + ' wall gap').toBeGreaterThan(0);
  expect(Math.min(...hardwareGap), label + ' hardware gap').toBeGreaterThan(0);
  const mm = (distance: number) => (distance * 1000).toFixed(2);
  console.log(label, 'mm | wall', mm(wallGap), '| ATX/GPU hardware', hardwareGap.map(mm).join('/'),
    '| centerlines', mm(centerlineGap));
}

test.each(combinations)('%s / %s / %s / %s / %s', async (caseId, psu, cooler, spine, gpu) => {
  const context = await mount(caseId, psu, cooler, spine, gpu);
  const previous = cooler.startsWith('cm-') ? buildAioCoolantTubes(context).children.flatMap(c => c.userData.route ? [c.userData.route] : []) : [];
  if (cooler.startsWith('cm-')) expect(previous).toHaveLength(2);
  verifyClearance({...context, previous}, [caseId, psu, spine, cooler].join(' / '));
}, 30000);

test('routes to community GLB Empties under a transformed case root', async () => {
  const caseRoot = new THREE.Group();
  caseRoot.rotation.set(0.2, 0.5, 0.1);
  caseRoot.position.set(1, 2, 3);
  const mountedHardware = new Map<string, THREE.Object3D>();
  const makePart = async (key: string, position: number[], nodes: Record<string, unknown>[]) => {
    const { scene } = await loader.parseAsync(makeGlb({
      min: [key === 'psu' ? -.06 : -.02, -.02, -.02], max: [key === 'psu' ? .06 : .02, .02, .02], nodes,
    }), '');
    scene.position.fromArray(position);
    caseRoot.add(scene);
    mountedHardware.set(key, scene);
  };
  await makePart('mobo', [-0.09, 0, -0.07], [{ name: 'port_atx24', translation: [0, 0, 0.02] }]);
  await makePart('gpu', [0.09, 0, -0.07], [{ name: 'port_12v2x6', translation: [0, 0, 0.02] }]);
  await makePart('psu', [0, 0, 0.09], [
    { name: 'port_atx24', translation: [-0.025, 0, -0.02] },
    { name: 'port_gpu_pwr', translation: [0.025, 0, -0.02] },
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

test('a complete numbered bank overrides nominal demand, but incomplete markers retain the fallback', () => {
  const gpu = new THREE.Group();
  for (const name of ['port_pcie8_2', 'port_pcie8_1']) {
    const port = new THREE.Object3D();
    port.name = name;
    gpu.add(port);
  }
  expect(gpuPowerPlan(gpu, { tdpW: 320 })).toEqual({ type: 'pcie8', count: 2 });
  gpu.children[0].name = 'port_pcie8_3';
  expect(gpuPowerPlan(gpu, { tdpW: 320 })).toEqual({ type: 'pcie8', count: 3 });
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
    for (const housing of lead.children.slice(0,2) as THREE.Mesh<THREE.BoxGeometry>[]) {
      expect(housing.geometry.parameters).toMatchObject({width:.0184,height:.0102});
    }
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

test.each(['MATX-B850M','ATX-X870E'])('%s marker axes follow both keyed headers',async id => {
  const board = await loadModel('/models/'+id+'.glb');
  board.updateMatrixWorld();
  for (const name of ['port_atx24','port_eps8']) {
    const marker = board.getObjectByName(name)!;
    const header = board.getObjectsByProperty('type','Object3D').find(n => n.name.startsWith('Keyed_power_header') && n.position.distanceTo(marker.position)<1e-6)!;
    const size = new THREE.Box3().setFromObject(header).getSize(new THREE.Vector3());
    expect(size.z).toBeGreaterThan(size.x);
    expect(new THREE.Vector3(1,0,0).transformDirection(marker.matrixWorld).z).toBeCloseTo(1);
  }
});

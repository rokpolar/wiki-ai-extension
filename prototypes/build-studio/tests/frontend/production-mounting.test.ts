import * as THREE from 'three';
import { MeshBVH } from 'three-mesh-bvh';
import { afterEach, describe, expect, it } from 'vitest';
import seed from '../../backend/data/sffwiki_seed.json';
import { buildAioCoolantTubes, outwardRadiatorNormal } from '../../src/engine/assembly/aioBuilder';
import type { CableRoute, PowerCableSceneContext } from '../../src/engine/assembly/cableRouter3D';
import { extractSocketFrames } from '../../src/engine/assembly/matingSystem';
import { findSnapTargetsForSocket } from '../../src/engine/assembly/partManipulationRules';
import { pinnableSockets, type SocketPinHost } from '../../src/engine/assembly/socketManager';
import { getCaseDefinition } from '../../src/engine/domain/caseRegistry';
import { getCatalogItem, HARDWARE_CATALOG, setRuntimeCatalog } from '../../src/engine/domain/hardwareCatalog';
import { DEFAULT_STUDIO_CONFIG } from '../../src/engine/domain/presets';
import type { MountOptions } from '../../src/engine/domain/types';
import { loadModel, worldBoxMm } from './datum-scene';
import { mountProduction, type ProductionBuild } from './production-scene';

afterEach(() => setRuntimeCatalog(null));

const kinds = ({ plan }: ProductionBuild) => plan.mounts.map(({ kind, socketId }) => `${kind}@${socketId}`);

/** Fractal North with its radiator socket taken out and these extras merged into its fan sockets. */
async function northWithout(prefix: string, extras: Record<string, Record<string, unknown>> = {}) {
  const root = await loadModel(getCaseDefinition('fractal-design-north').glbUrl);
  const drop: THREE.Object3D[] = [];
  root.traverse((node) => {
    if (node.name.startsWith(prefix)) drop.push(node);
    if (extras[node.name]) Object.assign(node.userData, extras[node.name]);
  });
  expect(drop.length).toBeGreaterThan(0);
  for (const node of drop) node.removeFromParent();
  return root;
}

describe('radiator on fan slots', () => {
  it.each([
    ['a list of interfaces', { compatibleInterfaces: ['fan.120.v1', 'rad.240.v1'] }],
    ['interfaces in one string', { compatibleInterfaces: 'fan.120.v1, rad.240.v1' }],
    ['rad_support_mm', { rad_support_mm: 240 }],
  ])('mounts block and radiator across both top slots declared by %s', async (_label, declared) => {
    const root = await northWithout('socket_rad_', { socket_fan_top_1: declared });
    const build = await mountProduction(root, { mobo: 'atx-x870e', cooler: 'cm-atmos-240', fan_top: 'nf-a12x25-brown' });
    expect(kinds(build)).toEqual([
      'mobo@socket_mobo_itx', 'cooler@socket_cooler_cpu', 'aio_radiator@socket_rad_top',
    ]);
    expect(build.plan.warnings).toEqual([]);

    // Seated where the case's own radiator socket is: between the two fan slots, 55 mm deep into the case.
    const frame = build.host.caseSocketFrames.get('socket_rad_top')!;
    expect(frame.coversFanSlots).toEqual(['socket_fan_top_1', 'socket_fan_top_2']);
    const authored = await loadModel(getCaseDefinition('fractal-design-north').glbUrl);
    const own = extractSocketFrames(authored).get('socket_rad_top')!;
    expect(frame.position.distanceTo(own.position)).toBeLessThan(0.001);
    expect(frame.quaternion.angleTo(own.quaternion)).toBeLessThan(0.01);
    const box = worldBoxMm(build.host.mountedHardware.get('socket_rad_top')!.group);
    const size = box.getSize(new THREE.Vector3());
    expect(size.z).toBeGreaterThan(260);
    expect(box.max.y).toBeCloseTo(frame.position.y * 1000, 0);
  });

  it('blocks the slots it spans in another zone, and only those', async () => {
    const root = await northWithout('socket_rad_', { socket_fan_front_1: { rad_support_mm: 240 } });
    const pick = { partId: 'nf-a12x25-brown' };
    const fanSlots: MountOptions['fanSlots'] = { socket_fan_front_1: pick, socket_fan_front_2: pick, socket_fan_front_3: pick };
    const build = await mountProduction(root, { mobo: 'atx-x870e', cooler: 'cm-atmos-240', fan_top: 'nf-a12x25-brown' }, { fanSlots });
    expect(kinds(build).slice(1)).toEqual([
      'cooler@socket_cooler_cpu', 'aio_radiator@socket_rad_front',
      'fan_top@socket_fan_top_1', 'fan_top@socket_fan_top_2', 'fan_top@socket_fan_front_3',
    ]);
    expect(build.plan.warnings).toEqual([
      expect.stringContaining('socket_fan_front_1'), expect.stringContaining('socket_fan_front_2'),
    ]);

    const mountedSocketIds = new Map(build.plan.mounts.map((mount) => [mount.socketId, mount.item.id]));
    const pins = (mounted: typeof mountedSocketIds) => pinnableSockets({
      sockets: build.host.sockets, coolerId: 'cm-atmos-240', mountedSocketIds: mounted,
    } as unknown as SocketPinHost).map(({ id }) => id).filter((id) => /^socket_fan_(top|front)_/.test(id));
    expect(pins(mountedSocketIds)).toEqual(['socket_fan_top_1', 'socket_fan_top_2', 'socket_fan_front_3']);
    expect(pins(new Map())).toEqual(['socket_fan_front_1', 'socket_fan_front_2', 'socket_fan_front_3']);

    const targets = findSnapTargetsForSocket({
      currentSocketId: 'socket_fan_front_3', category: 'fan_top', item: getCatalogItem('nf-a12x25-brown')!,
      caseId: 'fractal-design-north', sockets: build.host.sockets,
      mountOptions: { ...DEFAULT_STUDIO_CONFIG.mountOptions, fanSlots }, aioActive: true,
      occupiedSocketIds: new Set(mountedSocketIds.keys()),
    }).map(({ socketId }) => socketId);
    expect(targets).toEqual(['socket_fan_rear_1']);
  });

  it('leaves a case whose own radiator socket takes the size as it is', async () => {
    const root = await loadModel(getCaseDefinition('fractal-design-north').glbUrl);
    root.traverse((node) => { if (node.name === 'socket_fan_top_1') node.userData.rad_support_mm = 240; });
    const rads = [...extractSocketFrames(root).values()].filter(({ name }) => name.startsWith('socket_rad_'));
    expect(rads.map(({ name, coversFanSlots }) => [name, coversFanSlots])).toEqual([['socket_rad_top', undefined]]);
  });

  it('does not mount a radiator the slots do not declare', async () => {
    const root = await northWithout('socket_rad_', { socket_fan_top_1: { rad_support_mm: 360 } });
    const build = await mountProduction(root, { mobo: 'atx-x870e', cooler: 'cm-atmos-240' });
    expect(kinds(build)).toEqual(['mobo@socket_mobo_itx', 'cooler@socket_cooler_cpu']);
  });
});

describe('board socket without an interface', () => {
  const boardSocket = async (name: string, extras: Record<string, unknown> = {}) => {
    const root = await loadModel(getCaseDefinition('fractal-design-meshify-2').glbUrl);
    const socket = root.getObjectByName('socket_mobo_itx')!;
    socket.name = name;
    delete socket.userData.mountInterface;
    delete socket.userData.compatibleInterfaces;
    Object.assign(socket.userData, extras);
    return root;
  };

  it('takes the board its name states, with the memory and cooler on it', async () => {
    const build = await mountProduction(await boardSocket('socket_mobo_matx'),
      { mobo: 'matx-b850m', ram: 'trident-z5-rgb', cooler: 'pa120-mini' });
    expect([...new Set(build.plan.mounts.map(({ kind }) => kind))]).toEqual(['mobo', 'ram', 'cooler']);
    expect(kinds(build)[0]).toBe('mobo@socket_mobo_matx');
    expect(build.plan.warnings).toEqual([]);
    expect([...build.host.mountedHardware.keys()]).toEqual(expect.arrayContaining(build.plan.mounts.map(({ socketId }) => socketId)));
  });

  it.each([
    ['socket_mobo_itx', {}, 'rog-b850i'],
    ['socket_mobo_dtx', {}, 'rog-b850i'],
    ['socket_mobo_matx', {}, 'matx-b850m'],
    ['socket_mobo_atx', {}, 'atx-x870e'],
    ['socket_mobo_eatx', {}, 'atx-x870e'],
    ['socket_mobo_main', {}, 'rog-b850i'],
    // What a socket states wins over its name.
    ['socket_mobo_matx', { mountInterface: 'mobo.atx.v1' }, 'atx-x870e'],
    ['socket_mobo_matx', { compatibleInterfaces: ['mobo.itx.v1'] }, 'rog-b850i'],
  ])('%s %o takes only %s', async (name, extras, expected) => {
    const root = await boardSocket(name, extras);
    const mounted = [];
    for (const mobo of ['rog-b850i', 'matx-b850m', 'atx-x870e']) {
      if ((await mountProduction(root.clone(), { mobo })).plan.mounts.length) mounted.push(mobo);
    }
    expect(mounted).toEqual([expected]);
  });
});

describe('vertical-only GPU mount', () => {
  const m2 = () => loadModel(getCaseDefinition('ncase-m2-round').glbUrl);
  const without = async (name: string) => {
    const root = await m2();
    root.getObjectByName(name)!.removeFromParent();
    return root;
  };

  it('takes the riser adapter under the default mount options', async () => {
    const build = await mountProduction(await without('socket_gpu_pcie'), { mobo: 'rog-b850i', gpu: 'rtx-5090-fe' });
    const gpu = build.plan.mounts.find(({ kind }) => kind === 'gpu')!;
    expect(gpu).toMatchObject({ socketId: 'socket_gpu_vertical', adapter: { childSocket: 'socket_gpu_pcie' } });
    expect(build.plan.warnings).toEqual([]);
    const seated = build.host.mountedHardware.get('socket_gpu_vertical')!.group;
    const chosen = await mountProduction(await m2(), { mobo: 'rog-b850i', gpu: 'rtx-5090-fe' }, { gpuMountMode: 'vertical' });
    const same = chosen.host.mountedHardware.get('socket_gpu_vertical')!.group;
    expect(worldBoxMm(seated).min.distanceTo(worldBoxMm(same).min)).toBeLessThan(0.1);
  });

  it('mounts there without a board too, but not where the card fits directly', async () => {
    const noBoard = await mountProduction(await without('socket_gpu_pcie'), { gpu: 'rtx-5090-fe' });
    expect(kinds(noBoard)).toEqual(['gpu@socket_gpu_vertical']);
    const both = await mountProduction(await m2(), { mobo: 'rog-b850i', gpu: 'rtx-5090-fe' });
    expect(both.plan.mounts.find(({ kind }) => kind === 'gpu')).toMatchObject({ socketId: 'socket_gpu_pcie' });
    expect(both.plan.mounts.find(({ kind }) => kind === 'gpu')!.adapter).toBeUndefined();
  });
});

const FITTING_ZONE = 0.014;

/** Distance (m) between the hoses and the triangles of the parts, and of the hoses to each other and the walls. */
function measure(context: PowerCableSceneContext, routes: readonly CableRoute[]) {
  const inverse = context.caseRoot.matrixWorld.clone().invert();
  const parts: { key: string; box: THREE.Box3; bvh: MeshBVH }[] = [];
  for (const [key, object] of context.mountedHardware) {
    object.traverse((node) => {
      if (!(node instanceof THREE.Mesh) || !node.visible) return;
      const { position } = node.geometry.attributes;
      const toCase = inverse.clone().multiply(node.matrixWorld);
      const points = new Float32Array(position.count * 3);
      const point = new THREE.Vector3();
      for (let i = 0; i < position.count; i++) point.fromBufferAttribute(position, i).applyMatrix4(toCase).toArray(points, i * 3);
      const geometry = new THREE.BufferGeometry().setAttribute('position', new THREE.BufferAttribute(points, 3));
      geometry.setIndex(node.geometry.index?.clone() ?? null);
      geometry.computeBoundingBox();
      parts.push({ key, box: geometry.boundingBox!, bvh: new MeshBVH(geometry) });
    });
  }
  let hardware = Infinity;
  let wall = Infinity;
  const sampled = routes.map((route) => route.curve.getSpacedPoints(Math.ceil(route.curve.getLength() / 0.001))
    .map((point) => ({ point, radius: route.radiusAt?.(point) ?? route.radius })));
  routes.forEach((route, i) => {
    for (const { point, radius } of sampled[i]) {
      const inset = point.clone().sub(context.caseBox.min).min(context.caseBox.max.clone().sub(point));
      wall = Math.min(wall, Math.min(inset.x, inset.y, inset.z) - radius);
      for (const { key, box, bvh } of parts) {
        if (box.distanceToPoint(point) > 0.02) continue;
        // A hose starts inside the fitting of its own part.
        if (route.ports.some((port) => port.host === key && port.position.distanceTo(point) < FITTING_ZONE)) continue;
        hardware = Math.min(hardware, (bvh.closestPointToPoint(point)?.distance ?? Infinity) - radius);
      }
    }
  });
  let between = Infinity;
  for (const a of sampled[0]) for (const b of sampled[1]) between = Math.min(between, a.point.distanceTo(b.point) - a.radius - b.radius);
  return { hardware, wall, between };
}

const routesOf = (context: PowerCableSceneContext): CableRoute[] =>
  buildAioCoolantTubes(context).children.flatMap((child) => (child.userData.route ? [child.userData.route as CableRoute] : []));

function expectClean(context: PowerCableSceneContext) {
  const routes = routesOf(context);
  expect(routes).toHaveLength(2);
  const { hardware, wall, between } = measure(context, routes);
  expect(hardware).toBeGreaterThan(-0.0003);
  expect(wall).toBeGreaterThan(-0.0003);
  expect(between).toBeGreaterThan(-0.0003);
  return routes;
}

const populated = {
  mobo: 'atx-x870e', ram: 'trident-z5-rgb', gpu: 'rtx-5090-fe', psu: 'seasonic-focus-gx-1000', cooler: 'cm-atmos-240',
} as const;

describe('AIO hoses in a populated Fractal North', () => {
  it.each([0, 90, 180, 270] as const)('reach the radiator clear of every part with the block at %i°', async (turn) => {
    const build = await mountProduction('fractal-design-north', populated, { aioHoseOrientationDeg: turn });
    expect(build.plan.mounts.map(({ kind }) => kind)).toEqual(expect.arrayContaining(['ram', 'gpu', 'psu', 'aio_radiator']));
    expectClean(build.context);
  }, 30_000);
});

describe('AIO hose work budget', () => {
  it.each([
    'fractal-design-north', 'fractal-design-meshify-2', 'fractal-design-define-7', 'fractal-design-north-xl',
    'hyte-x50', 'dan-a4-h2o', 'formd-t1',
  ])('is enough for every block orientation in %s', async (id) => {
    const { defaultSelection } = seed.cases.find((entry) => entry.id === id)!;
    for (const turn of [0, 90, 180, 270] as const) {
      const selection = { ...defaultSelection, cooler: 'cm-atmos-240', fan_top: null };
      expectClean((await mountProduction(id, selection, { aioHoseOrientationDeg: turn })).context);
    }
  }, 30_000);

  it('is enough for the build that needs the most', async () => {
    const id = 'mcprue-apollo-s-v5';
    const { defaultSelection } = seed.cases.find((entry) => entry.id === id)!;
    expectClean((await mountProduction(id, { ...defaultSelection, cooler: 'krakencore240', fan_top: null })).context);
  }, 30_000);

  it.each(['cm-atmos-240', 'krakencore240'])('ends the search for a way through a closed wall with %s', async (cooler) => {
    const { context } = await mountProduction('hyte-x50', { ...populated, cooler });
    const [pump, radiator] = ['port_tube_1', 'port_rad_1'].map((name) => {
      const marker = [...context.mountedHardware.values()].flatMap((part) => part.getObjectByName(name) ?? [])[0];
      return marker.getWorldPosition(new THREE.Vector3());
    });
    const axis = (['x', 'y', 'z'] as const).reduce((a, b) => (
      Math.abs(radiator[b] - pump[b]) > Math.abs(radiator[a] - pump[a]) ? b : a));
    const wall = new THREE.Mesh(new THREE.BoxGeometry(2, 2, 2));
    wall.scale[axis] = 0.0015;
    wall.position.lerpVectors(pump, radiator, 0.5);
    wall.updateMatrixWorld(true);
    const blocked = { ...context, obstacles: undefined, mountedHardware: new Map([...context.mountedHardware, ['wall', wall]]) };

    const start = performance.now();
    expect(routesOf(blocked)).toEqual([]);
    // About 0.3 s, and 9 to 13 s without the budget. The limit leaves room for a busy machine.
    expect(performance.now() - start).toBeLessThan(2000);
  }, 60_000);
});

describe('radiator outlets', () => {
  const EK = '/models/EK-Nucleus-CR240-White-Rad-82267970.glb';
  /** The EK radiator with outlets that were never turned, so that they say nothing about where the hose leaves. */
  async function unturned() {
    setRuntimeCatalog(HARDWARE_CATALOG.map((item) => (item.id === 'cm-atmos-240' ? { ...item, radiatorGlbUrl: EK } : item)));
    const build = await mountProduction('fractal-design-north', { mobo: 'atx-x870e', cooler: 'cm-atmos-240' });
    const radiator = build.host.mountedHardware.get('socket_rad_top')!.group;
    const ports = [1, 2].map((n) => radiator.getObjectByName(`port_rad_${n}`)!);
    for (const port of ports) port.quaternion.identity();
    build.caseRoot.updateMatrixWorld(true);
    return { build, radiator, ports };
  }
  /** Unit direction in which each hose leaves the radiator. */
  const exits = (context: PowerCableSceneContext, ports: THREE.Object3D[]) => {
    const routes = routesOf(context);
    expect(routes).toHaveLength(2);
    return ports.map((marker) => {
      const at = context.caseRoot.worldToLocal(marker.getWorldPosition(new THREE.Vector3()));
      const [route, t] = routes.flatMap((r) => [0, 1].map((end) => [r, end] as const))
        .sort((a, b) => a[0].curve.getPointAt(a[1]).distanceTo(at) - b[0].curve.getPointAt(b[1]).distanceTo(at))[0];
      const near = route.curve.getPointAt(t ? 1 - 0.008 / route.curve.getLength() : 0.008 / route.curve.getLength());
      return near.sub(at).normalize();
    });
  };

  it('leave the body into the case when the markers were never turned', async () => {
    const { build, ports } = await unturned();
    for (const exit of exits(build.context, ports)) expect(exit.y).toBeLessThan(0.3);
    expectClean(build.context);
  }, 30_000);

  it('turn away from a part in the way, and follow markers that were turned', async () => {
    const { build, radiator, ports } = await unturned();
    // Outlets on the lower edge of the tank's end can leave either into the case or towards its rear (-Z).
    const end = new THREE.Box3().setFromObject(radiator, true);
    for (const port of ports) {
      const at = port.getWorldPosition(new THREE.Vector3());
      port.parent!.worldToLocal(at.setZ(end.min.z));
      port.position.copy(at);
    }
    build.caseRoot.updateMatrixWorld(true);
    const { context } = build;
    for (const exit of exits(context, ports)) expect(exit.y).toBeLessThan(-0.7);

    const middle = ports[0].getWorldPosition(new THREE.Vector3()).lerp(ports[1].getWorldPosition(new THREE.Vector3()), 0.5);
    const blocker = new THREE.Mesh(new THREE.BoxGeometry(0.09, 0.006, 0.02));
    blocker.position.copy(middle).y -= 0.013;
    blocker.updateMatrixWorld(true);
    const blocked = { ...context, mountedHardware: new Map([...context.mountedHardware, ['blocker', blocker]]) };
    for (const exit of exits(blocked, ports)) expect(exit.z).toBeLessThan(-0.7);
    expectClean(blocked);

    // Turned markers count, so these point out of the tank's end although the way into the case is free.
    for (const port of ports) port.quaternion.setFromAxisAngle(new THREE.Vector3(0, 0, 1), Math.PI / 2);
    build.caseRoot.updateMatrixWorld(true);
    for (const exit of exits(context, ports)) expect(exit.z).toBeLessThan(-0.7);
  }, 30_000);

  it('stay inside the case and clear of the neighbours, whichever way the marker points', () => {
    const V = (x: number, y: number, z: number) => new THREE.Vector3(x, y, z);
    const box = (min: THREE.Vector3, max: THREE.Vector3, key = 'other') => ({ key, box: new THREE.Box3(min, max) });
    // An outlet on the edge between the end (+Z) and the inner face (+Y) of the body.
    const port = { host: 'rad', position: V(0.02, 0.027, 0.138), normal: V(0, 0, 1) };
    const body = box(V(-0.06, 0, -0.138), V(0.06, 0.027, 0.138), 'rad');
    const above = box(V(-0.06, 0.035, 0.1), V(0.06, 0.05, 0.16));
    const roomy = new THREE.Box3(V(-0.2, -0.01, -0.3), V(0.2, 0.4, 0.3));
    const tight = new THREE.Box3(roomy.min, V(0.2, 0.4, 0.15));
    const exit = (authored: boolean, caseBox: THREE.Box3, ...others: (typeof body)[]) =>
      outwardRadiatorNormal(port, new THREE.Matrix4(), [body, ...others], caseBox, authored).toArray();
    expect(exit(true, roomy)).toEqual([0, 0, 1]);
    expect(exit(true, tight)).toEqual([0, 1, 0]);
    expect(exit(false, roomy)).toEqual([0, 1, 0]);
    expect(exit(false, roomy, above)).toEqual([0, 0, 1]);
    // Nowhere to go: the marker is the best guess left.
    expect(exit(false, tight, above)).toEqual([0, 0, 1]);
  });
});

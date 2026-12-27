import * as THREE from 'three';
import { describe, expect, it } from 'vitest';
import { buildAioCoolantTubes } from '../../src/engine/assembly/aioBuilder';
import {
  alignAioRadiatorTank,
  computeAioBlockUnifiedYawRad,
  detectAioBlockHoseLocalDir,
  detectAioRadiatorTankLocalDir,
} from '../../src/engine/assembly/aioOrientation';
import { addFallbackBlockPorts, seatHardware, type HardwareMountHost } from '../../src/engine/assembly/hardwareMounter';
import { mountToSocket } from '../../src/engine/assembly/matingSystem';
import { buildProceduralPart } from '../../src/engine/assembly/proceduralHardware';
import { seatPart } from '../../src/engine/assembly/variableMounting';
import { getCatalogItem } from '../../src/engine/domain/hardwareCatalog';
import { DEFAULT_STUDIO_CONFIG } from '../../src/engine/domain/presets';
import type { CaseId, MountOptions } from '../../src/engine/domain/types';
import { loadModel, mountBuild } from './datum-scene';

const defaults = DEFAULT_STUDIO_CONFIG.mountOptions;
const aio = getCatalogItem('cm-atmos-240')!;
const V = (x: number, y: number, z: number) => new THREE.Vector3(x, y, z);

type Port = { at: THREE.Vector3; exit?: THREE.Vector3 };
function model(prefix: string, size: THREE.Vector3, ports: Port[], shift = V(0, 0, 0)): THREE.Group {
  const group = new THREE.Group();
  const mesh = new THREE.Mesh(new THREE.BoxGeometry(size.x, size.y, size.z));
  mesh.position.set(0, size.y / 2, 0).add(shift);
  group.add(mesh);
  ports.forEach(({ at, exit }, i) => {
    const marker = new THREE.Object3D();
    marker.name = `${prefix}_${i + 1}`;
    marker.position.copy(at).add(shift);
    if (exit) marker.quaternion.setFromUnitVectors(V(0, 0, 1), exit);
    group.add(marker);
  });
  return group;
}
/** A block whose hoses leave on `side`. */
const block = (side: THREE.Vector3, prefix = 'port_tube') => {
  const across = V(side.z, 0, side.x).multiplyScalar(0.013);
  return model(prefix, V(0.07, 0.05, 0.07), [-1, 1].map((s) => ({
    at: side.clone().multiplyScalar(0.036).addScaledVector(across, s).setY(0.024), exit: side,
  })));
};
const sides = { '+X': V(1, 0, 0), '-X': V(-1, 0, 0), '+Z': V(0, 0, 1), '-Z': V(0, 0, -1) };

/** Where the hoses of a seated block leave, in the case. */
function hoseDir(part: THREE.Object3D): THREE.Vector3 {
  return detectAioBlockHoseLocalDir(part)!.applyQuaternion(part.getWorldQuaternion(new THREE.Quaternion()));
}

describe('waterblock hose side', () => {
  it.each(Object.entries(sides))('is read from ports on %s', (_name, side) => {
    expect(detectAioBlockHoseLocalDir(block(side))!.dot(side)).toBeCloseTo(1);
    expect(detectAioBlockHoseLocalDir(block(side, 'aio_port_block'))!.dot(side)).toBeCloseTo(1);
  });

  it.each(['Atmos240-Black-Block', 'Atmos240-White-Block', 'KrakenCore240-Block'])('is +X in %s', async (name) => {
    expect(detectAioBlockHoseLocalDir(await loadModel(`/models/${name}.glb`))!.x).toBe(1);
  });

  it('is measured from the body centre and ignores how the part is seated', () => {
    const size = V(0.07, 0.05, 0.07);
    const part = model('port_tube', size, [{ at: V(-0.012, 0.05, -0.03) }, { at: V(0.004, 0.05, -0.03) }], V(0, 0, 0.04));
    part.rotation.set(0.4, 1.1, -0.7);
    part.position.set(1, 2, 3);
    expect(detectAioBlockHoseLocalDir(part)!.z).toBe(-1);
  });

  it('falls back to the exit direction at a corner and to nothing for outlets centred on top', () => {
    const size = V(0.07, 0.05, 0.07);
    const corner = (exit?: THREE.Vector3) => detectAioBlockHoseLocalDir(
      model('port_tube', size, [{ at: V(0.022, 0.03, 0.02), exit }, { at: V(0.028, 0.03, 0.024), exit }]));
    expect(corner(V(0, 0, -1))!.z).toBe(-1);
    expect(corner()!.x).toBe(1);
    const top = (exit?: THREE.Vector3) => model('port_tube', size, [{ at: V(0.01, 0.05, 0), exit }, { at: V(-0.01, 0.05, 0), exit }]);
    expect(detectAioBlockHoseLocalDir(top())).toBeNull();
    expect(detectAioBlockHoseLocalDir(top(V(0, 1, 0)))).toBeNull();
    expect(detectAioBlockHoseLocalDir(new THREE.Group())).toBeNull();
    expect(computeAioBlockUnifiedYawRad(top(), new THREE.Group(), 90)).toBeCloseTo(Math.PI / 2);
  });
});

describe('unified hose direction', () => {
  // upright, inverted (DAN, T1), inverted on the other side (Apollo), and boards turned by 90° (CH170, Mood)
  const cases: CaseId[] = ['lp-p8', 'fractal-design-north', 'dan-a4-h2o', 'formd-t1', 'mcprue-apollo-s-v5',
    'deepcool-ch170', 'fractal-design-mood'];
  it.each(cases)('is the same for every block in %s', async (caseId) => {
    const { anchors } = await mountBuild(caseId, { mobo: 'rog-b850i' });
    const anchor = anchors.get('socket_cooler_cpu')!;
    const outward = V(0, 1, 0).applyQuaternion(anchor.getWorldQuaternion(new THREE.Quaternion()));
    const models = [...Object.values(sides).map((side) => block(side)), buildProceduralPart('cooler', aio, false),
      await loadModel('/models/Atmos240-Black-Block.glb'), await loadModel('/models/KrakenCore240-Block.glb')];
    for (const aioHoseOrientationDeg of [0, 90, 180, 270] as const) {
      // Seen from the open side: 0° down, then counter-clockwise (right, up, left).
      const expected = V(0, -1, 0).applyAxisAngle(outward, THREE.MathUtils.degToRad(aioHoseOrientationDeg));
      for (const part of models) {
        seatPart(anchor, part, aio, { ...defaults, aioHoseOrientationDeg }, true);
        expect(hoseDir(part).dot(expected), `${part.name} at ${aioHoseOrientationDeg}°`).toBeGreaterThan(0.999);
        expect(part.position.length()).toBe(0);
        part.removeFromParent();
      }
    }
  });

  it('uses the board -X when the board lies flat', () => {
    for (const side of Object.values(sides)) {
      const part = block(side);
      seatPart(new THREE.Group(), part, aio, defaults, true);
      expect(hoseDir(part).x).toBeCloseTo(-1);
    }
  });
});

describe('missing block ports', () => {
  it('are added on the -Z face pointing outward, whatever the body size', () => {
    const inner = model('unused', V(0.09, 0.06, 0.1), []);
    const wrapper = new THREE.Group();
    wrapper.add(inner);
    addFallbackBlockPorts(wrapper, inner);
    const port = wrapper.getObjectByName('aio_port_block_1')!;
    expect(port.position.z).toBeCloseTo(-0.062);
    expect(V(0, 0, 1).applyQuaternion(port.quaternion).z).toBeCloseTo(-1);
    expect(detectAioBlockHoseLocalDir(wrapper)!.z).toBe(-1);
  });

  it('are added next to the one that exists', () => {
    const inner = model('port_tube', V(0.07, 0.05, 0.07), [{ at: V(0.036, 0.024, 0.011), exit: V(1, 0, 0) }]);
    const wrapper = new THREE.Group();
    wrapper.add(inner);
    addFallbackBlockPorts(wrapper, inner);
    const twin = wrapper.getObjectByName('aio_port_block_2')!;
    expect(twin.position.distanceTo(V(0.036, 0.024, -0.011))).toBeLessThan(1e-6);
    expect(V(0, 0, 1).applyQuaternion(twin.quaternion).x).toBeCloseTo(1);
    expect(detectAioBlockHoseLocalDir(wrapper)!.x).toBe(1);
    const count = wrapper.children.length;
    addFallbackBlockPorts(wrapper, wrapper);
    expect(wrapper.children).toHaveLength(count);
  });
});

describe('radiators', () => {
  const rad = (tank: THREE.Vector3, exit?: THREE.Vector3) => {
    const alongX = Math.abs(tank.x) > 0;
    return model('port_rad', alongX ? V(0.277, 0.027, 0.12) : V(0.12, 0.027, 0.277), [-1, 1].map((s) => ({
      at: tank.clone().multiplyScalar(0.129).add(alongX ? V(0, 0.027, 0.018 * s) : V(0.018 * s, 0.027, 0)), exit,
    })));
  };

  it.each(Object.entries(sides))('with the hose end on %s are seated with it at +Z', (_name, tank) => {
    const part = rad(tank);
    expect(detectAioRadiatorTankLocalDir(part)!.dot(tank)).toBeCloseTo(1);
    const anchor = new THREE.Group();
    const host = { mountedHardware: new Map(), mountMeta: new Map(), glbHardwarePool: new Map(), mountOptions: defaults };
    seatHardware(host as unknown as HardwareMountHost,
      { item: aio, kind: 'aio_radiator', socketId: 'socket_rad_top', isAioRadiator: true },
      { id: 'socket_rad_top', anchor } as never, part, true);
    anchor.updateMatrixWorld(true);
    expect(part.getObjectByName('port_rad_1')!.getWorldPosition(new THREE.Vector3()).z).toBeCloseTo(0.129);
    const size = new THREE.Box3().setFromObject(part).getSize(new THREE.Vector3());
    expect(size.z).toBeGreaterThan(size.x);
  });

  it.each(['Atmos240-Black-Rad', 'KrakenCore240-Rad', 'EK-Nucleus-CR240-White-Rad-82267970'])(
    '%s already follows the datum and is not turned', async (name) => {
      const part = await loadModel(`/models/${name}.glb`);
      alignAioRadiatorTank(part);
      expect(part.quaternion.w).toBe(1);
    });

  it('without ports or with a square body are left alone', () => {
    expect(detectAioRadiatorTankLocalDir(new THREE.Group())).toBeNull();
    expect(detectAioRadiatorTankLocalDir(model('port_rad', V(0.12, 0.027, 0.12), [{ at: V(0, 0.027, 0) }]))).toBeNull();
  });

  it('turns the sideways EK port normals into the case and routes both hoses', async () => {
    const build = await mountBuild('fractal-design-north', { mobo: 'rog-b850i', cooler: aio.id });
    const old = build.mounted.get('socket_rad_top')!;
    const anchor = old.parent!;
    old.removeFromParent();
    const ek = await loadModel('/models/EK-Nucleus-CR240-White-Rad-82267970.glb');
    mountToSocket(anchor, ek);
    build.mounted.set('socket_rad_top', ek);
    seatPart(build.anchors.get('socket_cooler_cpu')!, build.mounted.get('socket_cooler_cpu') as THREE.Group, aio, defaults, true);
    build.caseRoot.updateMatrixWorld(true);
    const routes = buildAioCoolantTubes({ ...build, mountedHardware: build.mounted }).children
      .flatMap((node) => (node.userData.route ? [node.userData.route] : []));
    expect(routes).toHaveLength(2);
    const into = V(0, 1, 0).applyQuaternion(anchor.quaternion);
    for (const route of routes) {
      const port = route.ports.find((p: { host: string }) => p.host === 'socket_rad_top');
      expect(port.normal.dot(into)).toBeGreaterThan(0.99);
    }
  });
});

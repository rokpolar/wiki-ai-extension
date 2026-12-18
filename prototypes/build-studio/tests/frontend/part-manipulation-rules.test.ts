import { describe, expect, it } from 'vitest';
import * as THREE from 'three';
import {
  computeNextRotateSpec,
  computePullOutVector,
  findNearestSnapTarget,
  findNearestSnapTargetScreen,
  findSnapTargetsForSocket,
  projectDragToRailOffsetMm,
} from '../../src/engine/assembly/partManipulationRules';
import { formatSocketLabel } from '../../src/engine/assembly/socketOverlay';
import { boardLocalExplodeDelta } from '../../src/engine/assembly/socketManager';
import type { SocketFrame } from '../../src/engine/assembly/matingSystem';
import type { SnapTargetCandidate } from '../../src/engine/domain/interactionTypes';
import type { HardwareCatalogItem, MountOptions } from '../../src/engine/domain/types';

const OPTS: MountOptions = {
  psuPosition: 'front',
  psuFlip: false,
  gpuMountMode: 'horizontal',
  fanTopDirection: 'exhaust',
  fanRearDirection: 'exhaust',
  fanRailOffsetMm: 0,
  aioHoseOrientationDeg: 0,
  coolerOrientationDeg: 0,
};
const opts = (over: Partial<MountOptions> = {}): MountOptions => ({ ...OPTS, ...over });

const part = (over: Partial<HardwareCatalogItem> & Pick<HardwareCatalogItem, 'category'>): HardwareCatalogItem => ({
  id: 'p', name: 'p', brand: 'b', subtitle: '', socketId: 's', specs: {}, ...over,
});
const sfxPsu = part({ category: 'psu', mountInterface: 'psu.sfx.v1' });
const atxPsu = part({ category: 'psu', mountInterface: 'psu.atx.v1' });
const gpu = part({ category: 'gpu' });
const airCooler = part({ category: 'cooler', specs: { coolerStyle: 'air' } } as Partial<HardwareCatalogItem> & Pick<HardwareCatalogItem, 'category'>);
const aioCooler = part({ category: 'cooler', coolerStyle: 'aio' } as Partial<HardwareCatalogItem> & Pick<HardwareCatalogItem, 'category'>);

const frame = (name: string, over: Partial<SocketFrame> = {}): SocketFrame => ({
  name,
  mountInterface: '',
  compatibleInterfaces: [],
  spineFactor: 0,
  extraTravel: [0, 0, 0],
  position: new THREE.Vector3(),
  quaternion: new THREE.Quaternion(),
  ...over,
});

type SocketEntry = { anchor: THREE.Object3D; frame: SocketFrame };
function socketMap(specs: [string, Partial<SocketFrame>, [number, number, number]][], parentOffset = new THREE.Vector3()) {
  const root = new THREE.Group();
  root.position.copy(parentOffset);
  const map = new Map<string, SocketEntry>();
  for (const [name, over, pos] of specs) {
    const anchor = new THREE.Object3D();
    anchor.name = name;
    anchor.position.set(...pos);
    root.add(anchor);
    map.set(name, { anchor, frame: frame(name, over) });
  }
  return map;
}

const psuSockets = (radGroup?: string) => socketMap([
  ['socket_psu_sfx', { mountInterface: 'psu.sfx.v1' }, [0.1, 0, 0]],
  ['socket_psu_sfx_side', { mountInterface: 'psu.sfx.v1' }, [0, 0.2, 0]],
  ['socket_psu_atx', { mountInterface: 'psu.atx.v1' }, [0, 0, 0.3]],
  ['socket_rad_top', { mountInterface: 'rad.240.v1', exclusiveGroup: radGroup }, [0, 0.4, 0]],
], new THREE.Vector3(1, 0, 0));

describe('computeNextRotateSpec', () => {
  it('toggles PSU fan flip', () => {
    expect(computeNextRotateSpec('psu', sfxPsu, 'lp-p8', opts())).toEqual({ label: 'PSU 팬 반전', patch: { psuFlip: true } });
    expect(computeNextRotateSpec('psu', sfxPsu, 'lp-p8', opts({ psuFlip: true })))
      .toEqual({ label: 'PSU 팬 원위치', patch: { psuFlip: false } });
  });

  it('toggles GPU mount mode only on non-sandwich cases with vertical support', () => {
    expect(computeNextRotateSpec('gpu', gpu, 'ncase-m2-round', opts()))
      .toEqual({ label: 'GPU 수직 장착', patch: { gpuMountMode: 'vertical' } });
    expect(computeNextRotateSpec('gpu', gpu, 'ncase-m2-round', opts({ gpuMountMode: 'vertical' })))
      .toEqual({ label: 'GPU 수평 장착', patch: { gpuMountMode: 'horizontal' } });
    expect(computeNextRotateSpec('gpu', gpu, 'dan-a4-h2o', opts())).toBeNull();
    expect(computeNextRotateSpec('gpu', gpu, 'formd-t1', opts())).toBeNull();
  });

  it('cycles AIO hose orientation through 0/90/180/270', () => {
    const seq: MountOptions['aioHoseOrientationDeg'][] = [0, 90, 180, 270];
    seq.forEach((deg, i) => {
      expect(computeNextRotateSpec('cooler', aioCooler, 'lp-p8', opts({ aioHoseOrientationDeg: deg })))
        .toEqual({ label: 'AIO 호스 90° 회전', patch: { aioHoseOrientationDeg: seq[(i + 1) % 4] } });
    });
    expect(computeNextRotateSpec('aio_radiator', null, 'lp-p8', opts({ aioHoseOrientationDeg: 270 })))
      .toEqual({ label: 'AIO 호스 90° 회전', patch: { aioHoseOrientationDeg: 0 } });
  });

  it('toggles air cooler orientation 0 ↔ 90', () => {
    expect(computeNextRotateSpec('cooler', airCooler, 'lp-p8', opts()))
      .toEqual({ label: '쿨러 90° 회전', patch: { coolerOrientationDeg: 90 } });
    expect(computeNextRotateSpec('cooler', airCooler, 'lp-p8', opts({ coolerOrientationDeg: 90 })))
      .toEqual({ label: '쿨러 90° 회전', patch: { coolerOrientationDeg: 0 } });
  });

  it('flips top and rear fan airflow', () => {
    expect(computeNextRotateSpec('fan_top', null, 'lp-p8', opts()))
      .toEqual({ label: '흡기로 반전', patch: { fanTopDirection: 'intake' } });
    expect(computeNextRotateSpec('fan_top', null, 'lp-p8', opts({ fanTopDirection: 'intake' })))
      .toEqual({ label: '배기로 반전', patch: { fanTopDirection: 'exhaust' } });
    expect(computeNextRotateSpec('fan_rear', null, 'lp-p8', opts()))
      .toEqual({ label: '흡기로 반전', patch: { fanRearDirection: 'intake' } });
    expect(computeNextRotateSpec('fan_rear', null, 'lp-p8', opts({ fanRearDirection: 'intake' })))
      .toEqual({ label: '배기로 반전', patch: { fanRearDirection: 'exhaust' } });
  });

  it('has no rotation for motherboard and RAM', () => {
    expect(computeNextRotateSpec('mobo', null, 'lp-p8', opts())).toBeNull();
    expect(computeNextRotateSpec('ram', null, 'lp-p8', opts())).toBeNull();
  });
});

describe('findSnapTargetsForSocket', () => {
  const base = { caseId: 'ncase-m2-round' as const, mountOptions: opts(), aioActive: false };

  it('lists the other SFX PSU sockets with their mount-option patches and world positions', () => {
    const targets = findSnapTargetsForSocket({ ...base, currentSocketId: 'socket_psu_sfx', category: 'psu', item: sfxPsu, sockets: psuSockets() });
    expect(targets.map((t) => [t.socketId, t.mountOptionPatch])).toEqual([
      ['socket_psu_sfx_side', { psuPosition: 'side' }],
      ['socket_psu_atx', { psuPosition: 'atx-adapter' }],
    ]);
    expect(targets[0].position[0]).toBeCloseTo(1);
    expect(targets[0].position[1]).toBeCloseTo(0.2);
    expect(targets[1].position[2]).toBeCloseTo(0.3);
    expect(targets[0].label).toBe(formatSocketLabel('socket_psu_sfx_side', 'ncase-m2-round'));

    const fromAtx = findSnapTargetsForSocket({ ...base, currentSocketId: 'socket_psu_atx', category: 'psu', item: sfxPsu, sockets: psuSockets() });
    expect(fromAtx.map((t) => t.socketId)).toEqual(['socket_psu_sfx', 'socket_psu_sfx_side']);
    expect(fromAtx[0].mountOptionPatch).toEqual({ psuPosition: 'front' });
  });

  it('drops the side bracket when an active AIO radiator claims the side bay', () => {
    const blocked = findSnapTargetsForSocket({ ...base, aioActive: true, currentSocketId: 'socket_psu_sfx', category: 'psu', item: sfxPsu, sockets: psuSockets('side_bay') });
    expect(blocked.map((t) => t.socketId)).toEqual(['socket_psu_atx']);
    const inactive = findSnapTargetsForSocket({ ...base, aioActive: false, currentSocketId: 'socket_psu_sfx', category: 'psu', item: sfxPsu, sockets: psuSockets('side_bay') });
    expect(inactive.map((t) => t.socketId)).toContain('socket_psu_sfx_side');
  });

  it('offers no targets for non-SFX PSUs', () => {
    expect(findSnapTargetsForSocket({ ...base, currentSocketId: 'socket_psu_atx', category: 'psu', item: atxPsu, sockets: psuSockets() })).toEqual([]);
  });

  it('swaps GPU between horizontal and vertical sockets', () => {
    const sockets = socketMap([
      ['socket_gpu_pcie', { mountInterface: 'pcie.x16.v1' }, [0, 0.1, 0]],
      ['socket_gpu_vertical', { mountInterface: 'gpu.vertical.v1' }, [0, 0.1, 0.05]],
    ]);
    const toVertical = findSnapTargetsForSocket({ ...base, currentSocketId: 'socket_gpu_pcie', category: 'gpu', item: gpu, sockets });
    expect(toVertical).toHaveLength(1);
    expect(toVertical[0]).toMatchObject({ socketId: 'socket_gpu_vertical', mountOptionPatch: { gpuMountMode: 'vertical' } });
    const toHorizontal = findSnapTargetsForSocket({ ...base, currentSocketId: 'socket_gpu_vertical', category: 'gpu', item: gpu, sockets });
    expect(toHorizontal.map((t) => [t.socketId, t.mountOptionPatch])).toEqual([['socket_gpu_pcie', { gpuMountMode: 'horizontal' }]]);
    expect(findSnapTargetsForSocket({ ...base, caseId: 'dan-a4-h2o', currentSocketId: 'socket_gpu_pcie', category: 'gpu', item: gpu, sockets })).toEqual([]);
  });
});

describe('findNearestSnapTarget', () => {
  const cand = (socketId: string, position: [number, number, number]): SnapTargetCandidate =>
    ({ socketId, label: socketId, position, mountOptionPatch: {} });
  const list = [cand('a', [0, 0, 0]), cand('b', [0.05, 0, 0]), cand('c', [1, 0, 0])];

  it('returns the closest candidate within the radius', () => {
    expect(findNearestSnapTarget(new THREE.Vector3(0.04, 0, 0), list)?.socketId).toBe('b');
    expect(findNearestSnapTarget(new THREE.Vector3(0.01, 0, 0), list)?.socketId).toBe('a');
  });

  it('returns null outside the radius', () => {
    expect(findNearestSnapTarget(new THREE.Vector3(0.5, 0, 0), list)).toBeNull();
    expect(findNearestSnapTarget(new THREE.Vector3(0, 0.08, 0), list)).toBeNull();
    expect(findNearestSnapTarget(new THREE.Vector3(0, 0.08, 0), list, 0.1)?.socketId).toBe('a');
    expect(findNearestSnapTarget(new THREE.Vector3(), [])).toBeNull();
  });
});

describe('projectDragToRailOffsetMm', () => {
  const rail = { axis: new THREE.Vector3(1, 0, 0), min: -20, max: 30 };

  it('projects the drag delta onto the rail axis in mm', () => {
    expect(projectDragToRailOffsetMm(new THREE.Vector3(), new THREE.Vector3(0.01, 0.5, -0.5), 5, rail)).toBe(15);
  });

  it('rotates the axis by the parent world quaternion', () => {
    const q = new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(0, 0, 1), Math.PI / 2); // x → y
    expect(projectDragToRailOffsetMm(new THREE.Vector3(), new THREE.Vector3(0.01, 0, 0), 0, rail, q)).toBe(0);
    expect(projectDragToRailOffsetMm(new THREE.Vector3(), new THREE.Vector3(0, 0.012, 0), 0, rail, q)).toBe(12);
  });

  it('clamps to the rail bounds', () => {
    expect(projectDragToRailOffsetMm(new THREE.Vector3(), new THREE.Vector3(1, 0, 0), 0, rail)).toBe(30);
    expect(projectDragToRailOffsetMm(new THREE.Vector3(), new THREE.Vector3(-1, 0, 0), 0, rail)).toBe(-20);
  });

  it('rounds to integer mm', () => {
    expect(projectDragToRailOffsetMm(new THREE.Vector3(), new THREE.Vector3(0.0034, 0, 0), 0, rail)).toBe(3);
    expect(projectDragToRailOffsetMm(new THREE.Vector3(), new THREE.Vector3(0.0036, 0, 0), 0, rail)).toBe(4);
  });
});

describe('computePullOutVector', () => {
  it('prefers the socket extraTravel direction', () => {
    const anchor = new THREE.Object3D();
    anchor.position.set(5, 5, 5);
    const v = computePullOutVector(anchor, frame('s', { extraTravel: [0, 0.3, 0.4] }), new THREE.Vector3());
    expect(v.x).toBeCloseTo(0);
    expect(v.y).toBeCloseTo(0.095 * 0.6);
    expect(v.z).toBeCloseTo(0.095 * 0.8);
  });

  it('falls back to the outward direction from the case centre', () => {
    const parent = new THREE.Group();
    parent.position.set(1, 0, 0);
    const anchor = new THREE.Object3D();
    anchor.position.set(0, 0.2, 0);
    parent.add(anchor);
    const v = computePullOutVector(anchor, frame('s', { extraTravel: [0.001, 0, 0] }), new THREE.Vector3(1, 0, 0), 0.1);
    expect(v.toArray().map((n) => Number(n.toFixed(6)))).toEqual([0, 0.1, 0]);
  });

  it('uses +Z when the anchor sits at the case centre', () => {
    const anchor = new THREE.Object3D();
    const v = computePullOutVector(anchor, frame('s'), new THREE.Vector3());
    expect(v.toArray()).toEqual([0, 0, 0.095]);
  });

  it('rotates child-socket extraTravel by the parent board quaternion (matches boardLocalExplodeDelta)', () => {
    const parentQ = new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(0, 1, 0), Math.PI / 2);
    const extraTravel: [number, number, number] = [0, 0, 0.04];
    const v = computePullOutVector(new THREE.Object3D(), frame('s', { extraTravel }), new THREE.Vector3(), 0.1, { parentQuaternion: parentQ });
    const expected = boardLocalExplodeDelta(parentQ, extraTravel, 1).normalize().multiplyScalar(0.1);
    expect(v.x).toBeCloseTo(expected.x, 9);
    expect(v.y).toBeCloseTo(expected.y, 9);
    expect(v.z).toBeCloseTo(expected.z, 9);
    expect(v.x).toBeCloseTo(0.1); // +Z rotated 90° about Y → +X
    // Without the parent quaternion the legacy (unrotated) direction is kept.
    const legacy = computePullOutVector(new THREE.Object3D(), frame('s', { extraTravel }), new THREE.Vector3(), 0.1);
    expect(legacy.toArray().map((n) => Number(n.toFixed(6)))).toEqual([0, 0, 0.1]);
  });

  it('converts the outward fallback into socketRoot local space', () => {
    const socketRoot = new THREE.Group();
    socketRoot.position.set(2, 0, 0);
    socketRoot.quaternion.setFromAxisAngle(new THREE.Vector3(0, 1, 0), Math.PI / 2); // local +X → world -Z
    const anchor = new THREE.Object3D();
    anchor.position.set(0.3, 0, 0); // local +X
    socketRoot.add(anchor);
    const caseCenterWorld = new THREE.Vector3(2, 0, 0);
    const local = computePullOutVector(anchor, frame('s'), caseCenterWorld, 0.1, { socketRoot });
    expect(local.toArray().map((n) => Number(n.toFixed(6)))).toEqual([0.1, 0, 0]);
    // Legacy behaviour (no socketRoot) returns the world-space direction instead.
    const world = computePullOutVector(anchor, frame('s'), caseCenterWorld, 0.1);
    expect(world.toArray().map((n) => Number(n.toFixed(6)))).toEqual([0, 0, -0.1]);
    // Degenerate: anchor at case centre → +Z.
    const centred = new THREE.Object3D();
    socketRoot.add(centred);
    expect(computePullOutVector(centred, frame('s'), caseCenterWorld, 0.1, { socketRoot }).toArray()).toEqual([0, 0, 0.1]);
  });
});

describe('findNearestSnapTargetScreen', () => {
  const W = 800;
  const H = 600;
  const cand = (socketId: string, position: [number, number, number]): SnapTargetCandidate =>
    ({ socketId, label: socketId, position, mountOptionPatch: {} });
  const makeCamera = () => {
    const camera = new THREE.PerspectiveCamera(50, W / H, 0.01, 10);
    camera.position.set(0, 0, 0.6);
    camera.lookAt(0, 0, 0);
    camera.updateMatrixWorld();
    return camera;
  };
  const toScreen = (camera: THREE.Camera, p: [number, number, number]) => {
    const ndc = new THREE.Vector3(...p).project(camera);
    return { x: (ndc.x * 0.5 + 0.5) * W, y: (-ndc.y * 0.5 + 0.5) * H };
  };

  // Front socket near the camera, side socket 120 mm deeper — beyond the 75 mm world-space snap radius.
  const front = cand('socket_psu_sfx', [-0.05, 0, 0.06]);
  const side = cand('socket_psu_sfx_side', [0.08, 0.02, -0.06]);
  const behind = cand('socket_behind', [0, 0, 1]);

  it('snaps to sockets at very different camera depths when the pointer is over their ring', () => {
    const camera = makeCamera();
    expect(Math.abs(front.position[2] - side.position[2])).toBeCloseTo(0.12);
    for (const target of [front, side]) {
      const px = toScreen(camera, target.position);
      const hit = findNearestSnapTargetScreen({
        pointerPx: { x: px.x + 10, y: px.y - 8 },
        camera, viewportWidth: W, viewportHeight: H, candidates: [front, side],
      });
      expect(hit?.socketId).toBe(target.socketId);
    }
    // The world-space finder misses the deep socket from a pointer ray hit at the front depth.
    const sidePx = toScreen(camera, side.position);
    expect(sidePx.x).toBeGreaterThan(0);
    expect(findNearestSnapTarget(new THREE.Vector3(side.position[0], side.position[1], front.position[2]), [side])).toBeNull();
  });

  it('ignores candidates outside the pixel threshold or behind the camera', () => {
    const camera = makeCamera();
    const px = toScreen(camera, front.position);
    const base = { camera, viewportWidth: W, viewportHeight: H };
    expect(findNearestSnapTargetScreen({ ...base, pointerPx: { x: px.x + 80, y: px.y }, candidates: [front] })).toBeNull();
    expect(findNearestSnapTargetScreen({ ...base, pointerPx: { x: px.x + 80, y: px.y }, candidates: [front], thresholdPx: 100 })?.socketId)
      .toBe(front.socketId);
    // `behind` projects to the screen centre but sits behind the camera (z = 1 > camera z = 0.6).
    expect(findNearestSnapTargetScreen({ ...base, pointerPx: { x: W / 2, y: H / 2 }, candidates: [behind] })).toBeNull();
    expect(findNearestSnapTargetScreen({ ...base, pointerPx: { x: 0, y: 0 }, candidates: [] })).toBeNull();
    expect(findNearestSnapTargetScreen({ ...base, viewportWidth: 0, pointerPx: { x: px.x, y: px.y }, candidates: [front] })).toBeNull();
  });

  it('applies anchorScreenOffsetPx to the probe position', () => {
    const camera = makeCamera();
    const px = toScreen(camera, side.position);
    const base = { camera, viewportWidth: W, viewportHeight: H, candidates: [front, side] };
    const pointerPx = { x: px.x - 120, y: px.y + 90 };
    expect(findNearestSnapTargetScreen({ ...base, pointerPx })).toBeNull();
    expect(findNearestSnapTargetScreen({ ...base, pointerPx, anchorScreenOffsetPx: { x: 120, y: -90 } })?.socketId)
      .toBe(side.socketId);
  });

  it('breaks near-ties in favour of the candidate closer to the camera', () => {
    const camera = makeCamera();
    // Two candidates on the same camera ray project to the same pixel; the nearer one must win.
    const near = cand('near', [0, 0, 0.2]);
    const far = cand('far', [0, 0, -0.2]);
    const hit = findNearestSnapTargetScreen({ camera, viewportWidth: W, viewportHeight: H, pointerPx: { x: W / 2, y: H / 2 }, candidates: [far, near] });
    expect(hit?.socketId).toBe('near');
  });
});

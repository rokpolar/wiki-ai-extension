import * as THREE from 'three';
import { describe, expect, it } from 'vitest';
import {
  canFitFanAtSocket,
  clampFanOffsetAgainstNeighbors,
  computeEffectiveFanRail,
  computeSafeFanRailRange,
  computeSafeRangeForMountedFan,
  fanZoneOfSocket,
  getFanSizeMm,
  isFanSocket,
  moveFanBetweenSockets,
  patchFanSlot,
  resolveFanSlotDirection,
  resolveAllFanSlotOffsets,
  resolveFanSlotOffsetMm,
  type EffectiveFanRail,
  type MountedFanNeighbor,
} from '../../src/engine/assembly/fanSlotLayout';
import type { SocketFrame } from '../../src/engine/assembly/matingSystem';
import { DEFAULT_STUDIO_CONFIG } from '../../src/engine/domain/presets';
import type { HardwareCatalogItem, MountOptions } from '../../src/engine/domain/types';
import { sanitizeMountOptions } from '../../src/utils/studioConfig';

const baseOptions = (extra: Partial<MountOptions> = {}): MountOptions => ({
  ...DEFAULT_STUDIO_CONFIG.mountOptions,
  ...extra,
});

/** Top-facing (+Y normal) socket frame at `[x, y, z]` meters. */
function frame(name: string, position: [number, number, number], opts: {
  quaternion?: THREE.Quaternion;
  rail?: SocketFrame['rail'];
} = {}): SocketFrame {
  return {
    name,
    mountInterface: 'fan.120.v1',
    compatibleInterfaces: [],
    rail: opts.rail,
    spineFactor: 0,
    extraTravel: [0, 0, 0],
    position: new THREE.Vector3(...position),
    quaternion: opts.quaternion ?? new THREE.Quaternion(),
  };
}

const framesOf = (...list: SocketFrame[]) => new Map(list.map((f) => [f.name, f]));

const topRow3 = () => framesOf(
  frame('socket_fan_top_1', [-0.12, 0.4, 0]),
  frame('socket_fan_top_2', [0, 0.4, 0]),
  frame('socket_fan_top_3', [0.12, 0.4, 0]),
);

describe('fan zone parsing', () => {
  it.each([
    ['socket_fan_top_1', 'top'],
    ['socket_fan_bottom_2', 'bottom'],
    ['socket_fan_front_3', 'front'],
    ['socket_fan_rear_1', 'rear'],
    ['socket_fan_side_1', 'side'],
  ])('%s → %s', (id, zone) => {
    expect(fanZoneOfSocket(id)).toBe(zone);
    expect(isFanSocket(id)).toBe(true);
  });

  it.each(['socket_gpu_1', 'socket_rad_top', 'socket_fan_misc_1', 'fan_top_1', 'socket_fan_top'])(
    '%s is not a fan socket', (id) => {
      expect(fanZoneOfSocket(id)).toBeNull();
      expect(isFanSocket(id)).toBe(false);
    });
});

describe('resolveFanSlotDirection', () => {
  it('prefers the per-slot override', () => {
    const options = baseOptions({ fanSlots: { socket_fan_top_1: { direction: 'intake' }, socket_fan_front_1: { direction: 'exhaust' } } });
    expect(resolveFanSlotDirection('socket_fan_top_1', options)).toBe('intake');
    expect(resolveFanSlotDirection('socket_fan_front_1', options)).toBe('exhaust');
  });

  it('falls back to the global top/rear directions', () => {
    const options = baseOptions({ fanTopDirection: 'intake', fanRearDirection: 'exhaust' });
    expect(resolveFanSlotDirection('socket_fan_top_2', options)).toBe('intake');
    expect(resolveFanSlotDirection('socket_fan_rear_1', options)).toBe('exhaust');
    expect(resolveFanSlotDirection('socket_fan_rear_1', baseOptions({ fanRearDirection: 'intake' }))).toBe('intake');
  });

  it('defaults front/bottom/side to intake', () => {
    const options = baseOptions({ fanTopDirection: 'exhaust', fanRearDirection: 'exhaust' });
    for (const id of ['socket_fan_front_1', 'socket_fan_bottom_1', 'socket_fan_side_1']) {
      expect(resolveFanSlotDirection(id, options)).toBe('intake');
    }
  });
});

describe('computeEffectiveFanRail', () => {
  it('prefers an explicit rail datum and collects collinear peers', () => {
    const frames = framesOf(
      frame('socket_fan_top_1', [0, 0.4, 0], { rail: { axis: new THREE.Vector3(0, 0, 2), min: -30, max: 30 } }),
      frame('socket_fan_top_2', [0, 0.4, 0.12]),
      frame('socket_fan_top_3', [0.1, 0.4, 0.12]),
      frame('socket_fan_rear_1', [0, 0.4, -0.12]),
    );
    const rail = computeEffectiveFanRail('socket_fan_top_1', frames)!;
    expect(rail.explicit).toBe(true);
    expect([rail.min, rail.max]).toEqual([-30, 30]);
    expect(rail.axis.toArray()).toEqual([0, 0, 1]);
    expect(rail.peerSocketIds).toEqual(['socket_fan_top_2']);
  });

  it('returns null for a lone fixed slot, a missing frame or a non-fan socket', () => {
    const frames = framesOf(frame('socket_fan_rear_1', [0, 0.2, -0.2]), frame('socket_gpu_1', [0, 0.2, 0]));
    expect(computeEffectiveFanRail('socket_fan_rear_1', frames)).toBeNull();
    expect(computeEffectiveFanRail('socket_fan_top_9', frames)).toBeNull();
    expect(computeEffectiveFanRail('socket_gpu_1', frames)).toBeNull();
  });

  it('infers a 3-slot bracket [-120, 0, +120]', () => {
    const frames = topRow3();
    const r1 = computeEffectiveFanRail('socket_fan_top_1', frames)!;
    const r2 = computeEffectiveFanRail('socket_fan_top_2', frames)!;
    const r3 = computeEffectiveFanRail('socket_fan_top_3', frames)!;
    expect([r1.min, r1.max]).toEqual([0, 240]);
    expect([r2.min, r2.max]).toEqual([-120, 120]);
    expect([r3.min, r3.max]).toEqual([-240, 0]);
    for (const r of [r1, r2, r3]) expect(r.explicit).toBe(false);
    expect(r2.peerSocketIds.sort()).toEqual(['socket_fan_top_1', 'socket_fan_top_3']);
    expect(Math.abs(r1.axis.x)).toBeCloseTo(1);
  });

  it('infers a 2-slot bracket [-60, +60]', () => {
    const facingFront = new THREE.Quaternion().setFromUnitVectors(new THREE.Vector3(0, 1, 0), new THREE.Vector3(0, 0, 1));
    const frames = framesOf(
      frame('socket_fan_front_1', [0, -0.06, 0.2], { quaternion: facingFront }),
      frame('socket_fan_front_2', [0, 0.06, 0.2], { quaternion: facingFront }),
    );
    const r1 = computeEffectiveFanRail('socket_fan_front_1', frames)!;
    const r2 = computeEffectiveFanRail('socket_fan_front_2', frames)!;
    expect([r1.min, r1.max]).toEqual([0, 120]);
    expect([r2.min, r2.max]).toEqual([-120, 0]);
    expect(r1.peerSocketIds).toEqual(['socket_fan_front_2']);
  });

  it('does not group fans mounted on a differently oriented face', () => {
    const tilted = new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(1, 0, 0), Math.PI / 2);
    const frames = framesOf(
      frame('socket_fan_top_1', [-0.06, 0.4, 0]),
      frame('socket_fan_top_2', [0.06, 0.4, 0], { quaternion: tilted }),
    );
    expect(computeEffectiveFanRail('socket_fan_top_1', frames)).toBeNull();
    expect(computeEffectiveFanRail('socket_fan_top_2', frames)).toBeNull();
  });

  it('does not group sockets of another zone or another plane depth', () => {
    const frames = framesOf(
      frame('socket_fan_top_1', [-0.06, 0.4, 0]),
      frame('socket_fan_bottom_1', [0.06, 0.4, 0]),
      frame('socket_fan_top_2', [0.06, 0.43, 0]),
    );
    expect(computeEffectiveFanRail('socket_fan_top_1', frames)).toBeNull();
  });
});

describe('resolveFanSlotOffsetMm', () => {
  const inferred: EffectiveFanRail = { axis: new THREE.Vector3(1, 0, 0), min: -120, max: 120, explicit: false, peerSocketIds: [] };
  const explicit: EffectiveFanRail = { ...inferred, min: -30, max: 30, explicit: true };

  it('uses the clamped per-slot offset first', () => {
    const options = baseOptions({ fanSlots: { socket_fan_top_2: { railOffsetMm: 400.4 } } });
    expect(resolveFanSlotOffsetMm('socket_fan_top_2', inferred, options)).toBe(120);
    expect(resolveFanSlotOffsetMm('socket_fan_top_2', explicit, options)).toBe(30);
  });

  it('falls back to the global offset only on explicit rails', () => {
    const options = baseOptions({ fanRailOffsetMm: 12.6 });
    expect(resolveFanSlotOffsetMm('socket_fan_top_2', explicit, options)).toBe(13);
    expect(resolveFanSlotOffsetMm('socket_fan_top_2', inferred, options)).toBe(0);
  });
});

describe('neighbour-aware rail clamping', () => {
  const frames = topRow3();
  const rail2 = computeEffectiveFanRail('socket_fan_top_2', frames)!;
  const rail1 = computeEffectiveFanRail('socket_fan_top_1', frames)!;
  const pos = (id: string) => frames.get(id)!.position;
  const nb = (id: string, currentOffsetMm = 0, fanSizeMm = 120): MountedFanNeighbor =>
    ({ socketId: id, basePosition: pos(id), currentOffsetMm, fanSizeMm });

  it('lets a lone middle fan use the whole bracket', () => {
    const params = { basePosition: pos('socket_fan_top_2'), currentOffsetMm: 0, fanSizeMm: 120, rail: rail2, neighbors: [] };
    expect(computeSafeFanRailRange(params)).toEqual([-120, 120]);
    expect(clampFanOffsetAgainstNeighbors(500, params)).toBe(120);
  });

  it('stops the middle fan against a mounted left neighbour', () => {
    const params = { basePosition: pos('socket_fan_top_2'), currentOffsetMm: 0, fanSizeMm: 120, rail: rail2, neighbors: [nb('socket_fan_top_1')] };
    expect(computeSafeFanRailRange(params)).toEqual([0, 120]);
    expect(clampFanOffsetAgainstNeighbors(-1, params)).toBe(0);
    expect(clampFanOffsetAgainstNeighbors(120, params)).toBe(120);
  });

  it('pins the middle fan when both neighbours are mounted', () => {
    const params = {
      basePosition: pos('socket_fan_top_2'), currentOffsetMm: 0, fanSizeMm: 120, rail: rail2,
      neighbors: [nb('socket_fan_top_1'), nb('socket_fan_top_3')],
    };
    expect(computeSafeFanRailRange(params)).toEqual([0, 0]);
    expect(clampFanOffsetAgainstNeighbors(-50, params)).toBe(0);
    expect(clampFanOffsetAgainstNeighbors(50, params)).toBe(0);
  });

  it('slides the left fan right only until it touches the middle fan', () => {
    const blocked = { basePosition: pos('socket_fan_top_1'), currentOffsetMm: 0, fanSizeMm: 120, rail: rail1, neighbors: [nb('socket_fan_top_2')] };
    expect(computeSafeFanRailRange(blocked)).toEqual([0, 0]);
    const shifted = { ...blocked, neighbors: [nb('socket_fan_top_2', 60)] };
    expect(computeSafeFanRailRange(shifted)).toEqual([0, 60]);
    expect(clampFanOffsetAgainstNeighbors(200, shifted)).toBe(60);
  });

  it('uses the mean fan size as the minimum gap for mixed 140/120 fans', () => {
    const params = { basePosition: pos('socket_fan_top_2'), currentOffsetMm: 0, fanSizeMm: 140, rail: rail2, neighbors: [nb('socket_fan_top_1')] };
    expect(computeSafeFanRailRange(params)).toEqual([10, 120]);
    expect(clampFanOffsetAgainstNeighbors(0, params)).toBe(10);
  });

  it('pins to the current offset when already overlapping', () => {
    const params = { basePosition: pos('socket_fan_top_2'), currentOffsetMm: 5.4, fanSizeMm: 140, rail: rail2, neighbors: [nb('socket_fan_top_1'), nb('socket_fan_top_3')] };
    expect(computeSafeFanRailRange(params)).toEqual([5, 5]);
  });
});

describe('getFanSizeMm', () => {
  const item = (specs: HardwareCatalogItem['specs']) => ({ specs }) as HardwareCatalogItem;
  it('prefers fanSizeMm, then widthMm, then the default', () => {
    expect(getFanSizeMm(item({ fanSizeMm: 140, widthMm: 120 }))).toBe(140);
    expect(getFanSizeMm(item({ widthMm: 92 }))).toBe(92);
    expect(getFanSizeMm(item({}))).toBe(120);
    expect(getFanSizeMm(null, 140)).toBe(140);
    expect(getFanSizeMm(undefined)).toBe(120);
  });
});

describe('fanSlots patch helpers', () => {
  it('patchFanSlot merges immutably', () => {
    const options = baseOptions({ fanSlots: { socket_fan_top_1: { partId: 'a', direction: 'intake' }, socket_fan_rear_1: { partId: 'b' } } });
    const snapshot = structuredClone(options.fanSlots);
    const patch = patchFanSlot(options, 'socket_fan_top_1', { railOffsetMm: 20, direction: 'exhaust' });
    expect(patch.fanSlots).toEqual({
      socket_fan_top_1: { partId: 'a', direction: 'exhaust', railOffsetMm: 20 },
      socket_fan_rear_1: { partId: 'b' },
    });
    expect(options.fanSlots).toEqual(snapshot);
    expect(patch.fanSlots).not.toBe(options.fanSlots);
  });

  it('patchFanSlot creates entries and deletes fully cleared ones', () => {
    const created = patchFanSlot(baseOptions(), 'socket_fan_front_1', { partId: null });
    expect(created.fanSlots).toEqual({ socket_fan_front_1: { partId: null } });
    const options = baseOptions({ fanSlots: { socket_fan_top_1: { direction: 'intake' } } });
    const cleared = patchFanSlot(options, 'socket_fan_top_1', { direction: undefined });
    expect(cleared.fanSlots).toEqual({});
    const partial = patchFanSlot(
      baseOptions({ fanSlots: { socket_fan_top_1: { partId: 'a', railOffsetMm: 30 } } }),
      'socket_fan_top_1', { railOffsetMm: undefined },
    );
    expect(partial.fanSlots).toEqual({ socket_fan_top_1: { partId: 'a' } });
  });

  it('moveFanBetweenSockets empties the source and fills the target', () => {
    const options = baseOptions({
      fanSlots: { socket_fan_top_1: { partId: 'fan-a', direction: 'exhaust', railOffsetMm: 40 }, socket_fan_rear_1: { partId: 'fan-b' } },
    });
    const snapshot = structuredClone(options.fanSlots);
    const patch = moveFanBetweenSockets(options, 'socket_fan_top_1', 'socket_fan_front_2', 'fan-a', 'intake');
    expect(patch.fanSlots).toEqual({
      socket_fan_top_1: { partId: null },
      socket_fan_front_2: { partId: 'fan-a', direction: 'intake', railOffsetMm: 0 },
      socket_fan_rear_1: { partId: 'fan-b' },
    });
    expect(options.fanSlots).toEqual(snapshot);
  });
});

describe('sanitizeMountOptions fanSlots', () => {
  it('keeps valid entries and filters invalid keys, prototype keys and NaN', () => {
    const raw = JSON.parse(`{
      "fanSlots": {
        "socket_fan_top_1": { "partId": "fan-a", "direction": "intake", "railOffsetMm": 33.6 },
        "socket_fan_front_2": { "partId": null },
        "socket_fan_side_1": { "railOffsetMm": 9999 },
        "socket_gpu_1": { "partId": "x" },
        "__proto__": { "partId": "evil" },
        "socket_fan_rear_1": { "railOffsetMm": null, "direction": "sideways" },
        "socket_fan_bottom_1": "nope"
      }
    }`);
    raw.fanSlots.socket_fan_rear_2 = { railOffsetMm: Number.NaN };
    const out = sanitizeMountOptions(raw);
    expect(out.fanSlots).toEqual({
      socket_fan_top_1: { partId: 'fan-a', direction: 'intake', railOffsetMm: 34 },
      socket_fan_front_2: { partId: null },
      socket_fan_side_1: { railOffsetMm: 600 },
    });
    expect(Object.prototype.hasOwnProperty.call(out.fanSlots, '__proto__')).toBe(false);
    expect(({} as Record<string, unknown>).partId).toBeUndefined();
  });

  it('omits fanSlots when nothing survives', () => {
    expect(sanitizeMountOptions({ fanSlots: { bad: { partId: 'x' } } }).fanSlots).toBeUndefined();
    expect(sanitizeMountOptions({ fanSlots: [] }).fanSlots).toBeUndefined();
  });
});

describe('Astra review regressions', () => {
  const T1 = 'socket_fan_top_1';
  const T2 = 'socket_fan_top_2';
  const T3 = 'socket_fan_top_3';
  const sizes = (...ids: string[]) => new Map(ids.map((id) => [id, 120]));

  it('P1-9: positions an opposite-direction explicit-rail neighbour correctly', () => {
    // Fan A at x=-0.12 on a +X rail; neighbour B at x=+0.12 on a -X rail, slid 60mm along -X (world x=+0.06).
    const plusX: EffectiveFanRail = { axis: new THREE.Vector3(1, 0, 0), min: 0, max: 240, explicit: true, peerSocketIds: [T2] };
    const neighbor: MountedFanNeighbor = {
      socketId: T2, basePosition: new THREE.Vector3(0.12, 0.4, 0), currentOffsetMm: 60, fanSizeMm: 120,
      axis: new THREE.Vector3(-1, 0, 0),
    };
    const params = { basePosition: new THREE.Vector3(-0.12, 0.4, 0), currentOffsetMm: 0, fanSizeMm: 120, rail: plusX, neighbors: [neighbor] };
    // B sits at +60mm world, so A may travel until its center is at -60mm: offset 60.
    expect(computeSafeFanRailRange(params)).toEqual([0, 60]);
    // Without the axis it would wrongly be read as +X (+180mm world) → 180.
    expect(computeSafeFanRailRange({ ...params, neighbors: [{ ...neighbor, axis: undefined }] })).toEqual([0, 180]);
  });

  it('P1-9: infers the fan size from the mount interface when dimensions are missing', () => {
    const item = (mountInterface: string) => ({ specs: {}, mountInterface }) as HardwareCatalogItem;
    expect(getFanSizeMm(item('fan.140.v1'))).toBe(140);
    expect(getFanSizeMm(item('fan.180.v1'))).toBe(180);
    expect(getFanSizeMm(item('fan.92.v1'))).toBe(92);
    expect(getFanSizeMm(item('fan.80.v1'))).toBe(80);
    expect(getFanSizeMm(item('fan.120.v1'))).toBe(120);
    expect(getFanSizeMm(item('fan.weird.v1'), 140)).toBe(140);
    expect(getFanSizeMm({ specs: { fanSizeMm: 120 }, mountInterface: 'fan.140.v1' } as HardwareCatalogItem)).toBe(120);
  });

  it('P1-1: resolveAllFanSlotOffsets clamps overlapping fanSlots into a collision-free layout', () => {
    const frames = topRow3();
    const options = baseOptions({ fanSlots: { [T1]: { railOffsetMm: 100 }, [T2]: { railOffsetMm: 0 } } });
    const out = resolveAllFanSlotOffsets({ frames, mountedFanSizes: sizes(T1, T2), options });
    expect(out.get(T1)).toBe(0);
    expect(out.get(T2)).toBe(0);
    const s1 = -120 + out.get(T1)!;
    const s2 = 0 + out.get(T2)!;
    expect(s2 - s1).toBeGreaterThanOrEqual(120);
    expect(out.has(T3)).toBe(false);
  });

  it('P1-1: honours non-conflicting moves of adjacent fans in the same direction', () => {
    const frames = topRow3();
    const options = baseOptions({ fanSlots: { [T1]: { railOffsetMm: 60 }, [T2]: { railOffsetMm: 60 } } });
    const out = resolveAllFanSlotOffsets({ frames, mountedFanSizes: sizes(T1, T2), options });
    expect([out.get(T1), out.get(T2)]).toEqual([60, 60]);
    expect(computeSafeRangeForMountedFan({ socketId: T1, frames, mountedFanSizes: sizes(T1, T2), options, resolvedOffsets: out }))
      .toEqual([0, 60]);
    expect(computeSafeRangeForMountedFan({ socketId: T2, frames, mountedFanSizes: sizes(T1, T2), options })).toEqual([60, 120]);
  });

  it('P1-2: canFitFanAtSocket rejects a slot occupied by a slid-over neighbour unless that fan is moving', () => {
    const frames = topRow3();
    const options = baseOptions({ fanSlots: { [T1]: { railOffsetMm: 120 } } });
    const mounted = sizes(T1);
    expect(resolveAllFanSlotOffsets({ frames, mountedFanSizes: mounted, options }).get(T1)).toBe(120);
    const base = { fanSizeMm: 120, frames, mountedFanSizes: mounted, options };
    expect(canFitFanAtSocket({ ...base, targetSocketId: T2 })).toBe(false);
    expect(canFitFanAtSocket({ ...base, targetSocketId: T2, excludeSocketId: T1 })).toBe(true);
    expect(canFitFanAtSocket({ ...base, targetSocketId: T3 })).toBe(true);
    expect(canFitFanAtSocket({ ...base, targetSocketId: 'socket_fan_top_9' })).toBe(false);
  });

  it('P2-1: does not infer a diagonal rail across a 2×2 fan grid', () => {
    const frames = framesOf(
      frame('socket_fan_bottom_1', [-0.06, 0, -0.06]),
      frame('socket_fan_bottom_2', [0.06, 0, -0.06]),
      frame('socket_fan_bottom_3', [-0.06, 0, 0.06]),
      frame('socket_fan_bottom_4', [0.06, 0, 0.06]),
    );
    for (const id of frames.keys()) expect(computeEffectiveFanRail(id, frames)).toBeNull();
  });

  it('P2-3: sanitizeMountOptions keeps a 280mm offset and rejects unsupported zones', () => {
    const out = sanitizeMountOptions({
      fanSlots: {
        socket_fan_top_1: { railOffsetMm: 280 },
        socket_fan_unknown_1: { partId: 'x' },
      },
    });
    expect(out.fanSlots).toEqual({ socket_fan_top_1: { railOffsetMm: 280 } });
  });
});

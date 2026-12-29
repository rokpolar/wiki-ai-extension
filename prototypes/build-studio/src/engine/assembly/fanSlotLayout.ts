import * as THREE from 'three';
import type { SocketFrame } from './matingSystem';
import type {
  FanSlotOverride,
  FanZoneId,
  HardwareCatalogItem,
  MountOptions,
  PartFinishId,
  SocketId,
} from '../domain/types';

/**
 * Fan-1B — per-socket fan slot layout for every fan zone.
 *
 *  - Zone parsing (`socket_fan_<zone>_*`) and per-slot airflow direction.
 *  - Effective slide rail: an explicit `rail_*` datum wins; otherwise a rail is inferred from a row of
 *    coplanar, collinear sibling fan sockets (a multi-fan bracket) so a fan can slide between its peers
 *    without ever leaving the bracket.
 *  - Neighbour-aware clamping so two mounted fans never overlap on the same rail.
 *  - Immutable `fanSlots` patch helpers.
 */

const FAN_ZONE_PATTERN = /^socket_fan_(top|bottom|front|rear|side)_/;

/** Same mounting face when the socket normals are this aligned (~16°). */
const NORMAL_DOT_MIN = 0.96;
/** Max offset (m) along the shared normal for sockets to count as the same bracket plane. */
const PLANE_TOLERANCE_M = 0.015;
/** Max perpendicular deviation (m) from the bracket line. */
const LINE_TOLERANCE_M = 0.02;
const MIN_AXIS_LENGTH_M = 1e-4;

const UP = new THREE.Vector3(0, 1, 0);

export function fanZoneOfSocket(socketId: SocketId): FanZoneId | null {
  const match = FAN_ZONE_PATTERN.exec(socketId);
  return match ? (match[1] as FanZoneId) : null;
}

export function isFanSocket(socketId: SocketId): boolean {
  return fanZoneOfSocket(socketId) !== null;
}

export function resolveFanSlotDirection(
  socketId: SocketId,
  options: MountOptions,
  authoredDefaultDir?: 'intake' | 'exhaust',
): 'intake' | 'exhaust' {
  const override = options.fanSlots?.[socketId]?.direction;
  if (override === 'intake' || override === 'exhaust') return override;
  const zone = fanZoneOfSocket(socketId);
  if (zone === 'rear') return options.fanRearDirection;
  if (zone === 'top') return options.fanTopDirection;
  return authoredDefaultDir ?? 'intake';
}

export interface EffectiveFanRail {
  /** Unit slide direction in the parent (case) space. */
  axis: THREE.Vector3;
  /** Travel bounds in mm relative to the socket's authored position. */
  min: number;
  max: number;
  /** `true` when authored via `rail_*` extras, `false` when inferred from a bracket row. */
  explicit: boolean;
  /** Other fan sockets sharing this rail line. */
  peerSocketIds: SocketId[];
}

const normalOf = (frame: SocketFrame): THREE.Vector3 => UP.clone().applyQuaternion(frame.quaternion).normalize();

/** Perpendicular distance (m) of `point` from the line through `origin` along unit `axis`. */
function distanceFromLine(point: THREE.Vector3, origin: THREE.Vector3, axis: THREE.Vector3): number {
  const delta = point.clone().sub(origin);
  return delta.sub(axis.clone().multiplyScalar(delta.dot(axis))).length();
}

/** Deterministic axis sign: the dominant component is positive. */
function canonicalizeAxis(axis: THREE.Vector3): THREE.Vector3 {
  const components = [axis.x, axis.y, axis.z];
  let dominant = 0;
  for (let i = 1; i < 3; i++) if (Math.abs(components[i]) > Math.abs(components[dominant])) dominant = i;
  return components[dominant] < 0 ? axis.negate() : axis;
}

/** Fan sockets in the same zone whose mounting face is parallel to `frame`'s. */
function sameFaceSockets(
  socketId: SocketId,
  zone: FanZoneId,
  normal: THREE.Vector3,
  frames: ReadonlyMap<SocketId, SocketFrame>
): Array<[SocketId, SocketFrame]> {
  const out: Array<[SocketId, SocketFrame]> = [];
  for (const [id, other] of frames) {
    if (id !== socketId && fanZoneOfSocket(id) !== zone) continue;
    if (normalOf(other).dot(normal) < NORMAL_DOT_MIN) continue;
    out.push([id, other]);
  }
  return out;
}

export function computeEffectiveFanRail(
  socketId: SocketId,
  frames: ReadonlyMap<SocketId, SocketFrame>
): EffectiveFanRail | null {
  const frame = frames.get(socketId);
  const zone = fanZoneOfSocket(socketId);
  if (!frame || !zone) return null;
  const normal = normalOf(frame);

  if (frame.rail) {
    const axis = frame.rail.axis.clone().normalize();
    const peerSocketIds = sameFaceSockets(socketId, zone, normal, frames)
      .filter(([id, other]) => id !== socketId && distanceFromLine(other.position, frame.position, axis) <= LINE_TOLERANCE_M)
      .map(([id]) => id);
    return { axis, min: frame.rail.min, max: frame.rail.max, explicit: true, peerSocketIds };
  }

  const coplanar = sameFaceSockets(socketId, zone, normal, frames).filter(
    ([, other]) => Math.abs(other.position.clone().sub(frame.position).dot(normal)) <= PLANE_TOLERANCE_M
  );
  if (coplanar.length < 2) return null;

  let bestA = coplanar[0][1].position;
  let bestB = coplanar[1][1].position;
  let bestDist = -1;
  for (let i = 0; i < coplanar.length; i++) {
    for (let j = i + 1; j < coplanar.length; j++) {
      const d = coplanar[i][1].position.distanceTo(coplanar[j][1].position);
      if (d > bestDist) {
        bestDist = d;
        bestA = coplanar[i][1].position;
        bestB = coplanar[j][1].position;
      }
    }
  }
  if (bestDist < MIN_AXIS_LENGTH_M) return null;
  const axis = canonicalizeAxis(bestB.clone().sub(bestA).normalize());

  const row = coplanar.filter(([, other]) => distanceFromLine(other.position, bestA, axis) <= LINE_TOLERANCE_M);
  // Only a single straight bracket is unambiguous. A 2×2 grid (or any multi-row layout) would otherwise
  // yield a diagonal "rail" between its two farthest sockets.
  if (row.length < 2 || row.length !== coplanar.length || !row.some(([id]) => id === socketId)) return null;

  const projections = row.map(([, other]) => other.position.dot(axis) * 1000);
  const rowMinS = Math.min(...projections);
  const rowMaxS = Math.max(...projections);
  const sMe = frame.position.dot(axis) * 1000;
  return {
    axis,
    min: Math.round(rowMinS - sMe),
    max: Math.round(rowMaxS - sMe),
    explicit: false,
    peerSocketIds: row.map(([id]) => id).filter((id) => id !== socketId),
  };
}

const clampRound = (value: number, min: number, max: number): number =>
  THREE.MathUtils.clamp(Math.round(value), min, max);

export function resolveFanSlotOffsetMm(socketId: SocketId, rail: EffectiveFanRail, options: MountOptions): number {
  const slotOffset = options.fanSlots?.[socketId]?.railOffsetMm;
  if (typeof slotOffset === 'number' && Number.isFinite(slotOffset)) return clampRound(slotOffset, rail.min, rail.max);
  if (rail.explicit && Number.isFinite(options.fanRailOffsetMm)) {
    return clampRound(options.fanRailOffsetMm, rail.min, rail.max);
  }
  return 0;
}

export interface MountedFanNeighbor {
  socketId: SocketId;
  basePosition: THREE.Vector3;
  currentOffsetMm: number;
  fanSizeMm: number;
  /**
   * Slide axis the neighbour's `currentOffsetMm` is measured along. Defaults to the rail's axis; pass the
   * neighbour's own rail axis when it may point the opposite way (e.g. an explicit `-X` rail vs `+X`).
   */
  axis?: THREE.Vector3;
}

export function computeSafeFanRailRange(params: {
  basePosition: THREE.Vector3;
  currentOffsetMm: number;
  fanSizeMm: number;
  rail: EffectiveFanRail;
  neighbors: readonly MountedFanNeighbor[];
}): [number, number] {
  const { basePosition, currentOffsetMm, fanSizeMm, rail, neighbors } = params;
  let safeMin = rail.min;
  let safeMax = rail.max;
  const sMe = basePosition.dot(rail.axis) * 1000;
  const sCur = sMe + currentOffsetMm;
  for (const nb of neighbors) {
    const nbAxis = nb.axis ?? rail.axis;
    const nbWorld = nb.basePosition.clone().addScaledVector(nbAxis, nb.currentOffsetMm / 1000);
    const sNb = nbWorld.dot(rail.axis) * 1000;
    const minGap = (fanSizeMm + nb.fanSizeMm) / 2;
    if (sCur <= sNb) safeMax = Math.min(safeMax, Math.floor(sNb - minGap - sMe));
    else safeMin = Math.max(safeMin, Math.ceil(sNb + minGap - sMe));
  }
  if (safeMin > safeMax) {
    const pinned = clampRound(currentOffsetMm, rail.min, rail.max);
    return [pinned, pinned];
  }
  return [safeMin, safeMax];
}

export function clampFanOffsetAgainstNeighbors(
  desiredOffsetMm: number,
  params: Parameters<typeof computeSafeFanRailRange>[0]
): number {
  const [safeMin, safeMax] = computeSafeFanRailRange(params);
  return THREE.MathUtils.clamp(Math.round(desiredOffsetMm), safeMin, safeMax);
}

const FAN_INTERFACE_SIZE_MM: Readonly<Record<string, number>> = {
  'fan.140.v1': 140,
  'fan.180.v1': 180,
  'fan.92.v1': 92,
  'fan.80.v1': 80,
};

export function getFanSizeMm(item: HardwareCatalogItem | null | undefined, defaultMm = 120): number {
  const fromSpecs = item?.specs.fanSizeMm ?? item?.specs.widthMm;
  if (fromSpecs !== undefined) return fromSpecs;
  const iface = item?.mountInterface;
  return (iface && FAN_INTERFACE_SIZE_MM[iface]) || defaultMm;
}

const DEFAULT_FAN_SIZE_MM = 120;
/** Overlap tolerance (mm) for the snap/mount fit check — touching fans are fine. */
const FIT_TOLERANCE_MM = 0.5;

const naturalCompare = (a: string, b: string): number => a.localeCompare(b, undefined, { numeric: true });

interface FanLayoutContext {
  frames: ReadonlyMap<SocketId, SocketFrame>;
  mountedFanSizes: ReadonlyMap<SocketId, number>;
  rails: Map<SocketId, EffectiveFanRail | null>;
}

function railOf(ctx: FanLayoutContext, socketId: SocketId): EffectiveFanRail | null {
  if (!ctx.rails.has(socketId)) ctx.rails.set(socketId, computeEffectiveFanRail(socketId, ctx.frames));
  return ctx.rails.get(socketId) ?? null;
}

/** Mounted rail peers of `socketId` at their given offsets (unknown offsets count as the authored 0mm). */
function mountedNeighbors(
  ctx: FanLayoutContext,
  rail: EffectiveFanRail,
  offsets: ReadonlyMap<SocketId, number>,
  excludeSocketId?: SocketId
): MountedFanNeighbor[] {
  const out: MountedFanNeighbor[] = [];
  for (const peerId of rail.peerSocketIds) {
    if (peerId === excludeSocketId || !ctx.mountedFanSizes.has(peerId)) continue;
    const peerFrame = ctx.frames.get(peerId);
    if (!peerFrame) continue;
    out.push({
      socketId: peerId,
      basePosition: peerFrame.position,
      currentOffsetMm: offsets.get(peerId) ?? 0,
      fanSizeMm: ctx.mountedFanSizes.get(peerId) ?? DEFAULT_FAN_SIZE_MM,
      axis: railOf(ctx, peerId)?.axis,
    });
  }
  return out;
}

/**
 * Single source of truth for the final rail offset of every mounted fan.
 *
 * Fans are settled in natural socket order. Pass 1 clamps each fan's desired offset against already-settled
 * peers (at their settled offsets) and not-yet-settled peers (at their authored 0mm position), so no fan ever
 * lands on a slot a later fan still occupies. Pass 2 relaxes each fan toward its desired offset against the
 * now fully-settled layout; every step keeps the layout overlap-free. Whatever `fanSlots` came in (restored,
 * imported, stale), the result never has two fans overlapping on a rail.
 */
export function resolveAllFanSlotOffsets(params: {
  frames: ReadonlyMap<SocketId, SocketFrame>;
  mountedFanSizes: ReadonlyMap<SocketId, number>;
  options: MountOptions;
}): Map<SocketId, number> {
  const { frames, mountedFanSizes, options } = params;
  const ctx: FanLayoutContext = { frames, mountedFanSizes, rails: new Map() };
  const resolved = new Map<SocketId, number>();
  const mountedIds = [...frames.keys()]
    .filter((id) => isFanSocket(id) && mountedFanSizes.has(id))
    .sort(naturalCompare);

  const settle = (id: SocketId, currentOffsetMm: number): number => {
    const rail = railOf(ctx, id);
    const frame = frames.get(id);
    if (!rail || !frame) return 0;
    return clampFanOffsetAgainstNeighbors(resolveFanSlotOffsetMm(id, rail, options), {
      basePosition: frame.position,
      currentOffsetMm,
      fanSizeMm: mountedFanSizes.get(id) ?? DEFAULT_FAN_SIZE_MM,
      rail,
      neighbors: mountedNeighbors(ctx, rail, resolved),
    });
  };

  for (const id of mountedIds) resolved.set(id, settle(id, 0));
  for (const id of mountedIds) resolved.set(id, settle(id, resolved.get(id) ?? 0));
  return resolved;
}

/**
 * Safe slide range (mm) for a mounted fan against its mounted rail peers, or `null` when the socket has no
 * rail. Shared by the socket manager, the interactive drag controller and the socket popover.
 */
export function computeSafeRangeForMountedFan(params: {
  socketId: SocketId;
  frames: ReadonlyMap<SocketId, SocketFrame>;
  mountedFanSizes: ReadonlyMap<SocketId, number>;
  options: MountOptions;
  resolvedOffsets?: ReadonlyMap<SocketId, number>;
}): [number, number] | null {
  const { socketId, frames, mountedFanSizes, options } = params;
  const ctx: FanLayoutContext = { frames, mountedFanSizes, rails: new Map() };
  const frame = frames.get(socketId);
  const rail = railOf(ctx, socketId);
  if (!frame || !rail) return null;
  const offsets = params.resolvedOffsets ?? resolveAllFanSlotOffsets({ frames, mountedFanSizes, options });
  return computeSafeFanRailRange({
    basePosition: frame.position,
    currentOffsetMm: offsets.get(socketId) ?? resolveFanSlotOffsetMm(socketId, rail, options),
    fanSizeMm: mountedFanSizes.get(socketId) ?? DEFAULT_FAN_SIZE_MM,
    rail,
    neighbors: mountedNeighbors(ctx, rail, offsets),
  });
}

/**
 * Whether a fan of `fanSizeMm` fits at `targetSocketId`'s authored position (offset 0) without overlapping a
 * mounted rail peer that has slid into that slot. `excludeSocketId` is the fan being moved away (ignored).
 */
export function canFitFanAtSocket(params: {
  targetSocketId: SocketId;
  fanSizeMm: number;
  frames: ReadonlyMap<SocketId, SocketFrame>;
  mountedFanSizes: ReadonlyMap<SocketId, number>;
  options: MountOptions;
  excludeSocketId?: SocketId;
}): boolean {
  const { targetSocketId, fanSizeMm, frames, options, excludeSocketId } = params;
  const targetFrame = frames.get(targetSocketId);
  if (!targetFrame) return false;
  const mountedFanSizes = new Map(params.mountedFanSizes);
  mountedFanSizes.delete(targetSocketId);
  if (excludeSocketId !== undefined) mountedFanSizes.delete(excludeSocketId);
  const ctx: FanLayoutContext = { frames, mountedFanSizes, rails: new Map() };
  const rail = railOf(ctx, targetSocketId);
  if (!rail) return true;
  const offsets = resolveAllFanSlotOffsets({ frames, mountedFanSizes, options });
  const sTarget = targetFrame.position.dot(rail.axis) * 1000;
  for (const nb of mountedNeighbors(ctx, rail, offsets, excludeSocketId)) {
    const nbWorld = nb.basePosition.clone().addScaledVector(nb.axis ?? rail.axis, nb.currentOffsetMm / 1000);
    const sNb = nbWorld.dot(rail.axis) * 1000;
    if (Math.abs(sTarget - sNb) < (fanSizeMm + nb.fanSizeMm) / 2 - FIT_TOLERANCE_MM) return false;
  }
  return true;
}

function mergeSlot(base: FanSlotOverride | undefined, patch: Partial<FanSlotOverride>): FanSlotOverride | null {
  const merged: FanSlotOverride = { ...base, ...patch };
  for (const key of Object.keys(merged) as Array<keyof FanSlotOverride>) {
    if (merged[key] === undefined) delete merged[key];
  }
  return Object.keys(merged).length > 0 ? merged : null;
}

export function patchFanSlot(
  options: MountOptions,
  socketId: SocketId,
  patch: Partial<FanSlotOverride>
): Partial<MountOptions> {
  const next: Record<SocketId, FanSlotOverride> = { ...options.fanSlots };
  const merged = mergeSlot(options.fanSlots?.[socketId], patch);
  if (merged) next[socketId] = merged;
  else delete next[socketId];
  return { fanSlots: next };
}

/** `inheritedFinishId` is the color the fan shows without a finish of its own on the source socket. */
export function moveFanBetweenSockets(
  options: MountOptions,
  fromSocketId: SocketId,
  toSocketId: SocketId,
  partId: string,
  direction: 'intake' | 'exhaust',
  inheritedFinishId?: PartFinishId,
): Partial<MountOptions> {
  const next: Record<SocketId, FanSlotOverride> = { ...options.fanSlots };
  const finishId = options.fanSlots?.[fromSocketId]?.finishId ?? inheritedFinishId;
  next[fromSocketId] = { partId: null };
  next[toSocketId] = { partId, direction, railOffsetMm: 0, ...(finishId ? { finishId } : {}) };
  return { fanSlots: next };
}

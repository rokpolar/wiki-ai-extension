import * as THREE from 'three';
import { isAioCooler } from './aioBuilder';
import {
  canonicalMountInterface,
  deriveMountInterface,
  gpuSocketFrames,
  MOUNT_INTERFACES,
  socketAcceptsInterface,
  type SocketFrame,
} from './matingSystem';
import {
  canFitFanAtSocket,
  fanZoneOfSocket,
  getFanSizeMm,
  isFanSocket,
  moveFanBetweenSockets,
  patchFanSlot,
  resolveFanSlotDirection,
} from './fanSlotLayout';
import { formatSocketLabel, isPartCompatibleWithSocket } from './socketOverlay';
import { isLegacyGpuPair, patchGpuSocketSelection } from './variableMounting';
import { getCaseDefinition, getSeedCase } from '../domain/caseRegistry';
import type { SnapTargetCandidate } from '../domain/interactionTypes';
import type {
  CaseId, HardwareCatalogItem, MountOptions, PartCategory, PartFinishId, SocketId, StudioConfig,
} from '../domain/types';

/**
 * Pure rules/maths for direct manipulation of internal parts: rotate/flip, alternate-socket snapping,
 * rail drag projection and pull-out inspection vectors. No scene mutation happens here.
 */

export interface RotateSpec {
  label: string;
  patch: Partial<MountOptions>;
}

type ManipulatedCategory = PartCategory | 'aio_radiator';

function isSandwichCase(caseId: CaseId): boolean {
  try {
    return getSeedCase(caseId).layout === 'sandwich';
  } catch {
    return false;
  }
}

function canToggleGpuMount(caseId: CaseId): boolean {
  return Boolean(getCaseDefinition(caseId).supportsVerticalGpu) && !isSandwichCase(caseId);
}

function isSfxPsu(item: HardwareCatalogItem | null): item is HardwareCatalogItem {
  if (!item || item.category !== 'psu') return false;
  const iface = item.mountInterface ?? deriveMountInterface('psu', item.formFactor ?? item.specs.formFactor);
  return canonicalMountInterface(iface) === MOUNT_INTERFACES.psuSfx;
}

const flipDirection = (d: 'exhaust' | 'intake'): 'exhaust' | 'intake' => (d === 'exhaust' ? 'intake' : 'exhaust');
const directionLabel = (d: 'exhaust' | 'intake') => (d === 'exhaust' ? '흡기로 반전' : '배기로 반전');

function selectableGpuSockets(
  sockets: ReadonlyMap<SocketId, { frame: SocketFrame }>,
  caseId: CaseId,
): SocketFrame[] {
  const frameMap = new Map<SocketId, SocketFrame>();
  for (const [sid, s] of sockets) frameMap.set(sid, s.frame);
  const all = gpuSocketFrames(frameMap);
  if (isSandwichCase(caseId)) {
    return all.filter((f) => socketAcceptsInterface(f, MOUNT_INTERFACES.gpu));
  }
  return all;
}

/** The next rotate/flip step for the part, or `null` when the part has no rotation affordance. */
export function computeNextRotateSpec(
  category: ManipulatedCategory,
  item: HardwareCatalogItem | null,
  caseId: CaseId,
  mountOptions: MountOptions,
  socketId?: SocketId,
  sockets?: ReadonlyMap<SocketId, { frame: SocketFrame }>,
): RotateSpec | null {
  if (socketId && isFanSocket(socketId)) {
    const current = resolveFanSlotDirection(socketId, mountOptions, sockets?.get(socketId)?.frame.fanDefaultDir);
    return {
      label: directionLabel(current),
      patch: patchFanSlot(mountOptions, socketId, { direction: flipDirection(current) }),
    };
  }
  switch (category) {
    case 'psu':
      return {
        label: mountOptions.psuFlip ? 'PSU 팬 원위치' : 'PSU 팬 반전',
        patch: { psuFlip: !mountOptions.psuFlip },
      };
    case 'gpu': {
      if (sockets) {
        const gpuSockets = selectableGpuSockets(sockets, caseId);
        if (gpuSockets.length >= 2) {
          const ids = gpuSockets.map((f) => f.name);
          const idx = socketId ? ids.indexOf(socketId) : -1;
          const next = gpuSockets[(idx + 1) % gpuSockets.length];
          const label = isLegacyGpuPair(ids)
            ? (next.name === 'socket_gpu_vertical' ? 'GPU 수직 장착' : 'GPU 수평 장착')
            : `${formatSocketLabel(next.name, caseId, next.label)}(으)로 이동`;
          return { label, patch: patchGpuSocketSelection(next.name, ids) };
        }
      }
      if (!canToggleGpuMount(caseId)) return null;
      const vertical = mountOptions.gpuMountMode === 'vertical';
      return {
        label: vertical ? 'GPU 수평 장착' : 'GPU 수직 장착',
        patch: { gpuMountMode: vertical ? 'horizontal' : 'vertical' },
      };
    }
    case 'cooler':
    case 'aio_radiator': {
      if (category === 'aio_radiator' || isAioCooler(item)) {
        const next = ((mountOptions.aioHoseOrientationDeg + 90) % 360) as MountOptions['aioHoseOrientationDeg'];
        return { label: 'AIO 호스 90° 회전', patch: { aioHoseOrientationDeg: next } };
      }
      return {
        label: '쿨러 90° 회전',
        patch: { coolerOrientationDeg: mountOptions.coolerOrientationDeg === 90 ? 0 : 90 },
      };
    }
    case 'fan_top':
      return {
        label: directionLabel(mountOptions.fanTopDirection),
        patch: { fanTopDirection: flipDirection(mountOptions.fanTopDirection) },
      };
    case 'fan_rear':
      return {
        label: directionLabel(mountOptions.fanRearDirection),
        patch: { fanRearDirection: flipDirection(mountOptions.fanRearDirection) },
      };
    default:
      return null;
  }
}

/** Category color a fan socket falls back to; only the top and rear zones have one. */
function zoneFinishOf(socketId: SocketId, partFinishes: StudioConfig['partFinishes'] | undefined): PartFinishId | undefined {
  const zone = fanZoneOfSocket(socketId);
  return zone === 'top' ? partFinishes?.fan_top : zone === 'rear' ? partFinishes?.fan_rear : undefined;
}

/** Alternate compatible sockets the part can be dragged onto (the current socket is excluded). */
export function findSnapTargetsForSocket(params: {
  currentSocketId: SocketId;
  category: ManipulatedCategory;
  item: HardwareCatalogItem | null;
  caseId: CaseId;
  sockets: ReadonlyMap<SocketId, { anchor: THREE.Object3D; frame: SocketFrame; basePosition?: THREE.Vector3 }>;
  mountOptions: MountOptions;
  aioActive: boolean;
  /** Sockets that already hold a part; fans never snap onto them. */
  occupiedSocketIds?: ReadonlySet<SocketId>;
  /** Frame size (mm) of every mounted fan; with it, fan targets a slid rail neighbour overlaps are skipped. */
  mountedFanSizes?: ReadonlyMap<SocketId, number>;
  /** Exclusive groups already claimed by other mounted sockets; fan targets in them are skipped. */
  claimedExclusiveGroups?: ReadonlySet<string>;
  /** Category colors, so a moved fan keeps the one it showed. */
  partFinishes?: StudioConfig['partFinishes'];
}): SnapTargetCandidate[] {
  const {
    currentSocketId, category, item, caseId, sockets, mountOptions, aioActive, occupiedSocketIds,
    mountedFanSizes, claimedExclusiveGroups, partFinishes,
  } = params;
  const wanted: [SocketId, Partial<MountOptions>][] = [];
  const fanTargets = new Set<SocketId>();

  if (isFanSocket(currentSocketId)) {
    if (!item) return [];
    const itemInterface = item.mountInterface ?? deriveMountInterface(
      item.category, item.formFactor ?? item.specs.formFactor, item.specs.fanSizeMm ?? item.specs.widthMm);
    const radOnTop = aioActive && sockets.has('socket_rad_top')
      && ![...(occupiedSocketIds ?? [])].some((id) => id.startsWith('socket_rad_') && !id.startsWith('socket_rad_top'));
    const currentDir = resolveFanSlotDirection(currentSocketId, mountOptions);
    const fanSizeMm = getFanSizeMm(item);
    const covered = new Set([...sockets].flatMap(([id, { frame }]) => (occupiedSocketIds?.has(id) ? frame.coversFanSlots ?? [] : [])));
    let frames: Map<SocketId, SocketFrame> | null = null;
    for (const [id, sock] of sockets) {
      if (id === currentSocketId || !isFanSocket(id) || occupiedSocketIds?.has(id) || covered.has(id)) continue;
      if (radOnTop && id.startsWith('socket_fan_top_')) continue;
      if (sock.frame.exclusiveGroup && claimedExclusiveGroups?.has(sock.frame.exclusiveGroup)) continue;
      if (!socketAcceptsInterface(sock.frame, itemInterface)) continue;
      if (mountedFanSizes) {
        frames ??= new Map([...sockets].map(([sid, s]) => [sid, s.frame] as [SocketId, SocketFrame]));
        const fits = canFitFanAtSocket({
          targetSocketId: id,
          fanSizeMm,
          frames,
          mountedFanSizes,
          options: mountOptions,
          excludeSocketId: currentSocketId,
        });
        if (!fits) continue;
      }
      // A native fan entering a colored zone needs an explicit 'default' to stay native.
      const inherited = zoneFinishOf(currentSocketId, partFinishes)
        ?? (zoneFinishOf(id, partFinishes) ? 'default' : undefined);
      wanted.push([id, moveFanBetweenSockets(mountOptions, currentSocketId, id, item.id, currentDir, inherited)]);
      fanTargets.add(id);
    }
  } else if (category === 'psu' && isSfxPsu(item)) {
    const sfx = MOUNT_INTERFACES.psuSfx;
    const front = sockets.get('socket_psu_sfx');
    if (front && socketAcceptsInterface(front.frame, sfx)) wanted.push(['socket_psu_sfx', { psuPosition: 'front' }]);
    const side = sockets.get('socket_psu_sfx_side');
    const sideBlockedByAio = aioActive && sockets.get('socket_rad_top')?.frame.exclusiveGroup === 'side_bay';
    if (side && !sideBlockedByAio && socketAcceptsInterface(side.frame, sfx))
      wanted.push(['socket_psu_sfx_side', { psuPosition: 'side' }]);
    const atx = sockets.get('socket_psu_atx');
    if (atx && isPartCompatibleWithSocket(item, {
      socketId: 'socket_psu_atx',
      category: 'psu',
      mountInterface: atx.frame.mountInterface,
      compatibleInterfaces: atx.frame.compatibleInterfaces,
      isRadiatorSocket: false,
    })) wanted.push(['socket_psu_atx', { psuPosition: 'atx-adapter' }]);
  } else if (category === 'gpu') {
    const gpuSockets = selectableGpuSockets(sockets, caseId);
    if (gpuSockets.length >= 2) {
      const ids = gpuSockets.map((f) => f.name);
      for (const frame of gpuSockets) {
        wanted.push([frame.name, patchGpuSocketSelection(frame.name, ids)]);
      }
    } else if (canToggleGpuMount(caseId)) {
      if (sockets.has('socket_gpu_pcie')) wanted.push(['socket_gpu_pcie', { gpuMountMode: 'horizontal' }]);
      if (sockets.has('socket_gpu_vertical')) wanted.push(['socket_gpu_vertical', { gpuMountMode: 'vertical' }]);
    }
  }

  const world = new THREE.Vector3();
  const quat = new THREE.Quaternion();
  return wanted
    .filter(([socketId]) => socketId !== currentSocketId)
    .map(([socketId, patch]) => {
      const sock = sockets.get(socketId)!;
      const { anchor } = sock;
      anchor.updateWorldMatrix(true, false);
      if (fanTargets.has(socketId) && sock.basePosition && anchor.parent) {
        // The moved fan commits at railOffsetMm 0: aim at the rest base, not a stale slid anchor offset.
        // (Without a basePosition the anchor pose is the best available reference.)
        world.copy(sock.basePosition);
        anchor.parent.localToWorld(world);
      } else {
        anchor.getWorldPosition(world);
      }
      anchor.getWorldQuaternion(quat);
      return {
        socketId,
        label: formatSocketLabel(socketId, caseId, sock.frame.label),
        position: [world.x, world.y, world.z] as [number, number, number],
        quaternion: [quat.x, quat.y, quat.z, quat.w] as [number, number, number, number],
        mountOptionPatch: patch,
      };
    });
}

/** Closest candidate within `thresholdM` (meters) of `worldPoint`, else `null`. */
export function findNearestSnapTarget(
  worldPoint: THREE.Vector3,
  candidates: readonly SnapTargetCandidate[],
  thresholdM = 0.075,
): SnapTargetCandidate | null {
  let best: SnapTargetCandidate | null = null;
  let bestDistance = Infinity;
  const p = new THREE.Vector3();
  for (const candidate of candidates) {
    const d = worldPoint.distanceTo(p.fromArray(candidate.position));
    if (d < bestDistance) {
      bestDistance = d;
      best = candidate;
    }
  }
  return best && bestDistance <= thresholdM ? best : null;
}

export interface ScreenSnapParams {
  /** Pointer client offset relative to viewport top-left, in pixels. */
  pointerPx: { x: number; y: number };
  /** Optional screen-space offset from pointer to anchor center at drag start, in pixels. */
  anchorScreenOffsetPx?: { x: number; y: number };
  camera: THREE.Camera;
  viewportWidth: number;
  viewportHeight: number;
  candidates: readonly SnapTargetCandidate[];
  /** Max pixel distance on screen to snap (default 56px). */
  thresholdPx?: number;
}

/** Tie window (px) inside which the candidate nearer to the camera (smaller NDC z) wins. */
const SCREEN_SNAP_TIE_PX = 0.5;

/**
 * Screen-space snap: projects each candidate into the viewport and picks the one closest (in pixels) to the
 * pointer probe, so sockets at very different camera depths snap equally well when hovered.
 */
export function findNearestSnapTargetScreen(params: ScreenSnapParams): SnapTargetCandidate | null {
  const { pointerPx, anchorScreenOffsetPx, camera, viewportWidth, viewportHeight, candidates } = params;
  const thresholdPx = params.thresholdPx ?? 56;
  if (viewportWidth <= 0 || viewportHeight <= 0 || candidates.length === 0) return null;
  const probeX = pointerPx.x + (anchorScreenOffsetPx?.x ?? 0);
  const probeY = pointerPx.y + (anchorScreenOffsetPx?.y ?? 0);
  camera.updateMatrixWorld();
  let best: SnapTargetCandidate | null = null;
  let bestDist = Infinity;
  let bestZ = Infinity;
  const ndc = new THREE.Vector3();
  for (const candidate of candidates) {
    ndc.fromArray(candidate.position).project(camera);
    if (!Number.isFinite(ndc.z) || ndc.z < -1 || ndc.z > 1) continue;
    const sx = (ndc.x * 0.5 + 0.5) * viewportWidth;
    const sy = (-ndc.y * 0.5 + 0.5) * viewportHeight;
    const distPx = Math.hypot(sx - probeX, sy - probeY);
    if (distPx > thresholdPx) continue;
    const tie = Math.abs(distPx - bestDist) <= SCREEN_SNAP_TIE_PX;
    if ((tie && ndc.z < bestZ) || (!tie && distPx < bestDist)) {
      best = candidate;
      bestDist = distPx;
      bestZ = ndc.z;
    }
  }
  return best;
}

/** Projects a world-space drag onto the socket rail and returns the clamped, integer rail offset (mm). */
export function projectDragToRailOffsetMm(
  startWorldPoint: THREE.Vector3,
  currentWorldPoint: THREE.Vector3,
  startOffsetMm: number,
  rail: NonNullable<SocketFrame['rail']>,
  anchorParentWorldQuat?: THREE.Quaternion,
): number {
  const axis = rail.axis.clone();
  if (anchorParentWorldQuat) axis.applyQuaternion(anchorParentWorldQuat);
  if (axis.lengthSq() > 0) axis.normalize();
  const deltaMm = currentWorldPoint.clone().sub(startWorldPoint).dot(axis) * 1000;
  return Math.round(THREE.MathUtils.clamp(startOffsetMm + deltaMm, rail.min, rail.max));
}

export interface PullOutVectorOptions {
  /** Parent anchor quaternion in socketRoot space when `frame` belongs to a child socket (e.g. DIMM/cooler on mobo). */
  parentQuaternion?: THREE.Quaternion;
  /** Socket root container used to convert world-space fallback vectors into socketRoot local space. */
  socketRoot?: THREE.Object3D;
}

/** Translation (meters, socket-root/case space) that slides a part out of the case for inspection. */
export function computePullOutVector(
  anchor: THREE.Object3D,
  frame: SocketFrame,
  caseCenterWorld: THREE.Vector3,
  distanceM = 0.095,
  opts?: PullOutVectorOptions,
): THREE.Vector3 {
  const travel = new THREE.Vector3(...frame.extraTravel);
  if (travel.length() > 0.005) {
    // Same maths as socketManager.boardLocalExplodeDelta (explode = 1); inlined to keep this module scene-free.
    if (opts?.parentQuaternion) travel.applyQuaternion(opts.parentQuaternion);
    return travel.normalize().multiplyScalar(distanceM);
  }
  anchor.updateWorldMatrix(true, false);
  const anchorWorld = anchor.getWorldPosition(new THREE.Vector3());
  let outward: THREE.Vector3;
  if (opts?.socketRoot) {
    opts.socketRoot.updateWorldMatrix(true, false);
    const anchorLocal = opts.socketRoot.worldToLocal(anchorWorld);
    const centerLocal = opts.socketRoot.worldToLocal(caseCenterWorld.clone());
    outward = anchorLocal.sub(centerLocal);
  } else {
    outward = anchorWorld.sub(caseCenterWorld);
  }
  if (outward.length() < 1e-4) outward.set(0, 0, 1);
  return outward.normalize().multiplyScalar(distanceM);
}

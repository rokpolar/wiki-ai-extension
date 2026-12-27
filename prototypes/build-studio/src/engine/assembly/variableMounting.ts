import * as THREE from 'three';
import { adapters } from '../../../backend/data/sffwiki_seed.json';
import { gpuSocketFrames, mountToSocket, socketAcceptsInterface, type SocketFrame } from './matingSystem';
import { computeAioBlockUnifiedYawRad } from './aioOrientation';
import { isFanSocket, resolveFanSlotDirection } from './fanSlotLayout';
import type { HardwareCatalogItem, MountOptions, SocketId, SocketMarkerInfo } from '../domain/types';

export type Adapter = typeof adapters[number];

export function isLegacyGpuPair(socketIds: readonly SocketId[]): boolean {
  return socketIds.length === 2
    && socketIds.includes('socket_gpu_pcie')
    && socketIds.includes('socket_gpu_vertical');
}

export function resolveActiveGpuSocketId(
  gpuSockets: readonly Pick<SocketMarkerInfo, 'socketId' | 'occupied'>[],
  options: MountOptions,
): SocketId | '' {
  if (gpuSockets.length === 0) return '';
  if (options.gpuSocketId && gpuSockets.some((s) => s.socketId === options.gpuSocketId)) return options.gpuSocketId;
  const occupied = gpuSockets.find((s) => s.occupied);
  if (occupied) return occupied.socketId;
  if (options.gpuMountMode === 'vertical') {
    return gpuSockets.find((s) => s.socketId === 'socket_gpu_vertical')?.socketId
      ?? gpuSockets[1]?.socketId
      ?? gpuSockets[0].socketId;
  }
  return gpuSockets[0].socketId;
}

export function patchGpuSocketSelection(
  socketId: SocketId,
  allGpuIds?: readonly SocketId[],
): Partial<MountOptions> {
  const gpuMountMode = socketId === 'socket_gpu_vertical' ? 'vertical' : 'horizontal';
  const legacy = allGpuIds
    ? isLegacyGpuPair(allGpuIds)
    : socketId === 'socket_gpu_pcie' || socketId === 'socket_gpu_vertical';
  return legacy ? { gpuMountMode } : { gpuSocketId: socketId, gpuMountMode };
}

function mountGpuAt(host: SocketFrame, iface: string): { socketId: string; adapter?: Adapter } | undefined {
  if (socketAcceptsInterface(host, iface)) return { socketId: host.name };
  const adapter = adapters.find(a => a.childSocket === 'socket_gpu_pcie');
  if (adapter && socketAcceptsInterface(host, adapter.mountInterface)) return { socketId: host.name, adapter };
  return undefined;
}

/** `chassis` are the sockets of the case itself, without those a board brings along. */
export function chooseMount(frames: ReadonlyMap<string, SocketFrame>, item: HardwareCatalogItem,
  iface: string, options: MountOptions, chassis: ReadonlyMap<string, SocketFrame> = frames,
): { socketId: string; adapter?: Adapter } | undefined {
  const psu = item.category === 'psu' && iface === 'psu.sfx.v1';
  const side = frames.get('socket_psu_sfx_side');
  if (psu && options.psuPosition === 'side' && side && socketAcceptsInterface(side, iface))
    return { socketId: 'socket_psu_sfx_side' };
  const usePlate = psu && (options.psuPosition === 'atx-adapter' || !frames.has('socket_psu_sfx'));
  if (usePlate) {
    const host = frames.get('socket_psu_atx');
    if (!host) return;
    const adapter = adapters.find(a => a.childSocket === 'socket_psu_sfx');
    if (adapter && socketAcceptsInterface(host, adapter.mountInterface)) return { socketId: host.name, adapter };
    return;
  }
  if (item.category === 'gpu') {
    if (options.gpuSocketId) {
      const explicit = frames.get(options.gpuSocketId);
      if (explicit) {
        const mounted = mountGpuAt(explicit, iface);
        if (mounted) return mounted;
      }
    }
    if (options.gpuMountMode === 'vertical') {
      const host = frames.get('socket_gpu_vertical') ?? gpuSocketFrames(frames)[1];
      if (host) return mountGpuAt(host, iface);
    }
    // A chassis whose own GPU sockets are all vertical has no room at the board's slot.
    const own = gpuSocketFrames(chassis);
    if (!own.some((host) => socketAcceptsInterface(host, iface))) {
      for (const host of own) {
        const mounted = mountGpuAt(host, iface);
        if (mounted) return mounted;
      }
    }
  }
}

export function seatPart(anchor: THREE.Object3D, part: THREE.Group, item: HardwareCatalogItem,
  options: MountOptions, aio: boolean, adapter?: Adapter, plate?: THREE.Group, socketId?: SocketId,
  socketDefaultDir?: 'intake' | 'exhaust') {
  if (adapter) {
    const child = plate?.getObjectByName(adapter.childSocket);
    if (!plate || !child) throw new Error('Missing adapter socket ' + adapter.childSocket);
    mountToSocket(anchor, plate);
    anchor = child;
  }
  mountToSocket(anchor, part);
  if (item.category === 'psu' && options.psuFlip) part.rotateZ(Math.PI);
  if (item.category === 'cooler')
    part.rotateY(aio
      ? computeAioBlockUnifiedYawRad(part, anchor, options.aioHoseOrientationDeg)
      : THREE.MathUtils.degToRad(options.coolerOrientationDeg));
  const intake = socketId && isFanSocket(socketId)
    ? resolveFanSlotDirection(socketId, options, socketDefaultDir) === 'intake'
    : item.category === 'fan_top' ? options.fanTopDirection === 'intake'
    : item.category === 'fan_rear' && options.fanRearDirection === 'intake';
  if (intake) {
    // The datum is the screw face. Keep both faces inside the chassis after reversal.
    part.position.y = (item.specs.fanThicknessMm ?? item.specs.heightMm ?? 25) / 1000;
    part.rotateX(Math.PI);
  }
}

export function applyRailOffset(position: THREE.Vector3, frame: SocketFrame, offset: number) {
  const rail = frame.rail;
  if (rail) position.addScaledVector(rail.axis, THREE.MathUtils.clamp(offset, rail.min, rail.max) / 1000);
}

// Mood user guide pp. 13–15. The rear grille releases before the fabric sleeve lifts.
export function openMoodPanel(position: THREE.Vector3, group: number, progress: number) {
  const release = 0.24;
  if (group === 5) position.z -= .085 * Math.min(1, progress / release);
  if (group === 4) position.y += .44 * Math.max(0, (progress - release) / (1 - release));
}

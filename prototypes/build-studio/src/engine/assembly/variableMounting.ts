import * as THREE from 'three';
import { adapters } from '../../../backend/data/sffwiki_seed.json';
import { mountToSocket, socketAcceptsInterface, type SocketFrame } from './matingSystem';
import { isFanSocket, resolveFanSlotDirection } from './fanSlotLayout';
import type { HardwareCatalogItem, MountOptions, SocketId } from '../domain/types';

export type Adapter = typeof adapters[number];

export function chooseMount(frames: ReadonlyMap<string, SocketFrame>, item: HardwareCatalogItem,
  iface: string, options: MountOptions): { socketId: string; adapter?: Adapter } | undefined {
  const psu = item.category === 'psu' && iface === 'psu.sfx.v1';
  const side = frames.get('socket_psu_sfx_side');
  if (psu && options.psuPosition === 'side' && side && socketAcceptsInterface(side, iface))
    return { socketId: 'socket_psu_sfx_side' };
  const usePlate = psu && (options.psuPosition === 'atx-adapter' || !frames.has('socket_psu_sfx'));
  const vertical = item.category === 'gpu' && options.gpuMountMode === 'vertical';
  if (!usePlate && !vertical) return;
  const host = frames.get(usePlate ? 'socket_psu_atx' : 'socket_gpu_vertical');
  if (!host) return;
  const adapter = adapters.find(a => a.childSocket === (usePlate ? 'socket_psu_sfx' : 'socket_gpu_pcie'));
  if (adapter && socketAcceptsInterface(host, adapter.mountInterface)) return { socketId: host.name, adapter };
}

export function seatPart(anchor: THREE.Object3D, part: THREE.Group, item: HardwareCatalogItem,
  options: MountOptions, aio: boolean, adapter?: Adapter, plate?: THREE.Group, socketId?: SocketId) {
  if (adapter) {
    const child = plate?.getObjectByName(adapter.childSocket);
    if (!plate || !child) throw new Error('Missing adapter socket ' + adapter.childSocket);
    mountToSocket(anchor, plate);
    anchor = child;
  }
  mountToSocket(anchor, part);
  if (item.category === 'psu' && options.psuFlip) part.rotateZ(Math.PI);
  if (item.category === 'cooler')
    part.rotateY(THREE.MathUtils.degToRad(aio ? options.aioHoseOrientationDeg : options.coolerOrientationDeg));
  const intake = socketId && isFanSocket(socketId)
    ? resolveFanSlotDirection(socketId, options) === 'intake'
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

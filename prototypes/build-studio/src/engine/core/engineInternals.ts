import type * as THREE from 'three';
import type { SocketFrame } from '../assembly/matingSystem';
import type { ProceduralKind } from '../assembly/proceduralHardware';
import type { Adapter } from '../assembly/variableMounting';
import type { HardwareCatalogItem, PartCategory, SocketId } from '../domain/types';

/** Internal engine state shapes shared by StudioEngine and its extracted modules (type-only, no runtime). */

export interface TrackedNode {
  kind: 'case' | 'hardware';
  object: THREE.Object3D;
  basePosition: THREE.Vector3;
  travelMeters: THREE.Vector3;
  partGroup: number;
  label: string;
  vents?: number;
  userHidden: boolean;
  socketId?: SocketId;
  /** 1 = rides with the sliding spine (FormD T1), 0 = fixed */
  spineFactor: 0 | 1;
}

export interface SocketAnchor {
  id: SocketId;
  anchor: THREE.Group;
  /** Socket frame as authored in its parent GLB (case space for case sockets, board space for board sockets) */
  frame: SocketFrame;
  /** Case-space rest position without spine / explode offsets (case sockets only) */
  basePosition: THREE.Vector3;
  /** Name of the case socket this one is authored relative to (the mounted `socket_mobo_*` for board sockets) */
  parentSocket?: SocketId;
}

/** One part instance the current selection needs on one socket. */
export interface PlannedMount {
  adapter?: Adapter;
  item: HardwareCatalogItem;
  kind: ProceduralKind;
  socketId: SocketId;
  isAioRadiator: boolean;
}

export interface MountedHardwareEntry {
  group: THREE.Group;
  pooled: boolean;
  plate?: THREE.Group;
  /** LED materials copied for this mount: disposed with it, while their textures stay with the pool. */
  ownedMaterials?: THREE.Material[];
}

export interface MountMeta {
  category: PartCategory | 'aio_radiator';
  label: string;
  partId: string;
  partName: string;
}

export interface SandboxPreview {
  socketId: SocketId;
  wrapper: THREE.Group;
  sourceGroup: THREE.Group;
  hiddenGroup: THREE.Object3D | null;
}

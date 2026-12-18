import type { MountOptions, PartCategory, SocketId } from './types';

export type InteractiveDragKind = 'rail' | 'snap' | 'pullout';

export type InteractiveHoverTarget =
  | { kind: 'panel'; uuid: string; label: string }
  | {
      kind: 'part';
      socketId: SocketId;
      category: PartCategory | 'aio_radiator';
      label: string;
      partName: string;
    };

export interface DetachedPanelInfo {
  uuid: string;
  label: string;
  partGroup: number;
}

export interface SnapTargetCandidate {
  socketId: SocketId;
  label: string;
  position: [number, number, number];
  /** World-space rotation of the target socket (x, y, z, w), for a rotated snap preview. */
  quaternion?: [number, number, number, number];
  mountOptionPatch: Partial<MountOptions>;
}

export interface SelectedHardwareInfo {
  socketId: SocketId;
  category: PartCategory | 'aio_radiator';
  partId: string;
  partName: string;
  socketLabel: string;
  pulledOut: boolean;
  canRotate: boolean;
  rotateLabel: string | null;
  hasRail: boolean;
  railRange?: [number, number];
  railOffsetMm?: number;
  /** Rail range after neighbour-fan collision clamping; falls back to `railRange` when absent. */
  railSafeRange?: [number, number];
  /** Whether the selected fan/part can be detached directly from the action bar. */
  canDetach?: boolean;
  /** True only for fan sockets with a usable rail (the part can slide along it). */
  canSlideRail?: boolean;
  snapTargets: SnapTargetCandidate[];
}

export interface ActiveDragInfo {
  kind: InteractiveDragKind;
  socketId: SocketId;
  partName: string;
  railOffsetMm?: number;
  snappedSocketId?: SocketId | null;
  snappedLabel?: string | null;
  pullOutRatio?: number;
  /** Rail travel range (mm) for UI display during a rail drag. */
  railRange?: [number, number];
}

export interface InteractiveSnapshot {
  enabled: boolean;
  hovered: InteractiveHoverTarget | null;
  selectedPart: SelectedHardwareInfo | null;
  detachedPanels: DetachedPanelInfo[];
  activeDrag: ActiveDragInfo | null;
}

export const EMPTY_INTERACTIVE_SNAPSHOT: InteractiveSnapshot = {
  enabled: false,
  hovered: null,
  selectedPart: null,
  detachedPanels: [],
  activeDrag: null,
};

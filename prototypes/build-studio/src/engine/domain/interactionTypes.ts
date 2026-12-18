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

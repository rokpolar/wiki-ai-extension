import { useEffect, useState, type Dispatch, type MutableRefObject, type RefObject, type SetStateAction } from 'react';
import type { StudioEngine } from '../engine/StudioEngine';
import type { BuildSelection, MountOptions, SocketMarkerInfo } from '../engine/domain/types';

export interface ViewportSize {
  width: number;
  height: number;
}

export interface SocketPickerState {
  socketMarkersOpen: boolean;
  setSocketMarkersOpen: Dispatch<SetStateAction<boolean>>;
  socketInfo: SocketMarkerInfo | null;
  setSocketInfo: Dispatch<SetStateAction<SocketMarkerInfo | null>>;
  hoveredSocket: SocketMarkerInfo | null;
  setHoveredSocket: Dispatch<SetStateAction<SocketMarkerInfo | null>>;
  socketTick: number;
  setSocketTick: Dispatch<SetStateAction<number>>;
  viewportSize: ViewportSize;
  setViewportSize: Dispatch<SetStateAction<ViewportSize>>;
  closeSocketPopover: () => void;
}

/** Socket-marker picker state. Effects live in {@link useSocketPickerEffects} so they run after engine boot. */
export function useSocketPicker(engineRef: MutableRefObject<StudioEngine | null>): SocketPickerState {
  const [socketMarkersOpen, setSocketMarkersOpen] = useState(false);
  const [socketInfo, setSocketInfo] = useState<SocketMarkerInfo | null>(null);
  const [hoveredSocket, setHoveredSocket] = useState<SocketMarkerInfo | null>(null);
  const [socketTick, setSocketTick] = useState(0);
  const [viewportSize, setViewportSize] = useState<ViewportSize>({ width: 0, height: 0 });

  const closeSocketPopover = () => {
    setSocketInfo(null);
    setHoveredSocket(null);
    engineRef.current?.setSelectedSocket?.(null);
  };

  return {
    socketMarkersOpen,
    setSocketMarkersOpen,
    socketInfo,
    setSocketInfo,
    hoveredSocket,
    setHoveredSocket,
    socketTick,
    setSocketTick,
    viewportSize,
    setViewportSize,
    closeSocketPopover,
  };
}

export interface SocketPickerEffectsOptions {
  engineRef: MutableRefObject<StudioEngine | null>;
  viewportRef: RefObject<HTMLDivElement | null>;
  picker: SocketPickerState;
  comparing: boolean;
  selection: BuildSelection;
  mountOptions: MountOptions;
}

export function useSocketPickerEffects({
  engineRef,
  viewportRef,
  picker,
  comparing,
  selection,
  mountOptions,
}: SocketPickerEffectsOptions): void {
  const { setViewportSize, socketMarkersOpen, setSocketInfo, setHoveredSocket, socketInfo, socketTick, viewportSize } = picker;

  useEffect(() => {
    const host = viewportRef.current;
    if (!host) return;
    const measure = () => setViewportSize({ width: host.clientWidth, height: host.clientHeight });
    measure();
    if (typeof ResizeObserver === 'undefined') return;
    const observer = new ResizeObserver(measure);
    observer.observe(host);
    return () => observer.disconnect();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Pins live only outside comparison; leaving them clears any open popover.
  useEffect(() => {
    const on = socketMarkersOpen && !comparing;
    engineRef.current?.setSocketMarkersVisible?.(on);
    if (!on) {
      setSocketInfo(null);
      setHoveredSocket(null);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [socketMarkersOpen, comparing]);

  // Keep the open popover live as the build or viewport size changes.
  const openSocketId = socketInfo?.socketId;
  useEffect(() => {
    if (!openSocketId) return;
    const fresh = engineRef.current?.getSocketInfos?.().find(info => info.socketId === openSocketId);
    if (fresh) setSocketInfo(fresh);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selection, mountOptions, socketTick, openSocketId, viewportSize]);
}

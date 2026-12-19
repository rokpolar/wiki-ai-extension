import { useCallback, useEffect, useState, type Dispatch, type MutableRefObject, type SetStateAction } from 'react';
import type { StudioEngine } from '../engine/StudioEngine';
import { EMPTY_INTERACTIVE_SNAPSHOT, type InteractiveSnapshot } from '../engine/domain/interactionTypes';

export interface InteractiveManipulationOptions {
  engineRef: MutableRefObject<StudioEngine | null>;
  comparing: boolean;
  loading: boolean;
  sandboxPreviewActive: boolean;
  onCloseSocketPopover?: () => void;
}

export interface InteractiveManipulationApi {
  /** User-requested mode (may be suppressed by compare/loading/sandbox preview). */
  interactiveMode: boolean;
  setInteractiveMode: Dispatch<SetStateAction<boolean>>;
  toggleInteractiveMode: () => void;
  /** Whether the engine is actually in interactive mode right now. */
  effectiveOn: boolean;
  snapshot: InteractiveSnapshot;
  /** Wire to `StudioEngineCallbacks.onInteractiveStateChange`. */
  setSnapshot: Dispatch<SetStateAction<InteractiveSnapshot>>;
  togglePullOut: () => void;
  rotateSelected: () => void;
  clearSelection: () => void;
  restorePanel: (uuid: string) => void;
  restoreAllPanels: () => void;
  resetAllManipulation: () => void;
  /** Slide the selected fan along its rail (engine clamps against neighbours). */
  setFanOffsetMm: (offsetMm: number) => void;
  /** Unmount the selected part from its slot only. */
  detachSelected: () => void;
}

function isEditableTarget(target: EventTarget | null): boolean {
  const el = (target ?? document.activeElement) as HTMLElement | null;
  if (!el || typeof el !== 'object') return false;
  const tag = el.tagName;
  if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return true;
  return el.isContentEditable === true;
}

export function useInteractiveManipulation({
  engineRef,
  comparing,
  loading,
  sandboxPreviewActive,
  onCloseSocketPopover,
}: InteractiveManipulationOptions): InteractiveManipulationApi {
  const [interactiveMode, setInteractiveMode] = useState(false);
  const [snapshot, setSnapshot] = useState<InteractiveSnapshot>(EMPTY_INTERACTIVE_SNAPSHOT);

  const effectiveOn = interactiveMode && !comparing && !loading && !sandboxPreviewActive;

  // Compare / sandbox preview take over the viewport: drop the user's request too.
  useEffect(() => {
    if (comparing || sandboxPreviewActive) setInteractiveMode(false);
  }, [comparing, sandboxPreviewActive]);

  useEffect(() => {
    engineRef.current?.setInteractiveMode?.(effectiveOn);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [effectiveOn]);

  const hasSelection = snapshot.selectedPart !== null;

  useEffect(() => {
    if (!effectiveOn) return;
    const onKeyDown = (event: KeyboardEvent) => {
      if (event.defaultPrevented || event.metaKey || event.ctrlKey || event.altKey) return;
      if (isEditableTarget(event.target) || isEditableTarget(document.activeElement)) return;
      if (!hasSelection) return;
      const engine = engineRef.current;
      switch (event.key) {
        case 'r':
        case 'R':
          event.preventDefault();
          engine?.rotateSelectedPart?.();
          break;
        case 'i':
        case 'I':
          event.preventDefault();
          engine?.toggleSelectedPartPullOut?.();
          break;
        case 'Escape':
          event.preventDefault();
          engine?.selectInteractivePart?.(null);
          break;
        default:
          break;
      }
    };
    document.addEventListener('keydown', onKeyDown);
    return () => document.removeEventListener('keydown', onKeyDown);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [effectiveOn, hasSelection]);

  const toggleInteractiveMode = useCallback(() => {
    const next = !interactiveMode;
    if (next) onCloseSocketPopover?.();
    setInteractiveMode(next);
  }, [interactiveMode, onCloseSocketPopover]);

  const togglePullOut = useCallback(() => {
    engineRef.current?.toggleSelectedPartPullOut?.();
  }, [engineRef]);

  const rotateSelected = useCallback(() => {
    engineRef.current?.rotateSelectedPart?.();
  }, [engineRef]);

  const clearSelection = useCallback(() => {
    engineRef.current?.selectInteractivePart?.(null);
  }, [engineRef]);

  const restorePanel = useCallback((uuid: string) => {
    engineRef.current?.restoreDetachedPanel?.(uuid);
  }, [engineRef]);

  const restoreAllPanels = useCallback(() => {
    engineRef.current?.restoreAllDetachedPanels?.();
  }, [engineRef]);

  const resetAllManipulation = useCallback(() => {
    engineRef.current?.resetAllInteractiveManipulation?.();
  }, [engineRef]);

  const setFanOffsetMm = useCallback((offsetMm: number) => {
    engineRef.current?.setSelectedFanRailOffsetMm?.(offsetMm);
  }, [engineRef]);

  const detachSelected = useCallback(() => {
    engineRef.current?.detachSelectedInteractivePart?.();
  }, [engineRef]);

  return {
    interactiveMode,
    setInteractiveMode,
    toggleInteractiveMode,
    effectiveOn,
    snapshot,
    setSnapshot,
    togglePullOut,
    rotateSelected,
    clearSelection,
    restorePanel,
    restoreAllPanels,
    resetAllManipulation,
    setFanOffsetMm,
    detachSelected,
  };
}

import { useEffect, useMemo, useRef, useState, type Dispatch, type MutableRefObject, type SetStateAction } from 'react';
import { makeSlot, type CompareSlot } from '../engine/domain/multiCaseCompare';
import { evaluateCompatibility } from '../engine/domain/hardwareCatalog';
import type { StudioEngine } from '../engine/StudioEngine';
import type { BuildSelection, CasePartInfo, CaseId, HardwareCatalogItem, StudioConfig } from '../engine/domain/types';

export interface StudioComparisonOptions {
  initialIds: CaseId[];
  engineRef: MutableRefObject<StudioEngine | null>;
  config: StudioConfig;
  selection: BuildSelection;
  primaryWarnings: string[];
  catalogParts: HardwareCatalogItem[];
  loading: boolean;
  setConfig: Dispatch<SetStateAction<StudioConfig>>;
  setSelection: Dispatch<SetStateAction<BuildSelection>>;
  setSelectedPart: Dispatch<SetStateAction<CasePartInfo | null>>;
  setSavedBuildId: Dispatch<SetStateAction<string | null>>;
  setShareUrl: Dispatch<SetStateAction<string | null>>;
  setError: Dispatch<SetStateAction<string | null>>;
}

export interface StudioComparison {
  compareOpen: boolean;
  slots: CompareSlot[];
  active: number;
  hasMultiSlots: boolean;
  specWarningsFor: (slot: CompareSlot) => string[];
  mergeWarnings: (engineList: readonly string[] | undefined, slot: CompareSlot) => string[] | undefined;
  warnings: (index: number) => string[] | undefined;
  mountWarnings: string[];
  editSlot: (next: CompareSlot[], index: number) => void;
  toggleComparison: () => void;
}

export function useStudioComparison({
  initialIds,
  engineRef,
  config,
  selection,
  primaryWarnings,
  catalogParts,
  loading,
  setConfig,
  setSelection,
  setSelectedPart,
  setSavedBuildId,
  setShareUrl,
  setError,
}: StudioComparisonOptions): StudioComparison {
  const [compareOpen, setCompareOpen] = useState<boolean>(() => initialIds.length >= 2);
  const [savedSlots, setSavedSlots] = useState<CompareSlot[]>(() => initialIds.map(makeSlot));
  const [active, setActive] = useState(0);
  const [warnTick, refreshWarnings] = useState(0);

  const slots = useMemo(() => {
    const { caseId, caseFinish, partFinishes, mountOptions, spineSlotMode, customFinish } = config;
    const current = { caseId, caseFinish, partFinishes, mountOptions, spineSlotMode, customFinish, selection };
    return compareOpen && savedSlots.length > 0
      ? savedSlots.map((s, i) => (i === active ? current : s))
      : [current];
  }, [config, selection, savedSlots, active, compareOpen]);
  const hasMultiSlots = compareOpen && slots.length >= 2;

  const specWarningsFor = (slot: CompareSlot): string[] =>
    evaluateCompatibility(slot.selection, slot.caseId, slot.spineSlotMode, slot.mountOptions)
      .filter((notice) => notice.level === 'warn')
      .map((notice) => notice.message);
  const mergeWarnings = (engineList: readonly string[] | undefined, slot: CompareSlot): string[] | undefined => {
    if (!engineList) return undefined;
    const merged = [...engineList];
    for (const msg of specWarningsFor(slot)) {
      const isDupPsu = msg.includes('파워') && merged.some((m) => m.includes('파워') || m.includes('PSU'));
      const isDupMobo = msg.includes('메인보드') && merged.some((m) => m.includes('메인보드'));
      if (!isDupPsu && !isDupMobo && !merged.includes(msg)) merged.push(msg);
    }
    return merged;
  };
  const warnings = (index: number) => {
    const slot = slots[index];
    if (!slot) return [];
    const base = hasMultiSlots ? engineRef.current?.compareWarnings(index) : primaryWarnings;
    return mergeWarnings(base, slot);
  };
  const mountWarnings = useMemo(
    () => (hasMultiSlots ? warnings(active) ?? [] : mergeWarnings(primaryWarnings, slots[0]) ?? []),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [hasMultiSlots, active, primaryWarnings, slots, catalogParts, warnTick]
  );

  function editSlot(next: CompareSlot[], index: number) {
    const safeIndex = Math.max(0, Math.min(index, next.length - 1));
    const { selection: parts, ...settings } = next[safeIndex];
    setSavedSlots(next);
    setActive(safeIndex);
    setConfig(prev => ({ ...prev, ...settings, customFinish: settings.customFinish }));
    setSelection(parts);
    setSelectedPart(null);
    setSavedBuildId(null);
    setShareUrl(null);
    setError(null);
  }

  // Engine comparison sync + `?compare=` URL query sync.
  const wasMultiSlotsRef = useRef(initialIds.length >= 2);
  useEffect(() => {
    if (loading) return;
    if (compareOpen && slots.length >= 2) {
      wasMultiSlotsRef.current = true;
      engineRef.current?.syncComparison(slots, index => editSlot(slots, index),
        () => refreshWarnings(n => n + 1));
      refreshWarnings(n => n + 1);
      const url = new URL(window.location.href);
      const nextCompare = slots.map(s => s.caseId).join(',');
      if (url.searchParams.get('compare') !== nextCompare) {
        url.searchParams.set('compare', nextCompare);
        url.searchParams.delete('case');
        window.history.replaceState(window.history.state, '', url);
      }
    } else if (wasMultiSlotsRef.current) {
      wasMultiSlotsRef.current = false;
      engineRef.current?.syncComparison([], () => {}, () => {});
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [slots, compareOpen, loading]);

  function toggleComparison() {
    if (compareOpen) {
      const keep = slots[active] ?? slots[0];
      engineRef.current?.syncComparison([], () => {}, () => {});
      setCompareOpen(false);
      setSavedSlots([]);
      setActive(0);
      const { selection: parts, ...settings } = keep;
      setConfig(prev => ({ ...prev, ...settings }));
      setSelection(parts);
      const url = new URL(window.location.href);
      if (url.searchParams.has('compare')) {
        url.searchParams.delete('compare');
        url.searchParams.set('case', keep.caseId);
        window.history.replaceState(window.history.state, '', url);
      }
    } else {
      setCompareOpen(true);
      setSavedSlots([slots[0]]);
      setActive(0);
    }
  }

  return {
    compareOpen,
    slots,
    active,
    hasMultiSlots,
    specWarningsFor,
    mergeWarnings,
    warnings,
    mountWarnings,
    editSlot,
    toggleComparison,
  };
}

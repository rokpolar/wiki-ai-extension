import { useEffect, useMemo, useRef, useState, type Dispatch, type MutableRefObject, type SetStateAction } from 'react';
import {
  hasUnknownCompareId, makeSlot, resolveCompareIds, survivingCompareId, type CompareSlot,
} from '../engine/domain/multiCaseCompare';
import { fitCustomFinishToCase, syncPaintParam } from './customFinishSync';
import { getCaseDefinition } from '../engine/domain/caseRegistry';
import { ALL_PART_CATEGORIES, reconcileUntouchedDefaultSelection } from '../engine/domain/defaultBuildSelection';
import { evaluateCompatibility } from '../engine/domain/hardwareCatalog';
import { syncMountOptionsParam, syncPartFinishesParam } from '../utils/studioConfig';
import type { RemoteCaseSpec } from '../api/studioApi';
import type { StudioEngine } from '../engine/StudioEngine';
import type {
  BuildSelection,
  CasePartInfo,
  CaseId,
  HardwareCatalogItem,
  PartCategory,
  StudioConfig,
} from '../engine/domain/types';

export interface StudioComparisonOptions {
  initialIds: CaseId[];
  /** Raw `?compare=` IDs from the URL before live catalog registration filters community cases. */
  rawCompareIds?: readonly string[];
  catalogSettled: boolean;
  remoteCases: RemoteCaseSpec[] | null;
  caseIdRef: MutableRefObject<CaseId>;
  selectionRef: MutableRefObject<BuildSelection>;
  untouchedDefaultSlotsRef: MutableRefObject<Set<PartCategory>>;
  engineRef: MutableRefObject<StudioEngine | null>;
  loadSeqRef: MutableRefObject<number>;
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
  setLoading: Dispatch<SetStateAction<boolean>>;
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
  /** The default build the live catalog serves for a case, once it is known. */
  defaultsOf: (caseId: CaseId) => BuildSelection | undefined;
  editSlot: (next: CompareSlot[], index: number, clonedFrom?: number) => void;
  toggleComparison: () => void;
}

export function useStudioComparison({
  initialIds,
  rawCompareIds,
  catalogSettled,
  remoteCases,
  caseIdRef,
  selectionRef,
  untouchedDefaultSlotsRef,
  engineRef,
  loadSeqRef,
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
  setLoading,
}: StudioComparisonOptions): StudioComparison {
  const rawIds = rawCompareIds ?? initialIds;
  // Community cases are only known once the live registry has loaded, so links that name one wait for it.
  const [pendingCompare, setPendingCompare] = useState<boolean>(() => !catalogSettled && hasUnknownCompareId(rawIds));
  const [compareOpen, setCompareOpen] = useState<boolean>(() => !pendingCompare && initialIds.length >= 2);
  const [savedSlots, setSavedSlots] = useState<CompareSlot[]>(() => (pendingCompare ? [] : initialIds.map((id) => makeSlot(id))));
  const [active, setActive] = useState(0);
  const [warnTick, refreshWarnings] = useState(0);
  // Which parts of each slot are still untouched defaults. `untouchedDefaultSlotsRef` holds the active slot's.
  const untouchedBySlotRef = useRef<Set<PartCategory>[]>(savedSlots.map(() => new Set(ALL_PART_CATEGORIES)));
  const userModifiedRef = useRef(false);
  const linkResolvedRef = useRef(!pendingCompare);

  const slots = useMemo(() => {
    const { caseId, caseFinish, partFinishes, mountOptions, spineSlotMode, customFinish } = config;
    const current = { caseId, caseFinish, partFinishes, mountOptions, spineSlotMode, customFinish, selection };
    return compareOpen && savedSlots.length > 0
      ? savedSlots.map((s, i) => (i === active ? current : s))
      : [current];
  }, [config, selection, savedSlots, active, compareOpen]);
  const hasMultiSlots = compareOpen && slots.length >= 2;

  const defaultsOf = (caseId: CaseId) => remoteCases?.find((c) => c.id === caseId)?.defaultSelection;

  // Opens a waiting `?compare=` link, then moves untouched defaults of the other slots to the live catalog's.
  // `refreshCatalog` has already reconciled the active slot.
  useEffect(() => {
    if (!catalogSettled) return;
    if (!linkResolvedRef.current && !userModifiedRef.current) {
      setPendingCompare(false);
      // Without a live catalog the bundled cases open now, and the whole link once a later refresh succeeds.
      linkResolvedRef.current = Boolean(remoteCases);
      const ids = resolveCompareIds(rawIds);
      if (ids.length < 2) {
        // The registry is known and the link cannot be a comparison any more: point it at the case that is left.
        if (remoteCases) {
          const url = new URL(window.location.href);
          const left = survivingCompareId(rawIds);
          url.searchParams.delete('compare');
          if (left) url.searchParams.set('case', left);
          window.history.replaceState(window.history.state, '', url);
        }
        return;
      }
      const next = ids.map((id) => makeSlot(id, catalogParts, defaultsOf(id)));
      const keepActive = ids[0] === config.caseId;
      if (keepActive) next[0] = { ...slots[active], selection: selectionRef.current };
      untouchedBySlotRef.current = next.map(() => new Set(remoteCases ? [] : ALL_PART_CATEGORIES));
      setSavedSlots(next);
      setActive(0);
      setCompareOpen(true);
      if (!keepActive) {
        const { selection: parts, ...settings } = next[0];
        // Boot may still be adding the parts this link names, so none of these count as the user's yet.
        untouchedDefaultSlotsRef.current = new Set(ALL_PART_CATEGORIES);
        caseIdRef.current = settings.caseId;
        selectionRef.current = parts;
        setConfig((prev) => ({ ...prev, ...settings, customFinish: settings.customFinish }));
        setSelection(parts);
      }
      return;
    }
    if (!remoteCases) return;
    const reconciled = savedSlots.map((slot, i) => {
      const parts = i === active ? slot.selection : reconcileUntouchedDefaultSelection(
        slot.selection, untouchedBySlotRef.current[i], getCaseDefinition(slot.caseId), catalogParts, defaultsOf(slot.caseId));
      return parts === slot.selection ? slot : { ...slot, selection: parts };
    });
    untouchedBySlotRef.current = savedSlots.map(() => new Set());
    if (reconciled.some((slot, i) => slot !== savedSlots[i])) setSavedSlots(reconciled);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [catalogSettled, remoteCases, catalogParts]);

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

  /** `clonedFrom` is the slot a newly added one was copied from; any other new slot starts with its case's defaults. */
  function editSlot(next: CompareSlot[], index: number, clonedFrom?: number) {
    userModifiedRef.current = true;
    const safeIndex = Math.max(0, Math.min(index, next.length - 1));
    const { selection: parts, ...settings } = next[safeIndex];
    const untouched = [...untouchedBySlotRef.current];
    untouched[active] = untouchedDefaultSlotsRef.current;
    untouchedBySlotRef.current = next.map((slot) => {
      const from = slots.indexOf(slot);
      const source = from >= 0 ? from : clonedFrom;
      return new Set(source === undefined ? (remoteCases ? [] : ALL_PART_CATEGORIES) : untouched[source]);
    });
    untouchedDefaultSlotsRef.current = new Set(untouchedBySlotRef.current[safeIndex]);
    caseIdRef.current = settings.caseId;
    selectionRef.current = parts;
    setSavedSlots(next);
    setActive(safeIndex);
    setConfig(prev => ({ ...prev, ...settings, customFinish: settings.customFinish }));
    setSelection(parts);
    setSelectedPart(null);
    setSavedBuildId(null);
    setShareUrl(null);
    setError(null);
  }

  /** Leaves the comparison: the one engine that remains, and the link, take over the kept slot. */
  function syncKeptSlot(keep: CompareSlot) {
    const url = new URL(window.location.href);
    if (url.searchParams.has('compare') || url.searchParams.has('build')) {
      url.searchParams.delete('compare');
      url.searchParams.delete('build');
      url.searchParams.set('case', keep.caseId);
    }
    syncPaintParam(url, keep.customFinish);
    syncPartFinishesParam(url, keep.partFinishes);
    syncMountOptionsParam(url, keep.mountOptions);
    window.history.replaceState(window.history.state, '', url);

    const engine = engineRef.current;
    if (!engine) return;
    engine.syncComparison([], () => {}, () => {});
    const { selection: parts, caseId, ...settings } = keep;
    engine.updateConfig({ ...settings, customFinish: settings.customFinish });
    engine.setBuildSelection(parts);
    const fitPaint = () => {
      const fitted = fitCustomFinishToCase(engine, caseId, settings.customFinish);
      if (fitted === settings.customFinish) return;
      engine.updateConfig({ customFinish: fitted });
      setConfig((prev) => ({ ...prev, customFinish: fitted }));
      const next = new URL(window.location.href);
      syncPaintParam(next, fitted);
      window.history.replaceState(window.history.state, '', next);
    };
    // The removed slot's case may still be loading, so what was requested counts as much as what is shown.
    const shown = engine.getCaseId?.();
    if (shown === caseId && (engine.getRequestedCaseId?.() ?? shown) === caseId) {
      fitPaint();
      return;
    }
    const seq = ++loadSeqRef.current;
    setLoading(true);
    void engine.loadCaseById(caseId)
      .then(() => {
        if (seq !== loadSeqRef.current) return;
        engine.setCameraAngle('hero', false);
        fitPaint();
      })
      .catch(() => {}) // the engine reports load errors itself
      .finally(() => {
        if (seq === loadSeqRef.current) setLoading(false);
      });
  }

  // Engine comparison sync + `?compare=` URL query sync.
  const wasMultiSlotsRef = useRef(!pendingCompare && initialIds.length >= 2);
  useEffect(() => {
    if (loading || pendingCompare) return;
    if (compareOpen && slots.length >= 2) {
      wasMultiSlotsRef.current = true;
      engineRef.current?.syncComparison(slots, index => editSlot(slots, index),
        () => refreshWarnings(n => n + 1));
      refreshWarnings(n => n + 1);
      // The link stays as it is while it still names cases that only the live registry knows.
      if (!linkResolvedRef.current && !userModifiedRef.current) return;
      const url = new URL(window.location.href);
      const nextCompare = slots.map(s => s.caseId).join(',');
      const singleBuildParams = ['case', 'build', 'pfin', 'mountOptions'];
      if (url.searchParams.get('compare') !== nextCompare || singleBuildParams.some((p) => url.searchParams.has(p))) {
        for (const param of singleBuildParams) url.searchParams.delete(param);
        url.searchParams.set('compare', nextCompare);
        window.history.replaceState(window.history.state, '', url);
      }
    } else if (wasMultiSlotsRef.current) {
      wasMultiSlotsRef.current = false;
      syncKeptSlot(slots[0]);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [slots, compareOpen, loading, pendingCompare]);

  function toggleComparison() {
    userModifiedRef.current = true;
    setPendingCompare(false);
    if (compareOpen) {
      const keep = slots[active] ?? slots[0];
      wasMultiSlotsRef.current = false;
      setCompareOpen(false);
      setSavedSlots([]);
      untouchedBySlotRef.current = [];
      setActive(0);
      const { selection: parts, ...settings } = keep;
      setConfig(prev => ({ ...prev, ...settings, customFinish: settings.customFinish }));
      setSelection(parts);
      caseIdRef.current = settings.caseId;
      selectionRef.current = parts;
      syncKeptSlot(keep);
    } else {
      setCompareOpen(true);
      setSavedSlots([slots[0]]);
      untouchedBySlotRef.current = [new Set()];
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
    defaultsOf,
    editSlot,
    toggleComparison,
  };
}

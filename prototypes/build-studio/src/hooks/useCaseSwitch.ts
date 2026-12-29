import type { Dispatch, MutableRefObject, SetStateAction } from 'react';
import { DEFAULT_STUDIO_CONFIG } from '../engine/domain/presets';
import { getCaseDefinition, getCaseDefaultSpineMode } from '../engine/domain/caseRegistry';
import { ALL_PART_CATEGORIES, resolveCaseDefaultSelection } from '../engine/domain/defaultBuildSelection';
import { makeSlot, type CompareSlot } from '../engine/domain/multiCaseCompare';
import { fitCustomFinishToCase, syncPaintParam } from './customFinishSync';
import type { StudioEngine } from '../engine/StudioEngine';
import type { RemoteCaseSpec } from '../api/studioApi';
import { useI18n } from '../i18n';
import type {
  BuildSelection,
  CaseFinishId,
  CaseId,
  HardwareCatalogItem,
  PartCategory,
  StudioConfig,
} from '../engine/domain/types';

export interface CaseSwitchOptions {
  engineRef: MutableRefObject<StudioEngine | null>;
  loadSeqRef: MutableRefObject<number>;
  caseIdRef: MutableRefObject<CaseId>;
  selectionRef: MutableRefObject<BuildSelection>;
  untouchedDefaultSlotsRef: MutableRefObject<Set<PartCategory>>;
  config: StudioConfig;
  setConfig: Dispatch<SetStateAction<StudioConfig>>;
  selection: BuildSelection;
  setSelection: Dispatch<SetStateAction<BuildSelection>>;
  comparing: boolean;
  slots: CompareSlot[];
  active: number;
  editSlot: (next: CompareSlot[], index: number) => void;
  remoteCases: RemoteCaseSpec[] | null;
  catalogParts: HardwareCatalogItem[];
  setLoading: Dispatch<SetStateAction<boolean>>;
  setError: Dispatch<SetStateAction<string | null>>;
  setSandboxPreviewActive: Dispatch<SetStateAction<boolean>>;
  setSavedBuildId: Dispatch<SetStateAction<string | null>>;
  setShareUrl: Dispatch<SetStateAction<string | null>>;
  closeSocketPopover: () => void;
}

/** Returns the case-switch handler (comparison-slot aware, with stale-load guard via `loadSeqRef`). */
export function useCaseSwitch({
  engineRef, loadSeqRef, caseIdRef, selectionRef, untouchedDefaultSlotsRef,
  config, setConfig, selection, setSelection, comparing, slots, active, editSlot,
  remoteCases, catalogParts, setLoading, setError, setSandboxPreviewActive, setSavedBuildId, setShareUrl,
  closeSocketPopover,
}: CaseSwitchOptions): (nextCaseId: CaseId) => Promise<void> {
  const { t } = useI18n();
  const handleCaseSwitch = async (nextCaseId: CaseId) => {
    const engine = engineRef.current;
    if (!engine || nextCaseId === config.caseId) return;

    const localDef = getCaseDefinition(nextCaseId);
    const remoteMeta = remoteCases?.find((c) => c.id === nextCaseId);
    const nextFinish = (remoteMeta?.defaultFinish ?? localDef.defaultFinish) as CaseFinishId;
    const nextSelection = resolveCaseDefaultSelection(localDef, catalogParts, remoteMeta?.defaultSelection);
    if (comparing) {
      const next = [...slots];
      next[active] = {
        ...makeSlot(nextCaseId),
        selection: nextSelection,
        caseFinish: nextFinish,
        customFinish: config.customFinish?.enabled ? config.customFinish : undefined,
      };
      editSlot(next, active);
      return;
    }
    const nextSpine = getCaseDefaultSpineMode(nextCaseId) ?? 3.0;
    closeSocketPopover();

    const seq = ++loadSeqRef.current;
    const prevConfig = config;
    const prevSelection = selection;
    const prevUntouched = untouchedDefaultSlotsRef.current;

    setLoading(true);
    setError(null);
    setSandboxPreviewActive(false);
    setSavedBuildId(null);
    setShareUrl(null);
    setSelection(nextSelection);
    caseIdRef.current = nextCaseId;
    selectionRef.current = nextSelection;
    untouchedDefaultSlotsRef.current = new Set(remoteCases ? [] : ALL_PART_CATEGORIES);
    const nextConfig: StudioConfig = {
      ...config,
      caseId: nextCaseId,
      mountOptions: DEFAULT_STUDIO_CONFIG.mountOptions,
      caseFinish: nextFinish,
      customFinish: config.customFinish?.enabled ? config.customFinish : undefined,
      spineSlotMode: nextSpine,
      partFinishes: {},
      sidePanelOpen: false,
      explodeAmount: 0,
      caseOpacity: 1.0,
      viewMode: 'assemble',
    };
    setConfig(nextConfig);

    try {
      engine.updateConfig({ ...nextConfig, caseId: undefined });
      engine.setBuildSelection(nextSelection);
      await engine.loadCaseById(nextCaseId);
      if (seq !== loadSeqRef.current) return;
      engine.setCameraAngle('hero', false);
      // Only the loaded model tells whether the shell has a second paint zone.
      const fitted = fitCustomFinishToCase(engine, nextCaseId, nextConfig.customFinish);
      if (fitted !== nextConfig.customFinish) {
        engine.updateConfig({ customFinish: fitted });
        setConfig((prev) => ({ ...prev, customFinish: fitted }));
      }
      // A reload must open the new case, without the old build, its part finishes or its mount options.
      const url = new URL(window.location.href);
      url.searchParams.delete('build');
      url.searchParams.delete('pfin');
      url.searchParams.delete('mountOptions');
      url.searchParams.set('case', nextCaseId);
      syncPaintParam(url, fitted);
      window.history.replaceState(window.history.state, '', url);
    } catch (err) {
      if (seq !== loadSeqRef.current) return;
      setConfig(prevConfig);
      setSelection(prevSelection);
      untouchedDefaultSlotsRef.current = prevUntouched;
      engine.updateConfig({ ...prevConfig, caseId: undefined });
      engine.setBuildSelection(prevSelection);
      const msg = err instanceof Error ? err.message : String(err);
      setError(t('toast.caseSwitchFailed', { message: msg }));
    } finally {
      if (seq === loadSeqRef.current) {
        setLoading(false);
      }
    }
  };
  return handleCaseSwitch;
}

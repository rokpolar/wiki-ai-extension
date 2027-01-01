import type { AirflowAnalysis } from '../engine/simulation/airflowAnalyzer';
import type { ThermalSimulationSnapshot } from '../experimental/thermal/thermalTypes';
import { useEffect, type Dispatch, type MutableRefObject, type RefObject, type SetStateAction } from 'react';
import { cases as seedCases } from '../../backend/data/sffwiki_seed.json';
import { getCaseDefinition, getCaseFinishes } from '../engine/domain/caseRegistry';
import { ALL_PART_CATEGORIES, reconcileUntouchedDefaultSelection } from '../engine/domain/defaultBuildSelection';
import { parseRawCompare, resolveCompareIds, survivingCompareId } from '../engine/domain/multiCaseCompare';
import { HARDWARE_CATALOG } from '../engine/domain/hardwareCatalog';
import { StudioEngine } from '../engine/StudioEngine';
import type { GlbValidationReport } from '../engine/domain/glbValidator';
import { formatCategoryConflicts, resolveStudioQuery } from '../utils/filterDeepLink';
import type { parseInitialStateFromUrl } from '../utils/studioConfig';
import { loadBuild, resolvePartsByTitles, type fetchCatalog } from '../api/studioApi';
import type { InteractiveSnapshot } from '../engine/domain/interactionTypes';
import type {
  BuildSelection,
  CaseId,
  CasePartInfo,
  MountOptions,
  PartCategory,
  PowerCableResult,
  QualityTier,
  SocketMarkerInfo,
  StudioConfig,
} from '../engine/domain/types';
import type { BuildPersistence } from './useBuildPersistence';
import { useI18n } from '../i18n';

export interface StudioEngineBootOptions {
  viewportRef: RefObject<HTMLDivElement | null>;
  engineRef: MutableRefObject<StudioEngine | null>;
  activeTier: MutableRefObject<QualityTier>;
  initialUrlRef: MutableRefObject<ReturnType<typeof parseInitialStateFromUrl>>;
  initialSearch: MutableRefObject<string>;
  caseIdRef: MutableRefObject<CaseId>;
  selectionRef: MutableRefObject<BuildSelection>;
  untouchedDefaultSlotsRef: MutableRefObject<Set<PartCategory>>;
  latestCatalogRef: MutableRefObject<Awaited<ReturnType<typeof fetchCatalog>> | null>;
  sandboxReportRef: MutableRefObject<GlbValidationReport | null>;
  unmountedRef: MutableRefObject<boolean>;
  setLoading: Dispatch<SetStateAction<boolean>>;
  setMountWarnings: Dispatch<SetStateAction<string[]>>;
  setPowerReport?: Dispatch<SetStateAction<PowerCableResult[] | null>>;
  setSocketTick: Dispatch<SetStateAction<number>>;
  setSocketInfo: Dispatch<SetStateAction<SocketMarkerInfo | null>>;
  setHoveredSocket: Dispatch<SetStateAction<SocketMarkerInfo | null>>;
  setSelectedPart: Dispatch<SetStateAction<CasePartInfo | null>>;
  setSandboxPreviewActive: Dispatch<SetStateAction<boolean>>;
  setContextLost: Dispatch<SetStateAction<boolean>>;
  setError: Dispatch<SetStateAction<string | null>>;
  setConfig: Dispatch<SetStateAction<StudioConfig>>;
  setSelection: Dispatch<SetStateAction<BuildSelection>>;
  setFilterTemplate: Dispatch<SetStateAction<string | null>>;
  setSavedBuildId: Dispatch<SetStateAction<string | null>>;
  setShareUrl: Dispatch<SetStateAction<string | null>>;
  refreshCatalog: BuildPersistence['refreshCatalog'];
  applySavedBuildRecord: BuildPersistence['applySavedBuildRecord'];
  showToast: (msg: string) => void;
  addRestoreNotices: (...messages: Array<string | null>) => void;
  setAirflowAnalysis?: Dispatch<SetStateAction<AirflowAnalysis | null>>;
  setThermalSnapshot?: Dispatch<SetStateAction<ThermalSimulationSnapshot | null>>;
  setInteractiveSnapshot?: Dispatch<SetStateAction<InteractiveSnapshot>>;
  onInteractiveMountOptionsPatch?: (patch: Partial<MountOptions>) => void;
}

/**
 * Mount-only engine lifecycle: boots StudioEngine, fetches the catalog, restores `?build=<id>` or
 * resolves deep-link query params, and disposes the engine + sandbox report on unmount.
 * Handlers are captured from the first render on purpose (they only touch stable setters/refs).
 */
export function useStudioEngineBoot({
  viewportRef, engineRef, activeTier, initialUrlRef, initialSearch, caseIdRef, selectionRef,
  untouchedDefaultSlotsRef, latestCatalogRef, sandboxReportRef, unmountedRef,
  setLoading, setMountWarnings, setPowerReport, setSocketTick, setSocketInfo, setHoveredSocket, setSelectedPart,
  setSandboxPreviewActive, setContextLost, setError, setConfig, setSelection, setFilterTemplate,
  setSavedBuildId, setShareUrl, refreshCatalog, applySavedBuildRecord, showToast, addRestoreNotices,
  setAirflowAnalysis, setThermalSnapshot, setInteractiveSnapshot, onInteractiveMountOptionsPatch,
}: StudioEngineBootOptions): void {
  const { locale, t } = useI18n();
  // Boot 3D engine + fetch remote catalog + optionally restore shared `?build=<id>`
  useEffect(() => {
    const container = viewportRef.current;
    if (!container) return;

    let cancelled = false;
    const init = initialUrlRef.current;
    // Start fetching the initial case GLB at high priority BEFORE WebGL/PMREM init
    const requestedCase = new URLSearchParams(initialSearch.current).get('case');
    const needsCaseCatalog = Boolean(requestedCase && requestedCase !== init.config.caseId);
    if (!init.buildId && !needsCaseCatalog) {
      StudioEngine.preloadCaseGlb?.(getCaseDefinition(init.config.caseId).glbUrl);
    }

    const engine = new StudioEngine(container, init.config, {
      onAirflowAnalysis: analysis => {
        if (!cancelled) setAirflowAnalysis?.(analysis);
      },
      onThermalSnapshot: (snapshot: ThermalSimulationSnapshot | null) => {
        if (!cancelled) setThermalSnapshot?.(snapshot);
      },
      onLoaded: () => {
        if (!cancelled) {
          setLoading(false);
        }
      },
      onMountWarnings: warnings => {
        if (!cancelled) setMountWarnings(warnings);
      },
      onPowerReport: report => {
        if (!cancelled) setPowerReport?.(report);
      },
      onHardwareLoadingChange: () => {
        if (!cancelled) setSocketTick(tick => tick + 1);
      },
      onSocketSelect: info => {
        if (!cancelled) {
          setSocketInfo(info);
          if (info) setHoveredSocket(null);
        }
      },
      onSocketHover: info => {
        if (!cancelled) setHoveredSocket(info);
      },
      onSocketAnchorMove: ({ selected, hovered }) => {
        if (cancelled) return;
        if (selected !== undefined) {
          setSocketInfo(prev => {
            if (!prev || !selected) return prev;
            if (Math.abs(prev.screenPos.x - selected.x) < 0.5 && Math.abs(prev.screenPos.y - selected.y) < 0.5) return prev;
            return { ...prev, screenPos: selected };
          });
        }
        if (hovered !== undefined) {
          setHoveredSocket(prev => {
            if (!prev || !hovered) return prev;
            if (Math.abs(prev.screenPos.x - hovered.x) < 0.5 && Math.abs(prev.screenPos.y - hovered.y) < 0.5) return prev;
            return { ...prev, screenPos: hovered };
          });
        }
      },
      onPartSelected: (part) => {
        if (!cancelled) setSelectedPart(part);
      },
      onSandboxPreviewCleared: () => {
        if (!cancelled) setSandboxPreviewActive(false);
      },
      onContextLost: (lost) => {
        if (!cancelled) setContextLost(lost);
      },
      onError: (err) => {
        if (!cancelled) {
          setError(err.message);
          setLoading(false);
        }
      },
      onPowerToggle: (powerOn) => {
        if (!cancelled) setConfig((prev) => ({ ...prev, systemPowerOn: powerOn }));
      },
      onInteractiveStateChange: (snap) => {
        if (!cancelled) setInteractiveSnapshot?.(snap);
      },
      onInteractiveMountOptionsPatch: (patch) => {
        if (!cancelled) onInteractiveMountOptionsPatch?.(patch);
      },
    });
    engineRef.current = engine;
    // Sync hardware-recommended qualityTier to BOTH React state AND StudioEngine unless URL explicitly set ?tier= (H1 + L4)
    if (!init.hasExplicitTier) {
      const targetTier = engine.getGpuProfile().recommendedQualityTier;
      activeTier.current = targetTier;
      if (targetTier !== init.config.qualityTier) {
        engine.updateConfig({ qualityTier: targetTier });
        setConfig((prev) => ({ ...prev, qualityTier: targetTier }));
      }
    }

    const bootstrap = async () => {
      // 1. Fetch live SFFWiki / seed catalog in parallel
      const catPromise = refreshCatalog(() => cancelled);

      // 2. If `?build=<id>` is present, restore the shared build from the backend
      if (init.buildId) {
        try {
          const [, rec] = await Promise.all([catPromise, loadBuild(init.buildId, true)]);
          if (cancelled) return;
          await applySavedBuildRecord(engine, rec, {
            isCancelled: () => cancelled,
          });
          return;
        } catch (err) {
          if (!cancelled) {
            // Reset any partially mutated config and clear stale build share chip before falling back
            const reset = { ...init.config, qualityTier: activeTier.current };
            engine.updateConfig(reset);
            setConfig(reset);
            setSavedBuildId(null);
            setShareUrl(null);
            const cleanUrl = new URL(window.location.href);
            if (cleanUrl.searchParams.has('build')) {
              cleanUrl.searchParams.delete('build');
              window.history.replaceState(window.history.state, '', cleanUrl);
            }
            const msg = err instanceof Error ? err.message : String(err);
            showToast(t('toast.buildBootFailed', { id: init.buildId, message: msg }));
            untouchedDefaultSlotsRef.current = new Set(ALL_PART_CATEGORIES);
          }
        }
      }

      // 3. Default startup path: `?case=`, `?part(s)=`, `?wiki(s)=`, `?filter=`, `?spine=`, `?angle=`
      // Only block initial 3D load on `/api/studio/catalog` when the URL actually needs
      // live deep-link resolution (`?wiki(s)=` or `?part(s)=`); normal loads start GLBs immediately
      // from the bundled seed catalog while live SFFWiki parts hydrate in the background.
      const urlParams = new URLSearchParams(initialSearch.current);
      const needsLiveCatalogForBoot =
        needsCaseCatalog || urlParams.has('wiki') ||
        urlParams.has('wikis') ||
        urlParams.has('part') ||
        urlParams.has('parts') || urlParams.has('cooler');
      const catalog = needsLiveCatalogForBoot ? await catPromise : null;
      if (cancelled) return;
      const liveCatalog = catalog ?? latestCatalogRef.current;
      const parts = liveCatalog?.parts ?? HARDWARE_CATALOG;
      const caseMeta = (liveCatalog?.cases ?? seedCases).map((item) => ({
        id: item.id,
        name: item.name,
        wikiTitle: item.wikiTitle,
        wikiAliases: item.wikiAliases,
        defaultSelection: item.defaultSelection,
      }));
      // A comparison opens with its first case that exists, which for community cases only shows now.
      const rawCompare = parseRawCompare(initialSearch.current);
      const compared = resolveCompareIds(rawCompare)[0] ?? survivingCompareId(rawCompare);
      if (compared) urlParams.set('case', compared);
      const resolved = await resolveStudioQuery('?' + urlParams, parts, caseMeta, async (titles) => {
        try {
          return await resolvePartsByTitles(titles);
        } catch {
          return null;
        }
      });
      if (cancelled) return;
      // Parts the link names, and slots the user changed while it was being resolved, are no defaults.
      const edited = ALL_PART_CATEGORIES.filter((slot) => !untouchedDefaultSlotsRef.current.has(slot));
      for (const slot of resolved.explicitCategories) untouchedDefaultSlotsRef.current.delete(slot);
      // The live catalog may have arrived in the meantime: never fall back to the bundled defaults then.
      const settled = latestCatalogRef.current ?? liveCatalog;
      const initialSelection: BuildSelection = { ...(settled ? reconcileUntouchedDefaultSelection(
        resolved.selection,
        untouchedDefaultSlotsRef.current,
        getCaseDefinition(resolved.caseId),
        settled.parts,
        settled.cases.find((c) => c.id === resolved.caseId)?.defaultSelection,
      ) : resolved.selection) };
      for (const slot of edited) initialSelection[slot] = selectionRef.current[slot];
      addRestoreNotices(
        formatCategoryConflicts(resolved.categoryConflicts, locale),
        resolved.unresolvedTitles.length
          ? t('notice.unresolvedTitles', { titles: resolved.unresolvedTitles.join(', ') })
          : null,
        resolved.unresolvedPartIds.length
          ? t('notice.unresolvedPartIds', { ids: resolved.unresolvedPartIds.join(', ') })
          : null,
      );
      if (resolved.filterTemplate) setFilterTemplate(resolved.filterTemplate);
      caseIdRef.current = resolved.caseId;
      selectionRef.current = initialSelection;
      setSelection(initialSelection);
      if (resolved.caseId !== init.config.caseId) {
        const requestedFinish = urlParams.get('finish');
        const caseFinish = getCaseFinishes(resolved.caseId).find(f => f.id === requestedFinish)?.id
          ?? getCaseDefinition(resolved.caseId).defaultFinish;
        engine.updateConfig({ caseFinish });
        setConfig((prev) => ({ ...prev, caseId: resolved.caseId, caseFinish }));
      }
      engine.setBuildSelection(initialSelection);
      try {
        await engine.loadCaseById(resolved.caseId);
      } catch {
        // onError callback already updates UI error banner
        return;
      }
      if (cancelled) return;
      if (init.angle) {
        engine.setCameraAngle(init.angle, false);
      } else {
        engine.setCameraAngle('hero', false);
      }
      await catPromise;
      // From here on a catalog refresh leaves the build on screen alone.
      if (!cancelled && latestCatalogRef.current) untouchedDefaultSlotsRef.current = new Set();
    };

    void bootstrap();

    unmountedRef.current = false;
    return () => {
      cancelled = true;
      unmountedRef.current = true;
      engine.clearSandboxPreview(false);
      sandboxReportRef.current?.dispose(engine.getSandboxProtectedTextures());
      sandboxReportRef.current = null;
      engine.dispose();
      engineRef.current = null;
    };
    // Mount-only: boot intentionally captures first-render handlers (they only use stable setters/refs).
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
}

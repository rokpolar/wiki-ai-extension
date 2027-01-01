import { LazyThermalSimulationPanel, useThermalExperiment } from './experimental/thermal/useThermalExperiment';
import { CaseCompareBar } from './components/CaseCompareBar';
import {
  addSlot, hasUnknownCompareId, parseRawCompare, removeSlot, replaceSlotCase, resolveCompareIds,
} from './engine/domain/multiCaseCompare';
import { ALL_PART_CATEGORIES } from './engine/domain/defaultBuildSelection';
import type { fetchCatalog } from './api/studioApi';
import { SocketPopover } from './components/SocketPopover';
import { cases as seedCases } from '../backend/data/sffwiki_seed.json';
import { Suspense, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { RotateCcw } from 'lucide-react';
import {
  CASE_REGISTRY,
  getCaseDefinition,
  getCaseSpineLimits,
  getCaseSpineModes,
} from './engine/domain/caseRegistry';
import { isAioCooler } from './engine/assembly/aioBuilder';
import { fanZoneOfSocket, patchFanSlot } from './engine/assembly/fanSlotLayout';
import type { FanZoneId, SocketMarkerInfo } from './engine/domain/types';
import { getPartFinishes } from './engine/domain/partFinishes';
import { parseInitialStateFromUrl, syncCableParams, syncMountOptionsParam, syncPartFinishesParam } from './utils/studioConfig';
import { fitCustomFinishToCase, syncPaintParam } from './hooks/customFinishSync';
import { StudioEngine } from './engine/StudioEngine';
import { assetUrl } from './engine/core/assetUrl';
import { SaveBuildModal } from './components/SaveBuildModal';
import { BuildGalleryModal } from './components/BuildGalleryModal';
import { ModelSandboxModal } from './components/ModelSandboxModal';
import { useToast } from './hooks/useToast';
import { useStudioComparison } from './hooks/useStudioComparison';
import { useStudioEngineBoot } from './hooks/useStudioEngineBoot';
import { useCaseSwitch } from './hooks/useCaseSwitch';
import { useBuildPersistence } from './hooks/useBuildPersistence';
import { useSandboxPreview } from './hooks/useSandboxPreview';
import { useDraftPreview } from './hooks/useDraftPreview';
import { useSocketPicker, useSocketPickerEffects } from './hooks/useSocketPicker';
import { StudioTopBar } from './components/studio/StudioTopBar';
import { PartsSidebar } from './components/studio/PartsSidebar';
import { StudioControlsSidebar } from './components/studio/StudioControlsSidebar';
import { ViewportStatus } from './components/studio/ViewportStatus';
import { DraftPreviewBanner } from './components/studio/DraftPreviewBanner';
import { SandboxPreviewHud } from './components/studio/SandboxPreviewHud';
import { CameraBar } from './components/studio/CameraBar';
import { DetachedPanelsChip } from './components/studio/DetachedPanelsChip';
import { PartManipulationBar } from './components/studio/PartManipulationBar';
import { useInteractiveManipulation } from './hooks/useInteractiveManipulation';
import { SocketTooltip } from './components/studio/SocketTooltip';
import { MobileDrawerBar, type MobileDrawer } from './components/studio/MobileDrawerBar';
import { SidebarEdgeToggles } from './components/studio/SidebarEdgeToggles';
import { LegalNoticeModal } from './components/studio/LegalNoticeModal';
import { StudioProvider, createStudioState, useStudioActions, useStudioState } from './state/studioStore';
import { I18nProvider, useI18n } from './i18n';
import type {
  BuildSelection,
  MountOptions,
  PartCategory,
  PowerCableResult,
  QualityTier,
  SocketId,
  StudioConfig,
} from './engine/domain/types';

interface StudioBoot {
  rawCompareIds: string[];
  initialIds: ReturnType<typeof resolveCompareIds>;
  initialSearch: string;
  initialUrl: ReturnType<typeof parseInitialStateFromUrl>;
}

export default function App() {
  const [boot] = useState<StudioBoot>(() => {
    const rawCompareIds = parseRawCompare(window.location.search);
    const initialIds = resolveCompareIds(rawCompareIds);
    const hasPendingCompare = hasUnknownCompareId(rawCompareIds);
    const primaryCompareId = hasPendingCompare ? rawCompareIds[0] : initialIds[0];
    const params = new URLSearchParams(window.location.search);
    if (rawCompareIds.length >= 2 && primaryCompareId) params.set('case', primaryCompareId);
    const initialSearch = rawCompareIds.length >= 2 && primaryCompareId ? '?' + params.toString() : window.location.search;
    return { rawCompareIds, initialIds, initialSearch, initialUrl: parseInitialStateFromUrl(initialSearch) };
  });
  const [initialState] = useState(() => createStudioState({
    config: boot.initialUrl.config,
    selection: boot.initialUrl.selection,
    filterTemplate: new URLSearchParams(boot.initialSearch).get('filter')?.trim() || null,
    galleryOpen: boot.initialUrl.openGallery,
    sandboxOpen: boot.initialUrl.openSandbox,
  }));
  return (
    <I18nProvider>
      <StudioProvider initialState={initialState}>
        <StudioShell boot={boot} />
      </StudioProvider>
    </I18nProvider>
  );
}

function StudioShell({ boot }: { boot: StudioBoot }) {
  const { t } = useI18n();
  const viewportRef = useRef<HTMLDivElement | null>(null);
  const [legalOpen, setLegalOpen] = useState(false);
  const closeLegal = useCallback(() => setLegalOpen(false), []);
  const engineRef = useRef<StudioEngine | null>(null);
  const { rawCompareIds, initialIds } = boot;
  const initialSearch = useRef(boot.initialSearch);
  const initialUrlRef = useRef(boot.initialUrl);
  const loadSeqRef = useRef(0);
  // Applying the first catalog remounts the build (clearing any preview), so drafts & deferred `?compare=` wait for it.
  const [catalogSettled, setCatalogSettled] = useState(false);
  const [powerReport, setPowerReport] = useState<PowerCableResult[] | null>(null);

  const { config, selection, primaryWarnings, showParticles, galleryOpen, sandboxOpen, mobileDrawer,
    leftSidebarCollapsed, selectedPart, loading } = useStudioState();
  const caseIdRef = useRef(config.caseId);
  caseIdRef.current = config.caseId;
  const selectionRef = useRef(selection);
  selectionRef.current = selection;
  const untouchedDefaultSlotsRef = useRef<Set<PartCategory>>(
    new Set(boot.initialUrl.buildId ? [] : ALL_PART_CATEGORIES),
  );
  const latestCatalogRef = useRef<Awaited<ReturnType<typeof fetchCatalog>> | null>(null);
  const actions = useStudioActions();
  const { set } = actions;
  const { config: setConfig, filterTemplate: setFilterTemplate, primaryWarnings: setMountWarnings,
    showParticles: setShowParticles, selection: setSelection, selectedPart: setSelectedPart,
    loading: setLoading, contextLost: setContextLost, error: setError } = set;
  const activeTier = useRef(config.qualityTier);
  const airflow = useMemo(() => ({
    top: config.mountOptions.fanTopDirection,
    rear: config.mountOptions.fanRearDirection,
    showArrows: false, showParticles, fanRpm: 1200,
  }), [config.mountOptions.fanTopDirection, config.mountOptions.fanRearDirection, showParticles]);

  const { toast, showToast, restoreNotices, addRestoreNotices, dismissRestoreNotice } = useToast();
  const socketPicker = useSocketPicker(engineRef);
  const { socketMarkersOpen, setSocketMarkersOpen, socketInfo, setSocketInfo, hoveredSocket, setHoveredSocket,
    socketTick, setSocketTick, viewportSize, closeSocketPopover } = socketPicker;

  const activeCaseDef = useMemo(() => getCaseDefinition(config.caseId), [config.caseId]);
  const spineModes = getCaseSpineModes(config.caseId);
  const activeSpineLimits = getCaseSpineLimits(config.caseId, config.spineSlotMode);
  const activeSpineSlot = spineModes.length ? activeSpineLimits.mode : undefined;

  const persistence = useBuildPersistence({
    engineRef, loadSeqRef, activeTier, initialBuildId: initialUrlRef.current.buildId,
    caseIdRef, selectionRef, untouchedDefaultSlotsRef, latestCatalogRef,
    config, setConfig, selection, setSelection, setLoading, setError, setShowParticles,
    activeCaseName: activeCaseDef.name, activeSpineSlot, airflow,
    showToast, addRestoreNotices, closeSocketPopover,
  });
  const { catalogParts, remoteCases, apiConnected, savingBuild, savedBuildId, setSavedBuildId,
    shareUrl, setShareUrl, applySavedBuildRecord, refreshCatalog } = persistence;

  const {
    compareOpen: comparing, slots, active, hasMultiSlots, warnings, mountWarnings, defaultsOf, editSlot, toggleComparison,
  } = useStudioComparison({
    initialIds, rawCompareIds, catalogSettled, remoteCases, caseIdRef, selectionRef, untouchedDefaultSlotsRef,
    engineRef, loadSeqRef, config, selection, primaryWarnings, catalogParts, loading,
    setConfig, setSelection, setSelectedPart, setSavedBuildId, setShareUrl, setError, setLoading,
  });

  // Edits also write to it, so a second edit in the same event builds on the first one.
  const configRef = useRef(config);
  configRef.current = config;
  /** Points the link at what is on screen: a saved build that was changed no longer describes it. */
  const syncEditedUrl = (next: StudioConfig, multiSlots: boolean, editCables = false) => {
    const url = new URL(window.location.href);
    // The build's link also carried the case.
    if (url.searchParams.has('build')) {
      url.searchParams.delete('build');
      if (!multiSlots) url.searchParams.set('case', next.caseId);
    }
    if (editCables) syncCableParams(url, next);
    if (!multiSlots) {
      syncPaintParam(url, next.customFinish);
      syncPartFinishesParam(url, next.partFinishes);
      syncMountOptionsParam(url, next.mountOptions);
    }
    window.history.replaceState(window.history.state, '', url);
  };

  // A comparison with a single slot shows the primary engine, so only two or more slots bypass it.
  const patchConfig = (requested: Partial<StudioConfig>) => {
    let patch = requested;
    if (patch.customFinish && !hasMultiSlots && !loading) {
      patch = { ...patch, customFinish: fitCustomFinishToCase(engineRef.current, config.caseId, patch.customFinish) };
    }
    configRef.current = { ...configRef.current, ...patch };
    const repainted = 'customFinish' in patch || patch.caseFinish !== undefined || patch.partFinishes !== undefined;
    const editCables = patch.cableStudy !== undefined || patch.cableLengthsMm !== undefined ||
      patch.cableDensity !== undefined || patch.cableStyle !== undefined;
    if (patch.mountOptions || repainted || editCables) {
      setSavedBuildId(null);
      setShareUrl(null);
      syncEditedUrl(configRef.current, hasMultiSlots, editCables);
    }
    setConfig((prev) => ({ ...prev, ...patch }));
    if (hasMultiSlots) {
      const {caseId, caseFinish, customFinish, partFinishes, mountOptions, spineSlotMode, ...visual} = patch;
      engineRef.current?.updateConfig(visual);
    } else engineRef.current?.updateConfig(patch);
  };

  const sandbox = useSandboxPreview({
    engineRef, catalogParts, activeCaseName: activeCaseDef.name, patchConfig, showToast,
  });
  const { sandboxReport, sandboxReportRef, unmountedRef, sandboxPreviewActive, setSandboxPreviewActive } = sandbox;

  const draft = useDraftPreview({
    engineReady: !loading && catalogSettled, publishedCases: remoteCases,
    onPreviewModel: sandbox.previewModelFile, onExitPreview: sandbox.closeModelFile,
    onRefreshCatalog: refreshCatalog, showToast,
  });

  const selectedCoolerItem = useMemo(
    () => catalogParts.find((p) => p.id === selection.cooler) ?? null,
    [catalogParts, selection.cooler]
  );
  const isAioSelected = isAioCooler(selectedCoolerItem);
  const caseOptions = useMemo(() => Object.values(CASE_REGISTRY).flatMap((def) => {
    const remote = remoteCases?.find((item) => item.id === def.id);
    const seed = seedCases.find((item) => item.id === def.id);
    // The bundled definitions are a fallback: an official case missing from the live catalog was unlisted.
    if (remoteCases && !remote) return [];
    const glb = remote?.glbUrl ?? def.glbUrl;
    if (!glb) return [];
    let previewUrl: string | null = null;
    if (remote?.previewUrl) {
      try { previewUrl = assetUrl(remote.previewUrl); } catch { previewUrl = null; }
    } else if (glb.startsWith('/models/') && glb.toLowerCase().endsWith('.glb')) {
      const stem = glb.slice('/models/'.length, -4);
      try { previewUrl = assetUrl(`/previews/${stem}.webp`); } catch { previewUrl = null; }
    }
    const finishes = remote?.finishes ?? def.finishes ?? [];
    return [{
      value: def.id,
      label: remote?.name ?? def.name,
      brand: remote?.brand ?? seed?.brand,
      subtitle: remote?.subtitle ?? seed?.subtitle,
      searchText: [remote?.subtitle || seed?.subtitle, remote?.wikiTitle || seed?.wikiTitle].filter(Boolean).join(' '),
      previewUrl,
      volumeL: remote?.volumeL ?? seed?.volumeL,
      dimensionsMm: remote?.dimensionsMm ?? seed?.dimensionsMm,
      layout: (remote?.layout ?? seed?.layout) as 'direct' | 'sandwich' | undefined,
      maxGpuLengthMm: remote?.maxGpuLengthMm ?? seed?.maxGpuLengthMm,
      maxCoolerHeightMm: remote?.maxCoolerHeightMm ?? seed?.maxCoolerHeightMm,
      supportedMotherboards: remote?.supportedMotherboards ?? seed?.supportedMotherboards,
      finishSwatches: finishes.map((f) =>
        f.isTwoTone && f.secondaryHex
          ? `linear-gradient(135deg, ${f.albedoHex} 50%, ${f.secondaryHex} 50%)`
          : f.swatchHex
      ),
    }];
  }), [remoteCases]);
  const modeledParts = useMemo(() => catalogParts.filter((item) => item.glbUrl || item.category === 'fan_rear'), [catalogParts]);
  const activeSockets: SocketMarkerInfo[] = useMemo(
    () => (hasMultiSlots || loading ? [] : engineRef.current?.getSocketInfos?.() ?? []),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [socketTick, hasMultiSlots, loading, config.caseId, selection, config.mountOptions],
  );
  const activeGpuSockets = useMemo(
    () => activeSockets.filter((s) => s.category === 'gpu'),
    [activeSockets],
  );

  const interactive = useInteractiveManipulation({
    engineRef,
    comparing,
    loading,
    sandboxPreviewActive,
    onCloseSocketPopover: () => {
      setSocketMarkersOpen(false);
      closeSocketPopover();
    },
  });

  const thermal = useThermalExperiment({
    featureEnabled: boot.initialUrl.enableThermalSim,
    engineRef,
    selection,
    qualityTier: config.qualityTier,
    blocked: comparing || loading || sandboxPreviewActive,
    onBeforeOpen: () => {
      setSocketMarkersOpen(false);
      closeSocketPopover();
    },
  });

  const openReplaceForSocket = (socketId: SocketId) => {
    interactive.setInteractiveMode(false);
    setSocketMarkersOpen(true);
    engineRef.current?.setSocketMarkersVisible?.(true);
    engineRef.current?.setSelectedSocket?.(socketId);
    const info = engineRef.current?.getSocketInfos?.().find((s) => s.socketId === socketId) ?? null;
    if (info) setSocketInfo(info);
  };

  useStudioEngineBoot({
    viewportRef, engineRef, activeTier, initialUrlRef, initialSearch,
    caseIdRef, selectionRef, untouchedDefaultSlotsRef, latestCatalogRef, sandboxReportRef, unmountedRef,
    setLoading, setMountWarnings, setPowerReport, setSocketTick, setSocketInfo, setHoveredSocket, setSelectedPart,
    setSandboxPreviewActive, setContextLost, setError, setConfig, setSelection, setFilterTemplate,
    setSavedBuildId, setShareUrl, applySavedBuildRecord, showToast, addRestoreNotices,
    refreshCatalog: async (cancelled) => {
      const catalog = await refreshCatalog(cancelled);
      if (!cancelled?.()) setCatalogSettled(true);
      return catalog;
    },
    setAirflowAnalysis: thermal.featureEnabled ? thermal.setAirflowAnalysis : undefined,
    setThermalSnapshot: thermal.featureEnabled ? thermal.setSnapshot : undefined,
    setInteractiveSnapshot: interactive.setSnapshot,
    onInteractiveMountOptionsPatch: (patch) => {
      // Engine already applied the patch via commitMountOptions → updateConfig; only sync React
      // state and invalidate the share chip here to avoid a duplicate remount.
      setConfig((prev) => ({ ...prev, mountOptions: { ...prev.mountOptions, ...patch } }));
      // The engine keeps the callback of the first render, so read the live config.
      const live = configRef.current;
      configRef.current = { ...live, mountOptions: { ...live.mountOptions, ...patch } };
      setSavedBuildId(null);
      setShareUrl(null);
      // Dragging is off in comparisons.
      syncEditedUrl(configRef.current, false);
    },
  });

  useSocketPickerEffects({
    engineRef, viewportRef, picker: socketPicker, comparing, selection, mountOptions: config.mountOptions,
  });

  const selectPartFromSocket = (category: PartCategory, id: string | null, patch?: Partial<MountOptions>) => {
    if (patch) patchConfig({ mountOptions: { ...config.mountOptions, ...patch } });
    updatePart(category, id ?? '');
  };

  useEffect(() => {
    engineRef.current?.setAirflowConfig(
      thermal.fanRpm === airflow.fanRpm ? airflow : { ...airflow, fanRpm: thermal.fanRpm },
    );
  }, [airflow, thermal.fanRpm]);

  useEffect(() => {
    if (activeSpineSlot === undefined || activeSpineSlot === config.spineSlotMode) return;
    setConfig((prev) => ({ ...prev, spineSlotMode: activeSpineSlot }));
    if (!hasMultiSlots) engineRef.current?.setSpineSlotMode(activeSpineSlot);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeSpineSlot, config.spineSlotMode]);

  const chooseTier = (tier: QualityTier) => {
    const url = new URL(window.location.href);
    url.searchParams.set('tier', tier);
    window.history.replaceState(window.history.state, '', url);
    activeTier.current = tier;
    patchConfig({ qualityTier: tier });
  };

  const handleCaseSwitch = useCaseSwitch({
    engineRef, loadSeqRef, caseIdRef, selectionRef, untouchedDefaultSlotsRef,
    config, setConfig, selection, setSelection, comparing: hasMultiSlots, slots, active, editSlot,
    remoteCases, catalogParts, setLoading, setError, setSandboxPreviewActive, setSavedBuildId, setShareUrl,
    closeSocketPopover,
  });

  const supportsFinish = (partId: string, finishId: string) =>
    getPartFinishes(catalogParts.find((p) => p.id === partId)).some((f) => f.id === finishId);

  const updatePart = (category: PartCategory, id: string) => {
    untouchedDefaultSlotsRef.current.delete(category);
    const next: BuildSelection = {
      ...selection,
      [category]: id === '' ? null : id,
    };
    selectionRef.current = next;
    setSelection(next);
    setSandboxPreviewActive(false);
    setSavedBuildId(null);
    setShareUrl(null);
    if (!hasMultiSlots) engineRef.current?.setBuildSelection(next);
    const patch: Partial<StudioConfig> = {};
    const live = configRef.current;
    const prevFinish = live.partFinishes[category];
    if (prevFinish && !supportsFinish(id, prevFinish)) {
      const partFinishes = { ...live.partFinishes };
      delete partFinishes[category];
      patch.partFinishes = partFinishes;
    }
    if (category === 'fan_top' || category === 'fan_rear') {
      // A sidebar pick for the zone wins over per-slot part and color overrides in that zone only
      // (front/bottom/side slots and per-slot direction/offset are preserved).
      const zone = category === 'fan_top' ? 'top' : 'rear';
      let mountOptions: MountOptions = live.mountOptions;
      for (const [socketId, slot] of Object.entries(live.mountOptions.fanSlots ?? {})) {
        if (slot.partId === undefined && slot.finishId === undefined) continue;
        if (fanZoneOfSocket(socketId) !== zone) continue;
        mountOptions = {
          ...mountOptions,
          ...patchFanSlot(mountOptions, socketId, { partId: undefined, finishId: undefined }),
        };
      }
      if (mountOptions !== live.mountOptions) patch.mountOptions = mountOptions;
    }
    if (Object.keys(patch).length > 0) patchConfig(patch);
    else syncEditedUrl(live, hasMultiSlots);
  };

  const updateFanZone = (zone: FanZoneId, partId: string) => {
    const zoneSocketIds = activeSockets
      .filter((s) => fanZoneOfSocket(s.socketId) === zone)
      .map((s) => s.socketId);
    if (zoneSocketIds.length === 0) return;
    let mountOptions: MountOptions = config.mountOptions;
    for (const socketId of zoneSocketIds) {
      const prevFinish = mountOptions.fanSlots?.[socketId]?.finishId;
      mountOptions = {
        ...mountOptions,
        ...patchFanSlot(mountOptions, socketId, {
          partId: partId === '' ? null : partId,
          finishId: prevFinish && supportsFinish(partId, prevFinish) ? prevFinish : undefined,
        }),
      };
    }
    patchConfig({ mountOptions });
  };

  const toggleMobileDrawer = (drawer: Exclude<MobileDrawer, 'none'>) => {
    const next = mobileDrawer === drawer ? 'none' : drawer;
    if (next !== 'none') closeSocketPopover();
    actions.setMobileDrawer(next);
  };

  return (
    <div className="studio-shell">
      <StudioTopBar
        comparing={comparing} sandboxPreviewActive={sandboxPreviewActive}
        apiConnected={apiConnected} savingBuild={savingBuild}
        savedBuildId={savedBuildId} shareUrl={shareUrl}
        onToggleComparison={toggleComparison}
        onCopyShareUrl={() => void persistence.handleCopyShareUrl()}
        onOpenSaveModal={persistence.handleOpenSaveModal}
      />

      {comparing && !loading && (
        <CaseCompareBar
          slots={slots}
          active={active}
          catalog={catalogParts}
          warnings={warnings}
          focus={(i) => editSlot(slots, i)}
          addCase={(caseId) => editSlot(addSlot(slots, undefined, caseId, defaultsOf(caseId)), slots.length)}
          duplicate={() => editSlot(addSlot(slots, active), slots.length, active)}
          changeCase={(i, caseId) => {
            if (hasMultiSlots) editSlot(replaceSlotCase(slots, i, caseId, defaultsOf(caseId)), i);
            else void handleCaseSwitch(caseId);
          }}
          remove={(i) => {
            const next = removeSlot(slots, i, 1);
            editSlot(next, active > i ? active - 1 : Math.min(active, next.length - 1));
          }}
          close={toggleComparison}
        />
      )}
      <main className="studio-main">
        {mobileDrawer !== 'none' && (
          <div
            className="mobile-drawer-backdrop"
            onClick={actions.closeMobileDrawer}
            aria-hidden="true"
          />
        )}

        {/* LEFT PANEL: Case and Hardware Selection */}
        <PartsSidebar
          mobileOpen={mobileDrawer === 'parts'} collapsed={leftSidebarCollapsed}
          onCloseMobile={actions.closeMobileDrawer} onCollapse={() => actions.collapseSidebar('left')}
          config={config} selection={selection} loading={loading} caseOptions={caseOptions}
          spineModes={spineModes} activeSpineSlot={activeSpineSlot}
          visibleCategories={activeCaseDef.supportedCategories} modeledParts={modeledParts}
          catalogParts={catalogParts} isAioSelected={isAioSelected}
          activeSockets={activeSockets}
          hasTwoToneZones={!loading && (engineRef.current?.hasTwoToneZones?.(comparing ? active : 0) ?? false)}
          restoreNotices={restoreNotices} mountWarnings={mountWarnings}
          showParticles={showParticles} onParticlesChange={setShowParticles}
          onDismissNotice={dismissRestoreNotice}
          onCatalogOpen={() => { void refreshCatalog(() => unmountedRef.current); }}
          onCaseSwitch={(id) => void handleCaseSwitch(id)}
          onPartChange={updatePart} onFanZoneChange={updateFanZone} patchConfig={patchConfig}
        />

        {/* CENTER: 3D Viewport + Mode Dock */}
        <section className="viewport-area">
          <div ref={viewportRef} className="viewport-canvas-host" />

          <ViewportStatus />

          {sandboxPreviewActive && sandboxReport && (
            <SandboxPreviewHud
              report={sandboxReport} rotDeg={sandbox.sandboxRotDeg} comparing={comparing}
              onNudgeRot={sandbox.nudgeSandboxRot} onNudgeOffset={sandbox.nudgeSandboxOffset}
              onReset={sandbox.resetSandboxTransform} onOpenReport={actions.openSandbox}
              onClear={sandbox.handleClearSandboxPreview}
            />
          )}

          {draft.active && (
            <DraftPreviewBanner
              submission={draft.draftSubmission} loading={draft.loading} busy={draft.busy} error={draft.error}
              onPublish={() => void draft.publishDraft()} onDiscard={() => void draft.discardDraft()}
              onClose={draft.closePreview}
              onOpenReport={sandboxReport ? actions.openSandbox : undefined}
              onRemount={!sandboxPreviewActive && !comparing ? sandbox.remountSandboxPreview ?? undefined : undefined}
            />
          )}

          {selectedPart && (
            <div className="part-pill">
              <strong>{selectedPart.label}</strong>
              <button type="button" className="top-btn sm" onClick={() => engineRef.current?.resetAllPartVisibility()}>
                <RotateCcw size={12} /> {t('common.viewAll')}
              </button>
            </div>
          )}

          {toast && <div className="toast-pill">{toast}</div>}

          <CameraBar
            socketMarkersOpen={socketMarkersOpen} socketToggleDisabled={comparing || loading}
            onCameraAngle={(id) => engineRef.current?.setCameraAngle(id, true)}
            onToggleSocketMarkers={() => {
              if (!socketMarkersOpen) interactive.setInteractiveMode(false);
              setSocketMarkersOpen(open => !open);
            }}
            thermalOpen={thermal.open}
            thermalToggleDisabled={thermal.disabled}
            onToggleThermal={thermal.toggle}
            interactiveMode={interactive.effectiveOn}
            interactiveToggleDisabled={comparing || loading || sandboxPreviewActive}
            onToggleInteractiveMode={interactive.toggleInteractiveMode}
          />

          {thermal.open && (
            <Suspense fallback={null}>
              <LazyThermalSimulationPanel
                config={thermal.config} selection={selection} caseId={config.caseId}
                snapshot={thermal.snapshot} airflowAnalysis={thermal.airflowAnalysis}
                baseline={thermal.baseline} onBaselineChange={thermal.setBaseline}
                showParticles={showParticles} onParticlesChange={setShowParticles}
                onChangeConfig={thermal.setConfig}
                onClose={thermal.close}
                onReset={thermal.reset}
                onSeek={thermal.seek}
                onSteadyState={thermal.jumpSteady}
              />
            </Suspense>
          )}

          {!comparing && !loading && !sandboxPreviewActive && (
            <>
              <DetachedPanelsChip
                panels={interactive.snapshot.detachedPanels}
                onRestorePanel={interactive.restorePanel}
                onRestoreAll={interactive.restoreAllPanels}
              />
              <PartManipulationBar
                snapshot={interactive.snapshot}
                onTogglePullOut={interactive.togglePullOut}
                onRotate={interactive.rotateSelected}
                onOpenReplace={openReplaceForSocket}
                onClearSelection={interactive.clearSelection}
                onResetAll={interactive.resetAllManipulation}
                onSetFanOffsetMm={interactive.setFanOffsetMm}
                onDetachSelected={interactive.detachSelected}
              />
            </>
          )}

          {hoveredSocket && hoveredSocket.socketId !== socketInfo?.socketId && (
            <SocketTooltip socket={hoveredSocket} viewportSize={viewportSize} />
          )}

          {socketInfo && socketMarkersOpen && !comparing && !loading && (
            <SocketPopover
              socket={socketInfo}
              sockets={activeSockets}
              gpuSockets={activeGpuSockets}
              caseId={config.caseId}
              parts={modeledParts}
              selection={selection}
              mountOptions={config.mountOptions}
              viewportWidth={viewportSize.width}
              viewportHeight={viewportSize.height}
              onSelectPart={selectPartFromSocket}
              onChangeMountOptions={patch => patchConfig({ mountOptions: { ...config.mountOptions, ...patch } })}
              onClose={closeSocketPopover}
            />
          )}

          <MobileDrawerBar
            caseName={activeCaseDef.name} warningCount={mountWarnings.length}
            galleryDisabled={!apiConnected || comparing} onToggle={toggleMobileDrawer}
          />
          <SidebarEdgeToggles />
          <button type="button" className="legal-notice-trigger" onClick={() => { closeSocketPopover(); setLegalOpen(true); }}>
            {t('viewport.legalTrigger')}
          </button>
        </section>

        {/* RIGHT PANEL: Studio Lighting, Camera and Case Controls */}
        <StudioControlsSidebar
          activeCaseDef={activeCaseDef} patchConfig={patchConfig} onChooseTier={chooseTier}
          powerReport={loading ? null : powerReport} comparing={hasMultiSlots}
        />
      </main>

      <LegalNoticeModal open={legalOpen} onClose={closeLegal} />

      <SaveBuildModal
        open={persistence.saveModalOpen}
        defaultTitle={persistence.suggestedBuildTitle}
        thumbnail={persistence.savePreviewThumb}
        saving={savingBuild}
        onClose={() => persistence.setSaveModalOpen(false)}
        onSubmit={persistence.handleSubmitSaveBuild}
      />

      <BuildGalleryModal
        open={galleryOpen}
        apiConnected={apiConnected}
        catalogParts={catalogParts}
        onClose={actions.closeGallery}
        onSelectBuild={persistence.handleLoadFromGallery}
        onCopyBuildLink={persistence.handleCopyBuildLink}
        onOpenSaveModal={persistence.handleOpenSaveModal}
      />

      <ModelSandboxModal
        open={sandboxOpen}
        apiConnected={apiConnected}
        cases={remoteCases ?? seedCases}
        sandboxRotDeg={sandbox.sandboxRotDeg}
        sandboxOffsetMm={sandbox.sandboxOffsetMm}
        onRefreshCatalog={async () => { await refreshCatalog(); }}
        caseName={activeCaseDef.name}
        catalogParts={sandbox.sandboxParts}
        report={sandboxReport}
        previewActive={sandboxPreviewActive}
        getKtx2Loader={() => engineRef.current?.getKtx2Loader() ?? null}
        onReportChange={sandbox.handleSandboxReportChange}
        onMountPreview={sandbox.handleMountSandboxPreview}
        onClearPreview={sandbox.handleClearSandboxPreview}
        onCopyToast={showToast}
        onClose={actions.closeSandbox}
      />
    </div>
  );
}

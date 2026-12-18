import { CaseCompareBar } from './components/CaseCompareBar';
import { addSlot, makeSlot, parseCompare, removeSlot, replaceSlotCase, type CompareSlot } from './engine/multiCaseCompare';
import { MountControls } from './components/MountControls';
import { SocketPopover } from './components/SocketPopover';
import { PowerRgbControls } from './components/PowerRgbControls';
import { CustomPaintControls } from './components/CustomPaintControls';
import { createCustomFinishFromBase } from './engine/caseMaterials';
import { cases as seedCases, parts as seedParts } from '../backend/data/sffwiki_seed.json';
import { useEffect, useMemo, useRef, useState } from 'react';
import {
  Box,
  ChevronLeft,
  ChevronRight,
  Copy,
  Crosshair,
  ExternalLink,
  Eye,
  EyeOff,
  LayoutGrid,
  PanelLeftClose,
  PanelRightClose,
  RotateCcw,
  Save,
  Sparkles,
  X,
} from 'lucide-react';
import {
  CAMERA_PRESETS,
  DEFAULT_STUDIO_CONFIG,
  STUDIO_PRESETS,
} from './engine/presets';
import {
  CASE_REGISTRY,
  getCaseDefinition,
  getCaseDefaultSpineMode,
  getCaseFinishes,
  resolveCaseFinish,
  getCaseSpineLimits,
  getCaseSpineModes,
  setRuntimeCaseAppearance,
  setRuntimeCaseSpineModes,
} from './engine/caseRegistry';
import {
  CATEGORY_LABELS,
  evaluateCompatibility,
  HARDWARE_CATALOG,
} from './engine/hardwareCatalog';
import { CABLE_STYLES } from './engine/powerCables';
import { isAioCooler } from './engine/aioBuilder';
import {
  formatMissingParts,
  parseInitialStateFromUrl,
  sanitizeRestoredSelection,
  sanitizeRestoredStudioConfig,
  serializeCustomFinishParam,
} from './utils/studioConfig';
import { filterReturnHref, formatCategoryConflicts, resolveStudioQuery } from './utils/filterDeepLink';
import { StudioEngine } from './engine/StudioEngine';
import {
  type RemoteCaseSpec,
  type SavedBuildRecord,
  fetchCatalog,
  loadBuild,
  resolvePartsByTitles,
  saveBuild,
} from './api/studioApi';
import { SaveBuildModal, type SaveBuildDraft } from './components/SaveBuildModal';
import { BuildGalleryModal } from './components/BuildGalleryModal';
import { SearchableSelect } from './components/SearchableSelect';
import { ModelSandboxModal } from './components/ModelSandboxModal';
import { type GlbValidationReport } from './engine/glbValidator';
import type {
  BuildSelection,
  CableStyleId,
  CameraAngleId,
  CaseFinishId,
  CaseId,
  CasePartInfo,
  FocalLengthMm,
  HardwareCatalogItem,
  MountOptions,
  PartCategory,
  QualityTier,
  SocketMarkerInfo,
  StudioConfig,
  StudioPresetId,
  VolumetricInterferenceItem,
} from './engine/types';

const FOCAL_LENGTHS: FocalLengthMm[] = [35, 50, 85, 135];

function retainModeledParts(
  selection: BuildSelection,
  catalog: HardwareCatalogItem[],
  fallback?: BuildSelection
): BuildSelection {
  const next = { ...selection };
  for (const category of Object.keys(next) as PartCategory[]) {
    const id = next[category];
    if (id && !catalog.some((item) => item.id === id && item.category === category && (item.glbUrl || category === 'fan_rear'))) {
      next[category] = fallback?.[category] ?? null;
    }
  }
  return next;
}

const tierLabels = { high: '고품질', standard: '표준', mobile: '모바일 최적화' };

function updateBuildLocation(id: string) {
  const query = new URLSearchParams({ build: id });
  const override = new URLSearchParams(window.location.search).get('tier');
  if (override) query.set('tier', override);
  window.history.replaceState(null, '', '?' + query);
}

function SheetHandle({ label, close }: { label: string; close: () => void }) {
  const startY = useRef<number | null>(null);
  return (
    <button type="button" className="mobile-drawer-header icon-close-btn"
      aria-label={label + ' 접기'}
      onPointerDown={event => {
        startY.current = event.clientY;
        event.currentTarget.setPointerCapture(event.pointerId);
      }}
      onPointerCancel={() => { startY.current = null; }}
      onPointerUp={event => {
        if (startY.current !== null && event.clientY - startY.current > 48) close();
        startY.current = null;
      }}
      onClick={close}>
      <span>{label} 접기</span>
      <X size={18} />
    </button>
  );
}

export default function App() {
  const viewportRef = useRef<HTMLDivElement | null>(null);
  const engineRef = useRef<StudioEngine | null>(null);
  const [initialIds] = useState(() => parseCompare(window.location.search));
  const params = new URLSearchParams(window.location.search);
  if (initialIds.length) params.set('case', initialIds[0]);
  const initialSearch = useRef(initialIds.length ? '?' + params.toString() : window.location.search);
  const initialUrlRef = useRef(parseInitialStateFromUrl(initialSearch.current));
  const loadSeqRef = useRef(0);

  const [config, setConfig] = useState<StudioConfig>(initialUrlRef.current.config);
    const activeTier = useRef(config.qualityTier);
  const [filterTemplate, setFilterTemplate] = useState<string | null>(
    () => new URLSearchParams(initialSearch.current).get('filter')?.trim() || null,
  );
  const [primaryWarnings, setMountWarnings] = useState<string[]>([]);
  const [volumetricInterferences, setVolumetricInterferences] = useState<VolumetricInterferenceItem[]>([]);
  const [showInterferenceOverlay, setShowInterferenceOverlay] = useState(true);
  const [showParticles, setShowParticles] = useState(false);
  const airflow = useMemo(() => ({
    top: config.mountOptions.fanTopDirection,
    rear: config.mountOptions.fanRearDirection,
    showArrows: false, showParticles, fanRpm: 1200,
  }), [config.mountOptions.fanTopDirection, config.mountOptions.fanRearDirection, showParticles]);
  const [selection, setSelection] = useState<BuildSelection>(initialUrlRef.current.selection);
  const [catalogParts, setCatalogParts] = useState<HardwareCatalogItem[]>(HARDWARE_CATALOG);
  const sandboxParts = useMemo(() => catalogParts.map(part => {
    if (part.wikiTitle) return part;
    const seed = seedParts.find(item => item.id === part.id);
    return seed ? { ...part, wikiTitle: seed.wikiTitle } : part;
  }), [catalogParts]);
  const [remoteCases, setRemoteCases] = useState<RemoteCaseSpec[] | null>(null);
  const [apiConnected, setApiConnected] = useState(false);
  const [savingBuild, setSavingBuild] = useState(false);
  const [saveModalOpen, setSaveModalOpen] = useState(false);
  const [savePreviewThumb, setSavePreviewThumb] = useState<string | null>(null);
  const [galleryOpen, setGalleryOpen] = useState(initialUrlRef.current.openGallery);
  const [sandboxOpen, setSandboxOpen] = useState(initialUrlRef.current.openSandbox);
  const [sandboxReport, setSandboxReport] = useState<GlbValidationReport | null>(null);
  const [sandboxPreviewActive, setSandboxPreviewActive] = useState(false);
  const [sandboxRotDeg, setSandboxRotDeg] = useState<[number, number, number]>([0, 0, 0]);
  const [sandboxOffsetMm, setSandboxOffsetMm] = useState<[number, number, number]>([0, 0, 0]);
  const sandboxReportRef = useRef<GlbValidationReport | null>(null);
  const unmountedRef = useRef(false);
  const [mobileDrawer, setMobileDrawer] = useState<'none' | 'parts' | 'studio'>('none');
  const [leftSidebarCollapsed, setLeftSidebarCollapsed] = useState(false);
  const [rightSidebarCollapsed, setRightSidebarCollapsed] = useState(false);
  const [savedBuildId, setSavedBuildId] = useState<string | null>(initialUrlRef.current.buildId);
  const [shareUrl, setShareUrl] = useState<string | null>(() =>
    initialUrlRef.current.buildId ? window.location.href : null
  );

  const [selectedPart, setSelectedPart] = useState<CasePartInfo | null>(null);
  const [loading, setLoading] = useState(true);
  const [contextLost, setContextLost] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [toast, setToast] = useState<string | null>(null);
  /** Persistent (dismissible) notices: deep-link category conflicts, parts dropped on restore. */
  const [restoreNotices, setRestoreNotices] = useState<string[]>([]);
  const addRestoreNotices = (...messages: Array<string | null>) => {
    const next = messages.filter((message): message is string => Boolean(message));
    if (next.length) setRestoreNotices((prev) => [...prev, ...next.filter((message) => !prev.includes(message))]);
  };

  const showToast = (msg: string) => {
    setToast(msg);
    window.setTimeout(() => {
      setToast((prev) => (prev === msg ? null : prev));
    }, 3600);
  };

  const [compareOpen, setCompareOpen] = useState<boolean>(() => initialIds.length >= 2);
  const [savedSlots, setSavedSlots] = useState<CompareSlot[]>(() => initialIds.map(makeSlot));
  const [active, setActive] = useState(0);
  const [, refreshWarnings] = useState(0);
  const comparing = compareOpen;
  const [socketMarkersOpen, setSocketMarkersOpen] = useState(false);
  const [socketInfo, setSocketInfo] = useState<SocketMarkerInfo | null>(null);
  const [hoveredSocket, setHoveredSocket] = useState<SocketMarkerInfo | null>(null);
  const [socketTick, setSocketTick] = useState(0);
  const [viewportSize, setViewportSize] = useState({ width: 0, height: 0 });
  const slots = useMemo(() => {
    const {caseId, caseFinish, partFinishes, mountOptions, spineSlotMode, customFinish} = config;
    const current = {caseId, caseFinish, partFinishes, mountOptions, spineSlotMode, customFinish, selection};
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
    [hasMultiSlots, active, primaryWarnings, slots, catalogParts]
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

  const activeCaseDef = useMemo(() => getCaseDefinition(config.caseId), [config.caseId]);
  const selectedCoolerItem = useMemo(
    () => catalogParts.find((p) => p.id === selection.cooler) ?? null,
    [catalogParts, selection.cooler]
  );
  const isAioSelected = isAioCooler(selectedCoolerItem);
  const caseOptions = useMemo(() => Object.values(CASE_REGISTRY).flatMap((def) => {
    const remote = remoteCases?.find((item) => item.id === def.id);
    const seed = seedCases.find((item) => item.id === def.id);
    if (!(remote?.glbUrl ?? def.glbUrl)) return [];
    return [{
      value: def.id,
      label: remote?.name ?? def.name,
      brand: remote?.brand ?? seed?.brand,
      searchText: [remote?.subtitle || seed?.subtitle, remote?.wikiTitle || seed?.wikiTitle].filter(Boolean).join(' '),
    }];
  }), [remoteCases]);
  const modeledParts = useMemo(() => catalogParts.filter((item) => item.glbUrl || item.category === 'fan_rear'), [catalogParts]);
  const spineModes = getCaseSpineModes(config.caseId);
  const activeSpineLimits = getCaseSpineLimits(config.caseId, config.spineSlotMode);
  const activeSpineSlot = spineModes.length ? activeSpineLimits.mode : undefined;

  // Boot 3D engine + fetch remote catalog + optionally restore shared `?build=<id>`
  useEffect(() => {
    const container = viewportRef.current;
    if (!container) return;

    let cancelled = false;
    const init = initialUrlRef.current;
    // Start fetching the initial case GLB at high priority BEFORE WebGL/PMREM init
    if (!init.buildId) {
      StudioEngine.preloadCaseGlb?.(getCaseDefinition(init.config.caseId).glbUrl);
    }

    const engine = new StudioEngine(container, init.config, {
      onLoaded: () => {
        if (!cancelled) {
          setLoading(false);
        }
      },
      onMountWarnings: warnings => {
        if (!cancelled) setMountWarnings(warnings);
      },
      onInterferences: items => {
        if (!cancelled) {
          setVolumetricInterferences(items);
          setSocketTick(tick => tick + 1);
        }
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
          const [catalog, rec] = await Promise.all([catPromise, loadBuild(init.buildId, true)]);
          if (cancelled) return;
          await applySavedBuildRecord(engine, rec, {
            isCancelled: () => cancelled,
            catalog: catalog?.parts,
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
            showToast(`빌드 #${init.buildId} 로드 실패 (${msg}) · 기본 구성 사용`);
          }
        }
      }

      // 3. Default startup path: `?case=`, `?part(s)=`, `?wiki(s)=`, `?filter=`, `?spine=`, `?angle=`
      // Only block initial 3D load on `/api/studio/catalog` when the URL actually needs
      // live deep-link resolution (`?wiki(s)=` or `?part(s)=`); normal loads start GLBs immediately
      // from the bundled seed catalog while live SFFWiki parts hydrate in the background.
      const urlParams = new URLSearchParams(initialSearch.current);
      const needsLiveCatalogForBoot =
        urlParams.has('wiki') ||
        urlParams.has('wikis') ||
        urlParams.has('part') ||
        urlParams.has('parts');
      const catalog = needsLiveCatalogForBoot ? await catPromise : null;
      if (cancelled) return;
      const parts = catalog?.parts ?? HARDWARE_CATALOG;
      const caseMeta = (catalog?.cases ?? seedCases).map((item) => ({
        id: item.id,
        name: item.name,
        wikiTitle: item.wikiTitle,
        wikiAliases: item.wikiAliases,
      }));
      const resolved = await resolveStudioQuery(initialSearch.current, parts, caseMeta, async (titles) => {
        try {
          return await resolvePartsByTitles(titles);
        } catch {
          return null;
        }
      });
      if (cancelled) return;
      const initialSelection = resolved.selection;
      addRestoreNotices(
        formatCategoryConflicts(resolved.categoryConflicts),
        resolved.unresolvedTitles.length ? `찾지 못한 위키 문서: ${resolved.unresolvedTitles.join(', ')}` : null,
        resolved.unresolvedPartIds.length ? `카탈로그에 없는 부품 ID: ${resolved.unresolvedPartIds.join(', ')}` : null,
      );
      if (resolved.filterTemplate) setFilterTemplate(resolved.filterTemplate);
      setSelection(initialSelection);
      if (resolved.caseId !== init.config.caseId) {
        setConfig((prev) => ({ ...prev, caseId: resolved.caseId }));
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
  }, []);

  useEffect(() => {
    const host = viewportRef.current;
    if (!host) return;
    const measure = () => setViewportSize({ width: host.clientWidth, height: host.clientHeight });
    measure();
    if (typeof ResizeObserver === 'undefined') return;
    const observer = new ResizeObserver(measure);
    observer.observe(host);
    return () => observer.disconnect();
  }, []);

  // Pins live only outside comparison; leaving them clears any open popover.
  useEffect(() => {
    const on = socketMarkersOpen && !comparing;
    engineRef.current?.setSocketMarkersVisible?.(on);
    if (!on) {
      setSocketInfo(null);
      setHoveredSocket(null);
    }
  }, [socketMarkersOpen, comparing]);

  // Keep the open popover live as the build or viewport size changes.
  const openSocketId = socketInfo?.socketId;
  useEffect(() => {
    if (!openSocketId) return;
    const fresh = engineRef.current?.getSocketInfos?.().find(info => info.socketId === openSocketId);
    if (fresh) setSocketInfo(fresh);
  }, [selection, config.mountOptions, volumetricInterferences, socketTick, openSocketId, viewportSize]);

  const closeSocketPopover = () => {
    setSocketInfo(null);
    setHoveredSocket(null);
    engineRef.current?.setSelectedSocket?.(null);
  };

  const selectPartFromSocket = (category: PartCategory, id: string | null, patch?: Partial<MountOptions>) => {
    if (patch) patchConfig({ mountOptions: { ...config.mountOptions, ...patch } });
    updatePart(category, id ?? '');
  };

  useEffect(() => {
    engineRef.current?.setAirflowConfig(airflow);
  }, [airflow]);

  useEffect(() => {
    if (activeSpineSlot === undefined || activeSpineSlot === config.spineSlotMode) return;
    setConfig((prev) => ({ ...prev, spineSlotMode: activeSpineSlot }));
    if (!comparing) engineRef.current?.setSpineSlotMode(activeSpineSlot);
  }, [activeSpineSlot, config.spineSlotMode]);

  const patchConfig = (patch: Partial<StudioConfig>) => {
    if (patch.mountOptions) {
      setSavedBuildId(null);
      setShareUrl(null);
    }
    if ('customFinish' in patch && !comparing) {
      const url = new URL(window.location.href);
      if (!url.searchParams.has('build')) {
        const serialized = serializeCustomFinishParam(patch.customFinish);
        if (serialized) url.searchParams.set('paint', serialized);
        else url.searchParams.delete('paint');
        window.history.replaceState(window.history.state, '', url);
      }
    }
    setConfig((prev) => ({ ...prev, ...patch }));
    if (comparing) {
      const {caseId, caseFinish, customFinish, partFinishes, mountOptions, spineSlotMode, ...visual} = patch;
      engineRef.current?.updateConfig(visual);
    } else engineRef.current?.updateConfig(patch);
  };

  const chooseTier = (tier: QualityTier) => {
    const url = new URL(window.location.href);
    url.searchParams.set('tier', tier);
    window.history.replaceState(window.history.state, '', url);
    activeTier.current = tier;
    patchConfig({ qualityTier: tier });
  };

  const handleCaseSwitch = async (nextCaseId: CaseId) => {
    const engine = engineRef.current;
    if (!engine || nextCaseId === config.caseId) return;

    const localDef = getCaseDefinition(nextCaseId);
    const remoteMeta = remoteCases?.find((c) => c.id === nextCaseId);
    const nextFinish = (remoteMeta?.defaultFinish ?? localDef.defaultFinish) as CaseFinishId;
    const nextSelection = retainModeledParts(
      { ...localDef.defaultSelection, ...remoteMeta?.defaultSelection },
      catalogParts,
      retainModeledParts(localDef.defaultSelection, catalogParts)
    );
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

    setLoading(true);
    setError(null);
    setSandboxPreviewActive(false);
    setSavedBuildId(null);
    setShareUrl(null);
    setSelection(nextSelection);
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
    } catch (err) {
      if (seq !== loadSeqRef.current) return;
      setConfig(prevConfig);
      setSelection(prevSelection);
      engine.updateConfig({ ...prevConfig, caseId: undefined });
      engine.setBuildSelection(prevSelection);
      const msg = err instanceof Error ? err.message : String(err);
      setError(`케이스 전환 실패: ${msg}`);
    } finally {
      if (seq === loadSeqRef.current) {
        setLoading(false);
      }
    }
  };

  const updatePart = (category: PartCategory, id: string) => {
    const next: BuildSelection = {
      ...selection,
      [category]: id === '' ? null : id,
    };
    setSelection(next);
    setSandboxPreviewActive(false);
    setSavedBuildId(null);
    setShareUrl(null);
    if (!comparing) engineRef.current?.setBuildSelection(next);
  };

  const applySavedBuildRecord = async (
    engine: StudioEngine,
    rec: SavedBuildRecord,
    opts?: { isCancelled?: () => boolean; catalog?: HardwareCatalogItem[] }
  ) => {
    const seq = ++loadSeqRef.current;
    const p = rec.payload;
    const nextCaseDef = getCaseDefinition(p.caseId);
    const requestedSpine = p.spineSlotMode ?? getCaseDefaultSpineMode(p.caseId) ?? 3.0;
    const restoredConfig: StudioConfig = {
      ...DEFAULT_STUDIO_CONFIG,
      viewMode: 'assemble',
      customFinish: undefined,
      ...sanitizeRestoredStudioConfig(p.studioConfig as unknown as Record<string, unknown>, p.caseId),
      caseId: p.caseId,
      spineSlotMode: getCaseSpineLimits(p.caseId, requestedSpine).mode,
      partFinishes: p.partFinishes ?? {},
      qualityTier: activeTier.current,
    };
    const { selection: restoredSelection, missing: missingParts } = sanitizeRestoredSelection(
      p.selection,
      nextCaseDef.defaultSelection,
      opts?.catalog ?? catalogParts,
    );
    setLoading(true);
    setError(null);
    closeSocketPopover();
    try {
      engine.updateConfig({
        ...restoredConfig,
        caseId: undefined,
      });
      engine.setBuildSelection(restoredSelection);
      await engine.loadCaseById(p.caseId);
      if (opts?.isCancelled?.() || seq !== loadSeqRef.current) return;

      const nextUrl = `${window.location.origin}${window.location.pathname}?build=${encodeURIComponent(rec.id)}`;
      updateBuildLocation(rec.id);
      setConfig(restoredConfig);
      setShowParticles(p.airflow?.showParticles === true);
      setSelection(restoredSelection);
      setSavedBuildId(rec.id);
      setShareUrl(nextUrl);

      if (p.cameraPose) {
        engine.setCameraPose(p.cameraPose);
      } else {
        engine.setCameraAngle('hero', false);
      }
      showToast(`빌드 "${p.title || `#${rec.id}`}" 불러옴`);
      addRestoreNotices(formatMissingParts(missingParts));
    } finally {
      if (!opts?.isCancelled?.() && seq === loadSeqRef.current) {
        setLoading(false);
      }
    }
  };

  const suggestedBuildTitle = useMemo(() => {
    const pickName = (id: string | null) =>
      id ? catalogParts.find((p) => p.id === id)?.name.replace(/^★\s*|\s*★$/g, '') ?? null : null;
    const bits = [activeCaseDef.name, pickName(selection.gpu), pickName(selection.cooler)].filter(
      Boolean
    );
    return bits.slice(0, 3).join(' · ').slice(0, 120);
  }, [activeCaseDef.name, catalogParts, selection.gpu, selection.cooler]);

  const handleOpenSaveModal = () => {
    const engine = engineRef.current;
    if (!engine || savingBuild || !apiConnected) return;
    setSavePreviewThumb(engine.captureThumbnailDataUrl(320, 180));
    setSaveModalOpen(true);
  };

  const handleSubmitSaveBuild = async (draft: SaveBuildDraft) => {
    const engine = engineRef.current;
    if (!engine || savingBuild) return;

    setSavingBuild(true);
    try {
      const rec = await saveBuild({
        schemaVersion: 1,
        title: draft.title || suggestedBuildTitle,
        author: draft.author,
        note: draft.note,
        thumbnail: savePreviewThumb,
        caseId: config.caseId,
        spineSlotMode: activeSpineSlot,
        selection,
        partFinishes: config.partFinishes,
        studioConfig: config,
        airflow,
        cameraPose: engine.getCameraPose(),
      });
      const url = `${window.location.origin}${window.location.pathname}?build=${encodeURIComponent(rec.id)}`;
      updateBuildLocation(rec.id);
      setSavedBuildId(rec.id);
      setShareUrl(url);
      setApiConnected(true);
      setSaveModalOpen(false);

      let copied = false;
      try {
        if (navigator.clipboard?.writeText) {
          await navigator.clipboard.writeText(url);
          copied = true;
        }
      } catch {
        copied = false;
      }
      showToast(
        copied ? `빌드 #${rec.id} 저장 & 링크 복사 완료` : `빌드 #${rec.id} 저장됨 (주소창 URL 공유 가능)`
      );
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      showToast(`빌드 저장 실패: ${msg}`);
    } finally {
      setSavingBuild(false);
    }
  };

  const handleLoadFromGallery = async (buildId: string) => {
    const engine = engineRef.current;
    if (!engine || savingBuild) return;
    try {
      const rec = await loadBuild(buildId, true);
      await applySavedBuildRecord(engine, rec);
    } catch (err) {
      const msg = err instanceof Error ? err.message : String(err);
      showToast(`빌드 불러오기 실패: ${msg}`);
      throw err;
    }
  };

  const handleCopyBuildLink = async (buildId: string) => {
    const url = `${window.location.origin}${window.location.pathname}?build=${encodeURIComponent(buildId)}`;
    try {
      await navigator.clipboard.writeText(url);
      showToast(`공유 링크 복사됨 (?build=${buildId})`);
    } catch {
      showToast(`공유 URL: ${url}`);
    }
  };

  const handleCopyShareUrl = async () => {
    if (!shareUrl) return;
    try {
      await navigator.clipboard.writeText(shareUrl);
      showToast(`공유 링크 복사됨 (?build=${savedBuildId})`);
    } catch {
      showToast(`주소창 URL을 복사해 주세요: ?build=${savedBuildId}`);
    }
  };

  const refreshCatalog = async (cancelled = () => false) => {
    try {
      const cat = await fetchCatalog();
      if (cancelled()) return null;
      for (const rc of cat.cases) {
        setRuntimeCaseAppearance(rc.id, rc.finishes, rc.fixedParts);
        setRuntimeCaseSpineModes(rc.id, rc.spineModes, rc.defaultSpineSlot);
      }
      engineRef.current?.refreshCaseAppearance();
      setCatalogParts(cat.parts);
      setRemoteCases(cat.cases);
      setApiConnected(true);
      engineRef.current?.setCatalog(cat.parts);
      engineRef.current?.setCommunityCases(cat.cases);
      return cat;
    } catch {
      if (!cancelled()) setApiConnected(false);
      return null;
    }
  };

  const handleSandboxReportChange = (next: GlbValidationReport | null) => {
    if (unmountedRef.current) {
      next?.dispose();
      return;
    }
    const engine = engineRef.current;
    engine?.clearSandboxPreview(false);
    setSandboxPreviewActive(false);
    sandboxReportRef.current?.dispose(engine?.getSandboxProtectedTextures());
    sandboxReportRef.current = next;
    setSandboxReport(next);
    setSandboxRotDeg([0, 0, 0]);
    setSandboxOffsetMm([0, 0, 0]);
  };

  const handleMountSandboxPreview = (partCategory: PartCategory) => {
    const engine = engineRef.current;
    const report = sandboxReportRef.current;
    if (!engine || !report) return;
    // Datum v2: a conforming GLB's origin is its mate_primary, so the neutral mount needs no rotation.
    const nextRot: [number, number, number] = sandboxRotDeg;
    const ok = engine.mountSandboxPreviewPart(partCategory, report.sceneRoot, {
      rotDeg: nextRot,
      offsetMm: sandboxOffsetMm,
    });
    if (!ok) {
      showToast(`${activeCaseDef.name}에는 해당 소켓이 없어 임시 장착할 수 없습니다.`);
      return;
    }
    setSandboxPreviewActive(true);
    patchConfig({ sidePanelOpen: true });
    engine.setCameraAngle('interior', true);
    showToast(`${report.metrics.fileName} 임시 장착 프리뷰 활성화 (회전·오프셋 미세조정 가능)`);
  };

  const handleClearSandboxPreview = () => {
    engineRef.current?.clearSandboxPreview();
    setSandboxPreviewActive(false);
    showToast('샌드박스 임시 장착 프리뷰를 해제했습니다.');
  };

  const nudgeSandboxRot = (axis: 0 | 1 | 2) => {
    const next: [number, number, number] = [...sandboxRotDeg];
    next[axis] = (next[axis] + 90) % 360;
    setSandboxRotDeg(next);
    engineRef.current?.updateSandboxPreviewTransform(next, sandboxOffsetMm);
  };

  const nudgeSandboxOffset = (axis: 0 | 1 | 2, deltaMm: number) => {
    const next: [number, number, number] = [...sandboxOffsetMm];
    next[axis] = Math.max(-150, Math.min(150, next[axis] + deltaMm));
    setSandboxOffsetMm(next);
    engineRef.current?.updateSandboxPreviewTransform(sandboxRotDeg, next);
  };

  const resetSandboxTransform = () => {
    const z: [number, number, number] = [0, 0, 0];
    setSandboxRotDeg(z);
    setSandboxOffsetMm(z);
    engineRef.current?.updateSandboxPreviewTransform(z, z);
  };

  const visibleCategories = activeCaseDef.supportedCategories;

  return (
    <div className="studio-shell">
      <header className="studio-topbar">
        <div className="brand">
          <a
            href="https://sffwiki.org/"
            className="wiki-home-link"
            title="SFFWiki 홈"
          >
            SFFWiki
          </a>
          <span className="brand-sep">/</span>
          <Sparkles size={15} />
          <span className="brand-title">BUILD STUDIO</span>
        </div>

        <div className="topbar-actions">
          <button className={`top-btn ${comparing ? 'primary' : ''}`} aria-pressed={comparing}
            disabled={loading || sandboxPreviewActive} onClick={toggleComparison}>케이스 비교</button>
          {filterTemplate && (
            <a
              href={filterReturnHref(filterTemplate) ?? '/filter-extension/'}
              className="top-btn wiki-nav-btn"
              target="_blank"
              rel="noopener noreferrer"
            >
              <span>필터 ↗</span>
            </a>
          )}
          <a
            href="https://sffwiki.org/filter-extension/"
            className="top-btn wiki-nav-btn"
            target="_blank"
            rel="noopener noreferrer"
          >
            <ExternalLink size={13} /> <span>제품 비교</span>
          </a>
          <button
            className={`top-btn ${sandboxPreviewActive ? 'locked' : ''}`}
            disabled={comparing} onClick={() => setSandboxOpen(true)}
          >
            <Box size={14} /> <span>3D 모델 올리기</span>
          </button>
          <button
            className="top-btn"
            disabled={!apiConnected || comparing}
            onClick={() => setGalleryOpen(true)}
          >
            <LayoutGrid size={14} /> <span>갤러리</span>
          </button>
          {savedBuildId && (
            <button
              className="top-btn share-chip"
              title={shareUrl ?? ''}
              onClick={() => void handleCopyShareUrl()}
            >
              <Copy size={13} /> #{savedBuildId}
            </button>
          )}
          <button
            className="top-btn"
            disabled={loading || savingBuild || !apiConnected || comparing}
            onClick={handleOpenSaveModal}
          >
            <Save size={14} /> <span>{savingBuild ? '저장 중...' : '저장 · 공유'}</span>
          </button>
        </div>
      </header>

      {comparing && !loading && (
        <CaseCompareBar
          slots={slots}
          active={active}
          catalog={catalogParts}
          warnings={warnings}
          focus={(i) => editSlot(slots, i)}
          addCase={(caseId) => editSlot(addSlot(slots, undefined, caseId), slots.length)}
          duplicate={() => editSlot(addSlot(slots, active), slots.length)}
          changeCase={(i, caseId) => editSlot(replaceSlotCase(slots, i, caseId), i)}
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
            onClick={() => setMobileDrawer('none')}
            aria-hidden="true"
          />
        )}

        {/* LEFT PANEL: Case and Hardware Selection */}
        <aside
          id="parts-sheet"
          className={`studio-sidebar left ${mobileDrawer === 'parts' ? 'mobile-open' : ''} ${leftSidebarCollapsed ? 'collapsed' : ''}`}
        >
          <SheetHandle label="조립 · 설정" close={() => setMobileDrawer('none')} />
          <div className="panel-section">
            <h3 className="case-picker-heading sidebar-heading">
              케이스 & 마감
              <button
                type="button"
                className="sidebar-collapse-btn"
                title="케이스 & 마감 사이드바 접기"
                aria-label="케이스 & 마감 사이드바 접기"
                onClick={() => setLeftSidebarCollapsed(true)}
              >
                <PanelLeftClose size={14} />
              </button>
            </h3>
            <SearchableSelect
              ariaLabel="케이스"
              value={config.caseId}
              options={caseOptions}
              searchPlaceholder="케이스 검색"
              emptyStateText="등록된 3D 모델 없음"
              disabled={loading}
              onChange={(id) => void handleCaseSwitch(id as CaseId)}
            />

            {spineModes.length > 0 && (
              <div className="spine-box">
                <div className="spine-header">
                  <span>스파인 슬롯</span>
                </div>
                <div className="spine-pills">
                  {spineModes.map((m) => (
                    <button
                      key={m.mode}
                      className={`spine-pill ${activeSpineSlot === m.mode ? 'active' : ''}`}
                      onClick={() => patchConfig({ spineSlotMode: m.mode })}
                    >
                      {m.mode}
                    </button>
                  ))}
                </div>
              </div>
            )}

            <div className="swatch-row">
              {getCaseFinishes(config.caseId).map((finish) => (
                <button
                  key={finish.id}
                  className={`swatch-btn ${!config.customFinish?.enabled && config.caseFinish === finish.id ? 'active' : ''}`}
                  title={finish.label}
                  onClick={() => patchConfig({
                    caseFinish: finish.id,
                    ...(config.customFinish?.enabled ? { customFinish: { ...config.customFinish, enabled: false } } : {}),
                  })}
                >
                  <span
                    className="swatch-dot"
                    style={{
                      background: finish.isTwoTone
                        ? `linear-gradient(135deg, ${finish.albedoHex} 50%, ${finish.secondaryHex} 50%)`
                        : finish.swatchHex,
                    }}
                  />
                  <span>
                    {finish.isTwoTone ? '투톤' : finish.label.split(' ').pop()}
                  </span>
                </button>
              ))}
            </div>

            <CustomPaintControls
              custom={config.customFinish ?? createCustomFinishFromBase(resolveCaseFinish(config.caseId, config.caseFinish))}
              onChange={(next) => patchConfig({ customFinish: next })}
              onImportFromOfficial={() => patchConfig({
                customFinish: createCustomFinishFromBase(
                  resolveCaseFinish(config.caseId, config.caseFinish), config.customFinish?.enabled ?? false),
              })}
            />
          </div>

          <div className="panel-section">
            <h3>
              부품
            </h3>

            {visibleCategories.map((category) => {
              const allCatItems = modeledParts.filter((item) => item.category === category);
              const label =
                category === 'fan_top' && isAioSelected
                  ? '라디에이터 팬'
                  : config.caseId === 'formd-t1' && category === 'fan_top'
                    ? '하단 팬'
                    : CATEGORY_LABELS[category];

              return (
                <div key={category} className="field-group">
                  <div className="field-label-row">
                    <span>{label}</span>
                  </div>
                  <SearchableSelect
                    ariaLabel={label}
                    value={selection[category] ?? ''}
                    options={allCatItems.map((item) => ({
                      value: item.id,
                      label: item.name.replace(/^★\s*|\s*★$/g, ''),
                      brand: item.brand,
                      searchText: [item.subtitle, item.wikiTitle, ...(item.wikiAliases ?? [])].join(' '),
                    }))}
                    searchPlaceholder="부품 검색"
                    allowEmpty
                    disabled={loading || (allCatItems.length === 0 && !selection[category])}
                    onChange={(id) => updatePart(category, id)}
                    emptyStateText={`등록된 ${CATEGORY_LABELS[category]} 3D 모델 없음`}
                  />
                </div>
              );
            })}
          </div>
          {restoreNotices.map(message => (
            <div role="status" key={message} className="mount-warning">
              {message}{' '}
              <button type="button" aria-label="안내 닫기"
                onClick={() => setRestoreNotices((prev) => prev.filter((item) => item !== message))}>닫기</button>
            </div>
          ))}
          {mountWarnings.map(message => <div role="status" key={message} className="mount-warning">{message}</div>)}
          {volumetricInterferences.length > 0 && (
            <section className="interference-block" aria-label="체적 간섭">
              <div className="interference-head">
                <strong>체적 간섭 {volumetricInterferences.length}건</strong>
                <button type="button" className="interference-toggle" aria-pressed={showInterferenceOverlay}
                  onClick={() => {
                    const next = !showInterferenceOverlay;
                    setShowInterferenceOverlay(next);
                    engineRef.current?.setShowInterferenceOverlay(next);
                  }}>
                  {showInterferenceOverlay ? '3D 숨김' : '3D 표시'}
                </button>
              </div>
              <ul className="interference-list">
                {volumetricInterferences.map(item => (
                  <li key={item.id}>
                    <button type="button" className={`interference-item ${item.severity}`}
                      onClick={() => engineRef.current?.focusInterference(item.id)}>
                      <span className={`interference-badge ${item.severity}`}>{item.severity === 'critical' ? '심각' : '주의'}</span>
                      <span className="interference-message">{item.message}</span>
                    </button>
                  </li>
                ))}
              </ul>
            </section>
          )}
          <MountControls showParticles={showParticles} onParticlesChange={setShowParticles}
            caseId={config.caseId} selection={selection} aio={isAioSelected}
            sfx={catalogParts.some(p => p.id === selection.psu && p.mountInterface === 'psu.sfx.v1')}
            value={config.mountOptions} onChange={mountOptions => patchConfig({ mountOptions })} />
        </aside>

        {/* CENTER: 3D Viewport + Mode Dock */}
        <section className="viewport-area">
          <div ref={viewportRef} className="viewport-canvas-host" />

          {loading && <div className="viewport-overlay">로딩 중...</div>}
          {contextLost && (
            <div className="viewport-overlay error">
              WebGL 컨텍스트 복구 중...
            </div>
          )}
          {error && <div className="viewport-overlay error">오류: {error}</div>}

          {sandboxPreviewActive && sandboxReport && (
            <div className="sandbox-preview-hud">
              <div className="sandbox-hud-title">
                <Box size={13} />
                <strong title={sandboxReport.metrics.fileName}>
                  임시 장착: {sandboxReport.metrics.fileName}
                </strong>
              </div>
              <div className="sandbox-hud-controls">
                <button type="button" title="X축 +90° 회전" onClick={() => nudgeSandboxRot(0)}>
                  회전X {sandboxRotDeg[0]}°
                </button>
                <button type="button" title="Y축 +90° 회전" onClick={() => nudgeSandboxRot(1)}>
                  회전Y {sandboxRotDeg[1]}°
                </button>
                <button type="button" title="Z축 +90° 회전" onClick={() => nudgeSandboxRot(2)}>
                  회전Z {sandboxRotDeg[2]}°
                </button>
                <button type="button" title="X축 -5mm 이동" onClick={() => nudgeSandboxOffset(0, -5)}>
                  X-5mm
                </button>
                <button type="button" title="X축 +5mm 이동" onClick={() => nudgeSandboxOffset(0, 5)}>
                  X+5mm
                </button>
                <button type="button" title="Y축 -5mm 이동" onClick={() => nudgeSandboxOffset(1, -5)}>
                  Y-5mm
                </button>
                <button type="button" title="Y축 +5mm 이동" onClick={() => nudgeSandboxOffset(1, 5)}>
                  Y+5mm
                </button>
                <button type="button" title="Z축 -5mm 이동" onClick={() => nudgeSandboxOffset(2, -5)}>
                  Z-5mm
                </button>
                <button type="button" title="Z축 +5mm 이동" onClick={() => nudgeSandboxOffset(2, 5)}>
                  Z+5mm
                </button>
                <button type="button" onClick={resetSandboxTransform}>
                  초기화
                </button>
                <button type="button" disabled={comparing} onClick={() => setSandboxOpen(true)}>
                  리포트
                </button>
                <button
                  type="button"
                  className="danger"
                  onClick={handleClearSandboxPreview}
                >
                  해제
                </button>
              </div>
            </div>
          )}

          {selectedPart && (
            <div className="part-pill">
              <strong>{selectedPart.label}</strong>
              <button onClick={() => engineRef.current?.resetAllPartVisibility()}>
                <RotateCcw size={12} /> 전체 보기
              </button>
            </div>
          )}

          {toast && <div className="toast-pill">{toast}</div>}

          <div className="camera-bar">
            {(Object.keys(CAMERA_PRESETS) as CameraAngleId[]).map((id) => (
              <button
                key={id}
                className="chip-btn"
                onClick={() => engineRef.current?.setCameraAngle(id, true)}
              >
                {CAMERA_PRESETS[id].label}
              </button>
            ))}
            <span className="camera-bar-divider" aria-hidden="true" />
            <button
              type="button"
              className={`chip-btn socket-toggle-btn ${socketMarkersOpen ? 'active' : ''}`}
              aria-pressed={socketMarkersOpen}
              title="3D 결착점을 클릭해 부품을 추가 · 교체"
              disabled={comparing || loading}
              onClick={() => setSocketMarkersOpen(open => !open)}
            >
              <Crosshair size={13} /> 결착점
            </button>
          </div>

          {hoveredSocket && hoveredSocket.socketId !== socketInfo?.socketId && (
            <div className="socket-tooltip" role="tooltip"
              style={{
                left: Math.max(8, Math.min(hoveredSocket.screenPos.x + 14, Math.max(8, viewportSize.width - 210))),
                top: Math.max(8, Math.min(hoveredSocket.screenPos.y - 12, Math.max(8, viewportSize.height - 64))),
              }}>
              <strong>{hoveredSocket.label}</strong>
              <span>{hoveredSocket.mountedPartName ?? '비어 있음 · 클릭하여 장착'}</span>
            </div>
          )}

          {socketInfo && socketMarkersOpen && !comparing && !loading && (
            <SocketPopover
              socket={socketInfo}
              caseId={config.caseId}
              parts={modeledParts}
              selection={selection}
              mountOptions={config.mountOptions}
              interferences={volumetricInterferences}
              viewportWidth={viewportSize.width}
              viewportHeight={viewportSize.height}
              onSelectPart={selectPartFromSocket}
              onChangeMountOptions={patch => patchConfig({ mountOptions: { ...config.mountOptions, ...patch } })}
              onClose={closeSocketPopover}
            />
          )}

          <div className="mobile-drawer-bar">
            <button
              type="button"
              aria-controls="parts-sheet"
              aria-expanded={mobileDrawer === 'parts'}
              aria-label={mobileDrawer === 'parts' ? '조립 · 설정 접기' : '조립 · 설정 열기'}
              className={mobileDrawer === 'parts' ? 'active' : ''}
              onClick={() => {
                setMobileDrawer((prev) => {
                  const next = prev === 'parts' ? 'none' : 'parts';
                  if (next !== 'none') closeSocketPopover();
                  return next;
                });
              }}
            >
              조립 · 설정
              <span className="case-chip">{activeCaseDef.name}</span>
              {mountWarnings.length + volumetricInterferences.length > 0 && (
                <span className="warning-count" aria-label={`경고 ${mountWarnings.length + volumetricInterferences.length}개`}>⚠ {mountWarnings.length + volumetricInterferences.length}</span>
              )}
            </button>
            <button
              type="button"
              aria-controls="studio-sheet"
              aria-expanded={mobileDrawer === 'studio'}
              aria-label={mobileDrawer === 'studio' ? '스튜디오 접기' : '스튜디오 열기'}
              className={mobileDrawer === 'studio' ? 'active' : ''}
              onClick={() => {
                setMobileDrawer((prev) => {
                  const next = prev === 'studio' ? 'none' : 'studio';
                  if (next !== 'none') closeSocketPopover();
                  return next;
                });
              }}
            >
              스튜디오
            </button>
            <button
              type="button"
              disabled={!apiConnected || comparing}
              onClick={() => {
                setMobileDrawer('none');
                setGalleryOpen(true);
              }}
            >
              <LayoutGrid size={14} /> 갤러리
            </button>
          </div>
          <button
            type="button"
            className={`sidebar-edge-toggle left ${leftSidebarCollapsed ? 'is-collapsed' : ''}`}
            aria-controls="parts-sheet"
            aria-expanded={!leftSidebarCollapsed}
            aria-label={leftSidebarCollapsed ? '케이스 & 마감 사이드바 펼치기' : '케이스 & 마감 사이드바 접기'}
            title={leftSidebarCollapsed ? '케이스 & 마감 펼치기' : '케이스 & 마감 접기'}
            onClick={() => setLeftSidebarCollapsed((prev) => !prev)}
          >
            {leftSidebarCollapsed ? (
              <>
                <ChevronRight size={15} />
                <span className="sidebar-edge-label">케이스 & 마감</span>
              </>
            ) : (
              <ChevronLeft size={15} />
            )}
          </button>
          <button
            type="button"
            className={`sidebar-edge-toggle right ${rightSidebarCollapsed ? 'is-collapsed' : ''}`}
            aria-controls="studio-sheet"
            aria-expanded={!rightSidebarCollapsed}
            aria-label={rightSidebarCollapsed ? '스튜디오 환경 & 광원 사이드바 펼치기' : '스튜디오 환경 & 광원 사이드바 접기'}
            title={rightSidebarCollapsed ? '스튜디오 환경 & 광원 펼치기' : '스튜디오 환경 & 광원 접기'}
            onClick={() => setRightSidebarCollapsed((prev) => !prev)}
          >
            {rightSidebarCollapsed ? (
              <>
                <ChevronLeft size={15} />
                <span className="sidebar-edge-label">스튜디오 환경 & 광원</span>
              </>
            ) : (
              <ChevronRight size={15} />
            )}
          </button>
        </section>

        {/* RIGHT PANEL: Studio Lighting, Camera and Case Controls */}
        <aside
          id="studio-sheet"
          className={`studio-sidebar right ${mobileDrawer === 'studio' ? 'mobile-open' : ''} ${rightSidebarCollapsed ? 'collapsed' : ''}`}
        >
          <SheetHandle label="스튜디오" close={() => setMobileDrawer('none')} />
          <div className="panel-section">
            <h3 className="sidebar-heading">
              스튜디오 환경 & 광원
              <button
                type="button"
                className="sidebar-collapse-btn"
                title="스튜디오 환경 & 광원 사이드바 접기"
                aria-label="스튜디오 환경 & 광원 사이드바 접기"
                onClick={() => setRightSidebarCollapsed(true)}
              >
                <PanelRightClose size={14} />
              </button>
            </h3>
            <select
              value={config.preset}
              onChange={(e) => patchConfig({ preset: e.target.value as StudioPresetId })}
            >
              {(Object.keys(STUDIO_PRESETS) as StudioPresetId[]).map((id) => (
                <option key={id} value={id}>
                  {STUDIO_PRESETS[id].label}
                </option>
              ))}
            </select>

            <details className="power-rgb-panel">
              <summary>노출 · 색온도</summary>
              <div className="power-rgb-body">
                <label className="slider-row">
                  <span>노출 ({config.exposure.toFixed(2)})</span>
                  <input
                    type="range"
                    min={0.6}
                    max={1.8}
                    step={0.05}
                    value={config.exposure}
                    onChange={(e) => patchConfig({ exposure: Number(e.target.value) })}
                  />
                </label>

                <label className="slider-row">
                  <span>색온도 ({config.colorTempK}K)</span>
                  <input
                    type="range"
                    min={3200}
                    max={7500}
                    step={100}
                    value={config.colorTempK}
                    onChange={(e) => patchConfig({ colorTempK: Number(e.target.value) })}
                  />
                </label>
              </div>
            </details>
          </div>

          <div className="panel-section">
            <h3>
              렌즈 & 품질
            </h3>
            <div className="segmented">
              {(['high', 'standard', 'mobile'] as QualityTier[]).map((tier) => (
                <button
                  key={tier}
                  className={config.qualityTier === tier ? 'active' : ''}
                  aria-pressed={config.qualityTier === tier}
                  onClick={() => chooseTier(tier)}
                >
                  {tierLabels[tier]}
                </button>
              ))}
            </div>

            <div className="segmented">
              {FOCAL_LENGTHS.map((mm) => (
                <button
                  key={mm}
                  className={config.focalLengthMm === mm ? 'active' : ''}
                  onClick={() => patchConfig({ focalLengthMm: mm })}
                >
                  {mm}mm
                </button>
              ))}
            </div>

          </div>

          <div className="panel-section">
            <PowerRgbControls
              powerOn={config.systemPowerOn}
              rgbEnabled={config.rgbEnabled}
              rgb={config.rgbConfig}
              onPower={(systemPowerOn) => patchConfig({ systemPowerOn })}
              onRgbEnabled={(rgbEnabled) => patchConfig({ rgbEnabled })}
              interiorLighting={config.rtLightingEnabled}
              onInteriorLighting={(rtLightingEnabled) => patchConfig({ rtLightingEnabled })}
              onRgb={(rgbConfig) => patchConfig({ rgbConfig })}
            />
          </div>

          <div className="panel-section">
            <h3>
              케이스 제어
            </h3>
            <button
              className={`action-btn ${config.sidePanelOpen ? 'active' : ''}`}
              onClick={() => patchConfig({ sidePanelOpen: !config.sidePanelOpen })}
            >
              {config.sidePanelOpen ? <Eye size={14} /> : <EyeOff size={14} />}
              {(() => {
                const panelLabel =
                  activeCaseDef.sidePanelLabel ??
                  (activeCaseDef.sidePanelGroups.length === 2 ? '양측 메쉬' : '창 측판');
                return config.sidePanelOpen ? `${panelLabel} 닫기` : `${panelLabel} 열기`;
              })()}
            </button>

            <label className="slider-row">
              <span>불투명도 ({Math.round(config.caseOpacity * 100)}%)</span>
              <input
                type="range"
                min={0.18}
                max={1}
                step={0.02}
                value={config.caseOpacity}
                onChange={(e) => patchConfig({ caseOpacity: Number(e.target.value) })}
              />
            </label>

            <label className="slider-row">
              <span>분해도 ({Math.round(config.explodeAmount * 100)}%)</span>
              <input
                type="range"
                min={0}
                max={1}
                step={0.01}
                value={config.explodeAmount}
                onChange={(e) => patchConfig({ explodeAmount: Number(e.target.value) })}
              />
            </label>

            {activeCaseDef.supportsPowerCables !== false && (
              <>
                <label className="toggle-row">
                  <span>전원 케이블</span>
                  <input
                    type="checkbox"
                    checked={config.showPowerCables}
                    onChange={(e) => patchConfig({ showPowerCables: e.target.checked })}
                  />
                </label>

                {config.showPowerCables && (
                  <div className="segmented">
                    {(Object.keys(CABLE_STYLES) as CableStyleId[]).map((id) => (
                      <button
                        key={id}
                        className={config.cableStyle === id ? 'active' : ''}
                        onClick={() => patchConfig({ cableStyle: id })}
                      >
                        {CABLE_STYLES[id].label}
                      </button>
                    ))}
                  </div>
                )}
              </>
            )}

          </div>
        </aside>
      </main>

      <SaveBuildModal
        open={saveModalOpen}
        defaultTitle={suggestedBuildTitle}
        thumbnail={savePreviewThumb}
        saving={savingBuild}
        onClose={() => setSaveModalOpen(false)}
        onSubmit={handleSubmitSaveBuild}
      />

      <BuildGalleryModal
        open={galleryOpen}
        apiConnected={apiConnected}
        catalogParts={catalogParts}
        onClose={() => setGalleryOpen(false)}
        onSelectBuild={handleLoadFromGallery}
        onCopyBuildLink={handleCopyBuildLink}
        onOpenSaveModal={handleOpenSaveModal}
      />

      <ModelSandboxModal
        open={sandboxOpen}
        apiConnected={apiConnected}
        cases={remoteCases ?? seedCases}
        sandboxRotDeg={sandboxRotDeg}
        sandboxOffsetMm={sandboxOffsetMm}
        onRefreshCatalog={async () => { await refreshCatalog(); }}
        caseName={activeCaseDef.name}
        catalogParts={sandboxParts}
        report={sandboxReport}
        previewActive={sandboxPreviewActive}
        getKtx2Loader={() => engineRef.current?.getKtx2Loader() ?? null}
        onReportChange={handleSandboxReportChange}
        onMountPreview={handleMountSandboxPreview}
        onClearPreview={handleClearSandboxPreview}
        onCopyToast={showToast}
        onClose={() => setSandboxOpen(false)}
      />
    </div>
  );
}

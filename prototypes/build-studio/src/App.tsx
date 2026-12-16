import { MountControls } from './components/MountControls';
import { PartQuickLinks } from './components/PartQuickLinks';
import { PowerRgbControls } from './components/PowerRgbControls';
import { cases as seedCases, parts as seedParts } from '../backend/data/sffwiki_seed.json';
import { useEffect, useMemo, useRef, useState } from 'react';
import {
  Box,
  Camera,
  ChevronLeft,
  ChevronRight,
  Copy,
  Cpu,
  ExternalLink,
  Eye,
  EyeOff,
  Layers,
  LayoutGrid,
  Lock,
  PanelLeftClose,
  PanelRightClose,
  RotateCcw,
  Save,
  Sliders,
  Sparkles,
  Sun,
  Unlock,
  Wrench,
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
  getCaseFixedParts,
  getCaseSpineLimits,
  getCaseSpineModes,
  setRuntimeCaseAppearance,
  setRuntimeCaseSpineModes,
} from './engine/caseRegistry';
import {
  CATEGORY_LABELS,
  HARDWARE_CATALOG,
} from './engine/hardwareCatalog';
import { CABLE_STYLES } from './engine/powerCables';
import { isAioCooler } from './engine/aioBuilder';
import {
  parseInitialStateFromUrl,
  sanitizeRestoredStudioConfig,
} from './utils/studioConfig';
import { filterReturnHref, resolveStudioQuery } from './utils/filterDeepLink';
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
  PartCategory,
  QualityTier,
  SceneMetrics,
  StudioConfig,
  StudioPresetId,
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
  const initialSearch = useRef(window.location.search);
  const initialUrlRef = useRef(parseInitialStateFromUrl(initialSearch.current));
  const loadSeqRef = useRef(0);

  const [config, setConfig] = useState<StudioConfig>(initialUrlRef.current.config);
  const [automatic, setAutomatic] = useState(!initialUrlRef.current.hasExplicitTier);
  const activeTier = useRef(config.qualityTier);
  const preview = useRef<HTMLDialogElement>(null);
  const previewAbort = useRef<AbortController | null>(null);
  const [previewStatus, setPreviewStatus] = useState('');
  const [previewImage, setPreviewImage] = useState('');
  const [filterTemplate, setFilterTemplate] = useState<string | null>(
    () => new URLSearchParams(initialSearch.current).get('filter')?.trim() || null,
  );
  const [mountWarnings, setMountWarnings] = useState<string[]>([]);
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
  const [catalogSource, setCatalogSource] = useState<'seed' | 'sffwiki+seed'>('seed');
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

  const [metrics, setMetrics] = useState<SceneMetrics | null>(null);
  const [selectedPart, setSelectedPart] = useState<CasePartInfo | null>(null);
  const [loading, setLoading] = useState(true);
  const [hwLoadingCount, setHwLoadingCount] = useState(0);
  const [contextLost, setContextLost] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [toast, setToast] = useState<string | null>(null);

  const showToast = (msg: string) => {
    setToast(msg);
    window.setTimeout(() => {
      setToast((prev) => (prev === msg ? null : prev));
    }, 3600);
  };

  const activeCaseDef = useMemo(() => getCaseDefinition(config.caseId), [config.caseId]);
  const selectedCoolerItem = useMemo(
    () => catalogParts.find((p) => p.id === selection.cooler) ?? null,
    [catalogParts, selection.cooler]
  );
  const isAioSelected = isAioCooler(selectedCoolerItem);
  const activeRemoteCase = useMemo(
    () => remoteCases?.find((c) => c.id === config.caseId) ?? null,
    [remoteCases, config.caseId]
  );
  const caseOptions = useMemo(() => Object.values(CASE_REGISTRY).flatMap((def) => {
    const remote = remoteCases?.find((item) => item.id === def.id);
    const seed = seedCases.find((item) => item.id === def.id);
    if (!(remote?.glbUrl ?? def.glbUrl)) return [];
    return [{
      value: def.id,
      label: remote?.name ?? def.name,
      brand: remote?.brand ?? seed?.brand,
      subtitle: remote?.subtitle || seed?.subtitle,
    }];
  }), [remoteCases]);
  const activeCaseWikiUrl = activeRemoteCase?.wikiUrl;
  const activeCaseWikiTitle = activeRemoteCase?.wikiTitle
    ?? seedCases.find((item) => item.id === config.caseId)?.wikiTitle;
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

    const engine = new StudioEngine(container, init.config, {
      onLoaded: (_parts, nextMetrics) => {
        if (!cancelled) {
          setMetrics(nextMetrics);
          setLoading(false);
        }
      },
      onMountWarnings: warnings => {
        if (!cancelled) setMountWarnings(warnings);
      },
      onHardwareLoadingChange: (count) => {
        if (!cancelled) setHwLoadingCount(count);
      },
      onMetricsUpdate: (nextMetrics) => {
        if (!cancelled) setMetrics(nextMetrics);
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
            // Reset any partially mutated config before falling back to the default scene
            const reset = { ...init.config, qualityTier: activeTier.current };
            engine.updateConfig(reset);
            setConfig(reset);
            const msg = err instanceof Error ? err.message : String(err);
            showToast(`빌드 #${init.buildId} 로드 실패 (${msg}) · 기본 구성 사용`);
          }
        }
      }

      // 3. Default startup path: `?case=`, `?part(s)=`, `?wiki(s)=`, `?filter=`, `?spine=`, `?angle=`
      const catalog = await catPromise;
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
      previewAbort.current?.abort();
      engine.clearSandboxPreview(false);
      sandboxReportRef.current?.dispose(engine.getSandboxProtectedTextures());
      sandboxReportRef.current = null;
      engine.dispose();
      engineRef.current = null;
    };
  }, []);

  useEffect(() => {
    engineRef.current?.setAirflowConfig(airflow);
  }, [airflow]);

  useEffect(() => {
    if (activeSpineSlot === undefined || activeSpineSlot === config.spineSlotMode) return;
    setConfig((prev) => ({ ...prev, spineSlotMode: activeSpineSlot }));
    engineRef.current?.setSpineSlotMode(activeSpineSlot);
  }, [activeSpineSlot, config.spineSlotMode]);

  const patchConfig = (patch: Partial<StudioConfig>) => {
    if (patch.mountOptions) {
      setSavedBuildId(null);
      setShareUrl(null);
    }
    setConfig((prev) => ({ ...prev, ...patch }));
    engineRef.current?.updateConfig(patch);
  };

  const chooseTier = (tier?: QualityTier) => {
    const url = new URL(window.location.href);
    if (tier) url.searchParams.set('tier', tier);
    else url.searchParams.delete('tier');
    window.history.replaceState(window.history.state, '', url);
    setAutomatic(!tier);
    activeTier.current = tier ?? engineRef.current!.getGpuProfile().recommendedQualityTier;
    patchConfig({ qualityTier: activeTier.current });
  };

  const closePreview = () => {
    if (previewAbort.current) {
      previewAbort.current.abort();
      setPreviewStatus('렌더링 취소 중…');
    } else {
      preview.current?.close();
    }
  };

  const renderPreview = async () => {
    const engine = engineRef.current;
    if (!engine || previewAbort.current) return;
    const controller = new AbortController();
    previewAbort.current = controller;
    setPreviewImage('');
    setPreviewStatus('렌더링 준비 중…');
    preview.current?.showModal();
    let fallback = false;
    try {
      const canvas = await engine.captureStudioSnapshotAsync(960, 540, {
        qualityMode: 'pathtrace', pathtraceSamples: 24, resolution: 'fhd', aspect: '16:9',
        transparentBg: false, includeBuildCard: false, enableDof: false, enableOpticalBloom: true,
      }, ({ detail, percent }) => {
        if (controller.signal.aborted) return;
        fallback ||= detail.includes('SSAA');
        setPreviewStatus(Math.round(percent) + '% · ' + detail);
      }, controller.signal);
      if (!controller.signal.aborted) {
        setPreviewImage(canvas.toDataURL());
        setPreviewStatus(fallback ? '패스트레이싱 불가 · 스튜디오 SSAA' : 'RT 패스트레이싱 · 24 샘플');
      }
    } catch (err) {
      if (!controller.signal.aborted) setPreviewStatus(String(err));
    } finally {
      previewAbort.current = null;
      if (controller.signal.aborted) preview.current?.close();
    }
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
    const nextSpine = getCaseDefaultSpineMode(nextCaseId) ?? 3.0;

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
    engineRef.current?.setBuildSelection(next);
  };

  const handleViewMode = (mode: 'assemble' | 'explode') => {
    if (mode === 'assemble') {
      patchConfig({
        viewMode: mode,
        sidePanelOpen: true,
        caseOpacity: 1.0,
        explodeAmount: 0,
      });
      engineRef.current?.setCameraAngle('interior', true);
    } else if (mode === 'explode') {
      patchConfig({
        viewMode: mode,
        sidePanelOpen: false,
        caseOpacity: 1.0,
        explodeAmount: 0.85,
      });
      engineRef.current?.setCameraAngle('hero', true);
    }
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
      ...sanitizeRestoredStudioConfig(p.studioConfig as unknown as Record<string, unknown>, p.caseId),
      caseId: p.caseId,
      spineSlotMode: getCaseSpineLimits(p.caseId, requestedSpine).mode,
      partFinishes: p.partFinishes ?? {},
      qualityTier: activeTier.current,
    };
    const restoredSelection = retainModeledParts(
      { ...nextCaseDef.defaultSelection, ...p.selection },
      opts?.catalog ?? catalogParts
    );
    setLoading(true);
    setError(null);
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
      setCatalogSource(cat.source);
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

  const loadingFilename = activeCaseDef.glbUrl.split('/').pop();

  return (
    <div className="studio-shell">
      <dialog ref={preview} className="rt-preview" aria-label="RT 패스트레이싱 프리뷰"
        onCancel={event => { event.preventDefault(); closePreview(); }}
        onClose={() => setPreviewImage('')}>
        {previewImage && <img src={previewImage} alt="렌더링한 조립 PC" />}
        <p role="status">{previewStatus}</p>
        <button className="top-btn" onClick={closePreview}>{previewImage ? '닫기' : '취소 · 닫기'}</button>
      </dialog>
      <header className="studio-topbar">
        <div className="brand">
          <a
            href="https://sffwiki.org/"
            className="wiki-home-link"
            title="SFFWiki 홈으로 돌아가기"
          >
            SFFWiki
          </a>
          <span className="brand-sep">/</span>
          <Sparkles size={15} />
          <span className="brand-title">BUILD STUDIO</span>
          <span className="badge">{activeCaseDef.name}</span>
          <span className={`api-pill ${apiConnected ? 'online' : 'offline'}`}>
            <span className="api-dot" />
            {apiConnected
              ? catalogSource === 'sffwiki+seed'
                ? 'SFFWiki DB 연동'
                : 'Studio API 연동'
              : '로컬 오프라인'}
          </span>
        </div>

        <div className="topbar-metrics">
          {metrics && (
            <>
              <span>케이스 {metrics.caseTriangles.toLocaleString()} tris</span>
              <span>부품 {metrics.hardwareTriangles.toLocaleString()} tris</span>
              <span>GLB {(metrics.glbBytes / 1024 / 1024).toFixed(2)} MB</span>
              <span>로딩 {metrics.loadTimeMs}ms</span>
            </>
          )}
        </div>

        <div className="topbar-actions">
          <button
            type="button"
            className={`top-btn power-toggle ${config.systemPowerOn ? 'on' : 'off'}`}
            title={config.systemPowerOn ? '시스템 전원 끄기' : '시스템 전원 켜기'}
            onClick={() => patchConfig({ systemPowerOn: !config.systemPowerOn })}
          >
            <span className={`power-led-dot ${config.systemPowerOn ? 'on' : ''}`} />
            <span>전원 {config.systemPowerOn ? 'ON' : 'OFF'}</span>
          </button>
          {filterTemplate && (
            <a
              href={filterReturnHref(filterTemplate) ?? '/filter-extension/'}
              className="top-btn wiki-nav-btn"
              target="_blank"
              rel="noopener noreferrer"
              title="필터 확장으로 돌아가기"
            >
              <span>필터로 돌아가기 ↗</span>
            </a>
          )}
          <a
            href="https://sffwiki.org/filter-extension/"
            className="top-btn wiki-nav-btn"
            target="_blank"
            rel="noopener noreferrer"
            title="SFFWiki 제품 검색·비교 열기"
          >
            <ExternalLink size={13} /> <span>제품 비교</span>
          </a>
          <button
            className={`top-btn ${sandboxPreviewActive ? 'locked' : ''}`}
            title="커뮤니티 3D 모델(.glb) 자동 검수 및 케이스 임시 장착 샌드박스"
            onClick={() => setSandboxOpen(true)}
          >
            <Box size={14} /> <span>3D 모델 올리기</span>
          </button>
          <button
            className="top-btn"
            disabled={!apiConnected}
            title={
              apiConnected
                ? '저장된 커뮤니티 빌드 갤러리 열기'
                : 'API 연결 시 사용자 빌드 갤러리를 볼 수 있습니다'
            }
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
            disabled={loading || savingBuild || !apiConnected}
            title={
              apiConnected
                ? '현재 부품 구성과 스튜디오 설정을 서버에 저장하고 갤러리·링크로 공유합니다'
                : '백엔드 API 연결 시 빌드를 저장하고 URL로 공유할 수 있습니다'
            }
            onClick={handleOpenSaveModal}
          >
            <Save size={14} /> <span>{savingBuild ? '저장 중...' : '저장 · 공유'}</span>
          </button>
          <button
            className={`top-btn hide-mobile ${config.cameraLocked ? 'locked' : ''}`}
            title="카메라 시점 고정/해제"
            onClick={() => patchConfig({ cameraLocked: !config.cameraLocked })}
          >
            {config.cameraLocked ? <Lock size={14} /> : <Unlock size={14} />}
            <span>{config.cameraLocked ? '시점 고정됨' : '시점 고정'}</span>
          </button>
        </div>
      </header>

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
              <Cpu size={14} /> 케이스 & 마감
              <PartQuickLinks
                wikiUrl={activeCaseWikiUrl}
                wikiTitle={activeCaseWikiTitle}
                filterTemplate={filterTemplate}
              />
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
                  <span>스파인 슬롯 오프셋</span>
                  <span className="spine-readout">
                    CPU ≤{activeSpineLimits.maxCoolerHeightMm}mm · GPU ≤
                    {activeSpineLimits.maxGpuSlots}슬롯
                  </span>
                </div>
                <div className="spine-pills">
                  {spineModes.map((m) => (
                    <button
                      key={m.mode}
                      className={`spine-pill ${activeSpineSlot === m.mode ? 'active' : ''}`}
                      title={`CPU 쿨러 최대 ${m.maxCoolerHeightMm}mm / GPU 최대 ${m.maxGpuThicknessMm}mm`}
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
                  className={`swatch-btn ${config.caseFinish === finish.id ? 'active' : ''}`}
                  title={finish.label}
                  onClick={() => patchConfig({ caseFinish: finish.id })}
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
            {getCaseFixedParts(config.caseId).length > 0 && (
              <div className="hint-line" style={{ marginTop: 6, fontSize: 11, opacity: 0.78 }}>
                고정 파츠: {getCaseFixedParts(config.caseId).map((fp) => fp.label ?? fp.role).join(' · ')}
              </div>
            )}
          </div>

          <div className="panel-section">
            <h3>
              <Wrench size={14} /> 조립 · 설정
              <span className="case-chip">{activeCaseDef.name}</span>
              <span className="warning-count" aria-label={`경고 ${mountWarnings.length}개`}>⚠ {mountWarnings.length}</span> 장착 (3D 모델 {modeledParts.length}종)
            </h3>

            {visibleCategories.map((category) => {
              const allCatItems = modeledParts.filter((item) => item.category === category);
              const selectedItem = allCatItems.find((item) => item.id === selection[category]);
              const label =
                category === 'fan_top' && isAioSelected
                  ? config.caseId === 'formd-t1'
                    ? `라디에이터 팬 (${Math.round(selectedCoolerItem?.specs.radiatorSizeMm ?? 240)}mm AIO · 슬림 권장)`
                    : `라디에이터 팬 (${Math.round(selectedCoolerItem?.specs.radiatorSizeMm ?? 120)}mm AIO)`
                  : config.caseId === 'formd-t1' && category === 'fan_top'
                    ? '하단 듀얼 팬 (120×2)'
                    : CATEGORY_LABELS[category];

              return (
                <div key={category} className="field-group">
                  <div className="field-label-row">
                    <span>{label}</span>
                    {selectedItem && (
                      <PartQuickLinks
                        wikiUrl={sandboxParts.find((item) => item.id === selectedItem.id)?.wikiUrl ?? selectedItem.wikiUrl}
                        wikiTitle={sandboxParts.find((item) => item.id === selectedItem.id)?.wikiTitle ?? selectedItem.wikiTitle}
                        filterTemplate={filterTemplate}
                      />
                    )}
                  </div>
                  <SearchableSelect
                    ariaLabel={label}
                    value={selection[category] ?? ''}
                    options={allCatItems.map((item) => ({
                      value: item.id,
                      label: item.name.replace(/^★\s*|\s*★$/g, ''),
                      brand: item.brand,
                      subtitle: item.subtitle,
                      searchText: [item.wikiTitle, ...(item.wikiAliases ?? [])].join(' '),
                    }))}
                    searchPlaceholder="부품 검색"
                    allowEmpty
                    disabled={loading}
                    onChange={(id) => updatePart(category, id)}
                    emptyStateText="등록된 3D 모델 없음"
                  />
                </div>
              );
            })}
          </div>
          {mountWarnings.map(message => <div role="status" key={message} className="mount-warning">{message}</div>)}
          <MountControls showParticles={showParticles} onParticlesChange={setShowParticles}
            caseId={config.caseId} selection={selection} aio={isAioSelected}
            sfx={catalogParts.some(p => p.id === selection.psu && p.mountInterface === 'psu.sfx.v1')}
            value={config.mountOptions} onChange={mountOptions => patchConfig({ mountOptions })} />
        </aside>

        {/* CENTER: 3D Viewport + Mode Dock */}
        <section className="viewport-area">
          <div ref={viewportRef} className="viewport-canvas-host" />

          {loading && <div className="viewport-overlay">{loadingFilename} 로딩 중...</div>}
          {!loading && hwLoadingCount > 0 && (
            <div className="toast-pill">실물 3D 부품 GLB 로딩 중 ({hwLoadingCount}개)...</div>
          )}
          {contextLost && (
            <div className="viewport-overlay error">
              WebGL 컨텍스트가 일시 중단되었습니다. 복구 중...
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
                <button type="button" onClick={() => setSandboxOpen(true)}>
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

          {config.cameraLocked && (
            <div className="lock-pill">
              <Lock size={12} /> 시점 고정됨
              <button onClick={() => patchConfig({ cameraLocked: false })}>해제</button>
            </div>
          )}

          {selectedPart && (
            <div className="part-pill">
              <strong>{selectedPart.label}</strong>
              <span>{selectedPart.dimensionsMm.join(' × ')} mm</span>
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
                disabled={config.cameraLocked}
                className="chip-btn"
                onClick={() => engineRef.current?.setCameraAngle(id, true)}
              >
                {CAMERA_PRESETS[id].label}
              </button>
            ))}
          </div>

          <div className="mode-dock">
            <button
              className={config.viewMode === 'assemble' ? 'active' : ''}
              onClick={() => handleViewMode('assemble')}
            >
              <Wrench size={14} /> 조립 모드
            </button>
            <button
              className={config.viewMode === 'explode' ? 'active' : ''}
              onClick={() => handleViewMode('explode')}
            >
              <Layers size={14} /> 분해도
            </button>
          </div>
          <div className="mobile-drawer-bar">
            <button
              type="button"
              aria-controls="parts-sheet"
              aria-expanded={mobileDrawer === 'parts'}
              aria-label={mobileDrawer === 'parts' ? '조립 · 설정 접기' : '조립 · 설정 열기'}
              className={mobileDrawer === 'parts' ? 'active' : ''}
              onClick={() => setMobileDrawer((prev) => (prev === 'parts' ? 'none' : 'parts'))}
            >
              <Wrench size={14} /> 조립 · 설정
              <span className="case-chip">{activeCaseDef.name}</span>
              <span className="warning-count" aria-label={`경고 ${mountWarnings.length}개`}>⚠ {mountWarnings.length}</span>
            </button>
            <button
              type="button"
              aria-controls="studio-sheet"
              aria-expanded={mobileDrawer === 'studio'}
              aria-label={mobileDrawer === 'studio' ? '스튜디오 접기' : '스튜디오 열기'}
              className={mobileDrawer === 'studio' ? 'active' : ''}
              onClick={() => setMobileDrawer((prev) => (prev === 'studio' ? 'none' : 'studio'))}
            >
              <Sliders size={14} /> 스튜디오
            </button>
            <button
              type="button"
              disabled={!apiConnected}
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
              <Sun size={14} /> 스튜디오 환경 & 광원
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
            <p className="preset-desc">{STUDIO_PRESETS[config.preset].description}</p>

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

          <div className="panel-section">
            <h3>
              <Camera size={14} /> 렌즈 & 실시간 품질
            </h3>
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

            <button className="quality-badge" aria-pressed={automatic} onClick={() => chooseTier()}>
              {automatic ? '자동: ' : '자동으로 전환 · 현재 '}{tierLabels[config.qualityTier]}
            </button>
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

            <label className="toggle-row">
              <span>실시간 그림자</span>
              <input
                type="checkbox"
                checked={config.shadowsEnabled}
                onChange={(e) => patchConfig({ shadowsEnabled: e.target.checked })}
              />
            </label>

          </div>

          <div className="panel-section">
            <label className="toggle-row">
              <span>실사 RT 조명 · 유리 반사</span>
              <input type="checkbox" checked={config.rtLightingEnabled}
                onChange={e => patchConfig({ rtLightingEnabled: e.target.checked })} />
            </label>
            <button className="top-btn" onClick={renderPreview}
              disabled={loading || hwLoadingCount > 0 || contextLost || config.qualityTier === 'mobile'
                || !engineRef.current?.getGpuProfile().pathtraceSupported}>
              RT 패스트레이싱 프리뷰
            </button>
            <PowerRgbControls
              powerOn={config.systemPowerOn}
              rgbEnabled={config.rgbEnabled}
              rgb={config.rgbConfig}
              onPower={(systemPowerOn) => patchConfig({ systemPowerOn })}
              onRgbEnabled={(rgbEnabled) => patchConfig({ rgbEnabled })}
              onRgb={(rgbConfig) => patchConfig({ rgbConfig })}
            />
          </div>

          <div className="panel-section">
            <h3>
              <Sliders size={14} /> 케이스 제어
            </h3>
            <button
              className={`action-btn ${config.sidePanelOpen ? 'active' : ''}`}
              onClick={() => patchConfig({ sidePanelOpen: !config.sidePanelOpen })}
            >
              {config.sidePanelOpen ? <Eye size={14} /> : <EyeOff size={14} />}
              {activeCaseDef.sidePanelGroups.length === 2
                ? config.sidePanelOpen
                  ? '양측 메쉬 닫기'
                  : '양측 메쉬 열기'
                : config.sidePanelOpen
                  ? '창 측판 닫기'
                  : '창 측판 열기'}
            </button>

            <label className="slider-row">
              <span>케이스 불투명도 ({Math.round(config.caseOpacity * 100)}%)</span>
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

            <label className="toggle-row">
              <span>전원 케이블 (24핀 · 12V-2x6)</span>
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

            <label className="toggle-row">
              <span>부품 결착점 표시 (PCIe·AM5·DDR5)</span>
              <input
                type="checkbox"
                checked={config.showMatePoints}
                onChange={(e) => patchConfig({ showMatePoints: e.target.checked })}
              />
            </label>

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

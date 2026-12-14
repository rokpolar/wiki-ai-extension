import { useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertTriangle,
  Box,
  Camera,
  CheckCircle2,
  Copy,
  Cpu,
  Download,
  ExternalLink,
  Eye,
  EyeOff,
  Image,
  Info,
  Layers,
  LayoutGrid,
  Lock,
  Palette,
  RotateCcw,
  Save,
  Search,
  Sliders,
  Sparkles,
  Sun,
  Unlock,
  Wind,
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
  SPINE_MODES,
  getCaseDefinition,
  getCaseFinishes,
  getCaseFixedParts,
  getCaseSpineLimits,
  setRuntimeCaseAppearance,
} from './engine/caseRegistry';
import {
  CATEGORY_LABELS,
  HARDWARE_CATALOG,
  evaluateCompatibility,
} from './engine/hardwareCatalog';
import { PART_FINISH_OVERRIDES } from './engine/proceduralHardware';
import {
  exportSnapshotBlob,
  resolveSnapshotDimensions,
  triggerBlobDownload,
} from './engine/buildCard';
import { CABLE_STYLES } from './engine/powerCables';
import { isAioCooler } from './engine/aioBuilder';
import { analyzeAirflow } from './engine/airflowAnalyzer';
import { detectOsAndMobile, type GpuOsProfile } from './engine/gpuProfile';
import { StudioEngine } from './engine/StudioEngine';
import {
  type RemoteCaseSpec,
  type SavedBuildRecord,
  evaluateCompatibilityRemote,
  fetchCatalog,
  loadBuild,
  saveBuild,
} from './api/studioApi';
import { SaveBuildModal, type SaveBuildDraft } from './components/SaveBuildModal';
import { BuildGalleryModal } from './components/BuildGalleryModal';
import { ModelSandboxModal } from './components/ModelSandboxModal';
import type { GlbValidationReport } from './engine/glbValidator';
import type {
  AirflowConfig,
  BuildSelection,
  CableStyleId,
  CameraAngleId,
  CaseFinishId,
  CaseId,
  CasePartInfo,
  CompatibilityNotice,
  FocalLengthMm,
  HardwareCatalogItem,
  PartCategory,
  PartFinishId,
  PathtraceGpuMode,
  QualityTier,
  SceneMetrics,
  SnapshotAspect,
  SnapshotOptions,
  SnapshotProgress,
  SnapshotQualityMode,
  SnapshotResolution,
  SpineSlotMode,
  StudioConfig,
  StudioPresetId,
  ViewMode,
} from './engine/types';

const FOCAL_LENGTHS: FocalLengthMm[] = [35, 50, 85, 135];
const DEFAULT_DISCLAIMER =
  '※ SFFWiki DB 스펙 수치 기반 참고용 안내이며, 1~2mm 실물 제조 공차나 케이블 굽힘 간섭을 보장하지 않습니다.';

const SNAPSHOT_QUALITY_LABELS: Record<SnapshotQualityMode, string> = {
  fast: '빠름',
  studio: '스튜디오',
  ultra: '울트라',
  pathtrace: '실사 PT',
};

const PART_FINISH_META: Array<{ id: PartFinishId; label: string; swatch: string }> = [
  { id: 'default', label: '기본', swatch: '#475569' },
  { id: 'matte-black', label: '블랙', swatch: '#1a1d22' },
  { id: 'arctic-white', label: '화이트', swatch: '#e6e9ee' },
  { id: 'anodized-silver', label: '실버', swatch: '#b8bfca' },
  { id: 'copper-edition', label: '코퍼', swatch: '#b8683c' },
];

const PART_COLOR_TARGETS: Array<{ id: 'cooler' | 'gpu' | 'psu' | 'fan_top' | 'all'; label: string }> = [
  { id: 'cooler', label: '쿨러' },
  { id: 'gpu', label: 'GPU' },
  { id: 'psu', label: '파워' },
  { id: 'fan_top', label: '팬' },
  { id: 'all', label: '전체' },
];

function isSafeHttpUrl(url?: string | null): url is string {
  if (!url) return false;
  try {
    const parsed = new URL(url);
    return parsed.protocol === 'https:' || parsed.protocol === 'http:';
  } catch {
    return false;
  }
}

function isLikelyMobileViewport(): boolean {
  if (typeof window === 'undefined') return false;
  if (detectOsAndMobile().isMobileOrTablet) return true;
  return (
    window.innerWidth <= 768 ||
    (typeof window.matchMedia === 'function' && window.matchMedia('(pointer: coarse)').matches && window.innerWidth <= 1024)
  );
}

function parseInitialStateFromUrl(): {
  config: StudioConfig;
  selection: BuildSelection;
  airflow: AirflowConfig;
  angle: CameraAngleId | null;
  buildId: string | null;
  openGallery: boolean;
  openSandbox: boolean;
  hasExplicitTier: boolean;
} {
  const params = new URLSearchParams(window.location.search);
  const caseParam = params.get('case');
  const caseId: CaseId = caseParam === 'formd-t1' || caseParam === 'lp-p8' ? caseParam : 'lp-p8';
  const caseDef = getCaseDefinition(caseId);

  const spineRaw = Number(params.get('spine'));
  const validSpines: SpineSlotMode[] = [2.0, 2.25, 2.5, 2.75, 3.0, 3.25];
  const spineSlotMode: SpineSlotMode = validSpines.includes(spineRaw as SpineSlotMode)
    ? (spineRaw as SpineSlotMode)
    : caseDef.spine?.defaultMode ?? 3.0;

  const presetParam = params.get('preset') as StudioPresetId | null;
  const finishParam = params.get('finish') as CaseFinishId | null;
  const angleParam = params.get('angle') as CameraAngleId | null;
  const modeParam = params.get('mode');
  const isAirflowMode = modeParam === 'airflow';
  const rpmParam = Number(params.get('rpm'));
  const fanRpm = Number.isFinite(rpmParam) && rpmParam > 0
    ? Math.max(600, Math.min(2400, Math.round(rpmParam)))
    : 1200;
  const openParam = params.get('open') === '1';
  const buildId = params.get('build');
  const openGallery = params.get('gallery') === '1';
  const openSandbox = modeParam === 'submit';
  const tierParam = params.get('tier');
  const hasExplicitTier =
    tierParam === 'high' || tierParam === 'standard' || tierParam === 'mobile';
  const qualityTier: QualityTier = hasExplicitTier
    ? tierParam
    : isLikelyMobileViewport()
      ? 'mobile'
      : DEFAULT_STUDIO_CONFIG.qualityTier;

  const allowedFinishes = getCaseFinishes(caseId);
  const validInitialFinish =
    finishParam && allowedFinishes.some((f) => f.id === finishParam)
      ? finishParam
      : caseDef.defaultFinish;

  const config: StudioConfig = {
    ...DEFAULT_STUDIO_CONFIG,
    qualityTier,
    caseId,
    caseFinish: validInitialFinish,
    spineSlotMode,
    sidePanelOpen: isAirflowMode ? false : openParam,
    ...(isAirflowMode ? { viewMode: 'airflow' as ViewMode, caseOpacity: 0.36 } : {}),
    ...(presetParam && presetParam in STUDIO_PRESETS ? { preset: presetParam } : {}),
  };

  const airflow: AirflowConfig = {
    top: 'exhaust',
    rear: 'exhaust',
    showArrows: isAirflowMode,
    showParticles: isAirflowMode,
    fanRpm,
  };

  const coolerParam = params.get('cooler')?.trim() || null;
  const partParam = params.get('part')?.trim() || null;
  const matchedPart = partParam
    ? HARDWARE_CATALOG.find((p) => p.id === partParam)
    : undefined;
  const selection: BuildSelection = {
    ...caseDef.defaultSelection,
    ...(matchedPart ? { [matchedPart.category]: matchedPart.id } : {}),
    ...(coolerParam ? { cooler: coolerParam } : {}),
  };

  return {
    config,
    selection,
    airflow,
    angle:
      angleParam && angleParam in CAMERA_PRESETS
        ? angleParam
        : isAirflowMode
          ? 'side-window'
          : null,
    buildId: buildId?.trim() || null,
    openGallery,
    openSandbox,
    hasExplicitTier,
  };
}

export default function App() {
  const viewportRef = useRef<HTMLDivElement | null>(null);
  const engineRef = useRef<StudioEngine | null>(null);
  const captureAbortRef = useRef<AbortController | null>(null);
  const initialUrlRef = useRef(parseInitialStateFromUrl());
  const compatReqSeqRef = useRef(0);
  const loadSeqRef = useRef(0);

  const [config, setConfig] = useState<StudioConfig>(initialUrlRef.current.config);
  const [selection, setSelection] = useState<BuildSelection>(initialUrlRef.current.selection);
  const [airflow, setAirflow] = useState<AirflowConfig>(initialUrlRef.current.airflow);
  const [snapshotOpts, setSnapshotOpts] = useState<SnapshotOptions>({
    resolution: 'fhd',
    aspect: '16:9',
    transparentBg: false,
    includeBuildCard: true,
    qualityMode: 'studio',
    enableDof: false,
    enableOpticalBloom: true,
    pathtraceSamples: 48,
    pathtraceGpuMode: 'balanced',
  });
  const [gpuProfile, setGpuProfile] = useState<GpuOsProfile | null>(null);

  const [catalogParts, setCatalogParts] = useState<HardwareCatalogItem[]>(HARDWARE_CATALOG);
  const [remoteCases, setRemoteCases] = useState<RemoteCaseSpec[] | null>(null);
  const [apiConnected, setApiConnected] = useState(false);
  const [catalogSource, setCatalogSource] = useState<'seed' | 'sffwiki+seed'>('seed');
  const [partSearch, setPartSearch] = useState('');
  const [colorTarget, setColorTarget] = useState<'cooler' | 'gpu' | 'psu' | 'fan_top' | 'all'>('cooler');

  const [remoteNotices, setRemoteNotices] = useState<CompatibilityNotice[] | null>(null);
  const [disclaimer, setDisclaimer] = useState(DEFAULT_DISCLAIMER);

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
  const capturingRef = useRef(false);
  const unmountedRef = useRef(false);
  const [mobileDrawer, setMobileDrawer] = useState<'none' | 'parts' | 'studio'>('none');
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
  const [capturing, setCapturing] = useState(false);
  const [captureProgress, setCaptureProgress] = useState<SnapshotProgress | null>(null);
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
  const airflowAnalysis = useMemo(
    () => analyzeAirflow(selection, airflow, config.caseId),
    [selection, airflow, config.caseId, apiConnected, catalogParts]
  );
  const activeRemoteCase = useMemo(
    () => remoteCases?.find((c) => c.id === config.caseId) ?? null,
    [remoteCases, config.caseId]
  );
  const activeSpineLimits = useMemo(
    () => getCaseSpineLimits(config.caseId, config.spineSlotMode),
    [config.caseId, config.spineSlotMode]
  );

  const localNotices = useMemo(
    () => evaluateCompatibility(selection, config.caseId, config.spineSlotMode),
    [selection, config.caseId, config.spineSlotMode]
  );
  const notices = remoteNotices ?? localNotices;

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
    });
    engineRef.current = engine;
    const detectedProfile = engine.getGpuProfile();
    setGpuProfile(detectedProfile);
    // Sync hardware-recommended qualityTier to BOTH React state AND StudioEngine unless URL explicitly set ?tier= (H1 + L4)
    if (!init.hasExplicitTier) {
      const targetTier = isLikelyMobileViewport()
        ? 'mobile'
        : detectedProfile.recommendedQualityTier;
      if (targetTier !== init.config.qualityTier) {
        engine.updateConfig({ qualityTier: targetTier });
        setConfig((prev) => ({ ...prev, qualityTier: targetTier }));
      }
    }
    if (detectedProfile.isConfirmedSoftwareRenderer) {
      setSnapshotOpts((prev) =>
        prev.qualityMode === 'pathtrace' ? { ...prev, qualityMode: 'studio' } : prev
      );
    }

    const bootstrap = async () => {
      // 1. Fetch live SFFWiki / seed catalog in parallel
      const catPromise = fetchCatalog()
        .then((cat) => {
          if (cancelled) return null;
          for (const rc of cat.cases) {
            setRuntimeCaseAppearance(rc.id, rc.finishes, rc.fixedParts);
          }
          setCatalogParts(cat.parts);
          setRemoteCases(cat.cases);
          setCatalogSource(cat.source);
          setApiConnected(true);
          engine.setCatalog(cat.parts);
          return cat;
        })
        .catch(() => {
          if (!cancelled) setApiConnected(false);
          return null;
        });

      // 2. If `?build=<id>` is present, restore the exact shared build from backend
      if (init.buildId) {
        try {
          const [, rec] = await Promise.all([catPromise, loadBuild(init.buildId, true)]);
          if (cancelled) return;
          await applySavedBuildRecord(engine, rec, {
            isCancelled: () => cancelled,
            preserveMobileTier: isLikelyMobileViewport(),
          });
          return;
        } catch (err) {
          if (!cancelled) {
            // Reset any partially mutated config before falling back to the default scene
            engine.updateConfig({ ...DEFAULT_STUDIO_CONFIG, caseId: undefined });
            setConfig(init.config);
            const msg = err instanceof Error ? err.message : String(err);
            showToast(`빌드 #${init.buildId} 로드 실패 (${msg}) · 기본 구성 사용`);
          }
        }
      }

      // 3. Default startup path (supports `?case=`, `?spine=`, `?angle=`, `?open=1`, `?mode=airflow`)
      if (cancelled) return;
      engine.setBuildSelection(init.selection);
      engine.setAirflowConfig(init.airflow);
      try {
        await engine.loadCaseById(init.config.caseId);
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
      captureAbortRef.current?.abort();
      engine.clearSandboxPreview(false);
      sandboxReportRef.current?.dispose();
      sandboxReportRef.current = null;
      engine.dispose();
      engineRef.current = null;
    };
  }, []);

  // Debounced remote compatibility check when API is online
  useEffect(() => {
    if (!apiConnected) {
      setRemoteNotices(null);
      setDisclaimer(DEFAULT_DISCLAIMER);
      return;
    }
    const seq = ++compatReqSeqRef.current;
    const timer = window.setTimeout(() => {
      void evaluateCompatibilityRemote({
        caseId: config.caseId,
        spineSlotMode: config.caseId === 'formd-t1' ? config.spineSlotMode : undefined,
        selection,
      })
        .then((res) => {
          if (compatReqSeqRef.current !== seq) return;
          setRemoteNotices(res.notices);
          setDisclaimer(res.disclaimer || DEFAULT_DISCLAIMER);
        })
        .catch(() => {
          if (compatReqSeqRef.current !== seq) return;
          setRemoteNotices(null);
        });
    }, 100);
    return () => window.clearTimeout(timer);
  }, [apiConnected, config.caseId, config.spineSlotMode, selection]);

  const patchConfig = (patch: Partial<StudioConfig>) => {
    setConfig((prev) => ({ ...prev, ...patch }));
    engineRef.current?.updateConfig(patch);
  };

  const handleCaseSwitch = async (nextCaseId: CaseId) => {
    const engine = engineRef.current;
    if (!engine || capturing || nextCaseId === config.caseId) return;

    const localDef = getCaseDefinition(nextCaseId);
    const remoteMeta = remoteCases?.find((c) => c.id === nextCaseId);
    const nextFinish = (remoteMeta?.defaultFinish ?? localDef.defaultFinish) as CaseFinishId;
    const nextSelection: BuildSelection = {
      ...localDef.defaultSelection,
      ...(remoteMeta?.defaultSelection ?? {}),
    };
    const nextSpine: SpineSlotMode =
      remoteMeta?.defaultSpineSlot ?? localDef.spine?.defaultMode ?? 3.0;

    const seq = ++loadSeqRef.current;
    const prevConfig = config;
    const prevSelection = selection;
    const prevAirflow = airflow;

    setLoading(true);
    setError(null);
    setSandboxPreviewActive(false);
    setSavedBuildId(null);
    setShareUrl(null);
    setSelection(nextSelection);
    const resetAirflow: AirflowConfig = {
      top: 'exhaust',
      rear: 'exhaust',
      showArrows: false,
      showParticles: false,
      fanRpm: 1200,
    };
    setAirflow(resetAirflow);

    const nextConfig: StudioConfig = {
      ...config,
      caseId: nextCaseId,
      caseFinish: nextFinish,
      spineSlotMode: nextSpine,
      partFinishes: {},
      sidePanelOpen: false,
      explodeAmount: 0,
      caseOpacity: 1.0,
      viewMode: 'studio',
    };
    setConfig(nextConfig);

    try {
      engine.updateConfig({ ...nextConfig, caseId: undefined });
      engine.setAirflowConfig(resetAirflow);
      engine.setBuildSelection(nextSelection);
      await engine.loadCaseById(nextCaseId);
      if (seq !== loadSeqRef.current) return;
      engine.setCameraAngle('hero', false);
    } catch (err) {
      if (seq !== loadSeqRef.current) return;
      setConfig(prevConfig);
      setSelection(prevSelection);
      setAirflow(prevAirflow);
      engine.updateConfig({ ...prevConfig, caseId: undefined });
      engine.setAirflowConfig(prevAirflow);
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

  const applyPartFinish = (finishId: PartFinishId) => {
    const nextFinishes: Partial<Record<PartCategory, PartFinishId>> = {
      ...config.partFinishes,
    };
    if (colorTarget === 'all') {
      (['mobo', 'ram', 'gpu', 'psu', 'cooler', 'fan_top', 'fan_rear'] as PartCategory[]).forEach(
        (cat) => {
          nextFinishes[cat] = finishId;
        }
      );
    } else {
      nextFinishes[colorTarget] = finishId;
    }
    patchConfig({ partFinishes: nextFinishes });
  };

  const updateAirflow = (patch: Partial<AirflowConfig>) => {
    const next = { ...airflow, ...patch };
    setAirflow(next);
    engineRef.current?.setAirflowConfig(next);
  };

  const handleViewMode = (mode: ViewMode) => {
    if (capturing) return;
    if (mode === 'assemble') {
      patchConfig({
        viewMode: mode,
        sidePanelOpen: true,
        caseOpacity: 1.0,
        explodeAmount: 0,
      });
      updateAirflow({ showArrows: false, showParticles: false });
      engineRef.current?.setCameraAngle('interior', true);
    } else if (mode === 'studio') {
      patchConfig({
        viewMode: mode,
        sidePanelOpen: false,
        caseOpacity: 1.0,
        explodeAmount: 0,
      });
      updateAirflow({ showArrows: false, showParticles: false });
      engineRef.current?.setCameraAngle('hero', true);
    } else if (mode === 'airflow') {
      patchConfig({
        viewMode: mode,
        sidePanelOpen: false,
        caseOpacity: 0.36,
        explodeAmount: 0,
      });
      updateAirflow({ showArrows: true, showParticles: true });
      engineRef.current?.setCameraAngle('side-window', true);
    } else if (mode === 'explode') {
      patchConfig({
        viewMode: mode,
        sidePanelOpen: false,
        caseOpacity: 1.0,
        explodeAmount: 0.85,
      });
      updateAirflow({ showArrows: false, showParticles: false });
      engineRef.current?.setCameraAngle('hero', true);
    }
  };

  const sanitizeRestoredStudioConfig = (
    raw: Record<string, unknown> | undefined,
    caseId: CaseId
  ): Partial<StudioConfig> => {
    if (!raw || typeof raw !== 'object') return {};
    const out: Partial<StudioConfig> = {};
    if (typeof raw.preset === 'string' && raw.preset in STUDIO_PRESETS) {
      out.preset = raw.preset as StudioPresetId;
    }
    if (typeof raw.caseFinish === 'string' && raw.caseFinish.length > 0 && raw.caseFinish.length <= 48) {
      const allowed = getCaseFinishes(caseId);
      out.caseFinish = allowed.some((f) => f.id === raw.caseFinish)
        ? (raw.caseFinish as CaseFinishId)
        : getCaseDefinition(caseId).defaultFinish;
    }
    const numClamp = (v: unknown, lo: number, hi: number): number | undefined =>
      typeof v === 'number' && Number.isFinite(v) ? Math.max(lo, Math.min(hi, v)) : undefined;
    const exp = numClamp(raw.exposure, 0.6, 1.8);
    if (exp !== undefined) out.exposure = exp;
    const temp = numClamp(raw.colorTempK, 3200, 7500);
    if (temp !== undefined) out.colorTempK = temp;
    const op = numClamp(raw.caseOpacity, 0.15, 1.0);
    if (op !== undefined) out.caseOpacity = op;
    const explode = numClamp(raw.explodeAmount, 0, 1);
    if (explode !== undefined) out.explodeAmount = explode;
    if (raw.focalLengthMm === 35 || raw.focalLengthMm === 50 || raw.focalLengthMm === 85 || raw.focalLengthMm === 135) {
      out.focalLengthMm = raw.focalLengthMm;
    }
    if (raw.qualityTier === 'high' || raw.qualityTier === 'standard' || raw.qualityTier === 'mobile') {
      out.qualityTier = raw.qualityTier;
    }
    if (raw.viewMode === 'assemble' || raw.viewMode === 'studio' || raw.viewMode === 'airflow' || raw.viewMode === 'explode') {
      out.viewMode = raw.viewMode;
    }
    if (raw.cableStyle === 'carbon-black' || raw.cableStyle === 'titanium-grey' || raw.cableStyle === 'black-vermilion') {
      out.cableStyle = raw.cableStyle;
    }
    if (typeof raw.shadowsEnabled === 'boolean') out.shadowsEnabled = raw.shadowsEnabled;
    if (typeof raw.rgbEnabled === 'boolean') out.rgbEnabled = raw.rgbEnabled;
    if (typeof raw.sidePanelOpen === 'boolean') out.sidePanelOpen = raw.sidePanelOpen;
    if (typeof raw.cameraLocked === 'boolean') out.cameraLocked = raw.cameraLocked;
    if (typeof raw.showMatePoints === 'boolean') out.showMatePoints = raw.showMatePoints;
    if (typeof raw.showPowerCables === 'boolean') out.showPowerCables = raw.showPowerCables;
    return out;
  };

  const applySavedBuildRecord = async (
    engine: StudioEngine,
    rec: SavedBuildRecord,
    opts?: { isCancelled?: () => boolean; preserveMobileTier?: boolean }
  ) => {
    const seq = ++loadSeqRef.current;
    const p = rec.payload;
    const nextCaseDef = getCaseDefinition(p.caseId);
    const restoredConfig: StudioConfig = {
      ...DEFAULT_STUDIO_CONFIG,
      ...sanitizeRestoredStudioConfig(p.studioConfig as unknown as Record<string, unknown>, p.caseId),
      caseId: p.caseId,
      spineSlotMode: p.spineSlotMode ?? nextCaseDef.spine?.defaultMode ?? 3.0,
      partFinishes: p.partFinishes ?? {},
      ...(opts?.preserveMobileTier ? { qualityTier: 'mobile' as QualityTier } : {}),
    };
    const restoredSelection: BuildSelection = {
      ...nextCaseDef.defaultSelection,
      ...p.selection,
    };
    const rawRpm = Number(p.airflow?.fanRpm);
    const restoredAirflow: AirflowConfig = {
      top: p.airflow?.top === 'intake' ? 'intake' : 'exhaust',
      rear: p.airflow?.rear === 'intake' ? 'intake' : 'exhaust',
      showArrows: Boolean(p.airflow?.showArrows),
      showParticles: Boolean(p.airflow?.showParticles),
      fanRpm: Number.isFinite(rawRpm) ? Math.max(600, Math.min(2400, Math.round(rawRpm))) : 1200,
    };

    setLoading(true);
    setError(null);
    try {
      engine.updateConfig({
        ...restoredConfig,
        caseId: undefined,
      });
      engine.setBuildSelection(restoredSelection);
      engine.setAirflowConfig(restoredAirflow);
      await engine.loadCaseById(p.caseId);
      if (opts?.isCancelled?.() || seq !== loadSeqRef.current) return;

      const nextUrl = `${window.location.origin}${window.location.pathname}?build=${encodeURIComponent(rec.id)}`;
      window.history.replaceState(null, '', `?build=${encodeURIComponent(rec.id)}`);
      setConfig(restoredConfig);
      setSelection(restoredSelection);
      setAirflow(restoredAirflow);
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
    if (!engine || savingBuild || capturing || !apiConnected) return;
    setSavePreviewThumb(engine.captureThumbnailDataUrl(320, 180));
    setSaveModalOpen(true);
  };

  const handleSubmitSaveBuild = async (draft: SaveBuildDraft) => {
    const engine = engineRef.current;
    if (!engine || savingBuild || capturing) return;

    setSavingBuild(true);
    try {
      const rec = await saveBuild({
        schemaVersion: 1,
        title: draft.title || suggestedBuildTitle,
        author: draft.author,
        note: draft.note,
        thumbnail: savePreviewThumb,
        caseId: config.caseId,
        spineSlotMode: config.caseId === 'formd-t1' ? config.spineSlotMode : undefined,
        selection,
        partFinishes: config.partFinishes,
        studioConfig: config,
        airflow,
        cameraPose: engine.getCameraPose(),
      });
      const url = `${window.location.origin}${window.location.pathname}?build=${encodeURIComponent(rec.id)}`;
      window.history.replaceState(null, '', `?build=${encodeURIComponent(rec.id)}`);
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
    if (!engine || capturing || savingBuild) return;
    try {
      const rec = await loadBuild(buildId, true);
      await applySavedBuildRecord(engine, rec, {
        preserveMobileTier: isLikelyMobileViewport(),
      });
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

  const handleCapture = async (override?: Partial<SnapshotOptions>) => {
    const engine = engineRef.current;
    if (!engine || capturing) return;

    const opts: SnapshotOptions = { ...snapshotOpts, ...override };
    const { width, height } = resolveSnapshotDimensions(opts.resolution, opts.aspect);
    const abortCtrl = new AbortController();
    captureAbortRef.current = abortCtrl;

    capturingRef.current = true;
    setCapturing(true);
    setCaptureProgress({
      phase: 'preparing',
      percent: 0,
      detail: '시점 고정 · 고품질 스튜디오 렌더링 준비 중...',
    });

    try {
      const rawCanvas = await engine.captureStudioSnapshotAsync(
        width,
        height,
        opts,
        (prog) => setCaptureProgress(prog),
        abortCtrl.signal
      );
      const blob = await exportSnapshotBlob(rawCanvas, opts, {
        caseName: activeRemoteCase?.name ?? activeCaseDef.name,
        caseFinish: config.caseFinish,
        selection,
        notices,
        spineSlotMode: config.caseId === 'formd-t1' ? config.spineSlotMode : undefined,
        shareUrl: shareUrl ?? undefined,
      });
      const tag = opts.includeBuildCard ? 'build-card' : 'snapshot';
      const filename = `sffwiki-${config.caseId}-${tag}-${opts.qualityMode}-${opts.resolution}.png`;
      triggerBlobDownload(blob, filename);
      showToast(`${filename} (${width}×${height}) 저장 완료`);
    } catch (err) {
      const isAbort = err instanceof DOMException && err.name === 'AbortError';
      const msg = err instanceof Error ? err.message : String(err);
      showToast(
        isAbort || msg.includes('취소')
          ? '스냅샷 촬영을 취소했습니다.'
          : `스냅샷 오류: ${msg}`
      );
    } finally {
      captureAbortRef.current = null;
      capturingRef.current = false;
      setCapturing(false);
      setCaptureProgress(null);
    }
  };

  const cancelCapture = () => {
    captureAbortRef.current?.abort();
  };

  const handleSandboxReportChange = (next: GlbValidationReport | null) => {
    if (unmountedRef.current || capturingRef.current) {
      next?.dispose();
      return;
    }
    const engine = engineRef.current;
    engine?.clearSandboxPreview(false);
    setSandboxPreviewActive(false);
    sandboxReportRef.current?.dispose();
    sandboxReportRef.current = next;
    setSandboxReport(next);
    setSandboxRotDeg([0, 0, 0]);
    setSandboxOffsetMm([0, 0, 0]);
  };

  const handleMountSandboxPreview = (partCategory: PartCategory) => {
    const engine = engineRef.current;
    const report = sandboxReportRef.current;
    if (!engine || !report) return;
    // Map spec-standard +Y growth models directly onto socket orientation (e.g. CPU cooler +Y -> socket -X)
    const defaultRot: [number, number, number] =
      partCategory === 'cooler'
        ? [0, 0, 90]
        : partCategory === 'fan_rear'
          ? [90, 0, 0]
          : [0, 0, 0];
    const nextRot: [number, number, number] =
      sandboxRotDeg[0] === 0 && sandboxRotDeg[1] === 0 && sandboxRotDeg[2] === 0
        ? defaultRot
        : sandboxRotDeg;
    setSandboxRotDeg(nextRot);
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

  const query = partSearch.trim().toLowerCase();
  const visibleCategories = activeCaseDef.supportedCategories;
  const activeFinishValue: PartFinishId =
    colorTarget === 'all'
      ? config.partFinishes.cooler ?? 'default'
      : config.partFinishes[colorTarget] ?? 'default';

  const loadingFilename = config.caseId === 'formd-t1' ? 'T1.glb' : 'LP-P8.glb';

  return (
    <div className="studio-shell">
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
            disabled={capturing}
            title="커뮤니티 3D 모델(.glb) 자동 검수 및 케이스 임시 장착 샌드박스"
            onClick={() => setSandboxOpen(true)}
          >
            <Box size={14} /> <span>3D 검수</span>
          </button>
          <button
            className="top-btn"
            disabled={capturing || !apiConnected}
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
            disabled={capturing || loading || savingBuild || !apiConnected}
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
            disabled={capturing}
            title="카메라 시점 고정/해제"
            onClick={() => patchConfig({ cameraLocked: !config.cameraLocked })}
          >
            {config.cameraLocked ? <Lock size={14} /> : <Unlock size={14} />}
            <span>{config.cameraLocked ? '시점 고정됨' : '시점 고정'}</span>
          </button>
          <button
            className="top-btn hide-mobile"
            disabled={capturing || loading || hwLoadingCount > 0}
            onClick={() => void handleCapture({ includeBuildCard: false })}
          >
            <Camera size={14} /> <span>스냅샷</span>
          </button>
          <button
            className="top-btn primary"
            disabled={capturing || loading || hwLoadingCount > 0}
            onClick={() => void handleCapture({ includeBuildCard: true })}
          >
            <Image size={14} /> <span>빌드 카드</span>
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

        {/* LEFT PANEL: Case Switcher, Spine Mode, Hardware Config & Compatibility */}
        <aside className={`studio-sidebar left ${mobileDrawer === 'parts' ? 'mobile-open' : ''}`}>
          <div className="mobile-drawer-header">
            <span>부품 구성 & 호환성</span>
            <button
              type="button"
              className="icon-close-btn"
              onClick={() => setMobileDrawer('none')}
              aria-label="부품 패널 닫기"
            >
              <X size={16} />
            </button>
          </div>
          <div className="panel-section">
            <h3>
              <Cpu size={14} /> 케이스 & 마감
            </h3>
            <div className="case-switcher">
              {(['lp-p8', 'formd-t1'] as CaseId[]).map((cid) => {
                const def = CASE_REGISTRY[cid];
                const remote = remoteCases?.find((c) => c.id === cid);
                const selected = config.caseId === cid;
                return (
                  <button
                    key={cid}
                    disabled={capturing || loading}
                    className={`case-switch-btn ${selected ? 'active' : ''}`}
                    onClick={() => void handleCaseSwitch(cid)}
                  >
                    <div className="case-switch-title">{remote?.name ?? def.name}</div>
                    <div className="case-switch-meta">
                      {cid === 'lp-p8' ? '14.7L · 다이렉트 · 유리 창' : '9.95L · 샌드위치 · 투톤 메쉬'}
                    </div>
                  </button>
                );
              })}
            </div>

            {config.caseId === 'formd-t1' && (
              <div className="spine-box">
                <div className="spine-header">
                  <span>스파인 슬롯 오프셋</span>
                  <span className="spine-readout">
                    CPU ≤{activeSpineLimits.maxCoolerHeightMm}mm · GPU ≤
                    {activeSpineLimits.maxGpuSlots}슬롯
                  </span>
                </div>
                <div className="spine-pills">
                  {SPINE_MODES.map((m) => (
                    <button
                      key={m.mode}
                      disabled={capturing}
                      className={`spine-pill ${config.spineSlotMode === m.mode ? 'active' : ''}`}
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
                  disabled={capturing}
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
              <Wrench size={14} /> 부품 장착 ({catalogParts.length}종)
            </h3>

            <label className="search-box">
              <Search size={13} />
              <input
                type="search"
                value={partSearch}
                placeholder="모델명·브랜드 검색 (예: 5090, Noctua)"
                onChange={(e) => setPartSearch(e.target.value)}
              />
              {partSearch && (
                <button
                  type="button"
                  className="search-clear"
                  onClick={() => setPartSearch('')}
                  aria-label="검색어 지우기"
                >
                  <X size={12} />
                </button>
              )}
            </label>

            {visibleCategories.map((category) => {
              const allCatItems = catalogParts.filter((item) => item.category === category);
              const filteredItems = query
                ? allCatItems.filter(
                    (item) =>
                      item.id === selection[category] ||
                      `${item.brand} ${item.name} ${item.subtitle}`.toLowerCase().includes(query)
                  )
                : allCatItems;
              const curatedItems = filteredItems.filter((item) => item.source !== 'sffwiki');
              const wikiDbItems = filteredItems.filter((item) => item.source === 'sffwiki');
              const selectedItem = allCatItems.find((item) => item.id === selection[category]);
              const label =
                category === 'fan_top' && isAioSelected
                  ? config.caseId === 'formd-t1'
                    ? `라디에이터 팬 (${Math.round(selectedCoolerItem?.specs.radiatorSizeMm ?? 240)}mm AIO · 슬림 권장)`
                    : `라디에이터 팬 (${Math.round(selectedCoolerItem?.specs.radiatorSizeMm ?? 120)}mm AIO)`
                  : config.caseId === 'formd-t1' && category === 'fan_top'
                    ? '하단 듀얼 팬 (120×2)'
                    : CATEGORY_LABELS[category];

              const renderOption = (item: HardwareCatalogItem) => {
                const tierPrefix = item.glbUrl ? '★ ' : '◆ ';
                const cleanName = item.name.replace(/^★\s*|\s*★$/g, '');
                return (
                  <option key={item.id} value={item.id}>
                    {tierPrefix}
                    {cleanName}
                  </option>
                );
              };

              return (
                <label key={category} className="field-group">
                  <div className="field-label-row">
                    <span>{label}</span>
                    {selectedItem && isSafeHttpUrl(selectedItem.wikiUrl) && (
                      <a
                        href={selectedItem.wikiUrl}
                        target="_blank"
                        rel="noopener noreferrer"
                        className="part-wiki-link"
                        title={`${selectedItem.name.replace(/^★\s*/, '')} SFFWiki 문서 열기`}
                        onClick={(e) => e.stopPropagation()}
                      >
                        위키 <ExternalLink size={10} />
                      </a>
                    )}
                  </div>
                  <select
                    disabled={capturing}
                    value={selection[category] ?? ''}
                    onChange={(e) => updatePart(category, e.target.value)}
                  >
                    <option value="">미장착</option>
                    {wikiDbItems.length > 0 ? (
                      <>
                        <optgroup label={`★ 실물 3D · 대표 부품 (${curatedItems.length})`}>
                          {curatedItems.map(renderOption)}
                        </optgroup>
                        <optgroup label={`◆ SFFWiki 위키 DB (${wikiDbItems.length})`}>
                          {wikiDbItems.map(renderOption)}
                        </optgroup>
                      </>
                    ) : (
                      filteredItems.map(renderOption)
                    )}
                  </select>
                </label>
              );
            })}

            <div className="part-finish-box">
              <div className="part-finish-header">
                <span>
                  <Palette size={12} /> 간이 모델(◆) 컬러
                </span>
                <div className="part-target-pills">
                  {PART_COLOR_TARGETS.map((t) => (
                    <button
                      key={t.id}
                      type="button"
                      className={colorTarget === t.id ? 'active' : ''}
                      onClick={() => setColorTarget(t.id)}
                    >
                      {t.label}
                    </button>
                  ))}
                </div>
              </div>
              <div className="part-finish-swatches">
                {PART_FINISH_META.map((m) => (
                  <button
                    key={m.id}
                    type="button"
                    disabled={capturing}
                    className={`mini-swatch ${activeFinishValue === m.id ? 'active' : ''}`}
                    title={`${m.label} (${PART_FINISH_OVERRIDES[m.id]?.bodyHex ?? '원본'})`}
                    onClick={() => applyPartFinish(m.id)}
                  >
                    <span className="mini-dot" style={{ backgroundColor: m.swatch }} />
                    <span>{m.label}</span>
                  </button>
                ))}
              </div>
            </div>
          </div>

          <div className="panel-section">
            <h3>
              <Info size={14} /> 스펙 기반 호환성 (참고용)
            </h3>
            <div className="notice-list">
              {notices.map((n, i) => (
                <div key={i} className={`notice-item ${n.level}`}>
                  {n.level === 'warn' ? (
                    <AlertTriangle size={13} />
                  ) : n.level === 'ok' ? (
                    <CheckCircle2 size={13} />
                  ) : (
                    <Info size={13} />
                  )}
                  <span>{n.message}</span>
                </div>
              ))}
            </div>
            <p className="disclaimer">{disclaimer}</p>
          </div>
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

          {capturing && captureProgress && (
            <div className="capture-overlay">
              <div className="capture-card">
                <div className="capture-header">
                  <Lock size={15} />
                  <span>시점 정지 · 고품질 스튜디오 촬영</span>
                  <span className="capture-pct">{captureProgress.percent}%</span>
                </div>
                <div className="progress-track">
                  <div
                    className="progress-fill"
                    style={{ width: `${captureProgress.percent}%` }}
                  />
                </div>
                <div className="capture-detail">{captureProgress.detail}</div>
                <button className="capture-cancel" onClick={cancelCapture}>
                  <X size={13} /> 촬영 취소
                </button>
              </div>
            </div>
          )}

          {sandboxPreviewActive && sandboxReport && !capturing && (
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

          {config.cameraLocked && !capturing && (
            <div className="lock-pill">
              <Lock size={12} /> 시점 고정됨
              <button onClick={() => patchConfig({ cameraLocked: false })}>해제</button>
            </div>
          )}

          {selectedPart && !capturing && (
            <div className="part-pill">
              <strong>{selectedPart.label}</strong>
              <span>{selectedPart.dimensionsMm.join(' × ')} mm</span>
              <button onClick={() => engineRef.current?.resetAllPartVisibility()}>
                <RotateCcw size={12} /> 전체 보기
              </button>
            </div>
          )}

          {(airflow.showArrows || airflow.showParticles) && (
            <div className="airflow-legend">
              <span className="legend-dot intake" /> 외부 흡기
              <span className="legend-dot exhaust" /> 내부 열기 배기
              <span className={`legend-pressure ${airflowAnalysis.pressureState}`}>
                {airflowAnalysis.pressureLabel}
              </span>
              {airflow.showParticles && (
                <span className="legend-rpm">{airflow.fanRpm} RPM</span>
              )}
              <span className="legend-note">· 팬 역할·방향 참고용 시각화</span>
            </div>
          )}

          {toast && <div className="toast-pill">{toast}</div>}

          <div className="camera-bar">
            {(Object.keys(CAMERA_PRESETS) as CameraAngleId[]).map((id) => (
              <button
                key={id}
                disabled={capturing || config.cameraLocked}
                className="chip-btn"
                onClick={() => engineRef.current?.setCameraAngle(id, true)}
              >
                {CAMERA_PRESETS[id].label}
              </button>
            ))}
          </div>

          <div className="mode-dock">
            <button
              disabled={capturing}
              className={config.viewMode === 'assemble' ? 'active' : ''}
              onClick={() => handleViewMode('assemble')}
            >
              <Wrench size={14} /> 조립 모드
            </button>
            <button
              disabled={capturing}
              className={config.viewMode === 'studio' ? 'active' : ''}
              onClick={() => handleViewMode('studio')}
            >
              <Camera size={14} /> 촬영 모드
            </button>
            <button
              disabled={capturing}
              className={config.viewMode === 'airflow' ? 'active' : ''}
              onClick={() => handleViewMode('airflow')}
            >
              <Wind size={14} /> 에어플로우
            </button>
            <button
              disabled={capturing}
              className={config.viewMode === 'explode' ? 'active' : ''}
              onClick={() => handleViewMode('explode')}
            >
              <Layers size={14} /> 분해도
            </button>
          </div>
          <div className="mobile-drawer-bar">
            <button
              type="button"
              className={mobileDrawer === 'parts' ? 'active' : ''}
              onClick={() => setMobileDrawer((prev) => (prev === 'parts' ? 'none' : 'parts'))}
            >
              <Wrench size={14} /> 부품
            </button>
            <button
              type="button"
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
        </section>

        {/* RIGHT PANEL: Studio Lighting, Camera, Airflow & Snapshot */}
        <aside className={`studio-sidebar right ${mobileDrawer === 'studio' ? 'mobile-open' : ''}`}>
          <div className="mobile-drawer-header">
            <span>스튜디오 · 에어플로우 · 촬영</span>
            <button
              type="button"
              className="icon-close-btn"
              onClick={() => setMobileDrawer('none')}
              aria-label="스튜디오 패널 닫기"
            >
              <X size={16} />
            </button>
          </div>
          <div className="panel-section">
            <h3>
              <Sun size={14} /> 스튜디오 환경 & 광원
            </h3>
            <select
              disabled={capturing}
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
                disabled={capturing}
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
                disabled={capturing}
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
                  disabled={capturing}
                  className={config.focalLengthMm === mm ? 'active' : ''}
                  onClick={() => patchConfig({ focalLengthMm: mm })}
                >
                  {mm}mm
                </button>
              ))}
            </div>

            <div className="segmented">
              {(['high', 'standard', 'mobile'] as QualityTier[]).map((tier) => (
                <button
                  key={tier}
                  disabled={capturing}
                  className={config.qualityTier === tier ? 'active' : ''}
                  onClick={() => patchConfig({ qualityTier: tier })}
                >
                  {tier}
                </button>
              ))}
            </div>

            <label className="toggle-row">
              <span>실시간 그림자</span>
              <input
                disabled={capturing}
                type="checkbox"
                checked={config.shadowsEnabled}
                onChange={(e) => patchConfig({ shadowsEnabled: e.target.checked })}
              />
            </label>

            <label className="toggle-row">
              <span>내부 RGB / LED</span>
              <input
                disabled={capturing}
                type="checkbox"
                checked={config.rgbEnabled}
                onChange={(e) => patchConfig({ rgbEnabled: e.target.checked })}
              />
            </label>
          </div>

          <div className="panel-section">
            <h3>
              <Sliders size={14} /> 케이스 제어 & 에어플로우
            </h3>
            <button
              disabled={capturing}
              className={`action-btn ${config.sidePanelOpen ? 'active' : ''}`}
              onClick={() => patchConfig({ sidePanelOpen: !config.sidePanelOpen })}
            >
              {config.sidePanelOpen ? <Eye size={14} /> : <EyeOff size={14} />}
              {config.caseId === 'formd-t1'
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
                disabled={capturing}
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
                disabled={capturing}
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
                disabled={capturing}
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
                    disabled={capturing}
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
                disabled={capturing}
                type="checkbox"
                checked={config.showMatePoints}
                onChange={(e) => patchConfig({ showMatePoints: e.target.checked })}
              />
            </label>

            <label className="toggle-row">
              <span>에어플로우 화살표 (1단계)</span>
              <input
                disabled={capturing}
                type="checkbox"
                checked={airflow.showArrows}
                onChange={(e) => updateAirflow({ showArrows: e.target.checked })}
              />
            </label>

            <label className="toggle-row">
              <span>에어플로우 유선 파티클 (2단계)</span>
              <input
                disabled={capturing}
                type="checkbox"
                checked={airflow.showParticles}
                onChange={(e) => updateAirflow({ showParticles: e.target.checked })}
              />
            </label>

            {(airflow.showArrows || airflow.showParticles) && (
              <>
                <div className="airflow-grid">
                  <button
                    disabled={capturing}
                    className="chip-toggle"
                    onClick={() =>
                      updateAirflow({ top: airflow.top === 'exhaust' ? 'intake' : 'exhaust' })
                    }
                  >
                    {isAioSelected ? '라디 팬' : config.caseId === 'formd-t1' ? '하단 팬' : '상단'}:{' '}
                    {airflow.top === 'exhaust'
                      ? config.caseId === 'formd-t1'
                        ? '배기 ↓'
                        : '배기 ↑'
                      : config.caseId === 'formd-t1'
                        ? '흡기 ↑'
                        : '흡기 ↓'}
                  </button>
                  {config.caseId !== 'formd-t1' && (
                    <button
                      disabled={capturing}
                      className="chip-toggle"
                      onClick={() =>
                        updateAirflow({ rear: airflow.rear === 'exhaust' ? 'intake' : 'exhaust' })
                      }
                    >
                      후면: {airflow.rear === 'exhaust' ? '배기 ←' : '흡기 →'}
                    </button>
                  )}
                </div>

                {airflow.showParticles && (
                  <div className="airflow-rpm-box">
                    <div className="slider-row">
                      <span>팬 속도 (유선 속도)</span>
                      <span className="mono">{airflow.fanRpm} RPM</span>
                    </div>
                    <input
                      disabled={capturing}
                      type="range"
                      min={600}
                      max={2400}
                      step={100}
                      value={airflow.fanRpm}
                      onChange={(e) => updateAirflow({ fanRpm: Number(e.target.value) })}
                    />
                    <div className="rpm-presets">
                      {([
                        [800, '저소음 800'],
                        [1200, '표준 1200'],
                        [2000, '고풍량 2000'],
                      ] as const).map(([rpm, label]) => (
                        <button
                          key={rpm}
                          disabled={capturing}
                          className={`chip-toggle${airflow.fanRpm === rpm ? ' active' : ''}`}
                          onClick={() => updateAirflow({ fanRpm: rpm })}
                        >
                          {label}
                        </button>
                      ))}
                    </div>
                  </div>
                )}

                <div className="airflow-diag-box">
                  <div className="airflow-diag-head">
                    <span>팬 역할 &amp; 기압 밸런스</span>
                    <span className={`pressure-badge ${airflowAnalysis.pressureState}`}>
                      {airflowAnalysis.pressureLabel}
                    </span>
                  </div>
                  <div className="airflow-cfm-row">
                    <span>흡기 ~{airflowAnalysis.intakeCfm} CFM</span>
                    <span>배기 ~{airflowAnalysis.exhaustCfm} CFM</span>
                  </div>
                  <div className="airflow-role-list">
                    {airflowAnalysis.roles.map((r) => (
                      <div key={r.key} className="airflow-role-row">
                        <span className="role-name">{r.label}</span>
                        <span className={`role-tag ${r.badgeTone}`}>{r.roleText}</span>
                      </div>
                    ))}
                  </div>
                  {airflowAnalysis.diagnostics.length > 0 && (
                    <div className="airflow-diag-list">
                      {airflowAnalysis.diagnostics.map((d, i) => (
                        <div key={i} className={`airflow-diag-item ${d.level}`}>
                          <strong>{d.title}</strong>
                          <span>{d.detail}</span>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              </>
            )}
          </div>

          <div className="panel-section">
            <h3>
              <Download size={14} /> 고품질 스냅샷 촬영
            </h3>
            <div className="segmented">
              {(['fast', 'studio', 'ultra', 'pathtrace'] as SnapshotQualityMode[]).map((mode) => {
                const ptBlocked =
                  mode === 'pathtrace' && Boolean(gpuProfile?.isConfirmedSoftwareRenderer);
                return (
                  <button
                    key={mode}
                    disabled={capturing || ptBlocked}
                    title={
                      ptBlocked
                        ? 'CPU 소프트웨어 렌더러에서는 실사 PT가 비활성화됩니다 (스튜디오 SSAA 권장)'
                        : undefined
                    }
                    className={snapshotOpts.qualityMode === mode ? 'active' : ''}
                    onClick={() => setSnapshotOpts((p) => ({ ...p, qualityMode: mode }))}
                  >
                    {SNAPSHOT_QUALITY_LABELS[mode]}
                  </button>
                );
              })}
            </div>
            <p className="preset-desc">
              {gpuProfile?.isConfirmedSoftwareRenderer
                ? 'CPU 소프트웨어 렌더러 감지 · 실사 PT 자동 비활성화(스튜디오 SSAA 권장) · 에어플로우 15fps 절전'
                : snapshotOpts.qualityMode === 'pathtrace'
                  ? config.qualityTier === 'mobile' || gpuProfile?.isMobileOrTablet
                    ? `${gpuProfile?.label ?? '모바일'} 환경에서는 스튜디오 SSAA로 자동 폴백됩니다 (데스크톱 standard/high에서 실사 PT 활성화)`
                    : gpuProfile?.isMajorPerformanceCaveat
                      ? '저성능/제한 GPU 감지 · 실사 PT 속도가 느릴 수 있어 쾌적 모드 또는 스튜디오 SSAA를 권장합니다'
                      : `${gpuProfile?.label ?? 'GPU'} 패스트레이싱 · 원본 해상도 분할 촬영 · 4K는 FHD보다 약 4배 오래 걸립니다`
                  : snapshotOpts.qualityMode === 'ultra'
                    ? '시점 정지 · 12× 선형 소프트박스 누적 · 2× SSAA · 광학 마감'
                    : snapshotOpts.qualityMode === 'studio'
                      ? '시점 정지 · 6× 선형 소프트박스 누적 · 1.5× SSAA · 광학 마감'
                      : '시점 정지 · 단일 패스 빠른 저장'}
            </p>

            {snapshotOpts.qualityMode === 'pathtrace' && !gpuProfile?.isConfirmedSoftwareRenderer && (
              <>
                <div className="segmented">
                  {([
                    [24, '24 샘플 (빠름)'],
                    [48, '48 샘플 (표준)'],
                    [96, '96 샘플 (고품질)'],
                  ] as const).map(([samples, label]) => (
                    <button
                      key={samples}
                      disabled={capturing}
                      className={(snapshotOpts.pathtraceSamples ?? 48) === samples ? 'active' : ''}
                      onClick={() => setSnapshotOpts((p) => ({ ...p, pathtraceSamples: samples }))}
                    >
                      {label}
                    </button>
                  ))}
                </div>
                <div className="segmented">
                  {([
                    ['balanced', '쾌적 모드 (PC 작업 병행)'],
                    ['fast', '빠른 모드 (GPU 집중)'],
                  ] as ReadonlyArray<readonly [PathtraceGpuMode, string]>).map(([mode, label]) => (
                    <button
                      key={mode}
                      disabled={capturing}
                      className={(snapshotOpts.pathtraceGpuMode ?? 'balanced') === mode ? 'active' : ''}
                      onClick={() => setSnapshotOpts((p) => ({ ...p, pathtraceGpuMode: mode }))}
                    >
                      {label}
                    </button>
                  ))}
                </div>
              </>
            )}

            <div className="segmented">
              {(['fhd', 'qhd', '4k'] as SnapshotResolution[]).map((res) => (
                <button
                  key={res}
                  disabled={capturing}
                  className={snapshotOpts.resolution === res ? 'active' : ''}
                  onClick={() => setSnapshotOpts((p) => ({ ...p, resolution: res }))}
                >
                  {res.toUpperCase()}
                </button>
              ))}
            </div>

            <div className="segmented">
              {(['16:9', '4:3', '1:1'] as SnapshotAspect[]).map((asp) => (
                <button
                  key={asp}
                  disabled={capturing}
                  className={snapshotOpts.aspect === asp ? 'active' : ''}
                  onClick={() => setSnapshotOpts((p) => ({ ...p, aspect: asp }))}
                >
                  {asp}
                </button>
              ))}
            </div>

            <label
              className="toggle-row"
              style={{ opacity: snapshotOpts.qualityMode === 'fast' ? 0.5 : 1 }}
            >
              <span>피사계 심도 (배경 흐림 DoF)</span>
              <input
                type="checkbox"
                disabled={capturing || snapshotOpts.qualityMode === 'fast'}
                checked={snapshotOpts.qualityMode !== 'fast' && snapshotOpts.enableDof}
                onChange={(e) => setSnapshotOpts((p) => ({ ...p, enableDof: e.target.checked }))}
              />
            </label>

            <label className="toggle-row">
              <span>광학 블룸 & 렌즈 마감</span>
              <input
                type="checkbox"
                disabled={capturing}
                checked={snapshotOpts.enableOpticalBloom}
                onChange={(e) =>
                  setSnapshotOpts((p) => ({ ...p, enableOpticalBloom: e.target.checked }))
                }
              />
            </label>

            <label className="toggle-row" style={{ opacity: snapshotOpts.includeBuildCard ? 0.5 : 1 }}>
              <span>투명 배경 PNG {snapshotOpts.includeBuildCard ? '(카드 OFF 시)' : ''}</span>
              <input
                type="checkbox"
                disabled={capturing || snapshotOpts.includeBuildCard}
                checked={!snapshotOpts.includeBuildCard && snapshotOpts.transparentBg}
                onChange={(e) =>
                  setSnapshotOpts((p) => ({ ...p, transparentBg: e.target.checked }))
                }
              />
            </label>

            <label className="toggle-row">
              <span>부품 목록 빌드 카드 합성</span>
              <input
                type="checkbox"
                disabled={capturing}
                checked={snapshotOpts.includeBuildCard}
                onChange={(e) =>
                  setSnapshotOpts((p) => ({ ...p, includeBuildCard: e.target.checked }))
                }
              />
            </label>

            <button
              className="action-btn primary"
              disabled={capturing || loading || hwLoadingCount > 0}
              onClick={() => void handleCapture()}
            >
              <Camera size={14} />
              {capturing ? '고품질 촬영 중...' : '시점 정지 후 스튜디오 촬영'}
            </button>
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
        caseName={activeCaseDef.name}
        catalogParts={catalogParts}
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

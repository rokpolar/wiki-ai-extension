import { SPINE_MODES, getCaseDefinition, getCaseFinishes } from '../engine/caseRegistry';
import { detectOsAndMobile } from '../engine/gpuProfile';
import { HARDWARE_CATALOG } from '../engine/hardwareCatalog';
import { CAMERA_PRESETS, DEFAULT_STUDIO_CONFIG, STUDIO_PRESETS } from '../engine/presets';
import type {
  AirflowConfig,
  BuildSelection,
  CameraAngleId,
  CaseFinishId,
  CaseId,
  QualityTier,
  SpineSlotMode,
  StudioConfig,
  StudioPresetId,
  ViewMode,
} from '../engine/types';

export function isSafeHttpUrl(url?: string | null): url is string {
  if (!url) return false;
  try {
    const parsed = new URL(url);
    return parsed.protocol === 'https:' || parsed.protocol === 'http:';
  } catch {
    return false;
  }
}

export function isLikelyMobileViewport(): boolean {
  if (typeof window === 'undefined') return false;
  if (detectOsAndMobile().isMobileOrTablet) return true;
  return (
    window.innerWidth <= 768 ||
    (typeof window.matchMedia === 'function' && window.matchMedia('(pointer: coarse)').matches && window.innerWidth <= 1024)
  );
}

export function parseInitialStateFromUrl(
  search: string,
  isMobileViewport: () => boolean = isLikelyMobileViewport
): {
  config: StudioConfig;
  selection: BuildSelection;
  airflow: AirflowConfig;
  angle: CameraAngleId | null;
  buildId: string | null;
  openGallery: boolean;
  openSandbox: boolean;
  hasExplicitTier: boolean;
} {
  const params = new URLSearchParams(search);
  const caseParam = params.get('case');
  const caseId: CaseId = caseParam === 'formd-t1' || caseParam === 'lp-p8' ? caseParam : 'lp-p8';
  const caseDef = getCaseDefinition(caseId);

  const spineRaw = Number(params.get('spine'));
  const spineSlotMode: SpineSlotMode = SPINE_MODES.find(({ mode }) => mode === spineRaw)?.mode
    ?? caseDef.spine?.defaultMode ?? 3.0;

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
    : isMobileViewport()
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
    ...(presetParam && Object.hasOwn(STUDIO_PRESETS, presetParam) ? { preset: presetParam } : {}),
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
      angleParam && Object.hasOwn(CAMERA_PRESETS, angleParam)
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


export function sanitizeRestoredStudioConfig(
  raw: Record<string, unknown> | undefined,
  caseId: CaseId
): Partial<StudioConfig> {
  if (!raw || typeof raw !== 'object') return {};
  const out: Partial<StudioConfig> = {};
  if (typeof raw.preset === 'string' && Object.hasOwn(STUDIO_PRESETS, raw.preset)) {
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
}

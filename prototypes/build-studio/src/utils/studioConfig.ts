import { CASE_IDS } from '../engine/types';
import { SPINE_MODES, getCaseDefinition, getCaseFinishes } from '../engine/caseRegistry';
import { detectOsAndMobile } from '../engine/gpuProfile';
import { CATEGORY_LABELS, HARDWARE_CATALOG } from '../engine/hardwareCatalog';
import { CAMERA_PRESETS, cloneRgbConfig, DEFAULT_RGB_CONFIG, DEFAULT_STUDIO_CONFIG, STUDIO_PRESETS } from '../engine/presets';
import type {
  BuildSelection,
  CameraAngleId,
  CaseFinishId,
  CaseId,
  QualityTier,
  RgbConfig,
  RgbEffectId,
  SpineSlotMode,
  StudioConfig,
  StudioPresetId,
  HardwareCatalogItem,
  PartCategory,
} from '../engine/types';
import { RGB_ZONE_IDS } from '../engine/types';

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
  isMobileViewport: () => boolean = isLikelyMobileViewport,
  catalogParts: HardwareCatalogItem[] = HARDWARE_CATALOG
): {
  config: StudioConfig;
  selection: BuildSelection;
  angle: CameraAngleId | null;
  buildId: string | null;
  openGallery: boolean;
  openSandbox: boolean;
  hasExplicitTier: boolean;
} {
  const params = new URLSearchParams(search);
  const caseParam = params.get('case');
  const caseId = CASE_IDS.find(id => id === caseParam) ?? 'lp-p8';
  const caseDef = getCaseDefinition(caseId);

  const spineRaw = Number(params.get('spine'));
  const spineSlotMode: SpineSlotMode = SPINE_MODES.find(({ mode }) => mode === spineRaw)?.mode
    ?? caseDef.spine?.defaultMode ?? 3.0;

  const presetParam = params.get('preset') as StudioPresetId | null;
  const finishParam = params.get('finish') as CaseFinishId | null;
  const angleParam = params.get('angle') as CameraAngleId | null;
  const modeParam = params.get('mode');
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

  let mountOptions = DEFAULT_STUDIO_CONFIG.mountOptions;
  try {
    mountOptions = sanitizeMountOptions(JSON.parse(params.get('mountOptions') ?? '{}'));
  } catch { /* Ignore malformed links. */ }
  const config: StudioConfig = {
    ...DEFAULT_STUDIO_CONFIG,
    mountOptions,
    qualityTier,
    caseId,
    caseFinish: validInitialFinish,
    spineSlotMode,
    sidePanelOpen: openParam,
    viewMode: 'assemble',
    rgbConfig: cloneRgbConfig(DEFAULT_RGB_CONFIG),
    ...(presetParam && Object.hasOwn(STUDIO_PRESETS, presetParam) ? { preset: presetParam } : {}),
  };

  const coolerParam = params.get('cooler')?.trim() || null;
  const partParam = params.get('part')?.trim() || null;
  const matchedPart = partParam
    ? catalogParts.find((p) => p.id === partParam && Boolean(p.glbUrl))
    : undefined;
  const matchedCooler = catalogParts.find(
    (p) => p.id === coolerParam && p.category === 'cooler' && Boolean(p.glbUrl)
  );
  const selection: BuildSelection = {
    ...caseDef.defaultSelection,
    ...(matchedPart ? { [matchedPart.category]: matchedPart.id } : {}),
    ...(matchedCooler ? { cooler: matchedCooler.id } : {}),
  };

  return {
    config,
    selection,
    angle:
      angleParam && Object.hasOwn(CAMERA_PRESETS, angleParam)
        ? angleParam
        : null,
    buildId: buildId?.trim() || null,
    openGallery,
    openSandbox,
    hasExplicitTier,
  };
}


export function sanitizeMountOptions(raw: unknown): StudioConfig['mountOptions'] {
  const out = { ...DEFAULT_STUDIO_CONFIG.mountOptions };
  if (!raw || typeof raw !== 'object') return out;
  const v = raw as Record<string, unknown>;
  if (v.psuPosition === 'side' || v.psuPosition === 'atx-adapter') out.psuPosition = v.psuPosition;
  if (v.psuFlip === true) out.psuFlip = true;
  if (v.gpuMountMode === 'vertical') out.gpuMountMode = 'vertical';
  if (v.fanTopDirection === 'intake') out.fanTopDirection = 'intake';
  if (v.fanRearDirection === 'intake') out.fanRearDirection = 'intake';
  if (typeof v.fanRailOffsetMm === 'number' && Number.isFinite(v.fanRailOffsetMm))
    out.fanRailOffsetMm = Math.max(-30, Math.min(30, v.fanRailOffsetMm));
  const angle = v.aioHoseOrientationDeg;
  if (angle === 90 || angle === 180 || angle === 270) out.aioHoseOrientationDeg = angle;
  if (v.coolerOrientationDeg === 90) out.coolerOrientationDeg = 90;
  return out;
}

export function sanitizeRestoredStudioConfig(
  raw: Record<string, unknown> | undefined,
  caseId: CaseId
): Partial<StudioConfig> {
  if (!raw || typeof raw !== 'object') return {};
  const out: Partial<StudioConfig> = {};
  if (raw.mountOptions) out.mountOptions = sanitizeMountOptions(raw.mountOptions);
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
    out.viewMode = raw.viewMode === 'explode' ? 'explode' : 'assemble';
  }
  if (raw.cableStyle === 'carbon-black' || raw.cableStyle === 'titanium-grey' || raw.cableStyle === 'black-vermilion') {
    out.cableStyle = raw.cableStyle;
  }
  if (typeof raw.shadowsEnabled === 'boolean') out.shadowsEnabled = raw.shadowsEnabled;
  if (typeof raw.rtLightingEnabled === 'boolean') out.rtLightingEnabled = raw.rtLightingEnabled;
  if (typeof raw.rgbEnabled === 'boolean') out.rgbEnabled = raw.rgbEnabled;
  if (typeof raw.systemPowerOn === 'boolean') out.systemPowerOn = raw.systemPowerOn;
  const rgb = sanitizeRgbConfig(raw.rgbConfig);
  if (rgb) out.rgbConfig = rgb;
  if (typeof raw.sidePanelOpen === 'boolean') out.sidePanelOpen = raw.sidePanelOpen;
  if (typeof raw.cameraLocked === 'boolean') out.cameraLocked = raw.cameraLocked;
  if (typeof raw.showMatePoints === 'boolean') out.showMatePoints = raw.showMatePoints;
  if (typeof raw.showPowerCables === 'boolean') out.showPowerCables = raw.showPowerCables;
  return out;
}

const RGB_EFFECTS: readonly RgbEffectId[] = ['static', 'breathing', 'rainbow', 'off'];

function sanitizeRgbConfig(raw: unknown): RgbConfig | undefined {
  if (!raw || typeof raw !== 'object') return undefined;
  const value = raw as Record<string, unknown>;
  const next = cloneRgbConfig(DEFAULT_RGB_CONFIG);
  if (value.mode === 'sync' || value.mode === 'individual') next.mode = value.mode;
  if (typeof value.effect === 'string' && RGB_EFFECTS.includes(value.effect as RgbEffectId)) {
    next.effect = value.effect as RgbEffectId;
  }
  if (typeof value.syncColor === 'string' && /^#?[0-9a-f]{6}$/i.test(value.syncColor.trim())) {
    next.syncColor = normalizeHex(value.syncColor);
  }
  if (typeof value.brightness === 'number' && Number.isFinite(value.brightness)) {
    next.brightness = Math.max(0.2, Math.min(2, value.brightness));
  }
  if (value.zones && typeof value.zones === 'object') {
    const zones = value.zones as Record<string, unknown>;
    for (const zone of RGB_ZONE_IDS) {
      const spec = zones[zone];
      if (!spec || typeof spec !== 'object') continue;
      const row = spec as Record<string, unknown>;
      if (typeof row.enabled === 'boolean') next.zones[zone].enabled = row.enabled;
      if (typeof row.color === 'string' && /^#?[0-9a-f]{6}$/i.test(row.color.trim())) {
        next.zones[zone].color = normalizeHex(row.color);
      }
    }
  }
  return next;
}

function normalizeHex(hex: string): string {
  const body = hex.trim().replace(/^#/, '');
  return `#${body.toLowerCase()}`;
}

export interface MissingRestoredPart {
  category: PartCategory;
  id: string;
}

/** Whether `id` is a currently selectable (3D-modelled) part of `category` in `catalog`. */
export function isRestorablePart(
  catalog: readonly HardwareCatalogItem[],
  category: PartCategory,
  id: string,
): boolean {
  return catalog.some((item) => item.id === id && item.category === category && (Boolean(item.glbUrl) || category === 'fan_rear'));
}

/**
 * Merges a saved selection over the case defaults and nulls every slot whose part is no longer in the
 * catalog (e.g. removed dev stand-ins). `missing` lists only parts the saved build itself referenced.
 */
export function sanitizeRestoredSelection(
  saved: Partial<BuildSelection> | null | undefined,
  defaults: BuildSelection,
  catalog: readonly HardwareCatalogItem[],
): { selection: BuildSelection; missing: MissingRestoredPart[] } {
  const selection = { ...defaults, ...(saved ?? {}) } as BuildSelection;
  const missing: MissingRestoredPart[] = [];
  for (const category of Object.keys(defaults) as PartCategory[]) {
    const id = selection[category];
    if (!id || isRestorablePart(catalog, category, id)) continue;
    selection[category] = null;
    if (saved && typeof saved[category] === 'string' && saved[category] === id) missing.push({ category, id });
  }
  return { selection, missing };
}

export function formatMissingParts(missing: readonly MissingRestoredPart[]): string | null {
  if (!missing.length) return null;
  const rows = missing.map(({ category, id }) => `${CATEGORY_LABELS[category]} (${id})`);
  return `카탈로그에 없는 부품 ${missing.length}개를 제외하고 '미장착'으로 복원했습니다 · ${rows.join(', ')}`;
}

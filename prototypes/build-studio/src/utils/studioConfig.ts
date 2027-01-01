import { CASE_IDS } from '../engine/domain/types';
import { SPINE_MODES, getCaseDefinition, getCaseFinishes } from '../engine/domain/caseRegistry';
import { isRestorablePart, resolveCaseDefaultSelection } from '../engine/domain/defaultBuildSelection';
import { CABLE_STYLES } from '../engine/assembly/cableStyles';
import { isCableDensity, resolveCableDensity } from '../engine/domain/cableDensity';
import { readCableLengths } from '../engine/domain/cableLengths';
import { detectOsAndMobile, normalizeQualityTier } from '../engine/core/gpuProfile';
import { HARDWARE_CATALOG } from '../engine/domain/hardwareCatalog';
import { PART_FINISH_ID_RE, sanitizePartFinishes } from '../engine/domain/partFinishes';
import { createTranslator, translateCategory, type Locale } from '../i18n';
import { CAMERA_PRESETS, cloneRgbConfig, DEFAULT_RGB_CONFIG, DEFAULT_STUDIO_CONFIG, STUDIO_PRESETS } from '../engine/domain/presets';
import type {
  BuildSelection,
  CableStyleId,
  CameraAngleId,
  CaseFinishId,
  CaseId,
  CustomCaseFinish,
  CustomFinishTextureId,
  FanSlotOverride,
  MountOptions,
  QualityTier,
  RgbConfig,
  RgbEffectId,
  SpineSlotMode,
  StudioConfig,
  StudioPresetId,
  HardwareCatalogItem,
  PartCategory,
} from '../engine/domain/types';
import { RGB_ZONE_IDS } from '../engine/domain/types';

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
  enableThermalSim: boolean;
  hasExplicitTier: boolean;
} {
  const params = new URLSearchParams(search);
  const caseParam = params.get('case');
  const partParam = params.get('part')?.trim() || null;
  const matchedPart = partParam
    ? catalogParts.find((p) => p.id === partParam && Boolean(p.glbUrl))
    : undefined;
  const defaultCase = matchedPart?.category === 'mobo' && matchedPart.specs.formFactor === 'ATX'
    ? 'hyte-x50' : 'lp-p8';
  const caseId = CASE_IDS.find(id => id === caseParam) ?? defaultCase;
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
  const thermalParam = params.get('thermal')?.trim().toLowerCase();
  const enableThermalSim = thermalParam === '1' || thermalParam === 'true';
  const tierParam = params.get('tier');
  // Only an omitted or empty tier leaves the choice to the hardware recommendation; unknown values get the cheapest.
  const hasExplicitTier = Boolean(tierParam?.trim());
  const qualityTier: QualityTier = hasExplicitTier
    ? normalizeQualityTier(tierParam)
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
  // Same rules as a restored build: `cableDensity` wins over the older `showPowerCables` switch.
  const lower = (name: string) => params.get(name)?.trim().toLowerCase();
  const legacyCables: Record<string, boolean | undefined> = { true: true, 1: true, false: false, 0: false };
  let cableLengthsMm: unknown;
  try {
    cableLengthsMm = JSON.parse(params.get('cableLengthsMm') ?? 'null');
  } catch { /* Ignore malformed links. */ }
  const cableConfig = sanitizeRestoredStudioConfig({
    cableLengthsMm,
    cableDensity: lower('cableDensity'),
    showPowerCables: legacyCables[lower('showPowerCables') ?? ''],
    cableStyle: lower('cableStyle'),
    cableStudy: legacyCables[lower('cableStudy') ?? ''],
  }, caseId);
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
    // New high-quality builds include the small leads. Saved builds and explicit switches keep their density.
    ...(!buildId && qualityTier === 'high' && !params.has('showPowerCables') && !params.has('cableDensity')
      ? { cableDensity: 'full' as const } : {}),
    ...cableConfig,
  };
  const paintFinish = parseCustomFinishParam(params.get('paint'));
  if (paintFinish) config.customFinish = paintFinish;
  config.partFinishes = parsePartFinishesParam(params.get('pfin'));

  const coolerParam = params.get('cooler')?.trim() || null;
  const matchedCooler = catalogParts.find(
    (p) => p.id === coolerParam && p.category === 'cooler' && Boolean(p.glbUrl)
  );
  const selection: BuildSelection = {
    ...resolveCaseDefaultSelection(caseDef, catalogParts),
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
    enableThermalSim,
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
  if (typeof v.gpuSocketId === 'string' && v.gpuSocketId.length <= 64 && GPU_SOCKET_KEY.test(v.gpuSocketId)) {
    out.gpuSocketId = v.gpuSocketId;
  }
  if (v.fanTopDirection === 'intake') out.fanTopDirection = 'intake';
  if (v.fanRearDirection === 'intake') out.fanRearDirection = 'intake';
  if (typeof v.fanRailOffsetMm === 'number' && Number.isFinite(v.fanRailOffsetMm))
    out.fanRailOffsetMm = Math.max(-30, Math.min(30, v.fanRailOffsetMm));
  const angle = v.aioHoseOrientationDeg;
  if (angle === 90 || angle === 180 || angle === 270) out.aioHoseOrientationDeg = angle;
  if (v.coolerOrientationDeg === 90) out.coolerOrientationDeg = 90;
  const fanSlots = sanitizeFanSlots(v.fanSlots);
  if (fanSlots) out.fanSlots = fanSlots;
  return out;
}

const FAN_SLOT_KEY = /^socket_fan_(top|bottom|front|rear|side)_[a-z0-9_]+$/;
const GPU_SOCKET_KEY = /^socket_gpu_[a-z0-9_]+$/;
const FORBIDDEN_KEYS = new Set(['__proto__', 'constructor', 'prototype']);

function sanitizeFanSlots(raw: unknown): Record<string, FanSlotOverride> | undefined {
  if (!raw || typeof raw !== 'object' || Array.isArray(raw)) return undefined;
  const sanitizedSlots: Record<string, FanSlotOverride> = {};
  let count = 0;
  for (const [key, val] of Object.entries(raw as Record<string, unknown>)) {
    if (key.length > 64 || FORBIDDEN_KEYS.has(key) || !FAN_SLOT_KEY.test(key)) continue;
    if (!val || typeof val !== 'object' || Array.isArray(val)) continue;
    const slot = val as Record<string, unknown>;
    const entry: FanSlotOverride = {};
    let valid = false;
    if (slot.partId === null) {
      entry.partId = null;
      valid = true;
    } else if (typeof slot.partId === 'string' && slot.partId.length >= 1 && slot.partId.length <= 80) {
      entry.partId = slot.partId;
      valid = true;
    }
    if (slot.direction === 'intake' || slot.direction === 'exhaust') {
      entry.direction = slot.direction;
      valid = true;
    }
    if (typeof slot.railOffsetMm === 'number' && Number.isFinite(slot.railOffsetMm)) {
      // Loose bound only — the real clamp is the case's rail range applied after the case loads.
      entry.railOffsetMm = Math.round(Math.max(-600, Math.min(600, slot.railOffsetMm)));
      valid = true;
    }
    if (typeof slot.finishId === 'string' && PART_FINISH_ID_RE.test(slot.finishId)) {
      entry.finishId = slot.finishId;
      valid = true;
    }
    if (valid) {
      sanitizedSlots[key] = entry;
      count++;
    }
  }
  return count > 0 ? sanitizedSlots : undefined;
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
  if (typeof raw.qualityTier === 'string') out.qualityTier = normalizeQualityTier(raw.qualityTier);
  if (raw.viewMode === 'assemble' || raw.viewMode === 'studio' || raw.viewMode === 'airflow' || raw.viewMode === 'explode') {
    out.viewMode = raw.viewMode === 'explode' ? 'explode' : 'assemble';
  }
  if (typeof raw.cableStudy === 'boolean') out.cableStudy = raw.cableStudy;
  const lengths = readCableLengths(raw.cableLengthsMm);
  if (Object.keys(lengths).length) out.cableLengthsMm = lengths;
  if (typeof raw.cableStyle === 'string' && Object.hasOwn(CABLE_STYLES, raw.cableStyle)) {
    out.cableStyle = raw.cableStyle as CableStyleId;
  }
  if (typeof raw.rtLightingEnabled === 'boolean') out.rtLightingEnabled = raw.rtLightingEnabled;
  if (typeof raw.rgbEnabled === 'boolean') out.rgbEnabled = raw.rgbEnabled;
  if (typeof raw.systemPowerOn === 'boolean') out.systemPowerOn = raw.systemPowerOn;
  const rgb = sanitizeRgbConfig(raw.rgbConfig);
  if (rgb) out.rgbConfig = rgb;
  if (typeof raw.sidePanelOpen === 'boolean') out.sidePanelOpen = raw.sidePanelOpen;
  const showPowerCables = typeof raw.showPowerCables === 'boolean' ? raw.showPowerCables : undefined;
  if (isCableDensity(raw.cableDensity)) {
    out.cableDensity = raw.cableDensity;
    out.showPowerCables = raw.cableDensity !== 'off';
  } else if (showPowerCables !== undefined) {
    // Builds saved before `cableDensity` only carry the boolean.
    out.showPowerCables = showPowerCables;
    out.cableDensity = resolveCableDensity({ showPowerCables });
  }
  const customFinish = sanitizeCustomCaseFinish(raw.customFinish);
  if (customFinish) out.customFinish = customFinish;
  if (raw.partFinishes && typeof raw.partFinishes === 'object') {
    out.partFinishes = sanitizePartFinishes(raw.partFinishes);
  }
  return out;
}

/** Compact `?pfin=` value: `category:finish` pairs joined by commas; null when every part keeps its default. */
export function serializePartFinishesParam(partFinishes?: StudioConfig['partFinishes'] | null): string | null {
  const pairs = Object.entries(sanitizePartFinishes(partFinishes))
    .filter(([, finishId]) => finishId !== 'default')
    .map(([category, finishId]) => `${category}:${finishId}`);
  return pairs.length ? pairs.join(',') : null;
}

export function parsePartFinishesParam(raw: string | null | undefined): StudioConfig['partFinishes'] {
  if (!raw) return {};
  const pairs = raw.split(',')
    .map((pair) => pair.split(':').map((x) => x.trim()))
    .filter((pair) => pair.length === 2 && pair[1] !== 'default');
  return sanitizePartFinishes(Object.fromEntries(pairs));
}

/** Mirrors the part colors into `?pfin=`. A saved build carries its own, so its link is left alone. */
export function syncPartFinishesParam(url: URL, partFinishes: StudioConfig['partFinishes']): void {
  if (url.searchParams.has('build')) return;
  const serialized = serializePartFinishesParam(partFinishes);
  if (serialized) url.searchParams.set('pfin', serialized);
  else url.searchParams.delete('pfin');
}

/** JSON for `?mountOptions=` with only the values that differ from the defaults; null when none do. */
export function serializeMountOptionsParam(mountOptions: MountOptions): string | null {
  const defaults = DEFAULT_STUDIO_CONFIG.mountOptions;
  const changed = Object.entries(sanitizeMountOptions(mountOptions))
    .filter(([key, value]) => value !== defaults[key as keyof MountOptions]);
  return changed.length ? JSON.stringify(Object.fromEntries(changed)) : null;
}

/** Mirrors the mount options into `?mountOptions=`. A saved build carries its own, so its link is left alone. */
export function syncMountOptionsParam(url: URL, mountOptions: MountOptions): void {
  if (url.searchParams.has('build')) return;
  const serialized = serializeMountOptionsParam(mountOptions);
  if (serialized) url.searchParams.set('mountOptions', serialized);
  else url.searchParams.delete('mountOptions');
}

export function syncCableParams(url: URL, config: StudioConfig): void {
  if (url.searchParams.has('build')) return;
  const params = url.searchParams;
  params.delete('showPowerCables');
  params.set('cableDensity', resolveCableDensity(config));
  params.set('cableStyle', config.cableStyle);
  params.set('cableStudy', config.cableStudy ? '1' : '0');
  const lengths = readCableLengths(config.cableLengthsMm);
  if (Object.keys(lengths).length) params.set('cableLengthsMm', JSON.stringify(lengths));
  else params.delete('cableLengthsMm');
}

const HEX6 = /^#[0-9a-f]{6}$/i;
const CUSTOM_TEXTURE_IDS: readonly CustomFinishTextureId[] =
  ['anodized', 'powder-coat', 'cerakote-matte', 'brushed-metal', 'satin-gloss'];

export function sanitizeCustomCaseFinish(raw: unknown): CustomCaseFinish | undefined {
  if (!raw || typeof raw !== 'object') return undefined;
  const v = raw as Record<string, unknown>;
  const hex = (x: unknown) => (typeof x === 'string' && HEX6.test(x.trim()) ? normalizeHex(x) : undefined);
  const primaryHex = hex(v.primaryHex);
  const secondaryHex = hex(v.secondaryHex);
  const railHex = hex(v.railHex);
  if (!primaryHex || !secondaryHex || !railHex) return undefined;
  if (typeof v.metalness !== 'number' || !Number.isFinite(v.metalness)) return undefined;
  if (typeof v.roughness !== 'number' || !Number.isFinite(v.roughness)) return undefined;
  const out: CustomCaseFinish = {
    enabled: v.enabled === true,
    primaryHex, secondaryHex, railHex,
    metalness: Math.max(0, Math.min(1, v.metalness)),
    roughness: Math.max(0.05, Math.min(0.95, v.roughness)),
  };
  if (typeof v.texturePreset === 'string' && CUSTOM_TEXTURE_IDS.includes(v.texturePreset as CustomFinishTextureId)) {
    out.texturePreset = v.texturePreset as CustomFinishTextureId;
  }
  const optional = (x: unknown, lo: number, hi: number) =>
    (typeof x === 'number' && Number.isFinite(x) ? Math.max(lo, Math.min(hi, x)) : undefined);
  // Builds saved by earlier versions can hold a stale secondary surface with the option switched off.
  if (v.twoToneEnabled !== true) return out;
  out.twoToneEnabled = true;
  const secondaryMetalness = optional(v.secondaryMetalness, 0, 1);
  const secondaryRoughness = optional(v.secondaryRoughness, 0.05, 0.95);
  if (secondaryMetalness !== undefined) out.secondaryMetalness = secondaryMetalness;
  if (secondaryRoughness !== undefined) out.secondaryRoughness = secondaryRoughness;
  if (CUSTOM_TEXTURE_IDS.includes(v.secondaryTexturePreset as CustomFinishTextureId)) {
    out.secondaryTexturePreset = v.secondaryTexturePreset as CustomFinishTextureId;
  }
  return out;
}

const TWO_TONE_MARKER = '2t';

/**
 * Compact `?paint=` value: `primary,secondary,rail,metalness,roughness[,preset]` (hex without `#`).
 * Two-tone finishes append `,2t,metalness,roughness[,preset]` for the secondary zone and keep the first preset
 * slot (possibly empty), so older links parse unchanged and older clients ignore the suffix.
 */
export function serializeCustomFinishParam(custom?: CustomCaseFinish): string | null {
  if (!custom?.enabled) return null;
  const strip = (h: string) => h.replace(/^#/, '').toLowerCase();
  const num = (n: number) => String(Math.round(n * 100) / 100);
  const parts = [strip(custom.primaryHex), strip(custom.secondaryHex), strip(custom.railHex),
    num(custom.metalness), num(custom.roughness)];
  if (custom.texturePreset || custom.twoToneEnabled) parts.push(custom.texturePreset ?? '');
  if (custom.twoToneEnabled) {
    parts.push(TWO_TONE_MARKER, num(custom.secondaryMetalness ?? custom.metalness),
      num(custom.secondaryRoughness ?? custom.roughness));
    if (custom.secondaryTexturePreset) parts.push(custom.secondaryTexturePreset);
  }
  return parts.join(',');
}

function parseCustomFinishParam(value: string | null): CustomCaseFinish | undefined {
  if (!value) return undefined;
  const [primary, secondary, rail, metal, rough, preset, marker, metal2, rough2, preset2] =
    value.split(',').map((x) => x.trim());
  if (!primary || !secondary || !rail || metal === undefined || rough === undefined) return undefined;
  if (metal === '' || rough === '') return undefined;
  return sanitizeCustomCaseFinish({
    enabled: true,
    primaryHex: `#${primary}`, secondaryHex: `#${secondary}`, railHex: `#${rail}`,
    metalness: Number(metal), roughness: Number(rough),
    texturePreset: preset,
    ...(marker === TWO_TONE_MARKER ? {
      twoToneEnabled: true,
      secondaryMetalness: metal2 ? Number(metal2) : undefined,
      secondaryRoughness: rough2 ? Number(rough2) : undefined,
      secondaryTexturePreset: preset2,
    } : {}),
  });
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

export function formatMissingParts(missing: readonly MissingRestoredPart[], locale: Locale = 'ko'): string | null {
  if (!missing.length) return null;
  const t = createTranslator(locale);
  const rows = missing.map(({ category, id }) => `${translateCategory(category, locale)} (${id})`);
  return t('notice.missingParts', { count: missing.length, rows: rows.join(', ') });
}

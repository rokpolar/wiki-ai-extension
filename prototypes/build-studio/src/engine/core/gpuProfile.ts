import type { QualityTier } from '../domain/types';

export const QUALITY_SETTINGS = {
  mobile: { dprCap: 1.25, shadowMapSize: 512, maxInteriorLights: 1, glassTransmission: false },
  standard: { dprCap: 1.5, shadowMapSize: 1024, maxInteriorLights: 2, glassTransmission: true },
  high: { dprCap: 2, shadowMapSize: 2048, maxInteriorLights: 3, glassTransmission: true },
} as const;

/** `full` = MSAA + GTAO + bloom, `bloom` = MSAA + bloom, `off` = one direct `renderer.render`. */
export type PostProcessMode = 'off' | 'bloom' | 'full';

/** Restored builds, links and embedders can carry a tier this version does not know: assume the cheapest one. */
export function normalizeQualityTier(tier: unknown): QualityTier {
  return tier === 'high' || tier === 'standard' ? tier : 'mobile';
}

/**
 * Viewport post-processing for a quality tier on this GPU. Hardware limits win over the requested tier: software
 * renderers always draw directly, and phones, tablets and Intel iGPUs never run GTAO. Unknown tiers draw directly.
 */
export function resolvePostProcessMode(
  tier: QualityTier,
  gpu: Pick<GpuOsProfile, 'isSoftwareRenderer' | 'gpuTier' | 'gpuVendor' | 'isMobileOrTablet'>,
): PostProcessMode {
  if (gpu.isSoftwareRenderer || gpu.gpuTier === 'software') return 'off';
  if (tier === 'standard') return 'bloom';
  if (tier !== 'high') return 'off';
  if (gpu.gpuTier === 'mobile' || gpu.isMobileOrTablet) return 'bloom';
  return gpu.gpuVendor === 'intel' && gpu.gpuTier === 'integrated' ? 'bloom' : 'full';
}

interface QualityHints {
  isMobileViewport?: boolean;
  hardwareConcurrency?: number;
  deviceMemoryGb?: number;
  maxTextureSize?: number;
  rendererString?: string;
}

export function detectRecommendedQualityTier(hints: QualityHints) {
  const result = (tier: QualityTier, reason: string) => ({ tier, reason, ...QUALITY_SETTINGS[tier] });
  const renderer = hints.rendererString ?? '';
  if (hints.isMobileViewport || /adreno|mali|powervr/i.test(renderer))
    return result('mobile', 'mobile');
  return result('high', 'desktop');
}

export type DetectedOs =
  | 'windows'
  | 'macos'
  | 'linux'
  | 'ios'
  | 'ipados'
  | 'android'
  | 'unknown';

export type DetectedGpuVendor =
  | 'nvidia'
  | 'amd'
  | 'apple'
  | 'intel'
  | 'software'
  | 'unknown';

export type DetectedGpuTier =
  | 'discrete'
  | 'apple-silicon'
  | 'integrated'
  | 'mobile'
  | 'software';

export interface GpuOsProfile {
  os: DetectedOs;
  gpuVendor: DetectedGpuVendor;
  gpuTier: DetectedGpuTier;
  rendererString: string;
  /** True if renderer string explicitly matches a CPU software rasterizer */
  isConfirmedSoftwareRenderer: boolean;
  /** True if failIfMajorPerformanceCaveat failed (software renderer OR browser GPU blocklist) */
  isMajorPerformanceCaveat: boolean;
  /** True if either confirmed software or major performance caveat */
  isSoftwareRenderer: boolean;
  isMobileOrTablet: boolean;
  /** Hard-block PT only on confirmed CPU software renderers or mobile/tablet devices (M8) */
  pathtraceSupported: boolean;
  /** Cap for airflow animation FPS (15fps on software CPU renderer) */
  airflowMaxFps: number;
  recommendedQualityTier: 'high' | 'standard' | 'mobile';
  /** Internal path-tracing long edge cap (1920 = native FHD on discrete; 1600 on Apple Silicon) */
  recommendedPtMaxLongEdge: number;
  /** Starting tile grid [cols, rows] tuned for OS TDR margin & GPU throughput */
  initialPtTiles: [number, number];
  /** Compact user-facing label */
  label: string;
}

const SOFTWARE_RENDERER_RE =
  /(swiftshader|llvmpipe|softpipe|microsoft basic render driver|basic render driver|\bwarp\b|apple software|software rasterizer|mesa offscreen|lavapipe)/i;

let cachedProfile: GpuOsProfile | null = null;
let cachedWithGl = false;

export function detectOsAndMobile(): { os: DetectedOs; isMobileOrTablet: boolean } {
  if (typeof navigator === 'undefined') {
    return { os: 'unknown', isMobileOrTablet: false };
  }
  const ua = navigator.userAgent || '';
  const uaData = (
    navigator as Navigator & { userAgentData?: { platform?: string; mobile?: boolean } }
  ).userAgentData;
  const platform = uaData?.platform || navigator.platform || '';
  const maxTouchPoints = navigator.maxTouchPoints ?? 0;

  // iPadOS 13+ masquerades as MacIntel in Safari
  const isIpadOs =
    /iPad/i.test(ua) ||
    ((/Mac/i.test(platform) || /Macintosh/i.test(ua)) && maxTouchPoints > 1);
  if (isIpadOs) {
    return { os: 'ipados', isMobileOrTablet: true };
  }
  if (/iPhone|iPod/i.test(ua)) {
    return { os: 'ios', isMobileOrTablet: true };
  }
  if (/Android/i.test(ua)) {
    return { os: 'android', isMobileOrTablet: true };
  }

  let os: DetectedOs = 'unknown';
  if (/Win/i.test(platform) || /Windows/i.test(ua)) {
    os = 'windows';
  } else if (/Mac/i.test(platform) || /Macintosh|Mac OS X/i.test(ua)) {
    os = 'macos';
  } else if (/Linux|X11/i.test(platform) || /Linux/i.test(ua)) {
    os = 'linux';
  }

  // Also respect Chromium UA-CH mobile hint (catches Android tablets in Desktop Mode, L5)
  const uaDataMobile = Boolean(uaData?.mobile);
  const coarsePointer =
    typeof window !== 'undefined' &&
    typeof window.matchMedia === 'function' &&
    window.matchMedia('(pointer: coarse)').matches;
  const smallCoarseViewport =
    typeof window !== 'undefined' &&
    coarsePointer &&
    (window.innerWidth <= 1024 || maxTouchPoints > 1);

  return { os, isMobileOrTablet: uaDataMobile || smallCoarseViewport };
}

/**
 * Probes whether the browser can create a hardware-accelerated WebGL context without major
 * performance caveats (the standard browser signal for SwiftShader / WARP / llvmpipe / blocklist).
 */
function probeMajorPerformanceCaveat(): boolean {
  if (typeof document === 'undefined') return false;
  const probeCanvas = document.createElement('canvas');
  probeCanvas.width = 1;
  probeCanvas.height = 1;
  try {
    const hwCtx =
      probeCanvas.getContext('webgl2', { failIfMajorPerformanceCaveat: true }) ||
      probeCanvas.getContext('webgl', { failIfMajorPerformanceCaveat: true });
    if (hwCtx) {
      hwCtx.getExtension('WEBGL_lose_context')?.loseContext();
      return false;
    }
    const fallbackCtx = probeCanvas.getContext('webgl2') || probeCanvas.getContext('webgl');
    if (fallbackCtx) {
      fallbackCtx.getExtension('WEBGL_lose_context')?.loseContext();
      return true;
    }
    return false;
  } catch {
    return false;
  } finally {
    probeCanvas.width = 0;
    probeCanvas.height = 0;
  }
}

function readRendererString(
  gl?: WebGL2RenderingContext | WebGLRenderingContext | null
): string {
  if (!gl) return '';
  try {
    const ext = gl.getExtension('WEBGL_debug_renderer_info');
    if (ext) {
      const unmasked = gl.getParameter(ext.UNMASKED_RENDERER_WEBGL);
      if (typeof unmasked === 'string' && unmasked.trim()) {
        return unmasked.trim();
      }
    }
    const base = gl.getParameter(gl.RENDERER);
    return typeof base === 'string' ? base.trim() : '';
  } catch {
    return '';
  }
}

/**
 * Detects runtime OS, GPU vendor/tier, and software CPU rasterizers once and caches the result.
 * Uses `cachedWithGl` so Firefox's masked empty renderer string never triggers repeated probing (L6).
 */
export function detectGpuOsProfile(
  gl?: WebGL2RenderingContext | WebGLRenderingContext | null
): GpuOsProfile {
  if (cachedProfile && (!gl || cachedWithGl)) {
    return cachedProfile;
  }

  const { os, isMobileOrTablet } = detectOsAndMobile();
  const rendererString = readRendererString(gl);
  const isConfirmedSoftwareRenderer =
    rendererString.length > 0 && SOFTWARE_RENDERER_RE.test(rendererString);
  const isMajorPerformanceCaveat = probeMajorPerformanceCaveat();
  const isSoftwareRenderer = isConfirmedSoftwareRenderer || isMajorPerformanceCaveat;

  const lower = rendererString.toLowerCase();

  // Order matters (H2): check Intel and AMD BEFORE Apple so Intel/AMD Macs running Chrome
  // "ANGLE Metal Renderer: Intel(R) UHD 630" or "AMD Radeon Pro 5500M" are never misclassified as Apple Silicon.
  let gpuVendor: DetectedGpuVendor = 'unknown';
  if (isConfirmedSoftwareRenderer) {
    gpuVendor = 'software';
  } else if (/(nvidia|geforce|\brtx\b|\bgtx\b|quadro|titan)/i.test(lower)) {
    gpuVendor = 'nvidia';
  } else if (/(intel|iris|uhd|\bhd\s+graphics\b|\barc\b)/i.test(lower)) {
    gpuVendor = 'intel';
  } else if (/(amd|radeon|\bati\b)/i.test(lower)) {
    gpuVendor = 'amd';
  } else if (
    (os === 'macos' || os === 'ios' || os === 'ipados') &&
    /(\bapple\b|\bm[1-9]\d?\b)/i.test(lower)
  ) {
    gpuVendor = 'apple';
  } else if (isMajorPerformanceCaveat) {
    gpuVendor = 'software';
  }

  let gpuTier: DetectedGpuTier;
  if (isSoftwareRenderer) {
    gpuTier = 'software';
  } else if (isMobileOrTablet) {
    gpuTier = 'mobile';
  } else if (gpuVendor === 'apple') {
    gpuTier = 'apple-silicon';
  } else if (gpuVendor === 'nvidia') {
    gpuTier = 'discrete';
  } else if (gpuVendor === 'amd') {
    // Exclude Ryzen integrated APU strings like "Radeon RX Vega 11" / "Radeon Vega 8" (M1)
    const isIntegratedVega = /\bvega\s*\d{1,2}\b/i.test(lower);
    const isDiscreteAmd =
      !isIntegratedVega &&
      /\brx\s*[456789]\d{2,3}\b|\bradeon\s+pro\b|\bpro\s+w[567]\d{3}\b|\bradeon\s+vii\b/i.test(
        lower
      );
    gpuTier = isDiscreteAmd ? 'discrete' : 'integrated';
  } else if (gpuVendor === 'intel') {
    const isDiscreteArc = /\barc\s+[ab]\d{3}/i.test(lower);
    gpuTier = isDiscreteArc ? 'discrete' : 'integrated';
  } else {
    gpuTier = 'integrated';
  }

  // Hard-block PT only on confirmed CPU software renderers or mobile/tablet (M8);
  // caveat-only GPU blocklist entries remain selectable with a UI warning.
  const pathtraceSupported = !isConfirmedSoftwareRenderer && !isMobileOrTablet;
  const airflowMaxFps = isSoftwareRenderer ? 15 : isMobileOrTablet ? 24 : 30;
  const device = typeof navigator === 'undefined' ? undefined : navigator as Navigator & { deviceMemory?: number };
  const recommendedQualityTier = detectRecommendedQualityTier({
    isMobileViewport: isMobileOrTablet || (typeof window !== 'undefined' && window.innerWidth <= 768),
    hardwareConcurrency: device?.hardwareConcurrency,
    deviceMemoryGb: device?.deviceMemory,
    maxTextureSize: gl?.getParameter(gl.MAX_TEXTURE_SIZE),
    // Blank desktop OS renderer strings so Windows ARM laptops (Snapdragon X Adreno) are not misclassified as mobile
    rendererString: os === 'windows' || os === 'macos' ? '' : rendererString,
  }).tier;

  const recommendedPtMaxLongEdge =
    gpuTier === 'discrete'
      ? 1920
      : gpuTier === 'apple-silicon'
        ? 1600
        : gpuTier === 'integrated' || isMajorPerformanceCaveat
          ? 1280
          : 960;

  const initialPtTiles: [number, number] =
    gpuTier === 'discrete' || gpuTier === 'apple-silicon'
      ? [4, 3]
      : os === 'windows' || isMajorPerformanceCaveat
        ? [8, 6]
        : [6, 4];

  const label = isConfirmedSoftwareRenderer
    ? 'CPU 소프트웨어 렌더러'
    : isMajorPerformanceCaveat
      ? '저성능/제한 GPU'
      : isMobileOrTablet
        ? os === 'ipados'
          ? 'iPadOS 태블릿'
          : '모바일 GPU'
        : gpuTier === 'apple-silicon'
          ? 'Apple Silicon GPU'
          : gpuVendor === 'nvidia'
            ? 'NVIDIA 외장 GPU'
            : gpuVendor === 'amd' && gpuTier === 'discrete'
              ? 'AMD 외장 GPU'
              : gpuTier === 'discrete'
                ? '외장 GPU'
                : '내장/표준 GPU';

  const profile: GpuOsProfile = {
    os,
    gpuVendor,
    gpuTier,
    rendererString,
    isConfirmedSoftwareRenderer,
    isMajorPerformanceCaveat,
    isSoftwareRenderer,
    isMobileOrTablet,
    pathtraceSupported,
    airflowMaxFps,
    recommendedQualityTier,
    recommendedPtMaxLongEdge,
    initialPtTiles,
    label,
  };

  if (gl) {
    cachedProfile = profile;
    cachedWithGl = true;
  } else if (!cachedProfile) {
    cachedProfile = profile;
  }
  return profile;
}

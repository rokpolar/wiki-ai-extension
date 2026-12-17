import { cases as seedCases } from '../../backend/data/sffwiki_seed.json';
import type { FloorMaterialStyle } from './pbrTextures';
import type {
  BuildSelection,
  CameraAngleId,
  CaseFinishId,
  FocalLengthMm,
  RgbConfig,
  StudioConfig,
  StudioPresetId,
} from './types';

export interface StudioPresetDef {
  id: StudioPresetId;
  label: string;
  description: string;
  backdropTopHex: string;
  backdropMidHex: string;
  backdropBottomHex: string;
  backdropSpotHex: string;
  floorStyle: FloorMaterialStyle;
  floorColorHex: string;
  floorRoughness: number;
  floorMetalness: number;
  envIntensity: number;
  /** Physical area softbox spread radius in meters for multi-sample snapshot penumbra */
  keySoftboxRadiusM: number;
  keyLight: {
    color: string;
    intensity: number;
    position: [number, number, number];
  };
  fillLight: {
    color: string;
    intensity: number;
    position: [number, number, number];
  };
  rimLight: {
    color: string;
    intensity: number;
    position: [number, number, number];
  };
  hemiSky: string;
  hemiGround: string;
  hemiIntensity: number;
  softboxPanels: Array<{
    color: string;
    intensity: number;
    position: [number, number, number];
    rotation: [number, number, number];
    scale: [number, number, number];
  }>;
}

export const STUDIO_PRESETS: Record<StudioPresetId, StudioPresetDef> = {
  'white-studio': {
    id: 'white-studio',
    label: '화이트 시클로라마 스튜디오',
    description: 'LP-P8 Cycles 레퍼런스 기반 스튜디오 페이퍼 스윕 + 대형 소프트박스',
    backdropTopHex: '#c6cedb',
    backdropMidHex: '#dde2ea',
    backdropBottomHex: '#ebeef3',
    backdropSpotHex: '#f7f9fc',
    floorStyle: 'studio-paper',
    floorColorHex: '#edf0f5',
    floorRoughness: 0.92,
    floorMetalness: 0.02,
    envIntensity: 1.01,
    keySoftboxRadiusM: 0.14,
    keyLight: { color: '#ffffff', intensity: 2.65, position: [-0.65, 0.88, 0.62] },
    fillLight: { color: '#eef4ff', intensity: 0.94, position: [0.72, 0.55, 0.68] },
    rimLight: { color: '#fff7ea', intensity: 1.95, position: [0.25, 0.65, -0.72] },
    hemiSky: '#f4f7fc',
    hemiGround: '#adb5c2',
    hemiIntensity: 0.23,
    softboxPanels: [
      { color: '#ffffff', intensity: 5.2, position: [-1.4, 2.0, 1.2], rotation: [0.7, -0.6, 0], scale: [2.2, 1.2, 1] },
      { color: '#eef4ff', intensity: 3.8, position: [1.6, 1.4, 1.2], rotation: [0.4, 0.8, 0], scale: [1.6, 2.2, 1] },
      { color: '#fff8ed', intensity: 4.4, position: [0.2, 1.6, -1.8], rotation: [-0.6, 0, 0], scale: [2.4, 1.0, 1] },
      { color: '#f5f8fc', intensity: 2.4, position: [0.1, 1.0, 2.2], rotation: [0.25, 0, 0], scale: [2.2, 1.2, 1] },
      { color: '#dbe3ee', intensity: 1.4, position: [0, 3.2, 0], rotation: [Math.PI / 2, 0, 0], scale: [3.2, 3.2, 1] },
    ],
  },
  'black-studio': {
    id: 'black-studio',
    label: '블랙 슬레이트 스튜디오',
    description: '다크 현무암 슬레이트 테이블 + CNC 알루미늄 엣지 림라이트',
    backdropTopHex: '#07090d',
    backdropMidHex: '#10141c',
    backdropBottomHex: '#19202c',
    backdropSpotHex: '#252f42',
    floorStyle: 'black-slate',
    floorColorHex: '#5a6270',
    floorRoughness: 0.96,
    floorMetalness: 0.05,
    envIntensity: 1.0,
    keySoftboxRadiusM: 0.11,
    keyLight: { color: '#eef4ff', intensity: 2.85, position: [-0.75, 0.88, 0.48] },
    fillLight: { color: '#9bb8e8', intensity: 0.55, position: [0.75, 0.45, 0.55] },
    rimLight: { color: '#ffebd2', intensity: 3.1, position: [0.45, 0.6, -0.78] },
    hemiSky: '#56657c',
    hemiGround: '#101318',
    hemiIntensity: 0.14,
    softboxPanels: [
      { color: '#f2f7ff', intensity: 6.0, position: [-1.6, 1.9, 1.0], rotation: [0.6, -0.7, 0], scale: [1.8, 0.8, 1] },
      { color: '#ffe8cc', intensity: 5.2, position: [1.4, 1.3, -1.6], rotation: [-0.5, 2.3, 0], scale: [1.2, 2.4, 1] },
      { color: '#8ab4f8', intensity: 2.0, position: [1.8, 0.9, 1.4], rotation: [0.2, 0.8, 0], scale: [0.8, 1.8, 1] },
      { color: '#ffffff', intensity: 2.4, position: [0, 3.0, 0.1], rotation: [Math.PI / 2, 0, 0], scale: [1.6, 2.8, 1] },
    ],
  },
  'warm-desk': {
    id: 'warm-desk',
    label: '따뜻한 월넛 원목 데스크',
    description: '오일 마감 월넛 판재 데스크 + 자연광 창가 사광',
    backdropTopHex: '#bfb5a8',
    backdropMidHex: '#d6cdc0',
    backdropBottomHex: '#e6dfd5',
    backdropSpotHex: '#fff5e6',
    floorStyle: 'walnut-desk',
    floorColorHex: '#ffffff',
    floorRoughness: 0.88,
    floorMetalness: 0.03,
    envIntensity: 1.02,
    keySoftboxRadiusM: 0.16,
    keyLight: { color: '#fff0d8', intensity: 2.95, position: [-0.8, 0.95, 0.6] },
    fillLight: { color: '#dce8ff', intensity: 0.72, position: [0.85, 0.55, 0.3] },
    rimLight: { color: '#ffdfa8', intensity: 1.5, position: [0.1, 0.5, -0.8] },
    hemiSky: '#fff6e8',
    hemiGround: '#6c4d38',
    hemiIntensity: 0.25,
    softboxPanels: [
      { color: '#fff1da', intensity: 5.6, position: [-2.0, 1.8, 1.2], rotation: [0.5, -0.8, 0], scale: [2.4, 1.8, 1] },
      { color: '#d8e7ff', intensity: 2.2, position: [1.8, 1.5, 0.6], rotation: [0.3, 1.1, 0], scale: [1.8, 1.5, 1] },
      { color: '#ffdfb8', intensity: 2.5, position: [0, 2.8, -1.2], rotation: [-0.9, 0, 0], scale: [2.6, 1.2, 1] },
    ],
  },
  'dark-gaming': {
    id: 'dark-gaming',
    label: '다크 게이밍 데스크매트',
    description: '직조 코듀라 데스크매트 + 듀얼 네온 앰비언트 라이트',
    backdropTopHex: '#06080d',
    backdropMidHex: '#0f1322',
    backdropBottomHex: '#181e33',
    backdropSpotHex: '#253254',
    floorStyle: 'woven-deskmat',
    floorColorHex: '#d5ddf0',
    floorRoughness: 0.95,
    floorMetalness: 0.06,
    envIntensity: 0.85,
    keySoftboxRadiusM: 0.13,
    keyLight: { color: '#c4dcff', intensity: 1.9, position: [-0.7, 0.85, 0.6] },
    fillLight: { color: '#38bdf8', intensity: 1.4, position: [-0.9, 0.35, -0.45] },
    rimLight: { color: '#f97316', intensity: 2.3, position: [0.8, 0.5, -0.65] },
    hemiSky: '#2e3c5c',
    hemiGround: '#0d0f18',
    hemiIntensity: 0.14,
    softboxPanels: [
      { color: '#38bdf8', intensity: 4.5, position: [-1.8, 1.2, -0.8], rotation: [0.2, -1.2, 0], scale: [1.2, 2.0, 1] },
      { color: '#fb923c', intensity: 4.2, position: [1.8, 1.3, -1.2], rotation: [-0.3, 1.8, 0], scale: [1.1, 2.0, 1] },
      { color: '#e2ecff', intensity: 3.5, position: [0, 2.9, 0.8], rotation: [1.2, 0, 0], scale: [2.2, 0.9, 1] },
    ],
  },
  'product-rim': {
    id: 'product-rim',
    label: '건축 콘크리트 광고 스튜디오',
    description: '노출 콘크리트 석재 + 고대비 제품 광고 스트립 소프트박스',
    backdropTopHex: '#10141c',
    backdropMidHex: '#1d2432',
    backdropBottomHex: '#2b3547',
    backdropSpotHex: '#3f4d66',
    floorStyle: 'architectural-concrete',
    floorColorHex: '#dce3ee',
    floorRoughness: 0.88,
    floorMetalness: 0.08,
    envIntensity: 1.18,
    keySoftboxRadiusM: 0.1,
    keyLight: { color: '#ffffff', intensity: 2.6, position: [-0.55, 0.95, 0.35] },
    fillLight: { color: '#c9d7ee', intensity: 0.65, position: [0.65, 0.35, 0.72] },
    rimLight: { color: '#ffffff', intensity: 3.7, position: [0.1, 0.75, -0.85] },
    hemiSky: '#8fa1bd',
    hemiGround: '#1a1f28',
    hemiIntensity: 0.16,
    softboxPanels: [
      { color: '#ffffff', intensity: 7.0, position: [0, 2.8, -0.9], rotation: [1.1, 0, 0], scale: [3.0, 0.7, 1] },
      { color: '#e6efff', intensity: 4.5, position: [-1.9, 1.3, 0.4], rotation: [0.2, -1.2, 0], scale: [0.7, 2.6, 1] },
      { color: '#fff3e0', intensity: 4.5, position: [1.9, 1.3, 0.4], rotation: [0.2, 1.2, 0], scale: [0.7, 2.6, 1] },
    ],
  },
};

export interface CaseFinishDef {
  id: CaseFinishId;
  label: string;
  swatchHex: string;
  albedoHex: string;
  metalness: number;
  roughness: number;
  railHex: string;
  /** Secondary body color (T1 'Carbon' panels). Mono finishes use a close tonal variant. */
  secondaryHex: string;
  isTwoTone?: boolean;
}

export const CASE_FINISHES: Record<string, CaseFinishDef> = {
  ...Object.fromEntries(seedCases.flatMap(c => c.finishes.map(f => [c.id + '/' + f.id, f]))),
  obsidian: {
    id: 'obsidian',
    label: '6061 Obsidian',
    swatchHex: '#252932',
    albedoHex: '#2a2f38',
    metalness: 0.76,
    roughness: 0.31,
    railHex: '#3f4550',
    secondaryHex: '#20242b',
  },
  silver: {
    id: 'silver',
    label: 'Anodized Silver',
    swatchHex: '#c9cfd8',
    albedoHex: '#cfd5de',
    metalness: 0.84,
    roughness: 0.26,
    railHex: '#a5adb8',
    secondaryHex: '#b9c0ca',
  },
  titanium: {
    id: 'titanium',
    label: 'Raw Titanium',
    swatchHex: '#7d828c',
    albedoHex: '#828791',
    metalness: 0.82,
    roughness: 0.29,
    railHex: '#595f6a',
    secondaryHex: '#6f747e',
  },
  'e-white': {
    id: 'e-white',
    label: 'E-White',
    swatchHex: '#eceef2',
    albedoHex: '#e7eaef',
    metalness: 0.14,
    roughness: 0.36,
    railHex: '#b7bec8',
    secondaryHex: '#d7dce3',
  },
  'champagne-dark': {
    id: 'champagne-dark',
    label: 'Gunmetal Bronze',
    swatchHex: '#4f4945',
    albedoHex: '#524b46',
    metalness: 0.8,
    roughness: 0.3,
    railHex: '#3b3735',
    secondaryHex: '#443f3b',
  },
  'two-tone': {
    id: 'two-tone',
    label: 'Frost × Carbon Two-Tone',
    swatchHex: '#dfe4eb',
    albedoHex: '#dfe4eb',
    secondaryHex: '#242931',
    metalness: 0.78,
    roughness: 0.3,
    railHex: '#373d47',
    isTwoTone: true,
  },
};

export interface CameraPresetDef {
  id: CameraAngleId;
  label: string;
  direction: [number, number, number];
  baseDistance: number;
  target: [number, number, number];
}

export const CAMERA_PRESETS: Record<CameraAngleId, CameraPresetDef> = {
  hero: {
    id: 'hero',
    label: '대표 쿼터뷰',
    direction: [-0.74, 0.62, 0.76],
    baseDistance: 1.06,
    target: [0, 0.115, 0],
  },
  front: {
    id: 'front',
    label: '전면',
    direction: [0, 0.16, 1],
    baseDistance: 0.88,
    target: [0, 0.12, 0],
  },
  'side-window': {
    id: 'side-window',
    label: '창/GPU 측면',
    direction: [-1, 0.12, 0.08],
    baseDistance: 0.9,
    target: [0, 0.12, 0],
  },
  'side-mobo': {
    id: 'side-mobo',
    label: '보드 측면',
    direction: [1, 0.14, 0.1],
    baseDistance: 0.9,
    target: [0, 0.12, 0],
  },
  rear: {
    id: 'rear',
    label: '후면',
    direction: [0.68, 0.48, -0.78],
    baseDistance: 0.94,
    target: [0, 0.115, 0],
  },
  'top-iso': {
    id: 'top-iso',
    label: '상단 아이소',
    direction: [-0.62, 0.92, 0.62],
    baseDistance: 1.0,
    target: [0, 0.11, 0],
  },
  interior: {
    id: 'interior',
    label: '내부 클로즈업',
    direction: [-0.94, 0.2, 0.24],
    baseDistance: 0.66,
    target: [0.005, 0.125, -0.01],
  },
};

export const DEFAULT_BUILD_SELECTION: BuildSelection = {
  mobo: 'rog-b850i',
  ram: 'trident-z5-rgb',
  gpu: 'rtx-5090-fe',
  psu: 'sf1000',
  cooler: 'pa120-mini',
  fan_top: 'nf-a12x25-brown',
  // No real rear-fan GLB is published yet → keep the slot empty ("미장착").
  fan_rear: null,
};

/** Full-frame 35mm sensor height = 24mm */
export function focalLengthToVerticalFovDeg(focalLengthMm: FocalLengthMm): number {
  const safeFocal = Number.isFinite(focalLengthMm) && focalLengthMm > 0 ? Math.max(12, focalLengthMm) : 50;
  return (2 * Math.atan(24 / (2 * safeFocal)) * 180) / Math.PI;
}

/**
 * Approximate Kelvin (3200K–7500K) to RGB tint multiplier (5500K = neutral white)
 */
export function kelvinToTintRgb(kelvin: number): [number, number, number] {
  const safeK = Number.isFinite(kelvin) ? kelvin : 5500;
  const k = Math.max(3200, Math.min(7500, safeK));
  const t = (k - 5500) / 2000;
  if (t < 0) {
    const w = Math.min(1, -t);
    return [1, 1 - 0.14 * w, 1 - 0.3 * w];
  }
  const c = Math.min(1, t);
  return [1 - 0.16 * c, 1 - 0.05 * c, 1];
}

export function cloneRgbConfig(rgb: RgbConfig = DEFAULT_RGB_CONFIG): RgbConfig {
  return {
    mode: rgb.mode,
    effect: rgb.effect,
    syncColor: rgb.syncColor,
    brightness: rgb.brightness,
    zones: {
      case_exterior: { ...rgb.zones.case_exterior },
      case_interior: { ...rgb.zones.case_interior },
      ram: { ...rgb.zones.ram },
      cooler: { ...rgb.zones.cooler },
      gpu: { ...rgb.zones.gpu },
      fans: { ...rgb.zones.fans },
    },
  };
}

export const DEFAULT_RGB_CONFIG: RgbConfig = {
  mode: 'sync',
  effect: 'static',
  syncColor: '#7ee7ff',
  brightness: 1,
  zones: {
    case_exterior: { enabled: true, color: '#7ee7ff' },
    case_interior: { enabled: true, color: '#9ad7ff' },
    ram: { enabled: true, color: '#c4b5fd' },
    cooler: { enabled: true, color: '#7ee7ff' },
    gpu: { enabled: true, color: '#fb7185' },
    fans: { enabled: true, color: '#34d399' },
  },
};

export const DEFAULT_STUDIO_CONFIG: StudioConfig = {
  mountOptions: {
    psuPosition: 'front', psuFlip: false, gpuMountMode: 'horizontal',
    fanTopDirection: 'exhaust', fanRearDirection: 'exhaust', fanRailOffsetMm: 0,
    aioHoseOrientationDeg: 0, coolerOrientationDeg: 0,
  },
  preset: 'white-studio',
  caseFinish: 'obsidian',
  exposure: 1.02,
  colorTempK: 5500,
  focalLengthMm: 50,
  shadowsEnabled: true,
  rgbEnabled: true,
  rtLightingEnabled: true,
  systemPowerOn: false,
  rgbConfig: DEFAULT_RGB_CONFIG,
  sidePanelOpen: false,
  caseOpacity: 1.0,
  explodeAmount: 0,
  qualityTier: 'high',
  viewMode: 'studio',
  cameraLocked: false,
  showMatePoints: false,
  showPowerCables: true,
  cableStyle: 'carbon-black',
  caseId: 'lp-p8',
  spineSlotMode: 3.0,
  partFinishes: {},
};

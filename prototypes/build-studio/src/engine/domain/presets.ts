import { cases as seedCases } from '../../../backend/data/sffwiki_seed.json';
import type { FloorMaterialStyle } from '../rendering/pbrTextures';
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
  'daylight-desk': {
    id: 'daylight-desk',
    label: '자연광 우드 데스크',
    description: '좌측 창가 자연광 + 내추럴 오크 데스크 + 미니멀 워크스테이션',
    backdropTopHex: '#c2c7c4',
    backdropMidHex: '#cfd3d0',
    backdropBottomHex: '#dadcd8',
    backdropSpotHex: '#eaedea',
    floorStyle: 'linen-wallpaper',
    floorColorHex: '#e2e5e1',
    floorRoughness: 0.94,
    floorMetalness: 0.01,
    envIntensity: 0.9,
    keySoftboxRadiusM: 0.22,
    keyLight: { color: '#f7f9fc', intensity: 3.15, position: [-1.28, 0.86, 0.46] },
    fillLight: { color: '#eaeef2', intensity: 0.68, position: [0.95, 0.56, 0.88] },
    rimLight: { color: '#f4f0e8', intensity: 0.72, position: [-0.35, 0.82, -0.68] },
    hemiSky: '#e8edf2',
    hemiGround: '#826d54',
    hemiIntensity: 0.35,
    softboxPanels: [
      { color: '#f4f8ff', intensity: 5.6, position: [-2.2, 1.35, 0.55], rotation: [0.35, -1.15, 0], scale: [2.4, 2.2, 1] },
      { color: '#e4e8ec', intensity: 2.2, position: [2.0, 1.2, 0.7], rotation: [0.2, 1.15, 0], scale: [2.0, 1.8, 1] },
      { color: '#eef1f5', intensity: 2.6, position: [0, 2.9, 0.1], rotation: [Math.PI / 2, 0, 0], scale: [2.8, 2.4, 1] },
      { color: '#c8ae8c', intensity: 1.1, position: [0, -1.6, 0.2], rotation: [-Math.PI / 2, 0, 0], scale: [2.2, 1.6, 1] },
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
    label: '쿼터뷰',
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
    label: '측면',
    direction: [-1, 0.12, 0.08],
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
    label: '상단',
    direction: [-0.62, 0.92, 0.62],
    baseDistance: 1.0,
    target: [0, 0.11, 0],
  },
  interior: {
    id: 'interior',
    label: '내부',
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
  rgbEnabled: true,
  rtLightingEnabled: true,
  systemPowerOn: false,
  rgbConfig: DEFAULT_RGB_CONFIG,
  sidePanelOpen: false,
  caseOpacity: 1.0,
  explodeAmount: 0,
  qualityTier: 'high',
  viewMode: 'studio',
  showPowerCables: true,
  cableDensity: 'essential',
  cableStyle: 'carbon-black',
  cableStudy: import.meta.env.VITE_CABLE_STUDY === '1',
  cableLengthsMm: {},
  caseId: 'lp-p8',
  spineSlotMode: 3.0,
  partFinishes: {},
};

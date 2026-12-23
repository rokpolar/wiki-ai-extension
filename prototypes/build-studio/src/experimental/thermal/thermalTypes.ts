import type { AirflowConfig, BuildSelection, CaseId, FanZoneId, SocketId } from '../../engine/domain/types';
import { getCatalogItem } from '../../engine/domain/hardwareCatalog';
import type { ResolvedFanMount } from '../../engine/simulation/airflowAnalyzer';

export type ThermalSolverMode = 'zone' | 'voxel';
export type VoxelGridPreset = 16 | 24 | 32;
export type ThermalLoadPresetId = 'idle' | 'gaming' | 'full' | 'custom';
export type ThermalSliceAxis = 'none' | 'x' | 'y' | 'z';
export type ThermalZoneId = 'gpu' | 'cpu' | 'exhaust' | 'psu';
export type Vec3 = [number, number, number];

export interface ThermalSimulationConfig {
  enabled: boolean;
  mode: ThermalSolverMode;
  voxelResolution: VoxelGridPreset;
  loadPreset: ThermalLoadPresetId;
  cpuPowerW: number;
  gpuPowerW: number;
  psuEfficiency: number;
  ambientC: number;
  fanRpm: number;
  timeScale: 1 | 10 | 30 | 60;
  running: boolean;
  showHeatmap: boolean;
  heatmapOpacity: number;
  heatmapThreshold: number;
  sliceAxis: ThermalSliceAxis;
  slicePosition: number;
}

/** Air temperature rises above ambient. Powers are interval means ending at timeSec. */
export interface ThermalTimePoint {
  timeSec: number;
  heatGeneratedW: number;
  heatExhaustedW: number;
  heatPassiveLossW: number;
  heatRetainedW: number;
  storedHeatKj: number;
  avgDeltaC: number;
  peakDeltaC: number;
  exhaustEfficiencyPct: number;
  steadyStatePct: number;
}
export interface ThermalZoneReading {
  id: ThermalZoneId;
  deltaC: number;
  heatLoadW: number;
  airExchangeCfm: number;
}
export interface ThermalHotspot {
  positionNormalized: Vec3;
  worldPosition: Vec3;
  deltaC: number;
  zone: ThermalZoneId;
}
export interface ThermalSimulationSnapshot {
  mode: ThermalSolverMode;
  voxelGridDims: Vec3 | null;
  elapsedSec: number;
  running: boolean;
  current: ThermalTimePoint;
  history: ThermalTimePoint[];
  zones: ThermalZoneReading[];
  hotspots: ThermalHotspot[];
  steadyEstimateDeltaC: number;
  steadyEstimateTimeSec: number;
  lastStepMs: number;
  configHash: string;
}
export interface ThermalBaselineSnapshot {
  label: string;
  caseId: CaseId;
  mode: ThermalSolverMode;
  fanRpm: number;
  cpuPowerW: number;
  gpuPowerW: number;
  intakeCfm: number;
  exhaustCfm: number;
  finalAvgDeltaC: number;
  finalPeakDeltaC: number;
  finalExhaustEfficiencyPct: number;
  storedHeatKj: number;
  history: ThermalTimePoint[];
}

/** World coordinates in metres. Normal points outwards, cfm is rated at airflow.fanRpm. */
export interface ThermalFanBoundary {
  socketId: SocketId;
  zone: FanZoneId;
  position: Vec3;
  normal: Vec3;
  direction: 'intake' | 'exhaust';
  cfm: number;
  diameterM: number;
}
export interface ThermalObstacleBox {
  id: string;
  category: string;
  min: Vec3;
  max: Vec3;
  /** Zero blocks flow, one is free air. */
  porosity: number;
}
export interface ThermalHeatSourceBox {
  id: string;
  zone: ThermalZoneId;
  min: Vec3;
  max: Vec3;
  /** Relative share among sources in this zone. */
  weight: number;
}
export interface ThermalSceneGeometryInput {
  caseId: CaseId;
  boundsMin: Vec3;
  boundsMax: Vec3;
  selection: BuildSelection;
  airflow: AirflowConfig;
  resolvedFans?: readonly ResolvedFanMount[];
  fanSockets: ThermalFanBoundary[];
  obstacles: ThermalObstacleBox[];
  heatSources: ThermalHeatSourceBox[];
  sidePanelOpen: boolean;
  detachedPanelCount: number;
  spineDeltaX: number;
}

/** Live x-fastest field. Re-upload when version changes. */
export interface VoxelFieldVolume {
  nx: number;
  ny: number;
  nz: number;
  boundsMin: Vec3;
  boundsMax: Vec3;
  deltaT: Float32Array;
  solidMask: Uint8Array;
  maxScaleDeltaC: number;
  version: number;
}

export const THERMAL_MAX_SIM_SEC = 900;
export const DEFAULT_THERMAL_CONFIG: ThermalSimulationConfig = {
  enabled: false,
  mode: 'zone',
  voxelResolution: 24,
  loadPreset: 'gaming',
  cpuPowerW: 95,
  gpuPowerW: 320,
  psuEfficiency: 0.9,
  ambientC: 25,
  fanRpm: 1200,
  timeScale: 30,
  running: false,
  showHeatmap: true,
  heatmapOpacity: 0.62,
  heatmapThreshold: 0.12,
  sliceAxis: 'none',
  slicePosition: 0.5,
};

/** Custom starts from gaming defaults until the caller supplies edited wattages. */
export function resolveThermalLoadPreset(preset: ThermalLoadPresetId, selection: BuildSelection) {
  const tdp = selection.gpu ? (getCatalogItem(selection.gpu)?.tdpW ?? 250) : 0;
  if (preset === 'idle') return { cpuPowerW: 25, gpuPowerW: Math.round(tdp * 0.08) };
  if (preset === 'full') return { cpuPowerW: 170, gpuPowerW: tdp };
  return { cpuPowerW: 95, gpuPowerW: Math.round(tdp * 0.78) };
}

/** Playback and display controls do not invalidate the physical model. */
export function computeThermalConfigHash(c: ThermalSimulationConfig, g: ThermalSceneGeometryInput) {
  const key = JSON.stringify([
    c.mode,
    c.voxelResolution,
    c.cpuPowerW,
    c.gpuPowerW,
    c.psuEfficiency,
    c.ambientC,
    c.fanRpm,
    {
      ...g,
      airflow: {
        top: g.airflow.top,
        rear: g.airflow.rear,
        fanRpm: g.airflow.fanRpm,
      },
    },
  ]);
  let hash = 2166136261;
  for (let i = 0; i < key.length; i++) hash = Math.imul(hash ^ key.charCodeAt(i), 16777619);
  return (hash >>> 0).toString(36);
}

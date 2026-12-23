import { lazy, useEffect, useMemo, useState, type MutableRefObject } from 'react';
import type { BuildSelection, QualityTier } from '../../engine/domain/types';
import type { AirflowAnalysis } from '../../engine/simulation/airflowAnalyzer';
import type { StudioEngine } from '../../engine/StudioEngine';
import {
  DEFAULT_THERMAL_CONFIG,
  resolveThermalLoadPreset,
  type ThermalBaselineSnapshot,
  type ThermalSimulationSnapshot,
} from './thermalTypes';

/** Lazily loaded experimental thermal HUD (excluded from the default Build Studio bundle). */
export const LazyThermalSimulationPanel = lazy(() =>
  import('./ThermalSimulationPanel').then((m) => ({ default: m.ThermalSimulationPanel })),
);

export interface UseThermalExperimentOptions {
  featureEnabled: boolean;
  engineRef: MutableRefObject<StudioEngine | null>;
  selection: BuildSelection;
  qualityTier: QualityTier;
  blocked: boolean;
  onBeforeOpen?: () => void;
}

/**
 * Self-contained React state & engine bridge for the `?thermal=1` experimental simulation.
 * When `featureEnabled` is false, this hook performs no engine calls and loads zero lazy chunks.
 */
export function useThermalExperiment({
  featureEnabled,
  engineRef,
  selection,
  qualityTier,
  blocked,
  onBeforeOpen,
}: UseThermalExperimentOptions) {
  const [config, setConfig] = useState(DEFAULT_THERMAL_CONFIG);
  const [snapshot, setSnapshot] = useState<ThermalSimulationSnapshot | null>(null);
  const [airflowAnalysis, setAirflowAnalysis] = useState<AirflowAnalysis | null>(null);
  const [baseline, setBaseline] = useState<ThermalBaselineSnapshot | null>(null);

  const disabled = !featureEnabled || blocked;
  const effectiveConfig = useMemo(
    () => ({
      ...config,
      ...(config.loadPreset === 'custom' ? {} : resolveThermalLoadPreset(config.loadPreset, selection)),
      enabled: config.enabled && !disabled,
    }),
    [config, disabled, selection],
  );

  useEffect(() => {
    if (!featureEnabled) return;
    engineRef.current?.setThermalConfig?.(effectiveConfig);
  }, [featureEnabled, engineRef, effectiveConfig]);

  const fanRpm = featureEnabled && config.enabled ? config.fanRpm : 1200;

  const toggle = featureEnabled
    ? () => {
        if (!config.enabled) onBeforeOpen?.();
        setConfig((prev) => ({
          ...prev,
          enabled: !prev.enabled,
          voxelResolution: !prev.enabled && qualityTier === 'mobile' ? 16 : prev.voxelResolution,
        }));
      }
    : undefined;

  return {
    featureEnabled,
    open: effectiveConfig.enabled,
    disabled,
    fanRpm,
    config: effectiveConfig,
    snapshot,
    setSnapshot,
    airflowAnalysis,
    setAirflowAnalysis,
    baseline,
    setBaseline,
    setConfig,
    toggle,
    close: () => setConfig((prev) => ({ ...prev, enabled: false })),
    reset: () => engineRef.current?.resetThermalSimulation?.(),
    seek: (sec: number) => engineRef.current?.seekThermalSimulation?.(sec),
    jumpSteady: () => engineRef.current?.jumpThermalToSteadyState?.(),
  };
}

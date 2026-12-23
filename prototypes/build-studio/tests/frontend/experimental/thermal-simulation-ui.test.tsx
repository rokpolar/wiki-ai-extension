// @vitest-environment jsdom
import { act, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { ThermalSimulationPanel } from '../../../src/experimental/thermal/ThermalSimulationPanel';
import { thermalEn, thermalKo, type ThermalI18nKey } from '../../../src/experimental/thermal/thermalI18n';
import { CameraBar } from '../../../src/components/studio/CameraBar';
import { I18nProvider } from '../../../src/i18n';
import { parseInitialStateFromUrl } from '../../../src/utils/studioConfig';
import { CASE_REGISTRY } from '../../../src/engine/domain/caseRegistry';
import { analyzeAirflow } from '../../../src/engine/simulation/airflowAnalyzer';
import {
  DEFAULT_THERMAL_CONFIG, resolveThermalLoadPreset,
  type ThermalBaselineSnapshot, type ThermalSimulationSnapshot,
} from '../../../src/experimental/thermal/thermalTypes';

const selection = { ...CASE_REGISTRY['lp-p8'].defaultSelection, gpu: 'rtx-5090-fe' };
const analysis = analyzeAirflow(selection, {
  top: 'exhaust', rear: 'exhaust', fanRpm: 1200, showParticles: false, showArrows: false,
}, 'lp-p8', []);
const point = {
  timeSec: 0, heatGeneratedW: 420, heatExhaustedW: 240, heatPassiveLossW: 10,
  heatRetainedW: 170, storedHeatKj: 3, avgDeltaC: 6, peakDeltaC: 10,
  exhaustEfficiencyPct: 57, steadyStatePct: 50,
};
const initial: ThermalSimulationSnapshot = {
  mode: 'zone', voxelGridDims: null, elapsedSec: 0, running: false, current: point,
  history: [point], zones: [{ id: 'gpu', deltaC: 8, heatLoadW: 320, airExchangeCfm: 40 }],
  hotspots: [], steadyEstimateDeltaC: 9, steadyEstimateTimeSec: 200, lastStepMs: 1.8, configHash: 'a',
};
const change = vi.fn(), reset = vi.fn(), seek = vi.fn(), jump = vi.fn(), particles = vi.fn(), close = vi.fn();
let host: HTMLDivElement;
let root: ReturnType<typeof createRoot>;

function Harness({ snapshot }: { snapshot: ThermalSimulationSnapshot }) {
  const [config, setConfig] = useState({ ...DEFAULT_THERMAL_CONFIG, enabled: true });
  const [baseline, setBaseline] = useState<ThermalBaselineSnapshot | null>(null);
  return <ThermalSimulationPanel config={config} caseId="lp-p8" selection={selection}
    snapshot={snapshot} baseline={baseline} onBaselineChange={setBaseline}
    airflowAnalysis={analysis} showParticles={false} onParticlesChange={particles}
    onReset={reset} onSeek={seek} onSteadyState={jump} onClose={close}
    onChangeConfig={next => { change(next); setConfig(next); }} />;
}
function render(locale: 'ko' | 'en' = 'en', snapshot = initial) {
  act(() => root.render(<I18nProvider key={locale} initialLocale={locale} syncUrl={false}>
    <Harness snapshot={snapshot} />
  </I18nProvider>));
}
function click(name: string) {
  const button = Array.from(host.querySelectorAll('button')).find(b =>
    (b.getAttribute('aria-label') ?? b.textContent?.trim()) === name);
  expect(button, name).toBeDefined();
  act(() => button!.click());
}
function slide(name: string, value: number) {
  const input = host.querySelector<HTMLInputElement>(`input[aria-label="${name}"]`)!;
  act(() => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(input, String(value));
    input.dispatchEvent(new Event('input', { bubbles: true }));
  });
}
function changed(patch: object) {
  expect(change).toHaveBeenLastCalledWith(expect.objectContaining(patch));
}
beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
  host = document.createElement('div');
  document.body.append(host);
  root = createRoot(host);
  render();
});
afterEach(() => {
  act(() => root.unmount());
  host.remove();
  localStorage.clear();
  vi.clearAllMocks();
  vi.unstubAllGlobals();
});

it('localizes analyzer output, collapses, expands and closes', () => {
  expect(analysis.diagnostics.length).toBeGreaterThan(0);
  expect(host.textContent).toContain('Thermal Simulation');
  expect(host.innerHTML).not.toMatch(/[가-힣]/);
  expect(host.textContent).toContain('CFM');
  click('Minimize');
  expect(host.querySelector('header')?.textContent).toContain('+6.0°C');
  click('Expand');
  click('Close');
  expect(close).toHaveBeenCalledOnce();
  render('ko');
  expect(host.textContent).toContain('열 시뮬레이션');
  expect(host.textContent).toContain('기준 스냅샷 고정');
});

it('switches solvers and all grid presets', () => {
  click('3D Voxel Mini-CFD');
  changed({ mode: 'voxel' });
  render('en', { ...initial, mode: 'voxel', voxelGridDims: [14, 24, 19] });
  expect(host.textContent).toContain('14×24×19 / 1.8 ms');
  for (const voxelResolution of [16, 24, 32]) {
    click(voxelResolution + '³');
    changed({ voxelResolution });
  }
  click('Zone Heat Balance');
  changed({ mode: 'zone' });
  expect(host.textContent).not.toContain('32³');
});

it('resolves GPU presets and retains manual wattages across RPM changes', () => {
  for (const [label, loadPreset] of [['Idle', 'idle'], ['Gaming', 'gaming'], ['Full Load', 'full']] as const) {
    click(label);
    changed({ loadPreset, ...resolveThermalLoadPreset(loadPreset, selection) });
  }
  slide('CPU (W)', 140);
  changed({ loadPreset: 'custom', cpuPowerW: 140 });
  slide('GPU (W)', 400);
  changed({ loadPreset: 'custom', gpuPowerW: 400 });
  slide('Fan RPM', 1850);
  changed({ cpuPowerW: 140, gpuPowerW: 400, fanRpm: 1850 });
});

it('plays, pauses, resets, jumps, adjusts speed and seeks', () => {
  click('Play');
  changed({ running: true });
  click('Pause');
  changed({ running: false });
  click('Reset');
  click('Steady State');
  expect(reset).toHaveBeenCalledOnce();
  expect(jump).toHaveBeenCalledOnce();
  for (const timeScale of [1, 10, 30, 60]) {
    click(timeScale + 'x');
    changed({ timeScale });
  }
  slide('Timeline', 125);
  expect(seek).toHaveBeenCalledWith(125);
  render('en', { ...initial, elapsedSec: 125 });
  expect(host.textContent).toContain('02:05 / 15:00');
});

it('plots a single sample, overlays a pinned run and clears its deltas', () => {
  expect(host.querySelector('svg[role=img] polygon')).toBeTruthy();
  expect(host.querySelectorAll('svg[role=img] circle')).toHaveLength(2);
  expect(host.innerHTML).not.toMatch(/NaN|Infinity/);
  click('Pin Baseline');
  click('Temp Rise (ΔT °C)');
  const current = { ...point, timeSec: 10, avgDeltaC: 3.6, exhaustEfficiencyPct: 60 };
  render('en', { ...initial, current, history: [point, current], elapsedSec: 10 });
  expect(host.querySelector('svg[role=img] polygon')).toBeNull();
  expect(host.querySelectorAll('svg[role=img] polyline')).toHaveLength(3);
  expect(host.querySelector('svg[role=img] polyline[stroke-dasharray]')?.getAttribute('points')?.split(' ')).toHaveLength(1);
  expect(host.querySelector('.ts-metrics .ok')?.textContent).toBe('-2.4°C');
  expect(host.textContent).toContain('Exhaust +3.0 pp');
  click('Clear');
  expect(host.querySelectorAll('svg[role=img] polyline')).toHaveLength(2);
  expect(host.textContent).not.toContain('-2.4°C');
  click('Heat Balance (W)');
  expect(host.querySelector('svg[role=img] polygon')).toBeTruthy();
});

it('controls streamlines, heatmap opacity and normalized slice positions', () => {
  click('Streamlines');
  expect(particles).toHaveBeenCalledWith(true);
  click('3D Heatmap');
  changed({ showHeatmap: false });
  expect(host.textContent).not.toContain('Opacity');
  click('3D Heatmap');
  slide('Opacity', 35);
  changed({ heatmapOpacity: 0.35 });
  for (const axis of ['X', 'Y', 'Z']) {
    click(axis);
    changed({ sliceAxis: axis.toLowerCase() });
  }
  slide('Slice Position', 73);
  changed({ slicePosition: 0.73 });
  click('Off');
  changed({ sliceAxis: 'none' });
});

it('shows the optional thermal camera toggle with pressed and disabled states', () => {
  const toggle = vi.fn();
  function camera(open: boolean) {
    act(() => root.render(<I18nProvider initialLocale="en" syncUrl={false}>
      <CameraBar socketMarkersOpen={false} socketToggleDisabled={false} onCameraAngle={vi.fn()}
        onToggleSocketMarkers={vi.fn()} thermalOpen={open} thermalToggleDisabled={open} onToggleThermal={toggle} />
    </I18nProvider>));
    return host.querySelector<HTMLButtonElement>('.thermal-toggle-btn')!;
  }
  expect(camera(false).getAttribute('aria-pressed')).toBe('false');
  click('Thermal');
  expect(toggle).toHaveBeenCalledOnce();
  const button = camera(true);
  expect(button.getAttribute('aria-pressed')).toBe('true');
  expect(button.disabled).toBe(true);
});

it('gates thermal UI behind the ?thermal=1 URL flag and hides the CameraBar button by default', () => {
  expect(parseInitialStateFromUrl('?case=formd-t1', () => false).enableThermalSim).toBe(false);
  expect(parseInitialStateFromUrl('?case=formd-t1&thermal=0', () => false).enableThermalSim).toBe(false);
  expect(parseInitialStateFromUrl('?case=formd-t1&thermal=1', () => false).enableThermalSim).toBe(true);
  expect(parseInitialStateFromUrl('?thermal=true', () => false).enableThermalSim).toBe(true);

  act(() => root.render(<I18nProvider initialLocale="en" syncUrl={false}>
    <CameraBar socketMarkersOpen={false} socketToggleDisabled={false} onCameraAngle={vi.fn()}
      onToggleSocketMarkers={vi.fn()} />
  </I18nProvider>));
  expect(host.querySelector('.thermal-toggle-btn')).toBeNull();
});

it('keeps 1:1 ko/en key and placeholder parity inside experimental thermalI18n', () => {
  const koKeys = Object.keys(thermalKo).sort() as ThermalI18nKey[];
  const enKeys = Object.keys(thermalEn).sort() as ThermalI18nKey[];
  expect(enKeys).toEqual(koKeys);
  const placeholders = (text: string) => Array.from(text.matchAll(/\{([a-zA-Z0-9_]+)\}/g), (m) => m[1]).sort();
  for (const key of koKeys) {
    expect(thermalKo[key].trim().length).toBeGreaterThan(0);
    expect(thermalEn[key].trim().length).toBeGreaterThan(0);
    expect(placeholders(thermalEn[key])).toEqual(placeholders(thermalKo[key]));
  }
});

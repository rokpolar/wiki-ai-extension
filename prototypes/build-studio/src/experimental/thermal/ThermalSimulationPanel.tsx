import { useState } from 'react';
import { ChevronDown, ChevronUp, Flame, Pause, Pin, Play, RotateCcw, X } from 'lucide-react';
import './thermal-sim.css';
import type { BuildSelection, CaseId } from '../../engine/domain/types';
import type { AirflowAnalysis } from '../../engine/simulation/airflowAnalyzer';
import {
  resolveThermalLoadPreset, THERMAL_MAX_SIM_SEC,
  type ThermalBaselineSnapshot, type ThermalSimulationConfig,
  type ThermalSimulationSnapshot, type ThermalTimePoint,
} from './thermalTypes';
import { thermalKo, useThermalI18n } from './thermalI18n';

export interface ThermalSimulationPanelProps {
  caseId: CaseId;
  selection: BuildSelection;
  config: ThermalSimulationConfig;
  snapshot: ThermalSimulationSnapshot | null;
  baseline: ThermalBaselineSnapshot | null;
  airflowAnalysis: AirflowAnalysis | null;
  showParticles: boolean;
  onParticlesChange: (visible: boolean) => void;
  onChangeConfig: (config: ThermalSimulationConfig) => void;
  onBaselineChange: (baseline: ThermalBaselineSnapshot | null) => void;
  onReset: () => void;
  onSeek: (sec: number) => void;
  onSteadyState: () => void;
  onClose: () => void;
}

function clock(sec: number) {
  return [sec / 60, sec % 60].map(n => String(Math.floor(n)).padStart(2, '0')).join(':');
}

function signed(value: number) {
  return (value > 0 ? '+' : '') + value.toFixed(1);
}

function ThermalChart({ history, baseline }: {
  history: ThermalTimePoint[];
  baseline: ThermalBaselineSnapshot | null;
}) {
  const { t } = useThermalI18n();
  const [rise, setRise] = useState(false);
  const series = rise ? [
    { data: history, key: 'avgDeltaC', color: '#ff914d', label: t('thermal.avg'), dashed: false },
    { data: history, key: 'peakDeltaC', color: '#ff5675', label: t('thermal.peak'), dashed: false },
    ...(baseline ? [{ data: baseline.history, key: 'avgDeltaC' as const, color: '#91bfd6',
      label: t('thermal.baseline'), dashed: true }] : []),
  ] as const : [
    { data: history, key: 'heatGeneratedW', color: '#ffc060', label: t('thermal.generated'), dashed: true },
    { data: history, key: 'heatExhaustedW', color: '#52d6f5', label: t('thermal.exhaust'), dashed: false },
  ] as const;
  const duration = Math.ceil(Math.max(2, ...series.map(s => s.data.at(-1)?.timeSec ?? 0)) / 2) * 2;
  const maximum = Math.max(1, ...series.flatMap(s => s.data.map(p => p[s.key])));
  const step = rise ? 1 : 25;
  const ceiling = Math.ceil(maximum / (step * 2)) * step * 2;
  const lines = series.map(s => ({
    ...s, points: s.data.map(p => [32 + 276 * p.timeSec / duration, 94 - 84 * p[s.key] / ceiling]),
  }));
  const tabs = [t('thermal.balance'), t('thermal.rise')];
  return <>
    <div className="ts-row">
      {tabs.map((label, i) => <button key={label} aria-pressed={rise === !!i}
        onClick={() => setRise(!!i)}>{label}</button>)}
    </div>
    <svg viewBox="0 0 326 116" role="img" aria-label={tabs[Number(rise)]}>
      {[0, 0.5, 1].map(f => <g key={f}>
        <path d={`M32 ${94 - f * 84}h276`} stroke="var(--border)" />
        <text x="27" y={97 - f * 84} textAnchor="end">{ceiling * f}</text>
        <text x={32 + 276 * f} y="110" textAnchor="middle">{clock(f * duration)}</text>
      </g>)}
      {!rise && <polygon points={[...lines[0].points, ...lines[1].points.slice().reverse()].join(' ')}
        fill="#ffb74a30" />}
      {lines.map(line => <g key={line.label} fill={line.color}>
        <polyline points={line.points.join(' ')} fill="none" stroke={line.color}
          strokeWidth="2" strokeDasharray={line.dashed ? '5 3' : undefined} />
        {line.points.length === 1 && <circle cx={line.points[0][0]} cy={line.points[0][1]} r="3" />}
      </g>)}
    </svg>
    <div className="ts-legend">
      {lines.map(line => <span key={line.label} style={{ color: line.color }}>
        {line.dashed ? '┄' : '━'} {line.label}</span>)}
      {!rise && <span>▧ {t('thermal.gap')}</span>}
    </div>
  </>;
}

// Analyzer diagnostics currently have localized titles but no stable IDs.
const diagnosticKeys = [
  'thermal.noFan', 'thermal.trapped', 'thermal.radOut', 'thermal.radIn', 'thermal.vrm',
  'thermal.collision', 'thermal.short', 'thermal.gpuGood', 'thermal.gpuHot', 'thermal.down',
  'thermal.tower', 'thermal.t1', 'thermal.bottom', 'thermal.chambers',
] as const;

function Diagnostics({ analysis }: { analysis: AirflowAnalysis }) {
  const { t } = useThermalI18n();
  return <div className="ts-flow">
    <strong>{t('thermal.flow')} {Math.round(analysis.intakeCfm)} / {Math.round(analysis.exhaustCfm)} CFM
      {' / '}{t(`thermal.pressure.${analysis.pressureState}`)}</strong>
    {analysis.diagnostics.slice(0, 2).map(({ title, level }, index) => {
      const key = diagnosticKeys.find(k => title.includes(thermalKo[k]));
      return <div key={index}><b className={level}>{t(`thermal.${level}`)}</b> {key ? t(key) : t('thermal.flow')}</div>;
    })}
  </div>;
}

export function ThermalSimulationPanel({
  config, selection, caseId, snapshot, baseline, airflowAnalysis, showParticles,
  onChangeConfig, onBaselineChange, onParticlesChange, onClose, onReset, onSeek, onSteadyState,
}: ThermalSimulationPanelProps) {
  const { t, tCore } = useThermalI18n();
  const [collapsed, setCollapsed] = useState(false);
  const change = (patch: Partial<ThermalSimulationConfig>) => onChangeConfig({ ...config, ...patch });
  const elapsed = snapshot?.elapsedSec ?? 0;
  const current = snapshot?.current;
  const diff = current && baseline ? current.avgDeltaC - baseline.finalAvgDeltaC : undefined;
  const avg = current ? signed(current.avgDeltaC) + '°C' : '—';
  const voxel = config.mode === 'voxel';
  const playing = config.running && elapsed < THERMAL_MAX_SIM_SEC;
  const play = <button aria-label={t(playing ? 'thermal.pause' : 'thermal.play')} onClick={() => {
    if (elapsed >= THERMAL_MAX_SIM_SEC) onReset();
    change({ running: !playing });
  }}>{playing ? <Pause size={14} /> : <Play size={14} />}</button>;

  function slider(label: string, value: number, min: number, max: number, step: number,
    update: (value: number) => void, unit = '') {
    return <label className="ts-slider">{label}
      <input aria-label={label} type="range" min={min} max={max} step={step} value={value}
        onChange={e => update(e.target.valueAsNumber)} />
      <span>{value}{unit}</span>
    </label>;
  }

  function pin() {
    if (!snapshot || !current) return;
    onBaselineChange({
      label: `${caseId} / ${config.fanRpm} RPM`, caseId, mode: snapshot.mode,
      fanRpm: config.fanRpm, cpuPowerW: config.cpuPowerW, gpuPowerW: config.gpuPowerW,
      intakeCfm: airflowAnalysis?.intakeCfm ?? 0, exhaustCfm: airflowAnalysis?.exhaustCfm ?? 0,
      finalAvgDeltaC: current.avgDeltaC, finalPeakDeltaC: current.peakDeltaC,
      finalExhaustEfficiencyPct: current.exhaustEfficiencyPct, storedHeatKj: current.storedHeatKj,
      history: snapshot.history.map(point => ({ ...point })),
    });
  }

  return <aside className={`thermal-panel${collapsed ? ' collapsed' : ''}`} aria-label={t('thermal.title')}>
    <header>
      <Flame size={16} />
      {collapsed ? <><strong>{t('thermal.avg')} {avg}</strong>{clock(elapsed)}{play}</> :
        <><strong>{t('thermal.title')}</strong><small>{voxel ? `3D Voxel ${config.voxelResolution}³` : 'Zone'}</small></>}
      <button aria-label={t(collapsed ? 'thermal.expand' : 'thermal.collapse')}
        onClick={() => setCollapsed(!collapsed)}>{collapsed ? <ChevronDown size={15} /> : <ChevronUp size={15} />}</button>
      {!collapsed && <button aria-label={tCore('common.close')} onClick={onClose}><X size={15} /></button>}
    </header>
    <div hidden={collapsed}>
      <section>
        <p>{t('thermal.disclaimer')}</p>
        <div className="ts-row">
          {(['zone', 'voxel'] as const).map(mode => <button key={mode} aria-pressed={config.mode === mode}
            onClick={() => change({ mode })}>{t(`thermal.${mode}`)}</button>)}
        </div>
        {voxel && <div className="ts-row">
          {([16, 24, 32] as const).map(voxelResolution => <button key={voxelResolution}
            title={t(`thermal.${voxelResolution}`)} aria-pressed={config.voxelResolution === voxelResolution}
            onClick={() => change({ voxelResolution })}>{voxelResolution}³</button>)}
          {snapshot?.voxelGridDims && <span>{snapshot.voxelGridDims.join('×')} / {snapshot.lastStepMs.toFixed(1)} ms</span>}
        </div>}
        <div className="ts-row">
          {(['idle', 'gaming', 'full', 'custom'] as const).map(loadPreset => <button key={loadPreset}
            aria-pressed={config.loadPreset === loadPreset} onClick={() => change({
              loadPreset, ...(loadPreset === 'custom' ? {} : resolveThermalLoadPreset(loadPreset, selection)),
            })}>{t(`thermal.${loadPreset}`)}</button>)}
        </div>
        {slider('CPU (W)', config.cpuPowerW, 0, 300, 5, cpuPowerW => change({ cpuPowerW, loadPreset: 'custom' }))}
        {slider('GPU (W)', config.gpuPowerW, 0, 650, 5, gpuPowerW => change({ gpuPowerW, loadPreset: 'custom' }))}
        {slider(t('thermal.rpm'), config.fanRpm, 600, 2400, 50, fanRpm => change({ fanRpm }))}
      </section>
      <section>
        <div className="ts-row">
          {play}
          <button aria-label={t('thermal.reset')} onClick={onReset}><RotateCcw size={13} /></button>
          <button onClick={onSteadyState}>{t('thermal.steady')}</button>
          {([1, 10, 30, 60] as const).map(timeScale => <button key={timeScale}
            aria-pressed={config.timeScale === timeScale} onClick={() => change({ timeScale })}>{timeScale}x</button>)}
        </div>
        <div className="ts-row">
          <input type="range" aria-label={t('thermal.timeline')} min={0} max={THERMAL_MAX_SIM_SEC}
            value={Math.floor(elapsed)} onChange={e => onSeek(e.target.valueAsNumber)} />
          {clock(elapsed)} / {clock(THERMAL_MAX_SIM_SEC)}
        </div>
        {current && <div className="ts-metrics">
          <div>{t('thermal.inOut')}<strong>{Math.round(current.heatGeneratedW)}W → {Math.round(current.heatExhaustedW)}W</strong>
            {t('thermal.exhaust')} {current.exhaustEfficiencyPct.toFixed(1)}%</div>
          <div>{t('thermal.retained')}<strong>{Math.round(current.heatRetainedW)}W</strong>{current.storedHeatKj.toFixed(1)} kJ</div>
          <div>{t('thermal.avg')}<strong>{avg}</strong>
            {diff !== undefined && <b className={diff > 0 ? 'warn' : diff < 0 ? 'ok' : ''}>{signed(diff)}°C</b>}</div>
          <div>{t('thermal.peak')}<strong>{signed(current.peakDeltaC)}°C</strong>
            {t('thermal.progress')} {Math.round(current.steadyStatePct)}%
            <progress max={100} value={current.steadyStatePct} /></div>
        </div>}
        <ThermalChart history={snapshot?.history.length ? snapshot.history : current ? [current] : []} baseline={baseline} />
        <div className="ts-row ts-compare">
          {baseline ? <>
            <span>{current && diff !== undefined ? t('thermal.compare', {
              label: baseline.label, temp: signed(diff), eff: signed(current.exhaustEfficiencyPct - baseline.finalExhaustEfficiencyPct),
            }) : baseline.label}</span>
            <button onClick={() => onBaselineChange(null)}>{t('thermal.clear')}</button>
          </> : <button disabled={!current} onClick={pin}><Pin size={12} />{t('thermal.pin')}</button>}
        </div>
      </section>
      <section>
        {snapshot?.zones.map(zone => <div className="ts-zone" key={zone.id}>
          {zone.id === 'exhaust' ? t('thermal.exhaust') : zone.id.toUpperCase()}
          <progress value={zone.deltaC} max={Math.max(1, snapshot.current.peakDeltaC, ...snapshot.zones.map(z => z.deltaC))} />
          <span>{signed(zone.deltaC)}°C</span><span>{Math.round(zone.heatLoadW)}W</span>
        </div>)}
        <div className="ts-row ts-toggles">
          <button aria-pressed={showParticles} onClick={() => onParticlesChange(!showParticles)}>{t('thermal.particles')}</button>
          <button aria-pressed={config.showHeatmap} onClick={() => change({ showHeatmap: !config.showHeatmap })}>{t('thermal.heatmap')}</button>
        </div>
        {config.showHeatmap && <>
          {slider(t('thermal.opacity'), Math.round(config.heatmapOpacity * 100), 15, 95, 1,
            pct => change({ heatmapOpacity: pct / 100 }), '%')}
          <div className="ts-row">{t('thermal.slice')}
            {(['none', 'x', 'y', 'z'] as const).map(sliceAxis => <button key={sliceAxis}
              aria-pressed={config.sliceAxis === sliceAxis} onClick={() => change({ sliceAxis })}>
              {sliceAxis === 'none' ? t('thermal.none') : sliceAxis.toUpperCase()}</button>)}
          </div>
          {config.sliceAxis !== 'none' && slider(t('thermal.position'), Math.round(config.slicePosition * 100),
            0, 100, 1, pct => change({ slicePosition: pct / 100 }), '%')}
        </>}
        {airflowAnalysis && <Diagnostics analysis={airflowAnalysis} />}
      </section>
    </div>
  </aside>;
}

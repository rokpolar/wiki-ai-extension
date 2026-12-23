import { getSeedCase } from '../../engine/domain/caseRegistry';
import { analyzeAirflow } from '../../engine/simulation/airflowAnalyzer';
import { computeThermalConfigHash, THERMAL_MAX_SIM_SEC } from './thermalTypes';
import type {
  ThermalSimulationConfig as Config,
  ThermalSceneGeometryInput as Geometry,
  ThermalSimulationSnapshot,
  ThermalTimePoint,
  ThermalHotspot,
  Vec3,
  ThermalSolverMode,
} from './thermalTypes';

export const zones = ['gpu', 'cpu', 'exhaust', 'psu'] as const;
export const airRate = 0.000471947 * 1.184 * 1005;

function parameters(c: Config, g: Geometry) {
  const flow = analyzeAirflow(g.selection, { ...g.airflow, fanRpm: c.fanRpm }, g.caseId, g.resolvedFans);
  const size = g.boundsMax.map((v, i) => v - g.boundsMin[i]);
  const volume = size[0] * size[1] * size[2];
  const sandwich = getSeedCase(g.caseId).layout === 'sandwich';
  const large = volume > 0.03;
  const shares = sandwich
    ? [0.4, 0.3, 0.16, 0.14]
    : large
      ? [0.34, 0.29, 0.23, 0.14]
      : [0.37, 0.32, 0.17, 0.14];
  // Effective heat soak of chassis and hardware grows sublinearly with volume.
  const capacity = volume * 1189.92 + 3650 * (volume / 0.012) ** 0.52;
  const cpu = Math.max(0, c.cpuPowerW),
    gpu = Math.max(0, c.gpuPowerW);
  const eff = Math.min(1, Math.max(0.1, c.psuEfficiency));
  const psu = flow.hasPsuLoop ? (((cpu + gpu) * (1 - eff)) / eff) * 0.55 : 0;
  const aio = flow.coolerRole === 'aio';
  const direct = aio && g.airflow.top === 'exhaust' ? cpu * 0.78 : 0;
  const load = [gpu, cpu - direct, 0, psu];
  const rpmScale = c.fanRpm / Math.max(1, g.airflow.fanRpm);
  function cfm(direction: 'intake' | 'exhaust', estimated: number) {
    const explicit = g.fanSockets.reduce(
      (sum, f) => sum + (f.direction === direction ? f.cfm * rpmScale : 0),
      0,
    );
    return c.fanRpm <= 0 ? 0 : Math.max(estimated, explicit);
  }
  const intake = cfm('intake', flow.intakeCfm),
    exhaust = cfm('exhaust', flow.exhaustCfm);
  const open = (g.sidePanelOpen ? 1 : 0) + 0.55 * g.detachedPanelCount;
  const ventilation =
    (3.5 + open * 19 + exhaust * 0.78 + intake * (exhaust || open ? 0.36 : 0.14)) *
    (flow.hasTowerRearCollision ? 0.82 : 1) *
    (flow.hasShortCircuit ? 0.84 : 1);
  const passive = 2.4 * (volume / 0.012) ** 0.55;
  const positions: Vec3[] = [
    [sandwich ? 0.24 : 0.5, 0.28, 0.5],
    [sandwich ? 0.76 : 0.5, 0.62, 0.36],
    [0.5, 0.93, 0.5],
    [0.7, 0.35, 0.82],
  ];
  zones.forEach((z, i) => {
    const box = g.heatSources.find((b) => b.zone === z);
    if (box)
      positions[i] = box.min.map((v, k) =>
        Math.max(0, Math.min(1, ((v + box.max[k]) / 2 - g.boundsMin[k]) / size[k])),
      ) as Vec3;
  });
  return {
    size,
    shares,
    capacity,
    sandwich,
    flow,
    direct,
    load,
    total: cpu + gpu + psu,
    ventilation,
    passive,
    positions,
    rpmScale,
    aio,
    exhaust,
    intake,
  };
}

/** Shared clock and interval flux accounting. Rewinds replay the current inputs. */
export abstract class ThermalTimeline {
  protected config!: Config;
  protected geometry!: Geometry;
  protected model!: ReturnType<typeof parameters>;
  protected abstract mode: ThermalSolverMode;
  protected dims: Vec3 | null = null;
  protected readings = new Float64Array(4);
  protected mean = 0;
  protected peak = 0;
  protected passiveJ = 0;
  protected exhaustJ = 0;
  private time = 0;
  private hash = '';
  private history: ThermalTimePoint[] = [];
  private ms = 0;
  protected abstract setup(clear: boolean): void;
  protected abstract integrate(dt: number): void;
  protected abstract hotspots(): ThermalHotspot[];
  protected abstract clear(): void;
  protected hotspot(positionNormalized: Vec3, deltaC: number, index: number): ThermalHotspot {
    const worldPosition = positionNormalized.map(
      (v, k) => this.geometry.boundsMin[k] + v * this.model.size[k],
    ) as Vec3;
    return { positionNormalized, worldPosition, deltaC, zone: zones[index] };
  }
  updateInputs(config: Config, geometry: Geometry) {
    const hash = computeThermalConfigHash(config, geometry);
    this.config = { ...config };
    if (hash === this.hash) return;
    const clear =
      !this.geometry ||
      this.geometry.caseId !== geometry.caseId ||
      (this.dims !== null && Math.max(...this.dims) !== config.voxelResolution);
    this.geometry = geometry;
    this.hash = hash;
    this.model = parameters(config, geometry);
    this.setup(clear);
    if (clear || this.time === 0) this.reset();
  }
  private record(dt: number) {
    const m = this.model;
    const heatExhaustedW = m.direct + this.exhaustJ / dt;
    const heatPassiveLossW = this.passiveJ / dt;
    const heatRetainedW = m.total - heatExhaustedW - heatPassiveLossW;
    this.history.push({
      timeSec: this.time,
      heatGeneratedW: m.total,
      heatExhaustedW,
      heatPassiveLossW,
      heatRetainedW,
      storedHeatKj: (this.mean * m.capacity) / 1000,
      avgDeltaC: this.mean,
      peakDeltaC: this.peak,
      exhaustEfficiencyPct: m.total ? (100 * heatExhaustedW) / m.total : 0,
      steadyStatePct: 100 * Math.max(0, 1 - Math.abs(heatRetainedW) / Math.max(1, m.total - m.direct)),
    });
  }
  reset() {
    this.clear();
    this.readings.fill(0);
    this.time = this.ms = this.mean = this.peak = this.passiveJ = this.exhaustJ = 0;
    this.history = [];
    this.record(1);
    return this.getSnapshot();
  }
  step(simDtSec: number) {
    return this.advanceTo(this.time + Math.max(0, simDtSec));
  }
  advanceTo(targetSec: number) {
    const target = Math.max(0, Math.min(THERMAL_MAX_SIM_SEC, targetSec));
    if (target < this.time) this.reset();
    const start = performance.now();
    while (this.time < target) {
      const end = Math.min(target, Math.floor(this.time) + 1);
      const dt = end - this.time;
      this.passiveJ = this.exhaustJ = 0;
      this.integrate(dt);
      this.time = end;
      this.record(dt);
    }
    this.ms = performance.now() - start;
    return this.getSnapshot();
  }
  solveToSteadyState() {
    return this.advanceTo(THERMAL_MAX_SIM_SEC);
  }
  getSnapshot(): ThermalSimulationSnapshot {
    const m = this.model,
      current = this.history[this.history.length - 1];
    const conductance = m.passive + m.ventilation * airRate;
    return {
      mode: this.mode,
      voxelGridDims: this.dims,
      elapsedSec: this.time,
      running: this.config.running && this.time < THERMAL_MAX_SIM_SEC,
      current,
      history: this.history.slice(),
      zones: zones.map((id, i) => ({
        id,
        deltaC: this.readings[i],
        heatLoadW: m.load[i],
        airExchangeCfm: m.ventilation * m.shares[i],
      })),
      hotspots: this.hotspots(),
      steadyEstimateDeltaC: (m.total - m.direct) / conductance,
      steadyEstimateTimeSec: (3 * m.capacity) / conductance,
      lastStepMs: this.ms,
      configHash: this.hash,
    };
  }
}

export class ZoneThermalBalanceSolver extends ThermalTimeline {
  protected mode = 'zone' as const;
  private links: number[][] = [];
  constructor(config?: Config, geometry?: Geometry) {
    super();
    if (config && geometry) this.updateInputs(config, geometry);
  }
  protected clear() {}
  protected setup() {
    const m = this.model,
      mixing = 10 + m.ventilation * 0.22;
    const plume = m.flow.gpuRole === 'flow-through' ? 1.6 : 1;
    this.links = [
      [0, 1, m.sandwich ? 1 : mixing * plume],
      [0, 2, mixing * plume],
      [1, 2, mixing],
      [3, 2, mixing * 0.45],
      [3, 1, 4],
    ];
  }
  protected hotspots() {
    return this.model.positions
      .map((p, i) => this.hotspot(p, this.readings[i], i))
      .sort((a, b) => b.deltaC - a.deltaC);
  }
  protected integrate(dt: number) {
    const m = this.model,
      t = this.readings;
    const steps = Math.ceil(dt / 0.5),
      h = dt / steps;
    // Backward Euler for ambient exchange and each coupled pair. The same
    // joules leave one zone and enter its neighbour even at very large G.
    for (let step = 0; step < steps; step++) {
      for (let i = 0; i < 4; i++) {
        const share = m.shares[i],
          cap = m.capacity * share;
        const vent = m.ventilation * airRate * (0.55 * share + (i === 2 ? 0.45 : 0)),
          wall = m.passive * share;
        t[i] = (cap * t[i] + h * m.load[i]) / (cap + h * (vent + wall));
        this.exhaustJ += h * vent * t[i];
        this.passiveJ += h * wall * t[i];
      }
      for (const [i, j, g] of this.links) {
        const a = m.capacity * m.shares[i],
          b = m.capacity * m.shares[j];
        const energy = (h * g * (t[i] - t[j])) / (1 + h * g * (1 / a + 1 / b));
        t[i] -= energy / a;
        t[j] += energy / b;
      }
    }
    this.mean = t.reduce((sum, v, i) => sum + v * m.shares[i], 0);
    this.peak = Math.max(...t);
  }
}

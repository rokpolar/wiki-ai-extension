import { expect, it } from 'vitest';
import { ZoneThermalBalanceSolver } from '../../../src/experimental/thermal/thermalBalanceSolver';
import { VoxelCfdSolver } from '../../../src/experimental/thermal/voxelCfdSolver';
import {
  DEFAULT_THERMAL_CONFIG as defaults,
  resolveThermalLoadPreset,
  type ThermalSceneGeometryInput as Geometry,
} from '../../../src/experimental/thermal/thermalTypes';

function scene(): Geometry {
  return {
    caseId: 'lp-p8',
    boundsMin: [0, 0, 0],
    boundsMax: [0.2, 0.2, 0.3],
    selection: {
      gpu: 'rtx-5090-fe',
      psu: 'sf1000',
      fan_top: 'nf-a12x25-brown',
      fan_rear: null,
      cooler: 'pa120-mini',
      mobo: null,
      ram: null,
    },
    airflow: { top: 'exhaust', rear: 'exhaust', fanRpm: 1200, showParticles: false, showArrows: false },
    fanSockets: [],
    obstacles: [],
    heatSources: [
      { id: 'gpu', zone: 'gpu', min: [0.04, 0.04, 0.1], max: [0.09, 0.08, 0.2], weight: 1 },
      { id: 'cpu', zone: 'cpu', min: [0.12, 0.11, 0.08], max: [0.17, 0.15, 0.16], weight: 1 },
    ],
    sidePanelOpen: false,
    detachedPanelCount: 0,
    spineDeltaX: 0,
  };
}
it('resolves catalog TDP, fallbacks and ordered load presets', () => {
  const s = scene().selection;
  const idle = resolveThermalLoadPreset('idle', s),
    gaming = resolveThermalLoadPreset('gaming', s),
    full = resolveThermalLoadPreset('full', s);
  for (const key of ['cpuPowerW', 'gpuPowerW'] as const) {
    expect(idle[key]).toBeLessThan(gaming[key]);
    expect(gaming[key]).toBeLessThan(full[key]);
  }
  expect(full.gpuPowerW).toBe(575);
  for (const [gpu, w] of [
    ['rtx-4000-sff-ada', 70],
    ['unknown', 250],
    [null, 0],
  ] as const)
    expect(resolveThermalLoadPreset('full', { ...s, gpu }).gpuPowerW).toBe(w);
});
it('conserves every interval and replays the transient', () => {
  const solver = new ZoneThermalBalanceSolver(defaults, scene());
  expect(solver.getSnapshot().current).toMatchObject({ avgDeltaC: 0, storedHeatKj: 0 });
  const early = solver.advanceTo(80).current;
  const { history, current } = solver.solveToSteadyState();
  let energy = 0;
  const capacity = 0.012 * 1189.92 + 3650;
  for (let i = 1; i < history.length; i++) {
    const p = history[i],
      prev = history[i - 1];
    energy += p.heatRetainedW * (p.timeSec - prev.timeSec);
    expect(p.avgDeltaC).toBeGreaterThanOrEqual(prev.avgDeltaC);
    expect(p.storedHeatKj * 1000).toBeCloseTo(energy, 6);
    expect(p.avgDeltaC * capacity).toBeCloseTo(energy, 6);
    expect(Object.values(p).every(Number.isFinite)).toBe(true);
  }
  expect(current.steadyStatePct).toBeGreaterThan(95);
  expect(Math.abs(current.heatExhaustedW + current.heatPassiveLossW - current.heatGeneratedW)).toBeLessThan(
    10,
  );
  expect(solver.advanceTo(80).current).toEqual(early);
  solver.updateInputs({ ...defaults, fanRpm: 2000 }, scene());
  expect(solver.step(0.5).current.storedHeatKj).toBeGreaterThan(early.storedHeatKj);
});
function steady(g: Geometry, rpm = 1200) {
  return new ZoneThermalBalanceSolver({ ...defaults, fanRpm: rpm }, g).solveToSteadyState().current;
}
it('responds to fan speed, open panels and missing exhaust', () => {
  const g = scene(),
    fast = steady(g, 2000),
    slow = steady(g, 800);
  expect(fast.avgDeltaC).toBeLessThan(slow.avgDeltaC);
  expect(fast.heatExhaustedW).toBeGreaterThan(slow.heatExhaustedW);
  expect(steady({ ...g, sidePanelOpen: true }).avgDeltaC).toBeLessThan(steady(g).avgDeltaC);
  g.selection.fan_top = null;
  expect(steady(g).storedHeatKj).toBeGreaterThan(slow.storedHeatKj * 1.4);
});
it('routes radiator heat directly outside only with top exhaust', () => {
  const g = scene();
  g.selection.cooler = 'cm-atmos-240';
  const exhaust = steady(g);
  expect(new ZoneThermalBalanceSolver(defaults, g).getSnapshot().current.heatExhaustedW).toBeCloseTo(
    95 * 0.78,
  );
  g.airflow.top = 'intake';
  expect(steady(g).avgDeltaC).toBeGreaterThan(exhaust.avgDeltaC);
});
it('penalises tower/rear intake collision', () => {
  const g = scene();
  g.caseId = 'fractal-design-north';
  g.resolvedFans = [{ socketId: 'rear', zone: 'rear', partId: 'nf-a12x25-brown', direction: 'exhaust' }];
  const good = steady(g);
  g.resolvedFans = [{ ...g.resolvedFans[0], direction: 'intake' }];
  expect(steady(g).avgDeltaC).toBeGreaterThan(good.avgDeltaC);
});
it.each([16, 24, 32] as const)('seals a sub-cell spine at resolution %i', (voxelResolution) => {
  const g = scene();
  g.selection.psu = null;
  g.obstacles = [{ id: 'spine', category: 'wall', min: [0.099, 0, 0], max: [0.101, 0.2, 0.3], porosity: 0 }];
  const solver = new VoxelCfdSolver({ ...defaults, voxelResolution, cpuPowerW: 0 }, g);
  const snapshot = solver.step(8),
    v = solver.getVolume();
  expect(v.nz).toBe(voxelResolution);
  expect(v.nx).toBe(Math.round((voxelResolution * 2) / 3));
  expect(v.solidMask.reduce((a, b) => a + b, 0)).toBe(v.ny * v.nz);
  expect(
    v.deltaT.every(
      (x, i) => Number.isFinite(x) && x >= 0 && ((i % v.nx < v.nx / 2 && !v.solidMask[i]) || x === 0),
    ),
  ).toBe(true);
  expect(snapshot.hotspots[0].deltaC).toBeGreaterThan(0);
  expect(snapshot.hotspots[0].positionNormalized.every((x) => x >= 0 && x <= 1)).toBe(true);
  expect(snapshot.hotspots[0].worldPosition[0]).toBeLessThan(0.1);
  expect(snapshot.current.storedHeatKj * 1000).toBeCloseTo(
    snapshot.history.slice(1).reduce((s, p) => s + p.heatRetainedW, 0),
    2,
  );
});
it('lifts a passive plume and transports more heat upward under a top fan', () => {
  const g = scene();
  g.selection = { ...g.selection, fan_top: null, gpu: null, psu: null, cooler: null };
  g.heatSources = [
    { id: 'heater', zone: 'gpu', min: [0.07, 0.08, 0.12], max: [0.13, 0.12, 0.18], weight: 1 },
  ];
  function centroid() {
    const solver = new VoxelCfdSolver({ ...defaults, cpuPowerW: 0 }, g);
    solver.step(40);
    const { deltaT, nx, ny } = solver.getVolume();
    return (
      deltaT.reduce((s, v, i) => s + (v * ((Math.floor(i / nx) % ny) + 0.5)) / ny, 0) /
      deltaT.reduce((s, v) => s + v, 0)
    );
  }
  const passive = centroid();
  expect(passive).toBeGreaterThan(0.5);
  g.fanSockets = [
    {
      socketId: 'top',
      zone: 'top',
      direction: 'exhaust',
      position: [0.1, 0.2, 0.15],
      normal: [0, 1, 0],
      cfm: 70,
      diameterM: 0.14,
    },
  ];
  expect(centroid()).toBeGreaterThan(passive);
});
it('reduces voxel mean and peak with forced ventilation', () => {
  const g = scene();
  const run = (fanRpm: number) =>
    new VoxelCfdSolver({ ...defaults, voxelResolution: 16, fanRpm }, g).solveToSteadyState().current;
  const fast = run(2000),
    slow = run(800);
  g.selection.fan_top = null;
  const passive = run(0);
  for (const key of ['avgDeltaC', 'peakDeltaC'] as const) {
    expect(fast[key]).toBeLessThan(slow[key]);
    expect(slow[key]).toBeLessThan(passive[key]);
  }
});
it.each([24, 32] as const)(
  'updates a live %i cubed field within the interactive budget',
  (voxelResolution) => {
    const g = scene();
    g.boundsMax = [0.2, 0.2, 0.2];
    const solver = new VoxelCfdSolver({ ...defaults, voxelResolution }, g);
    solver.step(4);
    const v = solver.getVolume(),
      version = v.version;
    const start = performance.now();
    for (let i = 0; i < 20; i++) solver.step(1);
    expect((performance.now() - start) / 20).toBeLessThan(50);
    expect(v.version).toBeGreaterThan(version);
    expect(v.deltaT.length).toBe(voxelResolution ** 3);
    solver.reset();
    expect(v.deltaT.every((x) => x === 0)).toBe(true);
  },
);
it('keeps AIO rejection out of the field and introduces intake heat at the radiator', () => {
  const g = scene();
  g.selection.cooler = 'cm-atmos-240';
  g.selection.psu = null;
  const config = { ...defaults, cpuPowerW: 100, gpuPowerW: 0 };
  const solver = new VoxelCfdSolver(config, g);
  const exhaust = solver.step(0.1).current;
  expect(exhaust.heatExhaustedW).toBeCloseTo(78);
  expect(exhaust.storedHeatKj).toBeCloseTo(0.0022, 5);
  const original = solver.getVolume();
  solver.updateInputs({ ...config, cpuPowerW: 200 }, g);
  expect(solver.getVolume()).toBe(original);
  expect(solver.step(0.1).current.storedHeatKj).toBeCloseTo(0.0066, 5);
  g.airflow.top = 'intake';
  const intake = new VoxelCfdSolver(config, g);
  const state = intake.step(0.1);
  expect(state.current.storedHeatKj).toBeCloseTo(0.01, 4);
  const { nx, ny, deltaT } = intake.getVolume();
  const upper = deltaT.reduce((s, t, i) => s + (Math.floor(i / nx) % ny >= ny - 2 ? t : 0), 0);
  expect(upper / deltaT.reduce((s, t) => s + t, 0)).toBeCloseTo(0.78, 2);
});

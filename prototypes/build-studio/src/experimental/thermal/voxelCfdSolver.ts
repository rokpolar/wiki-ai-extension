import { computeThermalConfigHash } from './thermalTypes';
import { airRate, ThermalTimeline, zones } from './thermalBalanceSolver';
import type {
  ThermalSimulationConfig as Config,
  ThermalSceneGeometryInput as Geometry,
  Vec3,
  VoxelFieldVolume,
  ThermalHotspot,
} from './thermalTypes';

function buffers(n: number) {
  const field = () => new Float32Array(n);
  return {
    u: field(),
    v: field(),
    w: field(),
    uTmp: field(),
    vTmp: field(),
    wTmp: field(),
    p: field(),
    div: field(),
    porosity: field(),
    heatSrcW: field(),
    deltaTTmp: field(),
    vent: field(),
    leak: field(),
    wall: field(),
    region: new Uint8Array(n),
    neighbours: new Int32Array(n * 6),
    component: new Int32Array(n),
    before: new Float64Array(n),
    after: new Float64Array(n),
  };
}

export class VoxelCfdSolver extends ThermalTimeline {
  protected mode = 'voxel' as const;
  private volume!: VoxelFieldVolume;
  private b!: ReturnType<typeof buffers>;
  private spacing!: Vec3;
  private cap = 1;
  private maxDt = 1;
  private counts = new Int32Array(4);
  private components = 0;
  private version = 0;
  private flowHash = '';
  private distributions: Float32Array[] = [];
  private updateHeat() {
    const heat = this.b.heatSrcW;
    heat.fill(0);
    for (let z = 0; z < 4; z++) {
      const watts = this.model.load[z];
      if (!watts) continue;
      const weights = this.distributions[z];
      for (let i = 0; i < heat.length; i++) heat[i] += watts * weights[i];
    }
  }
  private alpha = 0;
  private inertia = 0;
  constructor(config?: Config, geometry?: Geometry) {
    super();
    if (config && geometry) this.updateInputs(config, geometry);
  }
  getVolume() {
    return this.volume;
  }
  protected clear() {
    this.volume.deltaT.fill(0);
    this.volume.maxScaleDeltaC = 1;
    this.volume.version = ++this.version;
  }
  private position(i: number): Vec3 {
    const { nx, ny, nz } = this.volume;
    return [
      ((i % nx) + 0.5) / nx,
      ((Math.floor(i / nx) % ny) + 0.5) / ny,
      (Math.floor(i / (nx * ny)) + 0.5) / nz,
    ];
  }
  protected setup(clear: boolean) {
    const g = this.geometry,
      m = this.model;
    const key = computeThermalConfigHash(
      { ...this.config, cpuPowerW: 0, gpuPowerW: 0, psuEfficiency: 1, ambientC: 0 },
      g,
    );
    if (!clear && this.flowHash === key) {
      this.updateHeat();
      return;
    }
    const scale = this.config.voxelResolution / Math.max(...m.size);
    const dims = (this.dims = m.size.map((s) => Math.max(8, Math.round(s * scale))) as Vec3);
    const [nx, ny, nz] = dims,
      n = nx * ny * nz;
    const spacing = (this.spacing = m.size.map((s, k) => s / dims[k]) as Vec3);
    const previous = this.volume;
    const deltaT =
      !clear && previous && previous.nx === nx && previous.ny === ny && previous.nz === nz
        ? previous.deltaT
        : new Float32Array(n);
    const solidMask = new Uint8Array(n);
    this.volume = {
      nx,
      ny,
      nz,
      boundsMin: g.boundsMin,
      boundsMax: g.boundsMax,
      deltaT,
      solidMask,
      maxScaleDeltaC: 1,
      version: ++this.version,
    };
    const b = (this.b = buffers(n));
    const stride = [1, nx, nx * ny];
    const world = (i: number) => this.position(i).map((v, k) => g.boundsMin[k] + m.size[k] * v);
    let active = 0;
    for (let i = 0; i < n; i++) {
      const point = world(i);
      let permeability = 1;
      for (const box of g.obstacles) {
        // Snap sub-cell plates to a single layer so a thin spine remains sealed.
        if (
          point.every((x, k) =>
            box.max[k] - box.min[k] < spacing[k]
              ? Math.floor(((box.min[k] + box.max[k]) / 2 - g.boundsMin[k]) / spacing[k]) ===
                Math.floor(i / stride[k]) % dims[k]
              : x >= box.min[k] && x <= box.max[k],
          )
        )
          permeability = Math.min(permeability, box.porosity);
      }
      b.porosity[i] = Math.max(0, permeability);
      if (!b.porosity[i]) {
        solidMask[i] = 1;
        deltaT[i] = 0;
      } else active++;
    }
    if (!active) throw new RangeError('Thermal grid contains no air cells');
    this.cap = m.capacity / active;
    this.inertia = (1189.92 * spacing[0] * spacing[1] * spacing[2]) / this.cap;
    this.counts.fill(0);
    let walls = 0;
    const fans = g.fanSockets.map((f) => ({ ...f, cfm: f.cfm * m.rpmScale }));
    // Fill missing boundary geometry for selection-only builds and built-in radiators.
    for (const direction of ['intake', 'exhaust'] as const) {
      const cfm =
        (direction === 'intake' ? m.intake : m.exhaust) -
        fans.reduce((s, f) => s + (f.direction === direction ? f.cfm : 0), 0);
      if (cfm <= 0) continue;
      const top =
        g.airflow.top === direction &&
        (m.aio || g.selection.fan_top || g.resolvedFans?.some((f) => f.zone === 'top'));
      const position = m.size.map((s, k) => g.boundsMin[k] + s * 0.5) as Vec3;
      if (top) position[1] = g.boundsMax[1];
      else position[2] = g.boundsMin[2];
      fans.push({
        socketId: 'inferred',
        zone: top ? 'top' : 'rear',
        position,
        normal: top ? [0, 1, 0] : [0, 0, -1],
        direction,
        cfm,
        diameterM: m.aio ? 0.2 : 0.12,
      });
    }
    for (let i = 0; i < n; i++) {
      if (solidMask[i]) continue;
      const point = world(i),
        pos = this.position(i);
      let nearest = Infinity;
      for (let z = 0; z < 4; z++) {
        const center = m.positions[z];
        const dist = (pos[0] - center[0]) ** 2 + (pos[1] - center[1]) ** 2 + (pos[2] - center[2]) ** 2;
        if (dist < nearest) {
          nearest = dist;
          b.region[i] = z;
        }
      }
      for (const box of g.heatSources) {
        if (point.every((x, k) => x >= box.min[k] && x <= box.max[k])) {
          b.region[i] = zones.indexOf(box.zone);
          break;
        }
      }
      this.counts[b.region[i]]++;
      for (let k = 0; k < 3; k++) {
        const coord = Math.floor(i / stride[k]) % dims[k];
        for (let side = 0; side < 2; side++) {
          const boundary = coord === (side ? dims[k] - 1 : 0);
          const j = i + (side ? 1 : -1) * stride[k];
          b.neighbours[6 * i + 2 * k + side] = boundary || solidMask[j] ? i : j;
          if (!boundary) continue;
          b.wall[i]++;
          const open =
            (k === 0 && (g.sidePanelOpen || g.detachedPanelCount > 0)) ||
            (k === 1 && side && g.detachedPanelCount > 1);
          // Open faces admit ambient air. Closed panels leak only through mesh.
          const permeability = open ? 1 : k === 1 ? 0.09 : 0.024;
          b.leak[i] += permeability / spacing[k] ** 2;
          b.vent[i] += (permeability * 0.05) / spacing[k];
        }
      }
      const velocity = [0, 0, 0];
      for (const fan of fans) {
        const radius = fan.diameterM / 2;
        if (radius <= 0) continue;
        const offset = point.map((x, k) => x - fan.position[k]);
        const depth = -offset.reduce((s, x, k) => s + x * fan.normal[k], 0);
        const radial = offset.reduce((s, x) => s + x * x, 0) - depth * depth;
        if (radial > radius * radius || depth < -Math.max(...spacing)) continue;
        const speed = (fan.cfm * 0.000471947) / (Math.PI * radius * radius);
        const sign = fan.direction === 'intake' ? -1 : 1;
        for (let k = 0; k < 3; k++)
          velocity[k] += sign * fan.normal[k] * speed * Math.exp(-Math.abs(depth) / 0.12);
        if (depth < Math.max(...spacing) * 1.1) {
          // Area-weighted jet flux. The total is calibrated to effective case CFM.
          const thickness = Math.max(...spacing) * 1.1;
          b.vent[i] += (speed / thickness) * (sign > 0 ? 1 : 0.35);
          b.div[i] += (sign * speed) / thickness;
        }
      }
      const z = b.region[i],
        center = m.positions[z];
      const influence = (Math.exp(-nearest * 13) * this.config.fanRpm) / 1200;
      if (z === 0 && m.flow.gpuRole !== 'none')
        velocity[1] += influence * (m.flow.gpuRole === 'flow-through' ? 1 : 0.35);
      if (z === 1 && m.flow.coolerRole === 'tower') velocity[2] -= influence;
      if (z === 1 && m.flow.coolerRole === 'top-down') {
        velocity[0] += 3 * influence * (pos[0] - center[0]);
        velocity[2] += 3 * influence * (pos[2] - center[2]);
      }
      b.uTmp[i] = velocity[0] * b.porosity[i];
      b.vTmp[i] = velocity[1] * b.porosity[i];
      b.wTmp[i] = velocity[2] * b.porosity[i];
      walls += b.wall[i];
    }
    for (let i = 0; i < n; i++) {
      b.wall[i] *= m.passive / Math.max(1, walls);
    }
    // Normalise each box separately, falling back to the nearest air cell for buried sources.
    zones.forEach((zone, z) => {
      const weights = (this.distributions[z] = new Float32Array(n));
      const boxes = g.heatSources.filter((box) => box.zone === zone && box.weight > 0);
      const total = boxes.reduce((s, box) => s + box.weight, 0);
      const inject = (center: number[], half: number[], watts: number) => {
        let nearest = Infinity,
          index = 0;
        const cells: number[] = [];
        for (let i = 0; i < n; i++) {
          if (solidMask[i]) continue;
          const p = world(i);
          const d = p.reduce((s, x, k) => s + (x - center[k]) ** 2, 0);
          if (d < nearest) {
            nearest = d;
            index = i;
          }
          if (p.every((x, k) => Math.abs(x - center[k]) <= half[k])) cells.push(i);
        }
        if (!cells.length) cells.push(index);
        for (const i of cells) weights[i] += watts / cells.length;
      };
      // With intake, the loop returns warm air just below the top radiator.
      const intakeRad = m.aio && zone === 'cpu' && g.airflow.top === 'intake';
      const local = intakeRad ? 0.22 : 1;
      if (intakeRad)
        inject(
          [
            g.boundsMin[0] + 0.5 * m.size[0],
            g.boundsMax[1] - 1.5 * spacing[1],
            g.boundsMin[2] + 0.5 * m.size[2],
          ],
          [0.38 * m.size[0], spacing[1] * 0.9, 0.38 * m.size[2]],
          0.78,
        );
      if (boxes.length)
        for (const box of boxes)
          inject(
            box.min.map((x, k) => (x + box.max[k]) / 2),
            box.min.map((x, k) => (box.max[k] - x) / 2),
            (local * box.weight) / total,
          );
      else
        inject(
          m.positions[z].map((v, k) => g.boundsMin[k] + m.size[k] * v),
          m.size.map((s) => s * 0.14),
          local,
        );
    });
    this.updateHeat();
    this.solveVelocityField();
    this.flowHash = key;
    this.measure();
  }
  private solveVelocityField() {
    const b = this.b,
      { solidMask } = this.volume,
      n = solidMask.length,
      N = b.neighbours;
    const velocities = [b.uTmp, b.vTmp, b.wTmp],
      projected = [b.u, b.v, b.w];
    const inv = this.spacing.map((h) => 1 / h);
    const queue = new Int32Array(n);
    this.components = 0;
    for (let i = 0; i < n; i++) {
      if (solidMask[i]) continue;
      if (!b.component[i]) {
        b.component[i] = ++this.components;
        queue[0] = i;
        let tail = 1;
        for (let head = 0; head < tail; head++)
          for (let k = 0; k < 6; k++) {
            const j = N[6 * queue[head] + k];
            if (!b.component[j]) {
              queue[tail++] = j;
              b.component[j] = this.components;
            }
          }
      }
      for (let k = 0; k < 3; k++) {
        const a = N[6 * i + 2 * k],
          d = N[6 * i + 2 * k + 1],
          f = velocities[k];
        b.div[i] += 0.5 * inv[k] * ((d === i ? 0 : f[d] + f[i]) - (a === i ? 0 : f[a] + f[i]));
      }
    }
    const denom = 2 * inv.reduce((s, x) => s + x * x, 0);
    for (let iter = 0; iter < 16; iter++)
      for (let i = 0; i < n; i++) {
        if (solidMask[i]) continue;
        let sum = -b.div[i];
        for (let k = 0; k < 3; k++) sum += (b.p[N[6 * i + 2 * k]] + b.p[N[6 * i + 2 * k + 1]]) * inv[k] ** 2;
        b.p[i] = sum / (denom + b.leak[i]);
      }
    // The pressure drop to ambient drives flow through the permeable faces.
    // Only outward flow exports heat. Intake dilution is included at the jets.
    let vents = 0;
    for (let i = 0; i < n; i++) {
      b.vent[i] += Math.max(0, b.p[i]) * b.leak[i];
      vents += b.vent[i];
    }
    const conductance = (this.model.ventilation * airRate) / Math.max(1, vents);
    for (let i = 0; i < n; i++) b.vent[i] *= conductance;
    let rate = 0;
    for (let i = 0; i < n; i++) {
      if (solidMask[i]) continue;
      for (let k = 0; k < 3; k++) {
        const a = N[6 * i + 2 * k],
          d = N[6 * i + 2 * k + 1];
        const speed = velocities[k][i] - 0.5 * (b.p[d] - b.p[a]) * inv[k] * b.porosity[i];
        projected[k][i] = speed * this.inertia;
        rate = Math.max(rate, (Math.abs(projected[k][i]) + (k === 1 ? 0.0015 : 0)) * inv[k]);
      }
    }
    // Effective turbulent mixing of the combined air/hardware thermal reservoir.
    this.alpha = 0.000018 + 0.00000045 * this.model.ventilation;
    this.maxDt = Math.min(1, 0.85 / rate, 0.85 / (denom * this.alpha));
  }
  protected integrate(dt: number) {
    const steps = Math.ceil(dt / this.maxDt),
      h = dt / steps;
    for (let s = 0; s < steps; s++) this.transport(h);
    this.measure();
    this.volume.version = ++this.version;
  }
  // No allocations inside the CFL loop. Snapshots and history are UI-owned values.
  private transport(h: number) {
    const { deltaT: t, solidMask } = this.volume;
    const b = this.b,
      N = b.neighbours,
      q = b.deltaTTmp;
    const sx = h / this.spacing[0],
      sy = h / this.spacing[1],
      sz = h / this.spacing[2];
    b.before.fill(0, 0, this.components + 1);
    b.after.fill(0, 0, this.components + 1);
    for (let i = 0; i < t.length; i++) {
      if (solidMask[i]) continue;
      const v = b.v[i] + Math.min(0.0015, 0.000055 * t[i]);
      const x = Math.abs(b.u[i]) * sx,
        y = Math.abs(v) * sy,
        z = Math.abs(b.w[i]) * sz;
      const ax = b.u[i] < 0 ? 1 : 0,
        ay = v < 0 ? 3 : 2,
        az = b.w[i] < 0 ? 5 : 4;
      // Follow connected neighbours for all eight interpolation corners.
      const a = N[6 * i + ax],
        d = N[6 * i + ay],
        e = N[6 * a + ay];
      const low = (1 - y) * ((1 - x) * t[i] + x * t[a]) + y * ((1 - x) * t[d] + x * t[e]);
      const high =
        (1 - y) * ((1 - x) * t[N[6 * i + az]] + x * t[N[6 * a + az]]) +
        y * ((1 - x) * t[N[6 * d + az]] + x * t[N[6 * e + az]]);
      q[i] = low + z * (high - low);
      b.before[b.component[i]] += t[i];
      b.after[b.component[i]] += q[i];
    }
    // Semi-Lagrangian interpolation is dissipative. Restore its energy per
    // connected air volume before applying measured boundary fluxes.
    for (let j = 1; j <= this.components; j++) b.after[j] = b.after[j] ? b.before[j] / b.after[j] : 1;
    const dx = (this.alpha * sx) / this.spacing[0],
      dy = (this.alpha * sy) / this.spacing[1],
      dz = (this.alpha * sz) / this.spacing[2];
    const r = h / this.cap;
    let exhaust = 0,
      passive = 0;
    for (let i = 0; i < t.length; i++) {
      if (solidMask[i]) continue;
      const k = 6 * i,
        c = q[i];
      const mixed =
        c +
        dx * (q[N[k]] + q[N[k + 1]] - 2 * c) +
        dy * (q[N[k + 2]] + q[N[k + 3]] - 2 * c) +
        dz * (q[N[k + 4]] + q[N[k + 5]] - 2 * c);
      const temp = (mixed * b.after[b.component[i]] + r * b.heatSrcW[i]) / (1 + r * (b.vent[i] + b.wall[i]));
      t[i] = temp;
      exhaust += temp * b.vent[i];
      passive += temp * b.wall[i];
    }
    this.exhaustJ += h * exhaust;
    this.passiveJ += h * passive;
  }
  private measure() {
    const { deltaT: t } = this.volume;
    this.readings.fill(0);
    let sum = 0,
      peak = 0;
    for (let i = 0; i < t.length; i++) {
      sum += t[i];
      peak = Math.max(peak, t[i]);
      this.readings[this.b.region[i]] += t[i];
    }
    for (let z = 0; z < 4; z++) this.readings[z] /= Math.max(1, this.counts[z]);
    this.mean = (sum * this.cap) / this.model.capacity;
    this.peak = peak;
    this.volume.maxScaleDeltaC = Math.max(1, peak);
  }
  protected hotspots() {
    const { deltaT: t } = this.volume,
      N = this.b.neighbours;
    const result: ThermalHotspot[] = [];
    for (let rank = 0; rank < 3; rank++) {
      let best = 0,
        index = -1;
      search: for (let i = 0; i < t.length; i++) {
        if (t[i] <= best) continue;
        for (let k = 0; k < 6; k++) if (t[N[6 * i + k]] > t[i]) continue search;
        const p = this.position(i);
        for (const spot of result) {
          const a = spot.positionNormalized;
          if ((a[0] - p[0]) ** 2 + (a[1] - p[1]) ** 2 + (a[2] - p[2]) ** 2 < 0.0225) continue search;
        }
        best = t[i];
        index = i;
      }
      if (index < 0) break;
      result.push(this.hotspot(this.position(index), best, this.b.region[index]));
    }
    return result;
  }
}

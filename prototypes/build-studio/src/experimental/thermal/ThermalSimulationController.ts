import * as THREE from 'three';
import type { Disposable } from '../../engine/core/pointerController';
import type { MountedHardwareEntry, SocketAnchor } from '../../engine/core/engineInternals';
import { getSeedCase } from '../../engine/domain/caseRegistry';
import { getCatalogItem } from '../../engine/domain/hardwareCatalog';
import type { AirflowConfig, BuildSelection, CaseId, SocketId, StudioConfig } from '../../engine/domain/types';
import { analyzeAirflow, type ResolvedFanMount } from '../../engine/simulation/airflowAnalyzer';
import { ZoneThermalBalanceSolver } from './thermalBalanceSolver';
import {
  DEFAULT_THERMAL_CONFIG,
  type ThermalSceneGeometryInput,
  type ThermalSimulationConfig,
  type ThermalSimulationSnapshot,
  type Vec3,
} from './thermalTypes';
import { ThermalVolumeRenderer } from './thermalVolumeRenderer';
import { VoxelCfdSolver } from './voxelCfdSolver';

/** Host surface supplied by AirflowAndMotionController when the experimental thermal runtime is loaded. */
export interface ThermalSimulationHost {
  readonly caseRoot: THREE.Group;
  readonly sockets: ReadonlyMap<SocketId, SocketAnchor>;
  readonly mountedHardware: ReadonlyMap<SocketId, MountedHardwareEntry>;
  readonly mountMeta?: ReadonlyMap<SocketId, { partId: string; category?: string }>;
  getCaseId(): CaseId;
  getShellBounds(): THREE.Box3;
  getConfig(): StudioConfig;
  getSelection(): BuildSelection;
  getAirflowConfig(): AirflowConfig;
  resolveMountedFans(): ResolvedFanMount[] | undefined;
  getDetachedPanelCount(): number;
  getSpineDeltaX(): number;
  onThermalSnapshot(snapshot: ThermalSimulationSnapshot | null): void;
  releaseAirflowCache(): void;
  invalidate(): void;
}

/** Runtime contract held lazily by AirflowAndMotionController (erased at compile time via `import type`). */
export interface ThermalSimulationRuntime extends Disposable {
  setConfig(config: ThermalSimulationConfig): void;
  refreshGeometry(): void;
  reset(): void;
  seek(targetSec: number): void;
  jumpToSteadyState(): void;
  getSnapshot(): ThermalSimulationSnapshot | null;
  animate(dtSec: number): boolean;
  /** Heatmap root; its colours are display-referred, so it is drawn after tone mapping. */
  getThermalOverlayRoot(): THREE.Object3D | null;
}

export class ThermalSimulationController implements ThermalSimulationRuntime {
  private config: ThermalSimulationConfig = { ...DEFAULT_THERMAL_CONFIG };
  private zoneSolver: ZoneThermalBalanceSolver | null = null;
  private voxelSolver: VoxelCfdSolver | null = null;
  private renderer: ThermalVolumeRenderer | null = null;
  private geometry: ThermalSceneGeometryInput | null = null;
  private lastSnapshot: ThermalSimulationSnapshot | null = null;
  private emitAccumSec = 0;
  private disposed = false;

  constructor(private readonly host: ThermalSimulationHost) {}

  private get activeSolver() {
    return this.config.mode === 'zone' ? this.zoneSolver : this.voxelSolver;
  }

  public setConfig(config: ThermalSimulationConfig): void {
    if (this.disposed) return;
    this.config = { ...config };
    if (!config.enabled) {
      const active = !!this.lastSnapshot;
      this.lastSnapshot = null;
      this.renderer?.setVisible(false);
      this.host.releaseAirflowCache();
      this.host.invalidate();
      if (active) this.host.onThermalSnapshot(null);
      return;
    }
    // Playback and slice sliders do not require a traversal of the mounted meshes.
    this.updateInputs(this.lastSnapshot && this.geometry ? this.geometry : this.buildGeometryInput());
  }

  public refreshGeometry(): void {
    if (this.config.enabled && !this.disposed) {
      this.updateInputs(this.buildGeometryInput());
    }
  }

  public reset(): void {
    if (this.lastSnapshot) this.sync(this.activeSolver!.reset());
  }

  public seek(targetSec: number): void {
    if (this.lastSnapshot && Number.isFinite(targetSec)) {
      this.sync(this.activeSolver!.advanceTo(targetSec));
    }
  }

  public jumpToSteadyState(): void {
    if (this.lastSnapshot) this.sync(this.activeSolver!.solveToSteadyState());
  }

  public getSnapshot(): ThermalSimulationSnapshot | null {
    return this.lastSnapshot;
  }

  public getThermalOverlayRoot(): THREE.Object3D | null {
    return this.renderer?.group ?? null;
  }

  public animate(dtSec: number): boolean {
    if (this.disposed || !this.config.enabled || !this.config.running || !this.lastSnapshot?.running) {
      return false;
    }
    const dt = THREE.MathUtils.clamp(dtSec, 0, 0.05);
    this.sync(this.activeSolver!.step(dt * this.config.timeScale), dt);
    return Boolean(this.lastSnapshot?.running);
  }

  public dispose(): void {
    if (this.disposed) return;
    this.disposed = true;
    this.renderer?.dispose();
    this.renderer = null;
    this.zoneSolver = null;
    this.voxelSolver = null;
    this.geometry = null;
    this.lastSnapshot = null;
  }

  private updateInputs(geometry: ThermalSceneGeometryInput): void {
    const config = this.config;
    const previous = this.lastSnapshot;
    const solver =
      config.mode === 'zone'
        ? (this.zoneSolver ??= new ZoneThermalBalanceSolver())
        : (this.voxelSolver ??= new VoxelCfdSolver());
    solver.updateInputs(config, geometry);
    const snapshot = solver.getSnapshot();
    const switching =
      previous &&
      (previous.mode !== config.mode ||
        this.geometry?.caseId !== geometry.caseId ||
        snapshot.elapsedSec !== previous.elapsedSec);
    this.geometry = geometry;
    const renderer = (this.renderer ??= new ThermalVolumeRenderer());
    if (renderer.group.parent !== this.host.caseRoot) this.host.caseRoot.add(renderer.group);
    if (switching) {
      solver.reset();
      this.sync(solver.advanceTo(previous.elapsedSec));
    } else {
      this.sync(snapshot);
    }
  }

  private sync(snapshot: ThermalSimulationSnapshot, frameSec?: number): void {
    this.lastSnapshot = snapshot;
    const renderer = this.renderer!;
    const config = this.config;
    const tier = this.host.getConfig().qualityTier;
    if (!config.showHeatmap) renderer.setVisible(false);
    else if (snapshot.mode === 'voxel') {
      renderer.syncVolume(this.voxelSolver!.getVolume(), config, snapshot.hotspots, tier);
    } else {
      const { boundsMin, boundsMax } = this.geometry!;
      renderer.syncZoneFallback(boundsMin, boundsMax, snapshot.hotspots, config, tier, snapshot.zones);
    }
    if (frameSec === undefined || !snapshot.running || config.showHeatmap) {
      this.host.releaseAirflowCache();
      this.host.invalidate();
    }
    this.emitAccumSec += frameSec ?? 0;
    if (frameSec === undefined || !snapshot.running || this.emitAccumSec >= 0.1 - 1e-9) {
      this.emitAccumSec = 0;
      this.host.onThermalSnapshot(snapshot);
    }
  }

  private buildGeometryInput(): ThermalSceneGeometryInput {
    const { host } = this;
    const airflow = host.getAirflowConfig();
    const caseId = host.getCaseId();
    const seed = getSeedCase(caseId);
    const shell = host.getShellBounds().clone();
    if (shell.isEmpty()) {
      const [w, d, h] = seed.dimensionsMm.map((mm) => mm / 1000);
      shell.min.set(-w / 2, 0, -d / 2);
      shell.max.set(w / 2, h, d / 2);
    }
    const selection = host.getSelection();
    const resolvedFans = host.resolveMountedFans();
    const spineDeltaX = host.getSpineDeltaX();
    const geometry: ThermalSceneGeometryInput = {
      caseId,
      selection: { ...selection },
      airflow: { ...airflow },
      resolvedFans,
      boundsMin: shell.min.toArray(),
      boundsMax: shell.max.toArray(),
      fanSockets: [],
      obstacles: [],
      heatSources: [],
      spineDeltaX,
      sidePanelOpen: host.getConfig().sidePanelOpen,
      detachedPanelCount: host.getDetachedPanelCount(),
    };
    host.caseRoot.updateWorldMatrix(true, true);
    const inverse = host.caseRoot.matrixWorld.clone().invert();
    const center = shell.getCenter(new THREE.Vector3());
    const size = shell.getSize(new THREE.Vector3());
    const socketPose = (id: string) => {
      const anchor = host.sockets.get(id)?.anchor;
      if (!anchor) return;
      anchor.updateWorldMatrix(true, false);
      const local = inverse.clone().multiply(anchor.matrixWorld);
      return {
        position: new THREE.Vector3().setFromMatrixPosition(local).toArray(),
        normal: new THREE.Vector3(0, 1, 0).transformDirection(local).toArray(),
      };
    };
    for (const fan of resolvedFans ?? []) {
      const pose = socketPose(fan.socketId);
      if (!pose) continue;
      const specs = getCatalogItem(fan.partId)?.specs;
      // Reuse the analyzer's per-fan rating without including built-in AIO fans.
      const flow = analyzeAirflow({ ...selection, cooler: null }, airflow, caseId, [fan]);
      geometry.fanSockets.push({
        ...pose,
        socketId: fan.socketId,
        zone: fan.zone,
        direction: fan.direction,
        diameterM: (specs?.fanSizeMm ?? specs?.widthMm ?? 120) / 1000,
        cfm: flow.intakeCfm + flow.exhaustCfm,
      });
    }
    const radiator = analyzeAirflow(selection, airflow, caseId, []);
    if (radiator.coolerRole === 'aio') {
      const socketId = 'socket_rad_top';
      const pose = socketPose(socketId) ?? {
        position: [center.x, shell.max.y, center.z] as Vec3,
        normal: [0, 1, 0] as Vec3,
      };
      const length = getCatalogItem(selection.cooler)?.specs.radiatorSizeMm ?? 240;
      geometry.fanSockets.push({
        ...pose,
        socketId,
        zone: 'top',
        direction: airflow.top,
        diameterM: Math.sqrt(length * 120) / 1000,
        cfm: radiator.intakeCfm + radiator.exhaustCfm,
      });
    }

    const sandwich = seed.layout === 'sandwich';
    const porosity: Record<string, number> = {
      gpu: 0.42,
      cooler: 0.5,
      aio_radiator: 0.5,
      psu: 0.3,
      mobo: 0.15,
      ram: 0.65,
    };
    for (const [id, { group }] of host.mountedHardware) {
      const meta = host.mountMeta?.get(id);
      const category =
        meta?.category ??
        getCatalogItem(meta?.partId ?? null)?.category ??
        Object.keys(porosity).find((key) => id.includes(key)) ??
        'other';
      const zone =
        category === 'aio_radiator' || category === 'cooler'
          ? 'cpu'
          : category === 'gpu' || category === 'psu'
            ? category
            : null;
      group.updateWorldMatrix(true, true);
      const box = new THREE.Box3().setFromObject(group).applyMatrix4(inverse);
      if (box.isEmpty()) {
        if (!zone) continue;
        const position = center.clone();
        if (sandwich) position.x += (zone === 'gpu' ? -0.25 : 0.25) * size.x;
        position.y += size.y * (category === 'aio_radiator' ? 0.4 : zone === 'cpu' ? 0.12 : -0.2);
        if (zone === 'psu') position.z += 0.3 * size.z;
        box.setFromCenterAndSize(position, size.clone().multiplyScalar(0.18));
      }
      const bounds = { id, min: box.min.toArray(), max: box.max.toArray() };
      geometry.obstacles.push({ ...bounds, category, porosity: porosity[category] ?? 0.8 });
      if (zone) geometry.heatSources.push({ ...bounds, zone, weight: category === 'aio_radiator' ? 4 : 1 });
    }
    if (sandwich) {
      const x = center.x + spineDeltaX;
      geometry.obstacles.push({
        id: 'spine',
        category: 'spine',
        porosity: 0,
        min: [x - 0.001, shell.min.y, shell.min.z],
        max: [x + 0.001, shell.max.y, shell.max.z],
      });
    }
    return geometry;
  }
}

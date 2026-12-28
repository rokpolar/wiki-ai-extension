import * as THREE from 'three';
import type { Disposable } from '../core/pointerController';
import { disposeObject3D } from '../core/disposeThree';
import type { GpuOsProfile } from '../core/gpuProfile';
import type { MountedHardwareEntry, SocketAnchor } from '../core/engineInternals';
import type { ThermalSimulationHost, ThermalSimulationRuntime } from '../../experimental/thermal/ThermalSimulationController';
import type { ThermalSimulationConfig, ThermalSimulationSnapshot } from '../../experimental/thermal/thermalTypes';
import type { CaseDefinition } from '../domain/caseRegistry';
import type { AirflowConfig, BuildSelection, CaseId, RgbZoneId, SocketId, StudioConfig } from '../domain/types';
import { buildAirflowArrows } from '../assembly/proceduralHardware';
import { disposeChildren } from '../assembly/cableAssembly';
import type { CaseMaterials } from '../rendering/caseMaterials';
import { InteriorRgbLighting } from '../rendering/interiorLighting';
import { fanZoneOfSocket, isFanSocket, resolveFanSlotDirection } from '../assembly/fanSlotLayout';
import { analyzeAirflow, type AirflowAnalysis, type ResolvedFanMount } from './airflowAnalyzer';
import { AirflowParticleSystem } from './airflowParticles';
import { FanBlurSystem } from './fanBlurDisc';
import { FanAnimator, fanHostKindFromSocket, type FanScanHost } from './fanAnimator';
import { RgbController, type RgbDriveState, type RgbHost } from './rgbController';
import {
  PowerButtonController,
  applyPowerLedMaterials,
  collectPowerLedMaterials,
  discoverOrAttachPowerButton,
} from './systemPowerAndRgb';

/** Engine-side surface the controller reads from / notifies. Implemented by StudioEngine (wired in Unit B4). */
export interface MotionSystemHost {
  readonly caseRoot: THREE.Group;
  readonly hardwareRoot: THREE.Group;
  readonly sockets: ReadonlyMap<SocketId, SocketAnchor>;
  readonly mountedHardware: ReadonlyMap<SocketId, MountedHardwareEntry>;
  readonly sharedEngineTextures: ReadonlySet<THREE.Texture>;
  /** Optional: part ids per mounted socket. Enables per-fan airflow analysis (placement + direction). */
  readonly mountMeta?: ReadonlyMap<SocketId, { partId: string; category?: string }>;
  getCaseId(): CaseId;
  getCaseDef(): CaseDefinition;
  getCaseMaterials(): CaseMaterials | null;
  getShellBounds(): THREE.Box3;
  getConfig(): StudioConfig;
  getSelection(): BuildSelection;
  getGpuProfile(): GpuOsProfile;
  isPowerHovered(): boolean;
  onPowerToggle(nextPowerOn: boolean): void;
  onAirflowAnalysis(analysis: AirflowAnalysis): void;
  releaseAirflowCache(): void;
  invalidate(): void;
  onThermalSnapshot?: (snapshot: ThermalSimulationSnapshot | null) => void;
  getDetachedPanelCount?(): number;
  /** Optional: current animated spine offset (particles bend around the spine). Defaults to 0. */
  getSpineDeltaX?(): number;
  /** Optional: airflow visibility changed (camera layer 1 toggle / pixel-ratio resync). */
  onAirflowVisibilityChange?(showAny: boolean, particlesToggled: boolean): void;
  /** Optional: toggle studio-room accent lights when RGB toggles. */
  setRoomAccentLightsEnabled?(enabled: boolean): void;
}

const DEFAULT_AIRFLOW: AirflowConfig = {
  top: 'exhaust',
  rear: 'exhaust',
  showArrows: false,
  showParticles: false,
  fanRpm: 1200,
};

export function rgbZoneForSocket(socketId: string): RgbZoneId | null {
  if (socketId.includes('fan_')) return 'fans';
  if (socketId.includes('rad') || socketId.includes('cooler')) return 'cooler';
  if (socketId.includes('gpu')) return 'gpu';
  if (socketId.includes('dimm') || socketId.includes('ram')) return 'ram';
  if (socketId.includes('mobo')) return 'case_interior';
  return null;
}

export class AirflowAndMotionController implements Disposable {
  private thermalController: ThermalSimulationRuntime | null = null;
  private thermalLoadPromise: Promise<void> | null = null;
  private pendingThermalConfig: ThermalSimulationConfig | null = null;
  private airflow: AirflowConfig = { ...DEFAULT_AIRFLOW };
  private readonly airflowRoot: THREE.Group;
  private airflowArrowsGroup: THREE.Group | null = null;
  private airflowParticleSystem: AirflowParticleSystem | null = null;
  private airflowElapsedSec = 0;
  private readonly fanAnimator: FanAnimator;
  private readonly rgbController: RgbController;
  private readonly fanBlur = new FanBlurSystem();
  private layoutMotion = false;
  private readonly interiorLighting: InteriorRgbLighting;
  private powerClick: PowerButtonController | null;
  private powerLedMaterials: THREE.MeshStandardMaterial[] = [];
  private powerLedFactor: number;
  private fallbackPowerButton: THREE.Object3D | null = null;
  private caseAccentLight: THREE.Object3D | null = null;
  private disposed = false;
  private lastAnalysisKey: string | null = null;
  private readonly chamber = new THREE.Box3();

  /** Force the next analysis publish (e.g. catalog specs changed under the same IDs). */
  public invalidateAnalysis(): void {
    this.lastAnalysisKey = null;
  }

  constructor(
    private readonly host: MotionSystemHost,
    /** Optional DI seam (tests inject animators to inspect their handles). */
    deps: { fanAnimator?: FanAnimator; rgbController?: RgbController } = {},
  ) {
    const powerOn = host.getConfig().systemPowerOn;
    this.fanAnimator = deps.fanAnimator ?? new FanAnimator();
    this.rgbController = deps.rgbController ?? new RgbController(powerOn ? 1 : 0);
    this.powerLedFactor = powerOn ? 1 : 0;
    this.interiorLighting = new InteriorRgbLighting(host.caseRoot);
    this.airflowRoot = new THREE.Group();
    this.airflowRoot.name = 'airflow_root';
    this.airflowRoot.layers.set(1);
    host.caseRoot.add(this.airflowRoot);
    this.powerClick = new PowerButtonController(powerOn, (next) => {
      this.host.onPowerToggle(next);
      this.paintPowerLed();
      this.host.invalidate();
    });
  }

  private get textures(): Set<THREE.Texture> {
    // disposal helpers take a mutable Set but only read membership
    return this.host.sharedEngineTextures as Set<THREE.Texture>;
  }

  getAirflowConfig(): AirflowConfig {
    return this.airflow;
  }

  getAirflowRoot(): THREE.Group {
    return this.airflowRoot;
  }

  getThermalOverlayRoot(): THREE.Object3D | null {
    return this.thermalController?.getThermalOverlayRoot() ?? null;
  }

  getAirflowArrows(): THREE.Group | null {
    return this.airflowArrowsGroup;
  }

  getAirflowParticleSystem(): AirflowParticleSystem | null {
    return this.airflowParticleSystem;
  }

  getPowerClick(): PowerButtonController | null {
    return this.powerClick;
  }

  /** Update top/rear fan directions only (from mount options), without visibility side-effects. */
  setFanDirections(top: AirflowConfig['top'], rear: AirflowConfig['rear'], refreshThermal = true): void {
    const changed = this.airflow.top !== top || this.airflow.rear !== rear;
    this.airflow.top = top;
    this.airflow.rear = rear;
    if (changed && refreshThermal) this.refreshThermalGeometry();
  }

  setAirflowConfig(airflow: AirflowConfig): void {
    const prev = this.airflow;
    const clampedRpm = Math.max(600, Math.min(2400, Math.round(airflow.fanRpm || 1200)));
    this.airflow = { ...airflow, fanRpm: clampedRpm };

    if (prev.top !== airflow.top || prev.rear !== airflow.rear || prev.fanRpm !== clampedRpm) {
      this.refreshThermalGeometry();
    }
    const showAny = this.airflow.showArrows || this.airflow.showParticles;
    const particlesToggled = prev.showParticles !== this.airflow.showParticles;
    const topologyChanged =
      prev.top !== this.airflow.top ||
      prev.rear !== this.airflow.rear ||
      prev.showArrows !== this.airflow.showArrows ||
      particlesToggled;

    this.host.onAirflowVisibilityChange?.(showAny, topologyChanged && particlesToggled);

    if (topologyChanged) {
      this.rebuildAirflow();
      if (particlesToggled) this.host.releaseAirflowCache();
    } else {
      // RPM-only update: keep existing geometry & phase, just adjust speed smoothly
      if (this.airflow.showParticles && this.airflowParticleSystem) {
        this.airflowParticleSystem.update(0, this.airflow.fanRpm);
      }
      this.publishAnalysis();
      if (this.airflow.showParticles && this.airflowParticleSystem) return;
    }
    this.host.invalidate();
  }

  rebuildAirflow(): void {
    if (this.airflowParticleSystem) {
      this.airflowElapsedSec = this.airflowParticleSystem.getElapsedSec();
      this.airflowParticleSystem = null;
    }
    this.airflowArrowsGroup = null;
    disposeChildren(this.airflowRoot, this.textures);
    const selection = this.host.getSelection();
    const caseId = this.host.getCaseDef().id;
    if (!this.airflow.showArrows && !this.airflow.showParticles) {
      this.publishAnalysis();
      return;
    }

    const posMap = new Map<SocketId, THREE.Vector3>();
    for (const [id, sock] of this.host.sockets.entries()) {
      posMap.set(id, sock.anchor.position.clone());
    }

    if (this.airflow.showArrows) {
      const arrows = buildAirflowArrows(this.airflow, selection, posMap, caseId);
      this.airflowArrowsGroup = arrows;
      this.airflowRoot.add(arrows);
    }

    if (this.airflow.showParticles) {
      const particleSys = new AirflowParticleSystem(this.airflow, selection, posMap, caseId, {
        spineDeltaX: this.host.getSpineDeltaX?.() ?? 0,
        qualityTier: this.host.getConfig().qualityTier,
        initialElapsedSec: this.airflowElapsedSec,
      });
      this.airflowParticleSystem = particleSys;
      this.airflowRoot.add(particleSys.group);
    }
    // Notify last: a re-entrant subscriber may rebuild airflow, which must see a consistent state.
    this.publishAnalysis();
  }

  /** Emit analysis only when its inputs (case, selection, directions, effective RPM) changed. */
  private publishAnalysis(): void {
    const selection = this.host.getSelection();
    const caseId = this.host.getCaseDef().id;
    const { top, rear, fanRpm } = this.airflow;
    const resolvedFans = this.resolveMountedFans();
    const fanKey = resolvedFans?.map((fan) => [fan.socketId, fan.partId, fan.direction]) ?? null;
    const key = JSON.stringify([caseId, top, rear, fanRpm, selection, fanKey]);
    if (key === this.lastAnalysisKey) return;
    this.lastAnalysisKey = key;
    this.host.onAirflowAnalysis(analyzeAirflow(selection, this.airflow, caseId, resolvedFans));
  }

  /** Mounted case fans with per-slot direction, sorted by socket id; `undefined` when the host has no mount meta. */
  private resolveMountedFans(): ResolvedFanMount[] | undefined {
    const meta = this.host.mountMeta;
    if (!meta) return undefined;
    const { mountOptions } = this.host.getConfig();
    const fans: ResolvedFanMount[] = [];
    for (const socketId of this.host.mountedHardware.keys()) {
      if (!isFanSocket(socketId)) continue;
      const zone = fanZoneOfSocket(socketId);
      const partId = meta.get(socketId)?.partId;
      if (!zone || !partId) continue;
      fans.push({ socketId, zone, partId, direction: resolveFanSlotDirection(socketId, mountOptions) });
    }
    return fans.sort((a, b) => (a.socketId < b.socketId ? -1 : a.socketId > b.socketId ? 1 : 0));
  }

  private createThermalHost(): ThermalSimulationHost {
    return {
      caseRoot: this.host.caseRoot,
      sockets: this.host.sockets,
      mountedHardware: this.host.mountedHardware,
      mountMeta: this.host.mountMeta,
      getCaseId: () => this.host.getCaseId(),
      getShellBounds: () => this.host.getShellBounds(),
      getConfig: () => this.host.getConfig(),
      getSelection: () => this.host.getSelection(),
      getAirflowConfig: () => this.airflow,
      resolveMountedFans: () => this.resolveMountedFans(),
      getDetachedPanelCount: () => this.host.getDetachedPanelCount?.() ?? 0,
      getSpineDeltaX: () => this.host.getSpineDeltaX?.() ?? 0,
      onThermalSnapshot: (snapshot) => this.host.onThermalSnapshot?.(snapshot),
      releaseAirflowCache: () => this.host.releaseAirflowCache(),
      invalidate: () => this.host.invalidate(),
    };
  }

  setThermalConfig(config: ThermalSimulationConfig): void {
    if (this.disposed) return;
    if (this.thermalController) {
      this.thermalController.setConfig(config);
      return;
    }
    this.pendingThermalConfig = { ...config };
    if (!config.enabled || this.thermalLoadPromise) return;
    this.thermalLoadPromise = import('../../experimental/thermal/ThermalSimulationController')
      .then(({ ThermalSimulationController }) => {
        if (this.disposed) return;
        this.thermalController ??= new ThermalSimulationController(this.createThermalHost());
        if (this.pendingThermalConfig) {
          this.thermalController.setConfig(this.pendingThermalConfig);
          this.pendingThermalConfig = null;
        }
      })
      .catch(() => {
        this.pendingThermalConfig = null;
      })
      .finally(() => {
        this.thermalLoadPromise = null;
      });
  }

  refreshThermalGeometry(): void {
    if (!this.disposed) this.thermalController?.refreshGeometry();
  }

  resetThermalSimulation(): void {
    this.thermalController?.reset();
  }

  seekThermalSimulation(targetSec: number): void {
    this.thermalController?.seek(targetSec);
  }

  jumpThermalToSteadyState(): void {
    this.thermalController?.jumpToSteadyState();
  }

  getThermalSnapshot(): ThermalSimulationSnapshot | null {
    return this.thermalController?.getSnapshot() ?? null;
  }

  applyRgbToggle(enabled: boolean): void {
    this.host.setRoomAccentLightsEnabled?.(enabled);
    this.rgbController.update(0, this.rgbDriveState());
  }

  /** Re-evaluate RGB targets immediately (e.g. after a config patch). */
  syncRgbNow(): void {
    this.rgbController.update(0, this.rgbDriveState());
  }

  setPower(powerOn: boolean): void {
    this.powerClick?.setPower(powerOn);
  }

  rgbDriveState(): RgbDriveState {
    const config = this.host.getConfig();
    return {
      powerOn: config.systemPowerOn,
      rgbEnabled: config.rgbEnabled,
      rgb: config.rgbConfig,
    };
  }

  refreshMotionAndLights(): void {
    this.fanBlur.release();
    const fanHosts: FanScanHost[] = [];
    const rgbHosts: RgbHost[] = [];
    for (const [socketId, entry] of this.host.mountedHardware) {
      const kind = fanHostKindFromSocket(socketId);
      if (kind) fanHosts.push({ object: entry.group, kind, socketId });
      rgbHosts.push({ object: entry.group, zone: rgbZoneForSocket(socketId) });
    }
    this.fanAnimator.rescan(fanHosts);
    this.rgbController.sync(rgbHosts);
    this.rgbController.update(0, this.rgbDriveState());
  }

  /** Puts the authored blades back. Must run before mounted hardware is cloned, disposed or rescanned. */
  releaseFanBlur(): void {
    this.fanBlur.release();
  }

  /** Still captures show sharp blades; the live blur returns as soon as the capture ends. */
  setCaptureMode(capturing: boolean): void {
    this.fanBlur.suspend(capturing);
    if (!capturing) this.fanBlur.update(this.fanAnimator.handles);
  }

  /** True when the last `animate` changed more than fan angles and lights, e.g. thermal geometry or blade swaps. */
  get hasLayoutMotion(): boolean {
    return this.layoutMotion;
  }

  /** True once after fading blades started or stopped casting shadows. */
  takeShadowChange(): boolean {
    return this.fanBlur.takeShadowChange();
  }

  /** World matrices of everything `animate` can move while the rest of the scene stands still. */
  updateMovingMatrices(): void {
    for (const { node } of this.fanAnimator.handles) node.updateWorldMatrix(false, true);
    for (const light of this.interiorLighting.lights) light.updateWorldMatrix(false, false);
  }

  installCasePowerAndAccents(caseBox: THREE.Box3): void {
    const caseRoot = this.host.caseRoot;
    this.disposeFallbackPowerButton();
    this.fallbackPowerButton = discoverOrAttachPowerButton(caseRoot, caseBox);
    this.powerLedMaterials = collectPowerLedMaterials(caseRoot);
    this.rgbController.attachCaseAccents(caseRoot, caseBox);
    this.refreshMotionAndLights();
    this.paintPowerLed();
  }

  paintPowerLed(): void {
    this.applyPowerLed(this.host.isPowerHovered());
  }

  applyPowerLed(hover: boolean): void {
    applyPowerLedMaterials(this.powerLedMaterials, this.powerLedFactor, hover);
  }

  clearCasePowerAndAccents(): void {
    this.disposeFallbackPowerButton();
    this.powerLedMaterials = [];
    this.caseAccentLight?.removeFromParent();
    this.caseAccentLight = null;
    this.rgbController.detachAccents();
  }

  /** Per-frame motion step. Returns true while anything is still animating. */
  animate(dtSec: number): boolean {
    let animating = false;
    const config = this.host.getConfig();

    if (this.fanAnimator.update(dtSec, config.systemPowerOn, config.mountOptions)) animating = true;

    const lightsLive = this.rgbController.update(dtSec, this.rgbDriveState());
    const { systemPowerOn: powerOn, rgbEnabled, rtLightingEnabled, qualityTier } = config;
    const samples = powerOn && rgbEnabled && rtLightingEnabled
      ? this.rgbController.getActiveInteriorRgbColors() : [];
    const fading = this.interiorLighting.sync(
      samples, { powerOn, rgbEnabled, rtLightingEnabled, qualityTier, explode: config.explodeAmount }, dtSec,
      samples.length > 0 ? this.interiorBounds() : undefined);
    if (lightsLive || fading) animating = true;

    if (this.powerClick) {
      const target = powerOn ? 1 : 0;
      const duration = target > this.powerLedFactor ? 0.55 : 0.8;
      const step = dtSec / Math.max(0.05, duration);
      if (this.powerLedFactor < target) this.powerLedFactor = Math.min(target, this.powerLedFactor + step);
      else if (this.powerLedFactor > target) this.powerLedFactor = Math.max(target, this.powerLedFactor - step);
      this.paintPowerLed();
      if (Math.abs(this.powerLedFactor - target) > 0.001) animating = true;
    }

    // After the LED update, so discs and fading blades show this frame's colours.
    const swappedBlades = this.fanBlur.update(this.fanAnimator.handles);

    this.layoutMotion = this.thermalController?.animate(dtSec) ?? false;
    // Blurred blades cast no AO, so the frame that swaps them needs a fresh AO map.
    this.layoutMotion ||= swappedBlades;
    return animating || this.layoutMotion;
  }

  /** Shell bounds are kept in case space; interior lights are placed in world space. */
  private interiorBounds(): THREE.Box3 {
    return this.chamber.copy(this.host.getShellBounds()).applyMatrix4(this.host.caseRoot.matrixWorld);
  }

  dispose(): void {
    if (this.disposed) return;
    this.disposed = true;
    this.pendingThermalConfig = null;
    this.fanBlur.dispose();
    this.thermalController?.dispose();
    this.thermalController = null;
    this.airflowParticleSystem = null;
    this.airflowArrowsGroup = null;
    this.airflowRoot.removeFromParent();
    disposeObject3D(this.airflowRoot, this.textures);
    // InteriorRgbLighting has no dispose(); an instant "off" sync releases its lights.
    const { qualityTier } = this.host.getConfig();
    this.interiorLighting.sync([], { powerOn: false, rgbEnabled: false, rtLightingEnabled: false, qualityTier });
    this.clearCasePowerAndAccents();
    this.powerClick = null;
  }

  private disposeFallbackPowerButton(): void {
    if (!this.fallbackPowerButton) return;
    this.fallbackPowerButton.removeFromParent();
    disposeObject3D(this.fallbackPowerButton, this.textures);
    this.fallbackPowerButton = null;
  }
}

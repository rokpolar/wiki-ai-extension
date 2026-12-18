import * as THREE from 'three';
import type { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { AirflowFrameCache } from './AirflowFrameCache';
import type { AirflowParticleSystem } from '../simulation/airflowParticles';
import { restoreCaseBatches, substituteCaseBatches, type CaseBatch } from '../assembly/caseLoader';

export interface CameraLerpState {
  startPos: THREE.Vector3;
  endPos: THREE.Vector3;
  startTarget: THREE.Vector3;
  endTarget: THREE.Vector3;
  startTime: number;
  durationMs: number;
}

export interface RenderBatchUnit {
  caseRoot: THREE.Group;
  isolatedUuid: string | null;
  isCurrentlyXray: boolean;
  caseBatches: CaseBatch[];
  /** Interactive panel detach offsets move nodes off their batched pose: render authored nodes. */
  hasCustomPanelMotion?: boolean;
}

export interface RenderLoopHost {
  renderer: THREE.WebGLRenderer;
  scene: THREE.Scene;
  camera: THREE.PerspectiveCamera;
  controls: OrbitControls;
  isDisposed(): boolean;
  isCapturing(): boolean;
  isVisibleInViewport(): boolean;
  getAirflowMaxFps(): number;
  getAirflowParticleSystem(): AirflowParticleSystem | null;
  isAirflowParticlesEnabled(): boolean;
  getAirflowFanRpm(): number;
  getCurrentExplode(): number;
  getDimmContacts(): readonly THREE.Object3D[];
  getBatchUnits(): RenderBatchUnit[];
  /** Advance build animations (self + peers). Returns true while anything is still animating. */
  animateBuilds(dtSec: number): boolean;
  updateActiveRoom(): void;
  fitShadowCamera(): void;
  updateSocketBillboards(): void;
  onFpsSample(fps: number): void;
}

const FPS_SAMPLE_WINDOW_MS = 800;

/** Owns RAF scheduling, camera easing, airflow throttling and FPS sampling for a StudioEngine. */
export class RenderLoopController {
  private rafId: number | null = null;
  private lastTickTime = 0;
  private needsRender = true;
  private controlsMoving = false;
  private viewChanged = false;
  private lastAirflowRenderTime = 0;
  private frameCounter = 0;
  private lastFpsSample = performance.now();
  private currentFps = 0;
  private activeCameraLerp: CameraLerpState | null = null;
  private airflowCache: AirflowFrameCache | null = null;

  constructor(private readonly host: RenderLoopHost) {}

  public invalidate(): void {
    if (this.host.isDisposed() || this.host.isCapturing()) return;
    this.airflowCache?.invalidate();
    this.needsRender = true;
    if (this.rafId === null && this.host.isVisibleInViewport()) {
      this.lastTickTime = performance.now();
      this.rafId = requestAnimationFrame(this.tick);
    }
  }

  public markControlsMoving(): void {
    this.controlsMoving = true;
  }

  public markViewChanged(): void {
    this.viewChanged = true;
  }

  public startCameraLerp(lerp: CameraLerpState): void {
    this.activeCameraLerp = lerp;
  }

  /** Clears the active lerp and returns it so callers can pause/resume it. */
  public cancelCameraLerp(): CameraLerpState | null {
    const previous = this.activeCameraLerp;
    this.activeCameraLerp = null;
    return previous;
  }

  public restoreCameraLerp(lerp: CameraLerpState | null): void {
    this.activeCameraLerp = lerp;
  }

  public cancelFrame(): void {
    if (this.rafId !== null) {
      cancelAnimationFrame(this.rafId);
      this.rafId = null;
    }
  }

  public releaseAirflowCache(): void {
    this.airflowCache?.dispose();
    this.airflowCache = null;
  }

  public isRunning(): boolean {
    return this.rafId !== null;
  }

  public get fps(): number {
    return this.currentFps;
  }

  public dispose(): void {
    this.cancelFrame();
    this.releaseAirflowCache();
  }

  private tick = (now: number): void => {
    const host = this.host;
    // Keep the current RAF id during controls.update: change events must not queue a second loop.
    if (host.isDisposed() || !host.isVisibleInViewport() || host.isCapturing()) {
      this.rafId = null;
      return;
    }

    const dtSec = Math.min(0.05, Math.max(0.001, (now - this.lastTickTime) / 1000));
    this.lastTickTime = now;

    let animating = this.stepCameraLerp(now);

    if (this.controlsMoving || animating) {
      this.controlsMoving = host.controls.update(dtSec);
      animating ||= this.controlsMoving;
    }

    if (host.animateBuilds(dtSec)) animating = true;

    const moving = animating || this.viewChanged;
    this.viewChanged = false;
    const particles = host.getAirflowParticleSystem();
    const airflow = host.isAirflowParticlesEnabled() && particles ? particles : null;
    let shouldRender = this.needsRender || animating;

    if (airflow) {
      const elapsedMs = now - this.lastAirflowRenderTime;
      const targetIntervalMs = Math.round(1000 / Math.max(10, host.getAirflowMaxFps()));
      if (shouldRender || elapsedMs >= targetIntervalMs) {
        // Cap airflow cadence per hardware/OS profile (15fps software CPU, 24fps tablet/mobile, 30fps desktop idle)
        const airflowDt =
          this.lastAirflowRenderTime > 0 ? Math.min(0.15, elapsedMs / 1000) : dtSec;
        airflow.update(airflowDt, host.getAirflowFanRpm());
        this.lastAirflowRenderTime = now;
        shouldRender = true;
      }
      animating = true;
    } else {
      this.lastAirflowRenderTime = 0;
    }

    if (shouldRender) {
      this.renderFrame(moving, airflow);
      this.needsRender = false;
      this.frameCounter++;
    }

    this.sampleFps(now);

    this.rafId = null;
    if (animating || this.needsRender) {
      this.rafId = requestAnimationFrame(this.tick);
    }
  };

  private stepCameraLerp(now: number): boolean {
    const lerp = this.activeCameraLerp;
    if (!lerp) return false;
    const t = Math.min(1, (now - lerp.startTime) / lerp.durationMs);
    const ease = 1 - Math.pow(1 - t, 3);
    this.host.camera.position.lerpVectors(lerp.startPos, lerp.endPos, ease);
    this.host.controls.target.lerpVectors(lerp.startTarget, lerp.endTarget, ease);
    if (t >= 1) this.activeCameraLerp = null;
    return true;
  }

  private renderFrame(moving: boolean, airflow: AirflowParticleSystem | null): void {
    const { renderer, scene, camera } = this.host;
    if (moving || this.needsRender) {
      this.host.updateActiveRoom();
      this.airflowCache?.invalidate();
    }
    if (renderer.shadowMap.needsUpdate) this.host.fitShadowCamera();
    this.host.updateSocketBillboards();

    // Substitute only during rasterization. Picking, snapshots and layout see authored nodes.
    const active: CaseBatch[] = [];
    for (const unit of this.host.getBatchUnits()) {
      if (!unit.caseRoot.visible || unit.isolatedUuid || unit.isCurrentlyXray || unit.hasCustomPanelMotion) continue;
      substituteCaseBatches(unit.caseRoot, unit.caseBatches, active);
    }
    try {
      if (!airflow) {
        renderer.render(scene, camera);
        return;
      }
      // During orbit the next frame cannot reuse the bake. Avoid the MSAA resolve and copy.
      const hideContacts = this.host.getCurrentExplode() === 0 && (moving || this.needsRender);
      const contacts = hideContacts ? this.host.getDimmContacts() : [];
      for (const contact of contacts) contact.visible = false;
      try {
        if (moving) {
          renderer.render(scene, camera);
        } else {
          this.airflowCache ??= new AirflowFrameCache(renderer);
          this.airflowCache.render(renderer, scene, camera, airflow);
        }
      } finally {
        for (const contact of contacts) contact.visible = true;
      }
    } finally {
      restoreCaseBatches(active);
    }
  }

  private sampleFps(now: number): void {
    if (now - this.lastFpsSample < FPS_SAMPLE_WINDOW_MS) return;
    const elapsedSec = (now - this.lastFpsSample) / 1000;
    const nextFps = Math.round(this.frameCounter / elapsedSec);
    if (nextFps !== this.currentFps) {
      this.currentFps = nextFps;
      this.host.onFpsSample(nextFps);
    }
    this.frameCounter = 0;
    this.lastFpsSample = now;
  }
}

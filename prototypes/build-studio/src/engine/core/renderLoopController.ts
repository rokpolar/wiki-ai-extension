import * as THREE from 'three';
import type { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { AirflowFrameCache } from './AirflowFrameCache';
import type { AirflowParticleSystem } from '../simulation/airflowParticles';
import type { PostProcessPipeline } from '../rendering/postProcessPipeline';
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
  /** After `animateBuilds`: true when only fan rotors and lights changed, so the static scene can be reused. */
  isRotorOnlyMotion?(): boolean;
  /** World matrices of the parts a rotor-only frame moves. */
  updateRotorMatrices?(): void;
  updateActiveRoom(): void;
  fitShadowCamera(): void;
  updateSocketBillboards(): void;
  onFpsSample(fps: number): void;
  /** HDR post chain, or null for the direct single-pass path. */
  getPostProcess?(): PostProcessPipeline | null;
  /** The chain threw while rendering: the host must dispose it and stop offering it. */
  onPostProcessFailure?(error: unknown): void;
  /** Display-referred overlay roots, composited after tone mapping by the post chain. */
  getOverlayRoots?(): THREE.Object3D[];
}

const FPS_SAMPLE_WINDOW_MS = 800;

/** Owns RAF scheduling, camera easing, airflow throttling and FPS sampling for a StudioEngine. */
export class RenderLoopController {
  private rafId: number | null = null;
  private inTick = false;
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
    if (this.rafId === null && !this.inTick && this.host.isVisibleInViewport()) {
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
    // Clear rafId before invoking callbacks so an exception never stalls future invalidate() calls;
    // `inTick` keeps synchronous controls.update('change') invalidations from queuing a second loop.
    this.rafId = null;
    if (host.isDisposed() || !host.isVisibleInViewport() || host.isCapturing()) {
      return;
    }

    this.inTick = true;
    let animating = false;
    try {
      const dtSec = Math.min(0.05, Math.max(0.001, (now - this.lastTickTime) / 1000));
      this.lastTickTime = now;

      animating = this.stepCameraLerp(now);

      if (this.controlsMoving || animating) {
        this.controlsMoving = host.controls.update(dtSec);
        animating ||= this.controlsMoving;
      }

      const buildsMoving = host.animateBuilds(dtSec);
      // Camera, layout, shadows and pending invalidations all need the full path.
      const rotorOnly = buildsMoving && !animating && !this.viewChanged && !this.needsRender
        && !host.renderer.shadowMap.needsUpdate && (host.isRotorOnlyMotion?.() ?? false);
      animating ||= buildsMoving;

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
        this.renderFrame(moving, airflow, rotorOnly);
        this.needsRender = false;
        this.frameCounter++;
      }

      this.sampleFps(now);
    } finally {
      this.inTick = false;
    }

    if ((animating || this.needsRender) && !host.isDisposed() && host.isVisibleInViewport() && !host.isCapturing()) {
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

  private renderFrame(moving: boolean, airflow: AirflowParticleSystem | null, rotorOnly: boolean): void {
    const { renderer, scene, camera } = this.host;
    if (moving || this.needsRender) {
      if (!rotorOnly) this.host.updateActiveRoom();
      this.airflowCache?.invalidate();
    }
    if (renderer.shadowMap.needsUpdate) this.host.fitShadowCamera();
    if (rotorOnly) this.host.updateRotorMatrices?.();
    else this.host.updateSocketBillboards();

    // Substitute only during rasterization. Picking, snapshots and layout see authored nodes.
    const active: CaseBatch[] = [];
    const { matrixWorldAutoUpdate } = scene;
    try {
      for (const unit of this.host.getBatchUnits()) {
        if (!unit.caseRoot.visible || unit.isolatedUuid || unit.isCurrentlyXray || unit.hasCustomPanelMotion) continue;
        substituteCaseBatches(unit.caseRoot, unit.caseBatches, active);
      }
      let post = this.host.getPostProcess?.() ?? null;
      const renderDirect = (target?: THREE.WebGLRenderTarget) => {
        if (!target) {
          renderer.render(scene, camera);
          return;
        }
        const prevTarget = renderer.getRenderTarget();
        renderer.setRenderTarget(target);
        try {
          renderer.render(scene, camera);
        } finally {
          renderer.setRenderTarget(prevTarget);
        }
      };
      const draw = (target?: THREE.WebGLRenderTarget) => {
        if (post) {
          try {
            post.render(camera, { overlays: this.host.getOverlayRoots?.(), target, reuseAO: rotorOnly });
            return;
          } catch (err) {
            // The chain restored the scene and renderer: finish this very frame without it.
            post = null;
            this.host.onPostProcessFailure?.(err);
          }
        }
        renderDirect(target);
      };
      if (rotorOnly) scene.matrixWorldAutoUpdate = false;
      if (!airflow) {
        draw();
        return;
      }
      // During orbit the next frame cannot reuse the bake. Avoid the MSAA resolve and copy.
      const hideContacts = this.host.getCurrentExplode() === 0 && (moving || this.needsRender);
      const contacts = hideContacts ? this.host.getDimmContacts() : [];
      for (const contact of contacts) contact.visible = false;
      try {
        if (moving) {
          draw();
        } else {
          if (this.airflowCache && this.airflowCache.multisampled === !!post) this.releaseAirflowCache();
          this.airflowCache ??= new AirflowFrameCache(renderer, !post);
          this.airflowCache.render(renderer, scene, camera, airflow, post ? draw : undefined);
        }
      } finally {
        for (const contact of contacts) contact.visible = true;
      }
    } finally {
      scene.matrixWorldAutoUpdate = matrixWorldAutoUpdate;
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

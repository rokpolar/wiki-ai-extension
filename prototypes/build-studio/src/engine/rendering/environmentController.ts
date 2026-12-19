import * as THREE from 'three';
import type { Disposable } from '../core/pointerController';
import { STUDIO_PRESETS } from '../domain/presets';
import type { StudioConfig } from '../domain/types';
import { createFloorSurfaceTextures, type FloorMaterialStyle, type SurfaceTextureSet } from './pbrTextures';
import {
  applyColorTemperature,
  applyPresetLights,
  createPresetBackdropTexture,
  getOrBuildEnvMap,
  type StudioLightRig,
} from './studioLighting';
import { buildStudioRoom, type StudioRoomHandle } from './studioRooms';

export type StudioRoomInstance = StudioRoomHandle;
export type StudioRoomStyle = StudioConfig['preset'];

/** Debounce for colour-temperature-driven PMREM rebuilds (ms). */
const ENV_REBUILD_DEBOUNCE_MS = 90;

export interface EnvironmentControllerHost {
  readonly renderer: THREE.WebGLRenderer;
  readonly scene: THREE.Scene;
  readonly roomRoot: THREE.Group;
  readonly backdropMat: THREE.MeshBasicMaterial;
  readonly pmremGenerator: THREE.PMREMGenerator;
  readonly hemiLight: THREE.HemisphereLight;
  readonly keyLight: THREE.DirectionalLight;
  readonly fillLight: THREE.DirectionalLight;
  readonly rimLight: THREE.DirectionalLight;
  readonly contactShadowMesh: THREE.Mesh;
  readonly contactCore: THREE.Mesh<THREE.PlaneGeometry, THREE.MeshBasicMaterial>;
  readonly sharedEngineTextures: Set<THREE.Texture>;
  getConfig(): StudioConfig;
  getCameraPosition(): THREE.Vector3;
  isDisposed(): boolean;
  /** Optional: debounced env rebuilds are skipped while a snapshot capture is running. */
  isCapturing?(): boolean;
  markShadowDirty(): void;
  invalidate(): void;
}

/**
 * Owns the studio environment: PMREM env-map LRU cache, debounced colour-temperature
 * rebuilds, floor surface textures, preset backdrop texture and the physical studio room.
 */
export class EnvironmentController implements Disposable {
  /** LRU-ordered (Map insertion order) PMREM targets; capped inside `getOrBuildEnvMap`. */
  private readonly envMapCache = new Map<string, THREE.WebGLRenderTarget>();
  private envRebuildTimer: number | null = null;
  private readonly floorSurfaceCache = new Map<FloorMaterialStyle, SurfaceTextureSet>();
  private activeRoom: StudioRoomInstance | null = null;
  private activeRoomStyle: StudioRoomStyle | null = null;
  private backdropTex: THREE.Texture | null = null;

  constructor(private readonly host: EnvironmentControllerHost) {}

  private get lightRig(): StudioLightRig {
    const { hemiLight, keyLight, fillLight, rimLight } = this.host;
    return { hemiLight, keyLight, fillLight, rimLight };
  }

  /** Cache keys in LRU order (oldest first). */
  get envMapKeys(): string[] {
    return [...this.envMapCache.keys()];
  }

  getActiveRoom(): StudioRoomInstance | null {
    return this.activeRoom;
  }

  getActiveRoomStyle(): StudioRoomStyle | null {
    return this.activeRoomStyle;
  }

  /** Engine-owned textures (env targets + floor surfaces + backdrop) for leak accounting. */
  collectTextures(into: Set<THREE.Texture>): void {
    for (const target of this.envMapCache.values()) into.add(target.texture);
    for (const { map, roughnessMap, bumpMap } of this.floorSurfaceCache.values()) {
      into.add(map);
      into.add(roughnessMap);
      into.add(bumpMap);
    }
    if (this.backdropTex) into.add(this.backdropTex);
  }

  getOrBuildEnvMap(presetId: StudioConfig['preset'], colorTempK: number): THREE.Texture {
    return getOrBuildEnvMap(this.envMapCache, this.host.pmremGenerator, presetId, colorTempK);
  }

  getOrBuildFloorSurface(style: FloorMaterialStyle): SurfaceTextureSet {
    let set = this.floorSurfaceCache.get(style);
    if (!set) {
      const maxAniso = Math.min(16, this.host.renderer.capabilities.getMaxAnisotropy());
      set = createFloorSurfaceTextures(style, maxAniso);
      this.floorSurfaceCache.set(style, set);
    }
    return set;
  }

  scheduleEnvRebuild(): void {
    if (this.envRebuildTimer !== null) window.clearTimeout(this.envRebuildTimer);
    this.envRebuildTimer = window.setTimeout(() => {
      this.envRebuildTimer = null;
      if (this.host.isDisposed() || this.host.isCapturing?.()) return;
      const config = this.host.getConfig();
      this.host.scene.environment = this.getOrBuildEnvMap(config.preset, config.colorTempK);
      this.host.invalidate();
    }, ENV_REBUILD_DEBOUNCE_MS);
  }

  applyPreset(presetId: StudioConfig['preset']): void {
    const preset = STUDIO_PRESETS[presetId];
    if (!preset) return;
    const { scene, roomRoot, backdropMat } = this.host;
    const config = this.host.getConfig();

    // Photographic cyclorama dome with studio spotlight pools
    const nextBackdropTex = createPresetBackdropTexture(presetId);
    this.backdropTex?.dispose();
    this.backdropTex = nextBackdropTex;
    backdropMat.map = nextBackdropTex;
    backdropMat.needsUpdate = true;

    // Cached procedural studio softbox PMREM env map
    scene.environment = this.getOrBuildEnvMap(presetId, config.colorTempK);
    scene.environmentIntensity = preset.envIntensity;

    // Rebuild 3D physical studio/room space for this preset
    const surface = this.getOrBuildFloorSurface(preset.floorStyle);
    this.disposeActiveRoom();
    this.activeRoom = buildStudioRoom(presetId, preset, surface, config.rgbEnabled);
    this.activeRoomStyle = presetId;
    roomRoot.add(this.activeRoom.root);
    this.activeRoom.updateForCamera(this.host.getCameraPosition());

    applyPresetLights(this.lightRig, presetId);
    this.applyColorTemperature(config.colorTempK);
    this.host.markShadowDirty();
    this.host.invalidate();
  }

  applyColorTemperature(kelvin: number): void {
    applyColorTemperature(this.lightRig, this.host.getConfig().preset, kelvin);
  }

  updateForCamera(cameraPos: THREE.Vector3): void {
    this.activeRoom?.updateForCamera(cameraPos);
  }

  /** Drop all cached PMREM targets (e.g. after WebGL context restore). */
  clearEnvMapCache(): void {
    for (const rt of this.envMapCache.values()) rt.dispose();
    this.envMapCache.clear();
  }

  dispose(): void {
    if (this.envRebuildTimer !== null) {
      window.clearTimeout(this.envRebuildTimer);
      this.envRebuildTimer = null;
    }
    this.disposeActiveRoom();
    this.clearEnvMapCache();
    for (const surface of this.floorSurfaceCache.values()) surface.dispose();
    this.floorSurfaceCache.clear();
    if (this.backdropTex && !this.host.sharedEngineTextures.has(this.backdropTex)) this.backdropTex.dispose();
    this.backdropTex = null;
  }

  private disposeActiveRoom(): void {
    if (!this.activeRoom) return;
    this.host.roomRoot.remove(this.activeRoom.root);
    this.activeRoom.dispose();
    this.activeRoom = null;
    this.activeRoomStyle = null;
  }
}

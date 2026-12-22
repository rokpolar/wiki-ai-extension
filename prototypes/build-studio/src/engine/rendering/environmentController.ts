import * as THREE from 'three';
import type { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { assetUrl } from '../core/assetUrl';
import { disposeObject3D } from '../core/disposeThree';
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
import {
  buildStudioRoom,
  isDeskStudioPreset,
  type StudioRoomHandle,
} from './studioRooms';

const DESK_PERIPHERAL_ACCENT_NAMES = new Set(['Monitor_Core_RGB_Ring', 'Keyboard_Chroma_RGB']);
const DESK_PERIPHERAL_SCREEN_NAMES = new Set(['Monitor_Screen', 'Laptop_Screen']);

function cloneDeskPeripheral(proto: THREE.Group, room: StudioRoomHandle): THREE.Group {
  const clone = proto.clone(true);
  clone.traverse((obj) => {
    if (!(obj instanceof THREE.Mesh)) return;
    obj.userData._sharedPropGeometry = true;
    const isScreen = DESK_PERIPHERAL_SCREEN_NAMES.has(obj.name);
    obj.castShadow = !isScreen;
    obj.receiveShadow = !isScreen;
    const isNamedAccent = DESK_PERIPHERAL_ACCENT_NAMES.has(obj.name);
    const prepareMaterial = (m: THREE.Material): THREE.Material => {
      const cloned = m.clone();
      if (isScreen) {
        // Prevent oblique depth precision artifacts against adjacent monitor bezels/housings.
        cloned.polygonOffset = true;
        cloned.polygonOffsetFactor = -1;
        cloned.polygonOffsetUnits = -1;
      }
      if ((isNamedAccent || Boolean(cloned.userData?.isRgb)) && cloned instanceof THREE.MeshStandardMaterial) {
        room.registerExternalAccentMaterial(cloned);
      }
      return cloned;
    };
    if (Array.isArray(obj.material)) {
      obj.material = obj.material.map(prepareMaterial);
    } else if (obj.material) {
      obj.material = prepareMaterial(obj.material);
    }
  });
  return clone;
}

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
  readonly gltfLoader?: GLTFLoader;
  getConfig(): StudioConfig;
  getCameraPosition(): THREE.Vector3;
  isDisposed(): boolean;
  /** Optional: debounced env rebuilds are skipped while a snapshot capture is running. */
  isCapturing?(): boolean;
  /** Optional: desk peripherals are hidden during multi-case comparison mode. */
  isComparing?(): boolean;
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
  private warmCacheTimer: number | null = null;
  private readonly floorSurfaceCache = new Map<FloorMaterialStyle, SurfaceTextureSet>();
  private readonly backdropCache = new Map<StudioRoomStyle, THREE.Texture>();
  private readonly roomCache = new Map<StudioRoomStyle, StudioRoomInstance>();
  private readonly deskPropCache = new Map<string, THREE.Group>();
  private readonly deskPropPromises = new Map<string, Promise<THREE.Group | null>>();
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
    for (const tex of this.backdropCache.values()) into.add(tex);
    const collectFromObject = (root: THREE.Object3D) => {
      root.traverse((obj) => {
        if (!(obj instanceof THREE.Mesh)) return;
        const mats = Array.isArray(obj.material) ? obj.material : [obj.material];
        for (const mat of mats) {
          if (!mat) continue;
          for (const value of Object.values(mat)) {
            if (value instanceof THREE.Texture) into.add(value);
          }
        }
      });
    };
    for (const room of this.roomCache.values()) collectFromObject(room.root);
    for (const proto of this.deskPropCache.values()) collectFromObject(proto);
  }

  getOrBuildBackdrop(presetId: StudioRoomStyle): THREE.Texture {
    let tex = this.backdropCache.get(presetId);
    if (!tex) {
      tex = createPresetBackdropTexture(presetId);
      this.backdropCache.set(presetId, tex);
    }
    return tex;
  }

  getOrBuildRoom(presetId: StudioRoomStyle): StudioRoomInstance {
    let room = this.roomCache.get(presetId);
    if (!room) {
      const preset = STUDIO_PRESETS[presetId];
      const surface = this.getOrBuildFloorSurface(preset.floorStyle);
      room = buildStudioRoom(presetId, preset, surface, this.host.getConfig().rgbEnabled);
      this.roomCache.set(presetId, room);
    }
    return room;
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

    // Cached photographic cyclorama dome with studio spotlight pools
    const nextBackdropTex = this.getOrBuildBackdrop(presetId);
    this.backdropTex = nextBackdropTex;
    backdropMat.map = nextBackdropTex;
    backdropMat.needsUpdate = true;

    // Cached procedural studio softbox PMREM env map
    scene.environment = this.getOrBuildEnvMap(presetId, config.colorTempK);
    scene.environmentIntensity = preset.envIntensity;

    // Swap cached 3D physical studio/room space without rebuilding geometry or textures
    const nextRoom = this.getOrBuildRoom(presetId);
    if (this.activeRoom && this.activeRoom !== nextRoom) {
      roomRoot.remove(this.activeRoom.root);
    }
    if (nextRoom.root.parent !== roomRoot) {
      roomRoot.add(nextRoom.root);
    }
    this.activeRoom = nextRoom;
    this.activeRoomStyle = presetId;
    nextRoom.setAccentLightsEnabled(config.rgbEnabled);
    nextRoom.setPeripheralsVisible(!this.host.isComparing?.());
    nextRoom.updateForCamera(this.host.getCameraPosition());

    if (isDeskStudioPreset(presetId) && nextRoom.deskPropSpecs.length > 0) {
      this.attachDeskPeripherals(presetId, nextRoom);
    }

    applyPresetLights(this.lightRig, presetId);
    this.applyColorTemperature(config.colorTempK);
    this.host.markShadowDirty();
    this.host.invalidate();
  }

  /**
   * Pre-warms an inactive preset (room geometry, textures, backdrop, PMREM env map, and desk
   * peripheral GLBs) so switching to it is instantaneous with zero pop-in.
   */
  warmPresetCache(presetId: StudioRoomStyle): void {
    if (this.host.isDisposed() || !(presetId in STUDIO_PRESETS)) return;
    const config = this.host.getConfig();
    this.getOrBuildBackdrop(presetId);
    this.getOrBuildEnvMap(presetId, config.colorTempK);
    const room = this.getOrBuildRoom(presetId);
    if (isDeskStudioPreset(presetId) && room.deskPropSpecs.length > 0) {
      this.attachDeskPeripherals(presetId, room);
    }
  }

  /** Schedules idle background pre-warming for all remaining studio presets. */
  scheduleWarmOtherPresets(): void {
    if (this.host.isDisposed() || this.warmCacheTimer !== null) return;
    if (typeof window === 'undefined') return;
    this.warmCacheTimer = window.setTimeout(() => {
      this.warmCacheTimer = null;
      if (this.host.isDisposed() || this.host.isCapturing?.()) return;
      for (const presetId of Object.keys(STUDIO_PRESETS) as StudioRoomStyle[]) {
        if (presetId !== this.activeRoomStyle) {
          this.warmPresetCache(presetId);
        }
      }
    }, 450);
  }

  setDeskPeripheralsVisible(visible: boolean): void {
    this.activeRoom?.setPeripheralsVisible(visible);
  }

  private loadDeskProp(glbPath: string): Promise<THREE.Group | null> {
    const cached = this.deskPropCache.get(glbPath);
    if (cached) return Promise.resolve(cached);
    const existing = this.deskPropPromises.get(glbPath);
    if (existing) return existing;
    const loader = this.host.gltfLoader;
    if (!loader || typeof loader.loadAsync !== 'function') return Promise.resolve(null);

    const url = assetUrl(glbPath);
    const promise = loader
      .loadAsync(url)
      .then((gltf) => {
        if (this.host.isDisposed()) {
          disposeObject3D(gltf.scene, this.host.sharedEngineTextures);
          return null;
        }
        this.deskPropCache.set(glbPath, gltf.scene);
        return gltf.scene;
      })
      .catch(() => null)
      .finally(() => {
        this.deskPropPromises.delete(glbPath);
      });
    this.deskPropPromises.set(glbPath, promise);
    return promise;
  }

  private attachDeskPeripherals(presetId: StudioRoomStyle, room: StudioRoomHandle): void {
    const markerHost = room.peripheralsMount ?? room.structureMount;
    if (!markerHost || markerHost.userData._peripheralsRequested) return;
    markerHost.userData._peripheralsRequested = true;
    for (const spec of room.deskPropSpecs) {
      void this.loadDeskProp(spec.url).then((proto) => {
        if (!proto || this.host.isDisposed() || this.roomCache.get(presetId) !== room) return;
        const targetMount = spec.isStructure ? room.structureMount : room.peripheralsMount;
        if (!targetMount || targetMount.getObjectByName(spec.name)) return;
        const instance = cloneDeskPeripheral(proto, room);
        instance.name = spec.name;
        instance.position.set(...spec.position);
        if (spec.rotationY) instance.rotation.y = spec.rotationY;
        targetMount.add(instance);
        if (spec.isStructure && room.structureFallback) {
          room.structureFallback.visible = false;
        }
        if (this.activeRoom === room) {
          this.host.markShadowDirty();
          this.host.invalidate();
        }
      });
    }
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
    if (this.warmCacheTimer !== null) {
      window.clearTimeout(this.warmCacheTimer);
      this.warmCacheTimer = null;
    }
    for (const room of this.roomCache.values()) {
      this.host.roomRoot.remove(room.root);
      room.dispose();
    }
    this.roomCache.clear();
    this.activeRoom = null;
    this.activeRoomStyle = null;
    this.clearEnvMapCache();
    for (const surface of this.floorSurfaceCache.values()) surface.dispose();
    this.floorSurfaceCache.clear();
    for (const tex of this.backdropCache.values()) {
      if (!this.host.sharedEngineTextures.has(tex)) tex.dispose();
    }
    this.backdropCache.clear();
    this.backdropTex = null;
    for (const proto of this.deskPropCache.values()) {
      disposeObject3D(proto, this.host.sharedEngineTextures);
    }
    this.deskPropCache.clear();
    this.deskPropPromises.clear();
  }
}

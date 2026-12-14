import { AirflowFrameCache } from './AirflowFrameCache';
import { assetUrl } from './assetUrl';
import { detectGpuOsProfile, type GpuOsProfile } from './gpuProfile';
import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { KTX2Loader } from 'three/addons/loaders/KTX2Loader.js';
import { MeshoptDecoder } from 'three/addons/libs/meshopt_decoder.module.js';
import {
  CAMERA_PRESETS,
  DEFAULT_BUILD_SELECTION,
  DEFAULT_STUDIO_CONFIG,
  STUDIO_PRESETS,
  focalLengthToVerticalFovDeg,
  kelvinToTintRgb,
} from './presets';
import {
  createAnodizedAluminumGrain,
  createFloorSurfaceTextures,
  createPerforatedMeshTextures,
  type AluminumGrainSet,
  type PerforatedMeshTextureSet,
  type PerforatedVariant,
  type FloorMaterialStyle,
  type SurfaceTextureSet,
} from './pbrTextures';
import {
  buildStudioEnvMap,
  createBackdropGradientTexture,
  createContactShadowTexture,
} from './studioEnvironment';
import { buildStudioRoom, type StudioRoomHandle } from './studioRooms';
import { applyPhotographicFinish } from './snapshotPostProcess';
import { buildAirflowArrows, buildProceduralHardwareForSelection } from './proceduralHardware';
import { AirflowParticleSystem } from './airflowParticles';
import { buildPowerCables } from './powerCables';
import {
  AIO_PORT_BLOCK_1,
  AIO_PORT_BLOCK_2,
  AIO_PORT_RAD_1,
  AIO_PORT_RAD_2,
  buildAioCoolantTubes,
  createEpdmSleeveTexture,
  isAioCooler,
} from './aioBuilder';
import { HARDWARE_CATALOG, getCatalogItem, setRuntimeCatalog } from './hardwareCatalog';
import {
  CASE_REGISTRY,
  getCaseDefinition,
  getCaseFixedParts,
  getSpineDeltaX,
  resolveCaseFinish,
  type CaseDefinition,
} from './caseRegistry';
import {
  SOCKET_TO_MATE_ID,
  basisToQuaternion,
  buildMatePointMarkers,
  computeMoboMateWorldPositions,
  normalizeGpuHorizontalChirality,
  solvePlugOffset,
  type MatePointId,
} from './matingSystem';
import type {
  AirflowConfig,
  BuildSelection,
  CameraAngleId,
  CameraPose,
  CaseId,
  CasePartInfo,
  GlbMountTransform,
  HardwareCatalogItem,
  PartCategory,
  QualityTier,
  SceneMetrics,
  SnapshotOptions,
  SnapshotProgress,
  SocketId,
  SpineSlotMode,
  StudioConfig,
} from './types';

type MaterialRole = 'alu' | 'rail' | 'glass' | 'frost' | 'carbon' | 'fixed' | 'other';
type OpacityBucket = 'outer' | 'chassis';

interface MaterialRegistryEntry {
  material: THREE.Material;
  role: MaterialRole;
  /** FormD T1 alpha-tested perforated mesh material */
  perf?: boolean;
  bucket: OpacityBucket;
  origTransparent: boolean;
  origOpacity: number;
  origDepthWrite: boolean;
  origSinglePass: boolean;
}

interface TrackedNode {
  kind: 'case' | 'hardware';
  object: THREE.Object3D;
  basePosition: THREE.Vector3;
  travelMeters: THREE.Vector3;
  partGroup: number;
  label: string;
  vents?: number;
  userHidden: boolean;
  socketId?: SocketId;
  /** 1 = rides with the sliding spine (FormD T1), 0 = fixed */
  spineFactor: 0 | 1;
}

interface SocketAnchor {
  id: SocketId;
  anchor: THREE.Group;
  basePosition: THREE.Vector3;
  followPartPrefix?: string;
  extraTravel: THREE.Vector3;
  spineFactor: 0 | 1;
  plugExtraOverride?: [number, number, number];
  dualFanOffsetZ?: number;
}

export interface StudioEngineCallbacks {
  onLoaded?: (parts: CasePartInfo[], metrics: SceneMetrics) => void;
  onHardwareLoadingChange?: (loadingCount: number) => void;
  onMetricsUpdate?: (metrics: SceneMetrics) => void;
  onPartSelected?: (part: CasePartInfo | null) => void;
  onSandboxPreviewCleared?: () => void;
  onContextLost?: (lost: boolean) => void;
  onError?: (err: Error) => void;
}

/** Convert Blender Z-up mm vector to glTF/Three.js Y-up meters */
export function blenderMmToThree(xMm: number, yMm: number, zMm: number): THREE.Vector3 {
  return new THREE.Vector3(xMm * 0.001, zMm * 0.001, -yMm * 0.001);
}

const TEXTURE_MAP_KEYS = [
  'map',
  'alphaMap',
  'aoMap',
  'bumpMap',
  'emissiveMap',
  'envMap',
  'lightMap',
  'metalnessMap',
  'normalMap',
  'roughnessMap',
] as const;

function disposeObject3D(
  root: THREE.Object3D,
  sharedTextures?: ReadonlySet<THREE.Texture>
): void {
  const geometries = new Set<THREE.BufferGeometry>();
  const materials = new Set<THREE.Material>();
  const textures = new Set<THREE.Texture>();

  root.traverse((obj) => {
    if (obj instanceof THREE.Mesh) {
      if (obj.geometry) geometries.add(obj.geometry);
      const mats = Array.isArray(obj.material) ? obj.material : [obj.material];
      for (const m of mats) {
        if (!m) continue;
        materials.add(m);
        for (const key of TEXTURE_MAP_KEYS) {
          const tex = (m as unknown as Record<string, unknown>)[key];
          if (tex instanceof THREE.Texture && !sharedTextures?.has(tex)) {
            textures.add(tex);
          }
        }
      }
    }
  });

  for (const g of geometries) g.dispose();
  for (const t of textures) t.dispose();
  for (const m of materials) m.dispose();
}

function isNearBlack(c: THREE.Color): boolean {
  return c.r <= 0.02 && c.g <= 0.02 && c.b <= 0.02;
}

/**
 * Generates clean world-scale box-projected UVs on meshes that have no TEXCOORD_0
 * (such as procedural bpy meshes from LP-P8.glb), enabling micro bead-blast
 * anodized aluminum roughness & bump maps without stretching.
 */
function ensureBoxUVs(
  geometry: THREE.BufferGeometry,
  metersPerTile = 0.16,
  scale: THREE.Vector3 = new THREE.Vector3(1, 1, 1)
): void {
  // Explicit UVs (e.g. 'T1 Perf *' millimetre-pitched TEXCOORD_0) are preserved untouched
  if (geometry.attributes.uv) return;
  const pos = geometry.attributes.position;
  if (!pos) return;
  if (!geometry.attributes.normal) {
    geometry.computeVertexNormals();
  }
  const norm = geometry.attributes.normal;
  const uvs = new Float32Array(pos.count * 2);
  const invScale = 1 / metersPerTile;

  for (let i = 0; i < pos.count; i++) {
    // KHR_mesh_quantization moves the real size into node.scale: apply it before tiling
    const x = pos.getX(i) * scale.x;
    const y = pos.getY(i) * scale.y;
    const z = pos.getZ(i) * scale.z;
    const ax = Math.abs(norm.getX(i));
    const ay = Math.abs(norm.getY(i));
    const az = Math.abs(norm.getZ(i));

    let u: number;
    let v: number;
    if (ax >= ay && ax >= az) {
      u = z * invScale;
      v = y * invScale;
    } else if (ay >= ax && ay >= az) {
      u = x * invScale;
      v = z * invScale;
    } else {
      u = x * invScale;
      v = y * invScale;
    }
    uvs[i * 2] = u;
    uvs[i * 2 + 1] = v;
  }

  geometry.setAttribute('uv', new THREE.BufferAttribute(uvs, 2));
}

function countTriangles(root: THREE.Object3D): { triangles: number; meshes: number } {
  let triangles = 0;
  let meshes = 0;
  root.traverse((obj) => {
    if (obj instanceof THREE.Mesh) {
      meshes++;
      const geom = obj.geometry;
      if (geom.index) {
        triangles += geom.index.count / 3;
      } else if (geom.attributes.position) {
        triangles += geom.attributes.position.count / 3;
      }
    }
  });
  return { triangles: Math.round(triangles), meshes };
}

/** Halton low-discrepancy sequence for jittered sub-pixel AA & softbox area-light sampling */
function halton(index: number, base: number): number {
  let result = 0;
  let f = 1 / base;
  let i = index;
  while (i > 0) {
    result += f * (i % base);
    i = Math.floor(i / base);
    f /= base;
  }
  return result;
}

/** Uniform disk sample (Vogel/concentric) from [0,1)^2 */
function sampleDisk(u1: number, u2: number): [number, number] {
  const r = Math.sqrt(u1);
  const theta = 2 * Math.PI * u2;
  return [r * Math.cos(theta), r * Math.sin(theta)];
}

function nextAnimationFrame(): Promise<void> {
  return new Promise((resolve) => requestAnimationFrame(() => resolve()));
}

/** 256-entry sRGB -> linear LUT for physically accurate linear-light sample accumulation */
const SRGB_TO_LINEAR = new Float32Array(256);
for (let i = 0; i < 256; i++) {
  const c = i / 255;
  SRGB_TO_LINEAR[i] = c <= 0.04045 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4);
}

function linearToSrgbByte(linear: number): number {
  const clamped = Math.max(0, Math.min(1, linear));
  const srgb =
    clamped <= 0.0031308
      ? clamped * 12.92
      : 1.055 * Math.pow(clamped, 1 / 2.4) - 0.055;
  return Math.round(srgb * 255);
}

export class StudioEngine {
  private container: HTMLElement;
  private callbacks: StudioEngineCallbacks;
  private config: StudioConfig;
  private selection: BuildSelection = { ...DEFAULT_BUILD_SELECTION };
  private airflow: AirflowConfig = {
    top: 'exhaust',
    rear: 'exhaust',
    showArrows: false,
    showParticles: false,
    fanRpm: 1200,
  };
  private airflowParticleSystem: AirflowParticleSystem | null = null;
  private viewChanged = false;
  private controlsMoving = false;
  private airflowCache: AirflowFrameCache | null = null;

  private releaseAirflowCache(): void {
    this.airflowCache?.dispose();
    this.airflowCache = null;
  }

  private airflowElapsedSec = 0;
  private lastAirflowRenderTime = 0;
  private pathtracerModule: typeof import('./pathtracerSnapshot') | null = null;
  private gpuProfile: GpuOsProfile;

  private renderer: THREE.WebGLRenderer;
  private scene: THREE.Scene;
  private camera: THREE.PerspectiveCamera;
  private controls: OrbitControls;

  private gltfLoader: GLTFLoader;
  private ktx2Loader: KTX2Loader;
  private pmremGenerator: THREE.PMREMGenerator;
  private envCache = new Map<string, THREE.WebGLRenderTarget>();
  private envRebuildTimer: number | null = null;

  private floorSurfaceCache = new Map<FloorMaterialStyle, SurfaceTextureSet>();
  private aluGrain: AluminumGrainSet;
  private sharedEngineTextures: Set<THREE.Texture>;

  private backdropDome: THREE.Mesh;
  private backdropMat: THREE.MeshBasicMaterial;
  private backdropTex: THREE.CanvasTexture | null = null;

  private contactTex: THREE.CanvasTexture;

  private roomRoot: THREE.Group;
  private activeRoom: StudioRoomHandle | null = null;
  private contactShadowMesh: THREE.Mesh;
  private feetBottomY = -0.006;

  private hemiLight: THREE.HemisphereLight;
  private keyLight: THREE.DirectionalLight;
  private fillLight: THREE.DirectionalLight;
  private rimLight: THREE.DirectionalLight;

  private caseRoot: THREE.Group;
  private socketRoot: THREE.Group;
  private cableRoot: THREE.Group;
  private aioTubeRoot: THREE.Group;
  private aioTubesDirty = false;
  private epdmSleeveTex: THREE.CanvasTexture | null = null;
  private sandboxPreview: {
    socketId: SocketId;
    wrapper: THREE.Group;
    sourceGroup: THREE.Group;
    hiddenGroup: THREE.Object3D | null;
  } | null = null;
  private airflowRoot: THREE.Group;
  private mateMarkerRoot: THREE.Group;

  private caseNodes: TrackedNode[] = [];
  private caseDef: CaseDefinition = getCaseDefinition(DEFAULT_STUDIO_CONFIG.caseId);
  private caseLoadVersion = 0;
  private perfTextureCache = new Map<PerforatedVariant, PerforatedMeshTextureSet>();
  private glbFailedIds = new Set<string>();
  private currentSpineDeltaX = 0;
  private targetSpineDeltaX = 0;
  private layoutDirty = false;
  private spineAnimating = false;
  private sockets = new Map<SocketId, SocketAnchor>();
  private mountedHardware = new Map<SocketId, { group: THREE.Group; pooled: boolean }>();
  private readonly dimmContacts: THREE.Object3D[] = [];
  private glbHardwarePool = new Map<string, THREE.Group>();
  private glbLoadingPromises = new Map<string, Promise<THREE.Group>>();
  private selectionVersion = 0;
  private materialRegistry: MaterialRegistryEntry[] = [];
  private isCurrentlyXray = false;

  private resizeObserver: ResizeObserver;
  private intersectionObserver: IntersectionObserver;
  private isVisibleInViewport = true;
  private isCapturing = false;
  private rafId: number | null = null;
  private disposed = false;
  private needsRender = true;
  private lastTickTime = 0;

  private activeCameraLerp: {
    startPos: THREE.Vector3;
    endPos: THREE.Vector3;
    startTarget: THREE.Vector3;
    endTarget: THREE.Vector3;
    startTime: number;
    durationMs: number;
  } | null = null;

  private currentExplode = 0;
  private currentSideOpen = 0;
  private isolatedUuid: string | null = null;

  private raycaster = new THREE.Raycaster();

  private metrics: SceneMetrics = {
    caseTriangles: 0,
    caseMeshes: 0,
    hardwareTriangles: 0,
    totalTriangles: 0,
    loadTimeMs: 0,
    glbBytes: 0,
    fps: 0,
  };
  private frameCounter = 0;
  private lastFpsSample = performance.now();

  constructor(
    container: HTMLElement,
    initialConfig: Partial<StudioConfig> = {},
    callbacks: StudioEngineCallbacks = {}
  ) {
    this.container = container;
    this.callbacks = callbacks;
    this.config = { ...DEFAULT_STUDIO_CONFIG, ...initialConfig };
    this.caseDef = getCaseDefinition(this.config.caseId);
    this.targetSpineDeltaX = getSpineDeltaX(this.config.caseId, this.config.spineSlotMode);
    this.currentSpineDeltaX = this.targetSpineDeltaX;

    // Renderer (PCFShadowMap enables shadow.radius softness; AgX matches Blender reference)
    this.renderer = new THREE.WebGLRenderer({
      antialias: true,
      alpha: true,
      powerPreference: 'high-performance',
    });
    this.renderer.outputColorSpace = THREE.SRGBColorSpace;
    this.renderer.toneMapping = THREE.AgXToneMapping;
    this.renderer.toneMappingExposure = this.config.exposure;
    this.renderer.shadowMap.enabled = this.config.shadowsEnabled;
    this.renderer.shadowMap.type = THREE.PCFShadowMap;
    this.renderer.shadowMap.autoUpdate = false;
    this.renderer.shadowMap.needsUpdate = true;

    this.renderer.domElement.style.display = 'block';
    this.renderer.domElement.style.width = '100%';
    this.renderer.domElement.style.height = '100%';
    this.container.appendChild(this.renderer.domElement);

    this.gpuProfile = detectGpuOsProfile(this.renderer.getContext());
    if (initialConfig?.qualityTier === undefined) {
      this.config.qualityTier = this.gpuProfile.recommendedQualityTier;
    }

    const maxAniso = Math.min(16, this.renderer.capabilities.getMaxAnisotropy());
    this.aluGrain = createAnodizedAluminumGrain(maxAniso);
    this.sharedEngineTextures = new Set<THREE.Texture>([
      this.aluGrain.roughnessMap,
      this.aluGrain.bumpMap,
    ]);

    // Persistent shared loaders (Meshopt + local KTX2 Basis transcoder ready)
    this.ktx2Loader = new KTX2Loader();
    this.ktx2Loader.setTranscoderPath(assetUrl('/basis/'));
    this.ktx2Loader.detectSupport(this.renderer);
    this.gltfLoader = new GLTFLoader();
    this.gltfLoader.setMeshoptDecoder(MeshoptDecoder);
    this.gltfLoader.setKTX2Loader(this.ktx2Loader);

    // Persistent PMREM generator (avoids shader recompiles on preset switch)
    this.pmremGenerator = new THREE.PMREMGenerator(this.renderer);

    // Scene (no Fog — seamless tone-mapped cyclorama dome + radial alpha floor)
    this.scene = new THREE.Scene();

    // Tone-mapped seamless cyclorama backdrop dome
    this.backdropMat = new THREE.MeshBasicMaterial({
      side: THREE.BackSide,
      depthWrite: false,
      fog: false,
      toneMapped: true,
    });
    this.backdropDome = new THREE.Mesh(new THREE.SphereGeometry(9, 32, 24), this.backdropMat);
    this.backdropDome.renderOrder = -10;
    this.scene.add(this.backdropDome);

    // Camera
    const width = Math.max(1, container.clientWidth);
    const height = Math.max(1, container.clientHeight);
    const fov = focalLengthToVerticalFovDeg(this.config.focalLengthMm);
    this.camera = new THREE.PerspectiveCamera(fov, width / height, 0.01, 25);
    this.renderer.setSize(width, height, false);

    // Controls
    this.controls = new OrbitControls(this.camera, this.renderer.domElement);
    this.controls.enableDamping = true;
    this.controls.dampingFactor = 0.08;
    this.controls.maxPolarAngle = Math.PI * 0.495;
    this.controls.enabled = !this.config.cameraLocked;
    this.updateOrbitDistanceLimits(this.config.focalLengthMm);
    this.controls.addEventListener('change', () => {
      this.viewChanged = true;
      this.controlsMoving = true;
      this.invalidate();
    });
    this.controls.addEventListener('start', () => {
      this.activeCameraLerp = null;
      this.invalidate();
    });

    // Lights
    this.hemiLight = new THREE.HemisphereLight('#ffffff', '#8892a0', 0.25);
    this.scene.add(this.hemiLight);

    this.keyLight = new THREE.DirectionalLight('#ffffff', 2.5);
    this.keyLight.castShadow = true;
    this.keyLight.shadow.camera.near = 0.1;
    this.keyLight.shadow.camera.far = 3.5;
    const shadowBound = 0.78;
    this.keyLight.shadow.camera.left = -shadowBound;
    this.keyLight.shadow.camera.right = shadowBound;
    this.keyLight.shadow.camera.top = shadowBound;
    this.keyLight.shadow.camera.bottom = -shadowBound;
    this.keyLight.shadow.bias = -0.0002;
    this.keyLight.shadow.normalBias = 0.0012;
    this.keyLight.shadow.radius = 2.8;
    this.scene.add(this.keyLight);

    this.fillLight = new THREE.DirectionalLight('#e6efff', 0.75);
    this.scene.add(this.fillLight);

    this.rimLight = new THREE.DirectionalLight('#fff7ea', 1.9);
    this.scene.add(this.rimLight);

    // Apply quality tier AFTER lights exist
    this.applyQualityTier(this.config.qualityTier);

    // 3D Physical Studio Room Root (tabletop / cyclorama floor sits at local y = 0)
    this.roomRoot = new THREE.Group();
    this.roomRoot.name = 'studio_room_root';
    this.roomRoot.position.y = this.feetBottomY;
    this.scene.add(this.roomRoot);

    // Contact shadow grounding plane
    this.contactTex = createContactShadowTexture();
    const contactMat = new THREE.MeshBasicMaterial({
      map: this.contactTex,
      transparent: true,
      opacity: 0.56,
      depthWrite: false,
      fog: false,
    });
    this.contactShadowMesh = new THREE.Mesh(new THREE.PlaneGeometry(0.32, 0.48), contactMat);
    this.contactShadowMesh.rotation.x = -Math.PI / 2;
    this.contactShadowMesh.position.set(0, this.feetBottomY + 0.0006, 0);
    this.scene.add(this.contactShadowMesh);

    // Scene hierarchy
    this.caseRoot = new THREE.Group();
    this.caseRoot.name = 'case_root';
    this.scene.add(this.caseRoot);

    this.socketRoot = new THREE.Group();
    this.socketRoot.name = 'socket_root';
    this.caseRoot.add(this.socketRoot);

    this.cableRoot = new THREE.Group();
    this.cableRoot.name = 'cable_root';
    this.caseRoot.add(this.cableRoot);

    this.aioTubeRoot = new THREE.Group();
    this.aioTubeRoot.name = 'aio_tube_root';
    this.caseRoot.add(this.aioTubeRoot);

    this.airflowRoot = new THREE.Group();
    this.airflowRoot.name = 'airflow_root';
    this.airflowRoot.layers.set(1);
    this.caseRoot.add(this.airflowRoot);

    this.mateMarkerRoot = new THREE.Group();
    this.mateMarkerRoot.name = 'mate_marker_root';
    this.caseRoot.add(this.mateMarkerRoot);

    // Listeners
    this.renderer.domElement.addEventListener('dblclick', this.onDoubleClick);
    this.renderer.domElement.addEventListener('webglcontextlost', this.onContextLost);
    this.renderer.domElement.addEventListener('webglcontextrestored', this.onContextRestored);

    this.resizeObserver = new ResizeObserver(() => this.handleResize());
    this.resizeObserver.observe(this.container);

    this.intersectionObserver = new IntersectionObserver(
      (entries) => {
        this.isVisibleInViewport = entries[0]?.isIntersecting ?? true;
        if (this.isVisibleInViewport) this.invalidate();
      },
      { threshold: 0.01 }
    );
    this.intersectionObserver.observe(this.container);

    // Apply initial preset + camera + default fallback sockets
    this.applyPreset(this.config.preset);
    this.setCameraAngle('hero', false);
    this.initSockets(null);
    this.setBuildSelection(this.selection);
  }

  public getSceneMetrics(): SceneMetrics {
    return { ...this.metrics };
  }

  public invalidate(): void {
    if (this.disposed || this.isCapturing) return;
    this.airflowCache?.invalidate();
    this.needsRender = true;
    if (this.rafId === null && this.isVisibleInViewport) {
      this.lastTickTime = performance.now();
      this.rafId = requestAnimationFrame(this.tick);
    }
  }

  /** Loads a registered case (LP-P8 / FormD T1) and re-mounts the current build into its sockets */
  public async loadCaseById(caseId: CaseId): Promise<void> {
    await this.loadCase(getCaseDefinition(caseId).glbUrl, caseId);
  }

  public getCaseId(): CaseId {
    return this.caseDef.id;
  }

  private getPerfTextures(variant: PerforatedVariant): PerforatedMeshTextureSet {
    let set = this.perfTextureCache.get(variant);
    if (!set) {
      set = createPerforatedMeshTextures(variant, 8);
      this.perfTextureCache.set(variant, set);
      this.sharedEngineTextures.add(set.alphaMap);
      this.sharedEngineTextures.add(set.normalMap);
      this.sharedEngineTextures.add(set.roughnessMap);
    }
    return set;
  }

  public async loadCase(glbUrl: string, caseId?: CaseId): Promise<void> {
    const startMs = performance.now();
    const loadVersion = ++this.caseLoadVersion;
    const resolvedId: CaseId =
      caseId ??
      Object.values(CASE_REGISTRY).find((c) => c.glbUrl === glbUrl)?.id ??
      this.config.caseId;
    try {
      const response = await fetch(assetUrl(glbUrl));
      if (!response.ok) {
        throw new Error(`Failed to fetch ${glbUrl}: ${response.status} ${response.statusText}`);
      }
      const buffer = await response.arrayBuffer();
      if (this.disposed || loadVersion !== this.caseLoadVersion) return;

      const gltf = await this.gltfLoader.parseAsync(buffer, '');
      if (this.disposed || loadVersion !== this.caseLoadVersion) return;

      this.caseDef = getCaseDefinition(resolvedId);
      this.config = { ...this.config, caseId: resolvedId };
      this.targetSpineDeltaX = getSpineDeltaX(resolvedId, this.config.spineSlotMode);
      this.currentSpineDeltaX = this.targetSpineDeltaX;
      this.spineAnimating = false;
      this.isolatedUuid = null;
      this.clearCaseNodes();

      // Extract native GLB socket_* world transforms BEFORE reparenting
      gltf.scene.updateMatrixWorld(true);
      const nativeSockets = new Map<
        string,
        { position: THREE.Vector3; quaternion: THREE.Quaternion }
      >();
      gltf.scene.traverse((obj) => {
        if (obj.name.startsWith('socket_')) {
          const position = new THREE.Vector3();
          const quaternion = new THREE.Quaternion();
          obj.getWorldPosition(position);
          obj.getWorldQuaternion(quaternion);
          nativeSockets.set(obj.name, { position, quaternion });
        }
      });

      const fixedParts = getCaseFixedParts(resolvedId);
      const matchFixedPart = (matName: string) => {
        if (matName.startsWith('SFF_Case_Fixed_')) {
          return { hex: null as string | null };
        }
        for (const fp of fixedParts) {
          if (fp.materialMatch?.some((m) => matName === m || matName.startsWith(m))) {
            return { hex: fp.hex };
          }
        }
        return null;
      };

      const clonedByKey = new Map<string, MaterialRegistryEntry>();
      const registerMaterial = (
        src: THREE.Material,
        partGroup: number
      ): THREE.Material => {
        const name = src.name || '';
        const lower = name.toLowerCase();
        const isPerf = name.startsWith('T1 Perf') || name === 'SFF_Perf_Mesh' || name.startsWith('SFF_Case_Fixed_Mesh');
        const isT1 = resolvedId === 'formd-t1';
        const fixedMatch = matchFixedPart(name);
        const role: MaterialRole = lower.includes('glass') || name === 'SFF_Glass_Smoke'
          ? 'glass'
          : fixedMatch
            ? 'fixed'
            : name === 'SFF_Case_Primary'
              ? 'alu'
              : name === 'SFF_Case_Secondary'
                ? 'carbon'
                : isPerf
                  ? name.includes('Top')
                    ? 'frost'
                    : 'carbon'
                  : name.includes('6061')
                    ? 'alu'
                    : name.includes('Satin graphite')
                      ? 'rail'
                      : name.startsWith('Frost')
                        ? 'frost'
                        : isT1 && name === 'Carbon'
                          ? 'carbon'
                          : 'other';
        const bucket: OpacityBucket = partGroup >= 7 ? 'chassis' : 'outer';
        const key = `${src.uuid}:${bucket}`;

        const existing = clonedByKey.get(key);
        if (existing) return existing.material;

        let targetMat: THREE.Material;
        if (role === 'glass') {
          targetMat = new THREE.MeshPhysicalMaterial({
            name,
            color: new THREE.Color('#8da2b3'),
            metalness: 0,
            roughness: 0.05,
            ior: 1.5,
            transparent: true,
            opacity: 0.16,
            envMapIntensity: 1.3,
            depthWrite: false,
            fog: false,
          });
        } else {
          const needClone = Array.from(clonedByKey.keys()).some((k) =>
            k.startsWith(`${src.uuid}:`)
          );
          targetMat = needClone ? src.clone() : src;
          if (targetMat instanceof THREE.MeshStandardMaterial) {
            targetMat.fog = false;
            targetMat.envMapIntensity = 1.18;
            if (isPerf) {
              // Alpha-tested perforation (holes are real transparency, not geometry)
              const variant: PerforatedVariant = name.includes('Side') ? 'fine-hex' : 'coarse-round';
              const tex = this.getPerfTextures(variant);
              targetMat.alphaMap = tex.alphaMap;
              targetMat.normalMap = tex.normalMap;
              targetMat.normalScale.set(1, 1);
              targetMat.roughnessMap = tex.roughnessMap;
              targetMat.alphaTest = 0.48;
              targetMat.transparent = false;
              targetMat.side = THREE.DoubleSide;
              targetMat.fog = false;
              if (role === 'fixed' && fixedMatch?.hex) {
                targetMat.color.set(fixedMatch.hex);
                targetMat.metalness = 0.52;
                targetMat.roughness = 0.42;
              }
            } else if (role === 'fixed') {
              if (fixedMatch?.hex) {
                targetMat.color.set(fixedMatch.hex);
              }
            } else if (role === 'alu' || role === 'rail' || role === 'frost') {
              // Apply micro bead-blasted anodized aluminum grain maps
              targetMat.roughnessMap = this.aluGrain.roughnessMap;
              targetMat.bumpMap = this.aluGrain.bumpMap;
              targetMat.bumpScale = role === 'rail' ? 0.0002 : 0.00028;
            } else if (name.includes('Champagne')) {
              targetMat.metalness = 0.88;
              targetMat.roughness = 0.24;
            } else if (name.includes('Vermilion')) {
              targetMat.roughness = 0.26;
              targetMat.metalness = 0.18;
            }
          }
        }

        const entry: MaterialRegistryEntry = {
          material: targetMat,
          role,
          perf: isPerf || undefined,
          bucket,
          origTransparent: targetMat.transparent,
          origOpacity: targetMat.opacity,
          origDepthWrite: targetMat.depthWrite,
          origSinglePass: targetMat.forceSinglePass,
        };
        clonedByKey.set(key, entry);
        this.materialRegistry.push(entry);
        return targetMat;
      };

      let triCount = 0;
      let meshCount = 0;
      const children = [...gltf.scene.children];
      const spinePrefixes = this.caseDef.spine?.partPrefixes ?? [];

      for (const child of children) {
        if (child.name.startsWith('socket_')) continue;

        const partGroup = Number(child.userData?.part ?? 0);
        child.traverse((obj) => {
          if (obj instanceof THREE.Mesh) {
            meshCount++;
            const geom = obj.geometry;
            ensureBoxUVs(geom, 0.14, obj.scale);

            if (geom.index) {
              triCount += geom.index.count / 3;
            } else if (geom.attributes.position) {
              triCount += geom.attributes.position.count / 3;
            }

            const matList = Array.isArray(obj.material) ? obj.material : [obj.material];
            const upgraded = matList.map((m) => registerMaterial(m, partGroup));
            obj.material = Array.isArray(obj.material) ? upgraded : upgraded[0];

            const isGlass = upgraded.some((m) => m.name.toLowerCase().includes('glass'));
            obj.userData._isGlass = isGlass;
            obj.castShadow = !isGlass;
            obj.receiveShadow = true;
          }
        });

        // Blender-space `userData.travel` (mm) when authored, else the case-level group vector (Three axes, mm)
        let travelMeters: THREE.Vector3;
        if (Array.isArray(child.userData?.travel)) {
          const t = child.userData.travel as [number, number, number];
          travelMeters = blenderMmToThree(t[0], t[1], t[2]);
        } else {
          const f = this.caseDef.fallbackGroupTravelMm?.[partGroup] ?? [0, 0, 0];
          travelMeters = new THREE.Vector3(f[0] * 0.001, f[1] * 0.001, f[2] * 0.001);
        }

        const label = String(child.userData?.label ?? child.name);
        this.caseRoot.add(child);
        this.caseNodes.push({
          kind: 'case',
          object: child,
          basePosition: child.position.clone(),
          travelMeters,
          partGroup,
          label,
          vents: typeof child.userData?.vents === 'number' ? child.userData.vents : undefined,
          userHidden: false,
          spineFactor: spinePrefixes.some((pre) => label.startsWith(pre)) ? 1 : 0,
        });
      }

      const caseBox = new THREE.Box3();
      for (const node of this.caseNodes) {
        caseBox.expandByObject(node.object);
      }
      if (!caseBox.isEmpty()) {
        this.feetBottomY = caseBox.min.y;
        this.roomRoot.position.y = this.feetBottomY;
        this.contactShadowMesh.position.y = this.feetBottomY + 0.0006;
      }

      this.initSockets(nativeSockets);
      this.layoutDirty = true;
      this.setBuildSelection(this.selection);

      this.applyCaseFinish(this.config.caseFinish);
      this.applyCaseOpacity(this.config.caseOpacity, true);

      this.metrics = {
        ...this.metrics,
        caseTriangles: Math.round(triCount),
        caseMeshes: meshCount,
        totalTriangles: Math.round(triCount) + this.metrics.hardwareTriangles,
        loadTimeMs: Math.round(performance.now() - startMs),
        glbBytes: buffer.byteLength,
      };

      this.invalidate();
      this.callbacks.onLoaded?.(this.getCaseParts(), { ...this.metrics });
    } catch (err) {
      if (loadVersion !== this.caseLoadVersion) return;
      const error = err instanceof Error ? err : new Error(String(err));
      this.callbacks.onError?.(error);
    }
  }

  private initSockets(
    nativeSockets: Map<string, { position: THREE.Vector3; quaternion: THREE.Quaternion }> | null
  ): void {
    this.clearSandboxPreview();
    this.clearMountedHardware();
    for (const sock of this.sockets.values()) {
      this.socketRoot.remove(sock.anchor);
    }
    this.sockets.clear();

    const defs = this.caseDef.sockets;
    for (const id of Object.keys(defs) as SocketId[]) {
      const def = defs[id];
      if (!def) continue;
      const native = nativeSockets?.get(id);
      const basePos = native
        ? native.position.clone()
        : new THREE.Vector3(...def.position);

      const anchor = new THREE.Group();
      anchor.name = id;
      anchor.position.copy(basePos);
      if (native) {
        anchor.quaternion.copy(native.quaternion);
      } else if (def.quaternion) {
        anchor.quaternion.set(...def.quaternion).normalize();
      }
      this.socketRoot.add(anchor);

      this.sockets.set(id, {
        id,
        anchor,
        basePosition: basePos,
        followPartPrefix: def.followPartPrefix,
        extraTravel: new THREE.Vector3(...def.extraTravel),
        spineFactor: def.spineFactor ?? 0,
        plugExtraOverride: def.plugExtraOverride,
        dualFanOffsetZ: def.dualFanOffsetZ,
      });
    }

    // Dynamically derive child mating sockets (AM5, DDR5, PCIe x16) directly from the motherboard socket.
    // FormD T1 only derives AM5 + DDR5 (its GPU socket is fixed in the outer chamber).
    const moboSocket = this.sockets.get('socket_mobo_itx');
    const moboCatalog =
      getCatalogItem('rog-b850i') ?? HARDWARE_CATALOG.find((i) => i.id === 'rog-b850i') ?? null;
    if (moboSocket && moboCatalog?.glbTransform) {
      const moboQuat = moboSocket.anchor.quaternion
        .clone()
        .multiply(basisToQuaternion(moboCatalog.glbTransform.basis));
      const moboMates = computeMoboMateWorldPositions(moboSocket.basePosition, moboQuat);

      for (const sid of this.caseDef.derivedSockets) {
        const matePos = moboMates.get(SOCKET_TO_MATE_ID[sid]);
        const sock = this.sockets.get(sid);
        if (matePos && sock && !nativeSockets?.has(sid)) {
          sock.basePosition.copy(matePos);
          sock.anchor.position.copy(matePos);
        }
      }
    }

    // Apply initial spine offset synchronously so mate markers, cables, and AIO tubes
    // use exact spine-shifted port coordinates on first mount (including restored non-default slots).
    for (const sock of this.sockets.values()) {
      if (sock.spineFactor && this.currentSpineDeltaX !== 0) {
        sock.anchor.position.x = sock.basePosition.x + this.currentSpineDeltaX * sock.spineFactor;
      }
    }

    this.rebuildMateMarkers();
  }

  private rebuildMateMarkers(): void {
    while (this.mateMarkerRoot.children.length > 0) {
      const ch = this.mateMarkerRoot.children[0];
      this.mateMarkerRoot.remove(ch);
      disposeObject3D(ch, this.sharedEngineTextures);
    }
    if (!this.config.showMatePoints) return;

    const map = new Map<MatePointId, THREE.Vector3>();
    for (const [sid, sock] of this.sockets.entries()) {
      map.set(SOCKET_TO_MATE_ID[sid], sock.anchor.position.clone());
    }
    this.mateMarkerRoot.add(buildMatePointMarkers(map));
  }

  private async loadPooledHardwareGlb(
    item: HardwareCatalogItem,
    opts?: { urlOverride?: string; transformOverride?: GlbMountTransform; isAioRadiator?: boolean }
  ): Promise<THREE.Group> {
    const url = opts?.urlOverride ?? item.glbUrl!;
    const transform = opts?.transformOverride ?? item.glbTransform;
    const isAioRadiator = Boolean(opts?.isAioRadiator);
    const cached = this.glbHardwarePool.get(url);
    if (cached) return cached;

    let pending = this.glbLoadingPromises.get(url);
    if (!pending) {
      pending = (async () => {
        const res = await fetch(assetUrl(url));
        if (!res.ok) {
          throw new Error(`Failed to fetch hardware GLB ${url}: ${res.status}`);
        }
        const buffer = await res.arrayBuffer();
        const gltf = await this.gltfLoader.parseAsync(buffer, '');
        const wrapper = new THREE.Group();
        wrapper.name = isAioRadiator ? `glb_aio_rad_${item.id}` : `glb_${item.id}`;

        const inner = gltf.scene;
        inner.name = 'glb_inner_model';
        this.applyGlbMountTransform(inner, transform);
        this.prepareRealHardwareMaterials(inner);
        wrapper.add(inner);

        // Attach dynamic coolant tube port markers for real GLB AIO blocks and radiators
        if (isAioRadiator) {
          const radPorts = [AIO_PORT_RAD_1, AIO_PORT_RAD_2] as const;
          for (let i = 0; i < 2; i++) {
            const marker = new THREE.Object3D();
            marker.name = radPorts[i];
            marker.position.set(i === 0 ? 0.012 : 0.036, 0.004, 0.129);
            wrapper.add(marker);
          }
        } else if (isAioCooler(item)) {
          const fittingMat = new THREE.MeshStandardMaterial({
            color: '#2b313c',
            metalness: 0.85,
            roughness: 0.25,
            fog: false,
          });
          const blockPorts = [AIO_PORT_BLOCK_1, AIO_PORT_BLOCK_2] as const;
          const zOffsets = [-0.011, 0.011];
          for (let i = 0; i < 2; i++) {
            const collar = new THREE.Mesh(
              new THREE.CylinderGeometry(0.006, 0.0064, 0.014, 14),
              fittingMat
            );
            collar.position.set(-0.024, 0.043, zOffsets[i]);
            collar.castShadow = true;
            wrapper.add(collar);

            const marker = new THREE.Object3D();
            marker.name = blockPorts[i];
            marker.position.set(-0.024, 0.050, zOffsets[i]);
            wrapper.add(marker);
          }
        }

        if (this.disposed) {
          disposeObject3D(wrapper, this.sharedEngineTextures);
          throw new Error('Engine disposed while loading hardware GLB');
        }
        this.glbHardwarePool.set(url, wrapper);
        return wrapper;
      })().finally(() => {
        this.glbLoadingPromises.delete(url);
      });
      this.glbLoadingPromises.set(url, pending);
    }

    return pending;
  }

  /** Returns a pooled dual-fan wrapper (two clones sharing GPU geometry/materials) for T1's dual top rail */
  private getOrCreateDualFanWrapper(singleUrl: string, singleGroup: THREE.Group, offsetZ: number): THREE.Group {
    const dualKey = `${singleUrl}::dual:${offsetZ.toFixed(4)}`;
    const existing = this.glbHardwarePool.get(dualKey);
    if (existing) return existing;

    const pair = new THREE.Group();
    pair.name = `${singleGroup.name}_dual`;
    for (const z of [-offsetZ, offsetZ]) {
      const clone = singleGroup.clone(true);
      clone.position.set(0, 0, z);
      pair.add(clone);
    }
    this.glbHardwarePool.set(dualKey, pair);
    return pair;
  }

  private applyGlbMountTransform(obj: THREE.Object3D, transform?: GlbMountTransform): void {
    if (!transform) return;
    if (transform.mirrorHorizontalGpuY) {
      normalizeGpuHorizontalChirality(obj);
    }
    const quat = basisToQuaternion(transform.basis);
    obj.quaternion.copy(quat);

    if (transform.plugLocal) {
      // The tweak (`transform.position`, or a socket's plugExtraOverride) is applied on the wrapper per mount
      obj.position.copy(solvePlugOffset(transform.plugLocal, quat, [0, 0, 0]));
    } else if (transform.position) {
      obj.position.set(...transform.position);
    }
  }

  private prepareRealHardwareMaterials(root: THREE.Object3D): void {
    root.traverse((obj) => {
      if (!(obj instanceof THREE.Mesh)) return;
      obj.castShadow = true;
      obj.receiveShadow = true;

      const mats = Array.isArray(obj.material) ? obj.material : [obj.material];
      const lowerNode = obj.name.toLowerCase();
      for (const m of mats) {
        if (!(m instanceof THREE.MeshStandardMaterial)) continue;
        m.fog = false;
        m.envMapIntensity = 1.15;

        const matName = m.name || '';
        const lowerMat = matName.toLowerCase();
        const isFixedLed = matName.startsWith('SFF_LED_Fixed_');
        const isStandardArgb =
          matName === 'SFF_LED_ARGB' || matName.startsWith('SFF_LED_RGB_');
        const rgbWordRe = /\b(rgb|led|diffuser)\b/i;
        // Black emissive never glows (a map or a name hit cannot light it), so it is never registered as RGB
        const emissiveLit = !isNearBlack(m.emissive) && m.emissiveIntensity > 0;
        const named = isFixedLed || isStandardArgb || rgbWordRe.test(lowerNode) || rgbWordRe.test(lowerMat);
        const hasEmissive = emissiveLit;
        if (named) m.userData.rgbNamed = true;

        // Material Normalizer Layer: unify tone across community/AI-authored GLBs
        if (!hasEmissive && !m.map && m.color.r < 0.008 && m.color.g < 0.009 && m.color.b < 0.011) {
          // Lift pure #000000 black to #16181d so AgX preserves edge highlights and depth
          m.color.set('#16181d');
        }
        if (
          (matName.startsWith('SFF_Alu_Anodized_') || matName.startsWith('SFF_Heatsink_Fin_')) &&
          !m.roughnessMap &&
          !m.bumpMap
        ) {
          m.roughnessMap = this.aluGrain.roughnessMap;
          m.bumpMap = this.aluGrain.bumpMap;
          m.bumpScale = 0.00024;
          m.roughness = THREE.MathUtils.clamp(m.roughness, 0.2, 0.42);
        } else if (matName.startsWith('SFF_Plastic_Matte_')) {
          m.metalness = Math.min(m.metalness, 0.08);
          m.roughness = THREE.MathUtils.clamp(m.roughness, 0.45, 0.72);
        }

        if (hasEmissive && !m.userData._rgbRegistered) {
          m.userData._rgbRegistered = true;
          m.userData.isRgb = true;
          m.userData.isFixedLed = isFixedLed;
          m.userData.rgbColor = `#${m.color.getHexString()}`;
          m.userData.rgbEmissiveHex = `#${m.emissive.getHexString()}`;
          m.userData.rgbIntensity = m.emissiveIntensity > 0 ? m.emissiveIntensity : 1.8;
          m.userData.isRealGlbRgb = true;
        }
      }
    });
  }

  /** Applies per-mount offsets for plug-solved GLBs and case-specific AIO radiator seating */
  private applyMountOffset(
    group: THREE.Group,
    item: HardwareCatalogItem,
    socketId: SocketId,
    isAioRadiator = false
  ): void {
    if (isAioRadiator) {
      const isT1 = this.caseDef.id === 'formd-t1';
      // T1 bottom chamber: shift radiator+fans up so fans stay flush inside bottom panel
      group.position.set(0, isT1 ? 0.022 : 0.0, 0);
      const p1 = group.getObjectByName(AIO_PORT_RAD_1);
      const p2 = group.getObjectByName(AIO_PORT_RAD_2);
      if (p1 && p2) {
        if (isT1) {
          p1.position.set(0.012, 0.004, 0.129);
          p2.position.set(0.036, 0.004, 0.129);
        } else {
          p1.position.set(-0.018, -0.044, 0.129);
          p2.position.set(0.018, -0.044, 0.129);
        }
      }
      return;
    }
    // Rotate real AIO pump block cap 180deg on inverted FormD T1 motherboard so ATMOS logo reads upright
    if (!isAioRadiator && isAioCooler(item)) {
      const inner = group.getObjectByName('glb_inner_model');
      if (inner && item.glbTransform) {
        const baseQ = basisToQuaternion(item.glbTransform.basis);
        if (this.caseDef.id === 'formd-t1') {
          const flipX = new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(1, 0, 0), Math.PI);
          inner.quaternion.copy(flipX.multiply(baseQ));
        } else {
          inner.quaternion.copy(baseQ);
        }
      }
    }
    const t = item.glbTransform;
    if (t?.plugLocal) {
      const extra = this.sockets.get(socketId)?.plugExtraOverride ?? t.position ?? [0, 0, 0];
      group.position.set(...extra);
    } else {
      group.position.set(0, 0, 0);
    }
  }

  private getHardwareCaseContext(): { caseId: CaseId; dualFanOffsetZ?: number } {
    return {
      caseId: this.caseDef.id,
      dualFanOffsetZ: this.caseDef.sockets.socket_fan_top_1?.dualFanOffsetZ,
    };
  }

  public setBuildSelection(selection: BuildSelection): void {
    this.selection = { ...selection };
    const version = ++this.selectionVersion;
    this.clearSandboxPreview();
    this.clearMountedHardware();

    // 1. Mount any synchronous procedural parts immediately (plus real GLBs that previously failed to load)
    const proceduralGroups = buildProceduralHardwareForSelection(
      this.selection,
      this.config.rgbEnabled,
      this.config.partFinishes,
      this.getHardwareCaseContext(),
      this.glbFailedIds
    );
    for (const [socketId, hwGroup] of proceduralGroups.entries()) {
      const socket = this.sockets.get(socketId);
      if (!socket) {
        disposeObject3D(hwGroup, this.sharedEngineTextures);
        continue;
      }
      socket.anchor.add(hwGroup);
      this.mountedHardware.set(socketId, { group: hwGroup, pooled: false });
    }

    // 2. Collect real GLB mount jobs (including dual top fans and real AIO radiator GLBs)
    type GlbMountJob = {
      item: HardwareCatalogItem;
      socketId: SocketId;
      url: string;
      transform?: GlbMountTransform;
      isAioRadiator: boolean;
      dualFanOffsetZ?: number;
    };

    const coolerItem = getCatalogItem(selection.cooler);
    const aioActive = isAioCooler(coolerItem);
    const selectedIds = [
      selection.mobo,
      selection.ram,
      selection.gpu,
      selection.psu,
      selection.cooler,
      // When AIO is active, socket_fan_top_1 is owned by the AIO radiator (not standalone fan_top)
      ...(aioActive ? [] : [selection.fan_top]),
      selection.fan_rear,
    ];

    const glbJobs: GlbMountJob[] = [];
    for (const id of selectedIds) {
      const item = getCatalogItem(id);
      if (item?.glbUrl && !this.glbFailedIds.has(item.id)) {
        const dualFanOffsetZ =
          item.category === 'fan_top'
            ? this.caseDef.sockets.socket_fan_top_1?.dualFanOffsetZ
            : undefined;
        glbJobs.push({
          item,
          socketId: item.socketId,
          url: item.glbUrl,
          transform: item.glbTransform,
          isAioRadiator: false,
          dualFanOffsetZ,
        });
      }
    }

    if (aioActive && coolerItem?.radiatorGlbUrl && !this.glbFailedIds.has(coolerItem.id)) {
      glbJobs.push({
        item: coolerItem,
        socketId: 'socket_fan_top_1',
        url: coolerItem.radiatorGlbUrl,
        transform: coolerItem.radiatorGlbTransform,
        isAioRadiator: true,
      });
    }

    const mountGlbJobResult = (job: GlbMountJob, baseGroup: THREE.Group) => {
      const socket = this.sockets.get(job.socketId);
      if (!socket) return;
      const mountGroup = job.dualFanOffsetZ
        ? this.getOrCreateDualFanWrapper(job.url, baseGroup, job.dualFanOffsetZ)
        : baseGroup;
      this.applyMountOffset(mountGroup, job.item, job.socketId, job.isAioRadiator);
      socket.anchor.add(mountGroup);
      this.mountedHardware.set(job.socketId, { group: mountGroup, pooled: true });
      if (this.sandboxPreview && this.sandboxPreview.socketId === job.socketId) {
        mountGroup.visible = false;
        this.sandboxPreview.hiddenGroup = mountGroup;
      }
    };

    // Mount already-cached GLBs synchronously to prevent any flicker on preset/part swaps
    const toFetch: GlbMountJob[] = [];
    for (const job of glbJobs) {
      const cached = this.glbHardwarePool.get(job.url);
      const socket = this.sockets.get(job.socketId);
      if (cached && socket) {
        mountGlbJobResult(job, cached);
      } else if (socket) {
        toFetch.push(job);
      }
    }

    this.applyRgbToggle(this.config.rgbEnabled);
    this.rebuildPowerCables();
    this.recomputeHardwareMetrics();
    this.rebuildAirflow();
    this.invalidate();

    if (toFetch.length === 0) {
      this.callbacks.onHardwareLoadingChange?.(0);
      return;
    }

    let remaining = toFetch.length;
    this.callbacks.onHardwareLoadingChange?.(remaining);

    for (const job of toFetch) {
      void this.loadPooledHardwareGlb(job.item, {
        urlOverride: job.url,
        transformOverride: job.transform,
        isAioRadiator: job.isAioRadiator,
      })
        .then((group) => {
          if (this.disposed || this.selectionVersion !== version) return;
          mountGlbJobResult(job, group);
          this.applyRgbToggle(this.config.rgbEnabled);
          this.rebuildPowerCables();
          this.recomputeHardwareMetrics();
          this.invalidate();
        })
        .catch((err) => {
          if (this.disposed || this.selectionVersion !== version) return;
          const item = job.item;
          this.glbFailedIds.add(item.id);
          const only: BuildSelection = {
            mobo: null,
            ram: null,
            gpu: null,
            psu: null,
            cooler: null,
            fan_top: null,
            fan_rear: null,
            [item.category]: item.id,
          };
          const fallback = buildProceduralHardwareForSelection(
            only,
            this.config.rgbEnabled,
            this.config.partFinishes,
            this.getHardwareCaseContext(),
            this.glbFailedIds
          );
          for (const [socketId, hwGroup] of fallback.entries()) {
            const socket = this.sockets.get(socketId);
            if (!socket || this.mountedHardware.has(socketId)) {
              disposeObject3D(hwGroup, this.sharedEngineTextures);
              continue;
            }
            socket.anchor.add(hwGroup);
            this.mountedHardware.set(socketId, { group: hwGroup, pooled: false });
          }
          this.applyRgbToggle(this.config.rgbEnabled);
          this.rebuildPowerCables();
          this.recomputeHardwareMetrics();
          this.invalidate();
          const error = err instanceof Error ? err : new Error(String(err));
          this.callbacks.onError?.(error);
        })
        .finally(() => {
          if (this.disposed || this.selectionVersion !== version) return;
          remaining = Math.max(0, remaining - 1);
          this.callbacks.onHardwareLoadingChange?.(remaining);
        });
    }
  }

  /** Replaces the part catalog (backend/DB items) and re-mounts the current selection. null restores the fallback. */
  public setCatalog(items: HardwareCatalogItem[] | null): void {
    setRuntimeCatalog(items);
    this.glbFailedIds.clear();
    this.setBuildSelection(this.selection);
  }

  public getKtx2Loader(): KTX2Loader {
    return this.ktx2Loader;
  }

  /**
   * Temporarily mounts a contributor's validated GLB scene into the matching socket
   * of the currently loaded case so they can inspect orientation and clearance live.
   * Ownership of `sourceGroup` stays with the caller (never disposed by StudioEngine).
   */
  public mountSandboxPreviewPart(
    category: PartCategory,
    sourceGroup: THREE.Group,
    transform?: { rotDeg: [number, number, number]; offsetMm: [number, number, number] }
  ): boolean {
    if (this.disposed || this.isCapturing) return false;
    const categoryToSocket: Record<PartCategory, SocketId> = {
      mobo: 'socket_mobo_itx',
      ram: 'socket_ram_ddr5',
      gpu: 'socket_gpu_pcie',
      psu: 'socket_psu_sfx',
      cooler: 'socket_cooler_cpu',
      fan_top: 'socket_fan_top_1',
      fan_rear: 'socket_fan_rear_1',
    };
    const socketId = categoryToSocket[category];
    const socket = this.sockets.get(socketId);
    if (!socket) return false;

    if (this.isolatedUuid !== null) {
      this.isolatePart(null);
    }

    this.clearSandboxPreview(false);

    const existing = this.mountedHardware.get(socketId)?.group ?? null;
    if (existing) existing.visible = false;

    const toStrip: THREE.Object3D[] = [];
    sourceGroup.traverse((obj) => {
      if ((obj as THREE.Light).isLight || (obj as THREE.Camera).isCamera) {
        toStrip.push(obj);
      } else if (obj instanceof THREE.Mesh) {
        obj.castShadow = true;
        obj.receiveShadow = true;
      }
    });
    for (const obj of toStrip) obj.parent?.remove(obj);

    const wrapper = new THREE.Group();
    wrapper.name = 'sandbox_preview_wrapper';
    wrapper.add(sourceGroup);

    const rot = transform?.rotDeg ?? [0, 0, 0];
    const off = transform?.offsetMm ?? [0, 0, 0];
    wrapper.rotation.set(
      THREE.MathUtils.degToRad(rot[0]),
      THREE.MathUtils.degToRad(rot[1]),
      THREE.MathUtils.degToRad(rot[2])
    );
    wrapper.position.set(off[0] * 0.001, off[1] * 0.001, off[2] * 0.001);

    socket.anchor.add(wrapper);
    this.sandboxPreview = {
      socketId,
      wrapper,
      sourceGroup,
      hiddenGroup: existing,
    };

    this.markShadowDirty();
    this.invalidate();
    return true;
  }

  public updateSandboxPreviewTransform(
    rotDeg: [number, number, number],
    offsetMm: [number, number, number]
  ): void {
    if (!this.sandboxPreview || this.isCapturing) return;
    const { wrapper } = this.sandboxPreview;
    wrapper.rotation.set(
      THREE.MathUtils.degToRad(rotDeg[0]),
      THREE.MathUtils.degToRad(rotDeg[1]),
      THREE.MathUtils.degToRad(rotDeg[2])
    );
    wrapper.position.set(offsetMm[0] * 0.001, offsetMm[1] * 0.001, offsetMm[2] * 0.001);
    this.markShadowDirty();
    this.invalidate();
  }

  public clearSandboxPreview(notify = true): void {
    if (!this.sandboxPreview) return;
    const { wrapper, sourceGroup, hiddenGroup } = this.sandboxPreview;
    wrapper.remove(sourceGroup);
    wrapper.parent?.remove(wrapper);
    if (hiddenGroup) {
      hiddenGroup.visible = true;
    }
    this.sandboxPreview = null;
    if (notify) {
      this.callbacks.onSandboxPreviewCleared?.();
    }
    this.markShadowDirty();
    this.invalidate();
  }

  private rebuildPowerCables(): void {
    while (this.cableRoot.children.length > 0) {
      const ch = this.cableRoot.children[0];
      this.cableRoot.remove(ch);
      disposeObject3D(ch, this.sharedEngineTextures);
    }
    if (this.config.showPowerCables) {
      const mountedSockets = new Set<string>(this.mountedHardware.keys());
      const cables = buildPowerCables(
        this.selection,
        this.config.cableStyle,
        mountedSockets,
        this.caseDef.id,
        this.currentSpineDeltaX
      );
      this.cableRoot.add(cables);
    }
    this.rebuildAioTubes();
    this.syncCableVisibility();
  }

  private clearAioTubes(): void {
    while (this.aioTubeRoot.children.length > 0) {
      const ch = this.aioTubeRoot.children[0];
      this.aioTubeRoot.remove(ch);
      disposeObject3D(ch, this.sharedEngineTextures);
    }
  }

  private rebuildAioTubes(): void {
    this.clearAioTubes();
    const cooler = getCatalogItem(this.selection.cooler);
    if (!isAioCooler(cooler)) {
      this.aioTubesDirty = false;
      return;
    }
    if (this.currentExplode > 0.03 || this.spineAnimating) {
      this.aioTubesDirty = true;
      return;
    }
    const blockGroup = this.mountedHardware.get('socket_cooler_cpu')?.group;
    const radGroup = this.mountedHardware.get('socket_fan_top_1')?.group;
    if (!blockGroup || !radGroup) {
      this.aioTubesDirty = false;
      return;
    }
    const bp1 = blockGroup.getObjectByName(AIO_PORT_BLOCK_1);
    const bp2 = blockGroup.getObjectByName(AIO_PORT_BLOCK_2);
    const rp1 = radGroup.getObjectByName(AIO_PORT_RAD_1);
    const rp2 = radGroup.getObjectByName(AIO_PORT_RAD_2);
    if (!bp1 || !bp2 || !rp1 || !rp2) {
      this.aioTubesDirty = false;
      return;
    }

    this.caseRoot.updateMatrixWorld(true);
    const toCaseLocal = (obj: THREE.Object3D): THREE.Vector3 => {
      const v = new THREE.Vector3();
      obj.getWorldPosition(v);
      return this.caseRoot.worldToLocal(v);
    };
    if (!this.epdmSleeveTex) {
      this.epdmSleeveTex = createEpdmSleeveTexture();
      this.sharedEngineTextures.add(this.epdmSleeveTex);
    }
    const isWhiteAio = Boolean(
      cooler && (cooler.id.includes('white') || cooler.name.toLowerCase().includes('white'))
    );
    const tubes = buildAioCoolantTubes(
      toCaseLocal(bp1),
      toCaseLocal(bp2),
      toCaseLocal(rp1),
      toCaseLocal(rp2),
      this.caseDef.id,
      this.config.cableStyle,
      this.epdmSleeveTex,
      isWhiteAio
    );
    this.aioTubeRoot.add(tubes);
    this.aioTubesDirty = false;
  }

  private syncCableVisibility(): void {
    const canShow =
      this.isolatedUuid === null && !this.spineAnimating && this.currentExplode <= 0.03;
    if (canShow && this.aioTubesDirty) {
      this.rebuildAioTubes();
      this.recomputeHardwareMetrics();
    }
    this.cableRoot.visible = this.config.showPowerCables && canShow;
    this.aioTubeRoot.visible = canShow && this.aioTubeRoot.children.length > 0;
  }

  private recomputeHardwareMetrics(): void {
    // The two Trident Z5 contact strips (135,936 triangles) sit inside the
    // B850-I slots. Keep them for exploded views and all other combinations.
    this.dimmContacts.length = 0;
    if (this.mountedHardware.get('socket_mobo_itx')?.group.name === 'glb_rog-b850i') {
      const ram = this.mountedHardware.get('socket_ram_ddr5')?.group;
      if (ram?.name === 'glb_trident-z5-rgb') {
        ram.traverse(obj => {
          if (obj.visible && obj.name.endsWith('__288_contacts')) {
            this.dimmContacts.push(obj);
          }
        });
      }
    }
    let hwTris = 0;
    for (const entry of this.mountedHardware.values()) {
      hwTris += countTriangles(entry.group).triangles;
    }
    if (this.config.showPowerCables && this.cableRoot.children.length > 0) {
      hwTris += countTriangles(this.cableRoot).triangles;
    }
    if (this.aioTubeRoot.children.length > 0) {
      hwTris += countTriangles(this.aioTubeRoot).triangles;
    }
    this.metrics.hardwareTriangles = hwTris;
    this.metrics.totalTriangles = this.metrics.caseTriangles + hwTris;
    this.markShadowDirty();
    this.callbacks.onMetricsUpdate?.({ ...this.metrics });
  }

  private markShadowDirty(): void {
    if (this.renderer.shadowMap.enabled) {
      this.renderer.shadowMap.needsUpdate = true;
    }
  }

  private syncEffectivePixelRatio(): void {
    const dpr = window.devicePixelRatio || 1;
    const tierMax =
      this.config.qualityTier === 'high' ? 2 : this.config.qualityTier === 'standard' ? 1.5 : 1;
    const baseDpr = Math.min(dpr, tierMax);
    // Cap pixel ratio during continuous airflow animation to cut fragment fill-rate by ~60% on Retina displays
    const effective = this.airflow.showParticles ? Math.min(baseDpr, 1.25) : baseDpr;
    if (Math.abs(this.renderer.getPixelRatio() - effective) > 0.01) {
      this.releaseAirflowCache();
      this.renderer.setPixelRatio(effective);
    }
  }

  public setAirflowConfig(airflow: AirflowConfig): void {
    const prev = this.airflow;
    const clampedRpm = Math.max(600, Math.min(2400, Math.round(airflow.fanRpm || 1200)));
    this.airflow = { ...airflow, fanRpm: clampedRpm };

    const showAny = this.airflow.showArrows || this.airflow.showParticles;
    if (showAny) {
      this.camera.layers.enable(1);
    } else {
      this.camera.layers.disable(1);
    }

    const topologyChanged =
      prev.top !== this.airflow.top ||
      prev.rear !== this.airflow.rear ||
      prev.showArrows !== this.airflow.showArrows ||
      prev.showParticles !== this.airflow.showParticles;

    if (topologyChanged) {
      this.rebuildAirflow();
      if (prev.showParticles !== this.airflow.showParticles) {
        this.releaseAirflowCache();
        this.syncEffectivePixelRatio();
      }
    } else if (this.airflow.showParticles && this.airflowParticleSystem) {
      // RPM-only update: keep existing geometry & phase, just adjust speed smoothly
      this.airflowParticleSystem.update(0, this.airflow.fanRpm);
      return;
    }
    this.invalidate();
  }

  private rebuildAirflow(): void {
    if (this.airflowParticleSystem) {
      this.airflowElapsedSec = this.airflowParticleSystem.getElapsedSec();
      this.airflowParticleSystem = null;
    }
    while (this.airflowRoot.children.length > 0) {
      const child = this.airflowRoot.children[0];
      this.airflowRoot.remove(child);
      disposeObject3D(child, this.sharedEngineTextures);
    }
    if (!this.airflow.showArrows && !this.airflow.showParticles) return;

    const posMap = new Map<SocketId, THREE.Vector3>();
    for (const [id, sock] of this.sockets.entries()) {
      posMap.set(id, sock.anchor.position.clone());
    }
    const dualFanOffsetZ = this.caseDef.sockets.socket_fan_top_1?.dualFanOffsetZ;

    if (this.airflow.showArrows) {
      const arrows = buildAirflowArrows(
        this.airflow,
        this.selection,
        posMap,
        this.caseDef.id,
        dualFanOffsetZ
      );
      this.airflowRoot.add(arrows);
    }

    if (this.airflow.showParticles) {
      const particleSys = new AirflowParticleSystem(
        this.airflow,
        this.selection,
        posMap,
        this.caseDef.id,
        {
          dualFanOffsetZ,
          spineDeltaX: this.currentSpineDeltaX,
          qualityTier: this.config.qualityTier,
          initialElapsedSec: this.airflowElapsedSec,
        }
      );
      this.airflowParticleSystem = particleSys;
      this.airflowRoot.add(particleSys.group);
    }
  }

  private clearMountedHardware(): void {
    for (const [socketId, entry] of this.mountedHardware.entries()) {
      const sock = this.sockets.get(socketId);
      sock?.anchor.remove(entry.group);
      // Only dispose procedural hardware; pooled real GLBs stay cached until engine.dispose()
      if (!entry.pooled) {
        disposeObject3D(entry.group, this.sharedEngineTextures);
      }
    }
    this.mountedHardware.clear();
  }

  public getCaseParts(): CasePartInfo[] {
    return this.caseNodes
      .map((node) => {
        const box = new THREE.Box3().setFromObject(node.object);
        const size = box.getSize(new THREE.Vector3());
        return {
          uuid: node.object.uuid,
          label: node.label,
          partGroup: node.partGroup,
          vents: node.vents,
          visible: node.object.visible,
          dimensionsMm: [
            +(size.x * 1000).toFixed(1),
            +(size.z * 1000).toFixed(1),
            +(size.y * 1000).toFixed(1),
          ] as [number, number, number],
        };
      })
      .sort((a, b) => a.partGroup - b.partGroup || a.label.localeCompare(b.label));
  }

  public updateConfig(patch: Partial<StudioConfig>): void {
    const prev = this.config;
    this.config = { ...this.config, ...patch };

    if (patch.cameraLocked !== undefined) {
      this.controls.enabled = !this.config.cameraLocked && !this.isCapturing;
      if (this.config.cameraLocked) {
        this.activeCameraLerp = null;
      }
    }
    if (patch.qualityTier && patch.qualityTier !== prev.qualityTier) {
      this.applyQualityTier(patch.qualityTier);
    }
    if (patch.preset && patch.preset !== prev.preset) {
      this.applyPreset(patch.preset);
    }
    if (patch.caseFinish && patch.caseFinish !== prev.caseFinish) {
      this.applyCaseFinish(patch.caseFinish);
    }
    if (patch.caseId && patch.caseId !== this.caseDef.id) {
      void this.loadCaseById(patch.caseId);
    }
    if (patch.spineSlotMode !== undefined && patch.spineSlotMode !== prev.spineSlotMode) {
      this.setSpineSlotMode(patch.spineSlotMode);
    }
    if (
      patch.partFinishes !== undefined &&
      JSON.stringify(patch.partFinishes) !== JSON.stringify(prev.partFinishes)
    ) {
      this.setBuildSelection(this.selection);
    }
    if (patch.exposure !== undefined) {
      this.renderer.toneMappingExposure = this.config.exposure;
    }
    if (patch.colorTempK !== undefined && patch.colorTempK !== prev.colorTempK) {
      this.applyColorTemperature(this.config.colorTempK);
      this.scheduleEnvRebuild();
    }
    if (patch.focalLengthMm && patch.focalLengthMm !== prev.focalLengthMm) {
      this.applyFocalLength(patch.focalLengthMm, prev.focalLengthMm);
    }
    if (patch.shadowsEnabled !== undefined) {
      this.renderer.shadowMap.enabled = this.config.shadowsEnabled;
      this.keyLight.castShadow = this.config.shadowsEnabled;
      this.renderer.shadowMap.needsUpdate = true;
    }
    if (patch.rgbEnabled !== undefined && patch.rgbEnabled !== prev.rgbEnabled) {
      this.applyRgbToggle(this.config.rgbEnabled);
    }
    if (patch.caseOpacity !== undefined) {
      this.applyCaseOpacity(this.config.caseOpacity, false);
    }
    if (patch.showMatePoints !== undefined && patch.showMatePoints !== prev.showMatePoints) {
      this.rebuildMateMarkers();
    }
    if (
      (patch.showPowerCables !== undefined && patch.showPowerCables !== prev.showPowerCables) ||
      (patch.cableStyle !== undefined && patch.cableStyle !== prev.cableStyle)
    ) {
      this.rebuildPowerCables();
      this.recomputeHardwareMetrics();
    }

    this.invalidate();
  }

  /** Slides the FormD T1 spine (no-op for cases without a spine). Animated; cables rebuild once settled. */
  public setSpineSlotMode(mode: SpineSlotMode): void {
    this.config = { ...this.config, spineSlotMode: mode };
    const next = getSpineDeltaX(this.caseDef.id, mode);
    if (Math.abs(next - this.targetSpineDeltaX) < 1e-9) return;
    this.targetSpineDeltaX = next;
    this.layoutDirty = true;
    this.spineAnimating = true;
    this.syncCableVisibility();
    this.invalidate();
  }

  public getCameraPose(): CameraPose {
    return {
      position: [this.camera.position.x, this.camera.position.y, this.camera.position.z],
      target: [this.controls.target.x, this.controls.target.y, this.controls.target.z],
      focalLengthMm: this.config.focalLengthMm,
    };
  }

  public setCameraPose(pose: CameraPose): void {
    if (this.isCapturing) return;
    this.activeCameraLerp = null;
    if (pose.focalLengthMm !== this.config.focalLengthMm) {
      this.config = { ...this.config, focalLengthMm: pose.focalLengthMm };
      this.updateOrbitDistanceLimits(pose.focalLengthMm);
      this.camera.fov = focalLengthToVerticalFovDeg(pose.focalLengthMm);
      this.camera.updateProjectionMatrix();
    }
    this.controls.target.set(...pose.target);
    this.camera.position.set(...pose.position);
    this.controls.update();
    this.invalidate();
  }

  public getGpuProfile(): GpuOsProfile {
    return this.gpuProfile;
  }

  public setCameraAngle(angleId: CameraAngleId, animate = true): void {
    if (this.config.cameraLocked || this.isCapturing) return;

    const preset = CAMERA_PRESETS[angleId];
    const targetArr =
      (angleId === 'interior' ? this.caseDef.cameraInteriorTarget : this.caseDef.cameraTarget) ??
      preset.target;
    const target = new THREE.Vector3(...targetArr);
    const dir = new THREE.Vector3(...preset.direction).normalize();

    const scaleByFocal = this.config.focalLengthMm / 50;
    const aspectComp = Math.max(1, 1.05 / Math.max(0.4, this.camera.aspect));
    const dist = preset.baseDistance * this.caseDef.cameraDistanceScale * scaleByFocal * aspectComp;
    const endPos = target.clone().addScaledVector(dir, dist);

    if (!animate) {
      this.activeCameraLerp = null;
      this.controls.target.copy(target);
      this.camera.position.copy(endPos);
      this.controls.update();
      this.invalidate();
      return;
    }

    this.activeCameraLerp = {
      startPos: this.camera.position.clone(),
      endPos,
      startTarget: this.controls.target.clone(),
      endTarget: target,
      startTime: performance.now(),
      durationMs: 420,
    };
    this.invalidate();
  }

  public resetAllPartVisibility(): void {
    this.isolatedUuid = null;
    this.socketRoot.visible = true;
    this.mateMarkerRoot.visible = true;
    this.syncCableVisibility();
    for (const node of this.caseNodes) {
      node.userHidden = false;
      node.object.visible = true;
    }
    this.callbacks.onPartSelected?.(null);
    this.markShadowDirty();
    this.invalidate();
  }

  public isolatePart(uuid: string | null): void {
    this.isolatedUuid = uuid;
    if (!uuid) {
      this.socketRoot.visible = true;
      this.mateMarkerRoot.visible = true;
      this.syncCableVisibility();
      for (const node of this.caseNodes) {
        node.object.visible = !node.userHidden;
      }
      this.callbacks.onPartSelected?.(null);
      this.markShadowDirty();
      this.invalidate();
      return;
    }

    this.socketRoot.visible = false;
    this.mateMarkerRoot.visible = false;
    this.cableRoot.visible = false;
    this.aioTubeRoot.visible = false;
    let selected: TrackedNode | null = null;
    for (const node of this.caseNodes) {
      const match = node.object.uuid === uuid;
      node.object.visible = match;
      if (match) selected = node;
    }

    if (selected) {
      const info = this.getCaseParts().find((p) => p.uuid === uuid) ?? null;
      this.callbacks.onPartSelected?.(info);
    }
    this.markShadowDirty();
    this.invalidate();
  }

  /**
   * Synchronously capture a compact 16:9 thumbnail data URL (WebP or JPEG)
   * of the current 3D viewport for Build Gallery cards.
   */
  public captureThumbnailDataUrl(width = 320, height = 180): string | null {
    if (this.disposed || this.isCapturing || this.renderer.getContext().isContextLost()) {
      return null;
    }
    try {
      this.activeRoom?.updateForCamera(this.camera.position);
      this.controls.update();
      this.renderer.render(this.scene, this.camera);

      const src = this.renderer.domElement;
      if (src.width === 0 || src.height === 0) return null;

      const out = document.createElement('canvas');
      out.width = width;
      out.height = height;
      const ctx = out.getContext('2d');
      if (!ctx) return null;

      // Center-crop source to target aspect ratio so thumbnails never stretch
      const srcAspect = src.width / src.height;
      const dstAspect = width / height;
      let sx = 0;
      let sy = 0;
      let sw = src.width;
      let sh = src.height;
      if (srcAspect > dstAspect) {
        sw = Math.round(src.height * dstAspect);
        sx = Math.round((src.width - sw) / 2);
      } else {
        sh = Math.round(src.width / dstAspect);
        sy = Math.round((src.height - sh) / 2);
      }

      ctx.imageSmoothingEnabled = true;
      ctx.imageSmoothingQuality = 'high';
      ctx.drawImage(src, sx, sy, sw, sh, 0, 0, width, height);

      // Prefer WebP when supported; fall back to JPEG for older browsers
      let dataUrl = out.toDataURL('image/webp', 0.74);
      if (!dataUrl.startsWith('data:image/webp;base64,')) {
        dataUrl = out.toDataURL('image/jpeg', 0.76);
      }
      if (dataUrl.length > 35000) {
        dataUrl = out.toDataURL('image/jpeg', 0.58);
      }
      if (
        dataUrl.length <= 35000 &&
        (dataUrl.startsWith('data:image/webp;base64,') ||
          dataUrl.startsWith('data:image/jpeg;base64,'))
      ) {
        return dataUrl;
      }
      return null;
    } catch {
      return null;
    }
  }

  /**
   * Frozen-Viewpoint Multi-Sample Studio Snapshot Renderer.
   *
   * 1. Freezes OrbitControls, active camera lerps, and interactive rAF loop.
   * 2. Temporarily upgrades shadow map resolution (up to 4096x4096) & shadow softness.
   * 3. Renders in memory-safe tiles with SSAA supersampling + Halton sub-pixel AA +
   *    physical area-light softbox jittered penumbra shadow accumulation + optional DoF.
   * 4. Applies photographic optical highlight bloom, lens vignette, and anti-banding micro-grain.
   * 5. Restores every single camera, light, renderer, and control state cleanly in `finally`.
   */
  public async captureStudioSnapshotAsync(
    width: number,
    height: number,
    options: SnapshotOptions,
    onProgress?: (progress: SnapshotProgress) => void,
    signal?: AbortSignal
  ): Promise<HTMLCanvasElement> {
    if (this.disposed) {
      throw new Error('StudioEngine has been disposed.');
    }
    if (this.renderer.getContext().isContextLost()) {
      throw new Error('WebGL 컨텍스트가 손실되어 스냅샷을 촬영할 수 없습니다.');
    }

    // Cancel any interactive loop & freeze viewpoint immediately
    this.releaseAirflowCache();
    this.isCapturing = true;
    this.activeCameraLerp = null;
    this.controls.enabled = false;
    if (this.rafId !== null) {
      cancelAnimationFrame(this.rafId);
      this.rafId = null;
    }

    // Optional GPU Path-Tracing branch (lazy-loaded so default bundle size stays 0KB larger)
    if (options.qualityMode === 'pathtrace' && !this.gpuProfile.pathtraceSupported) {
      onProgress?.({
        phase: 'preparing',
        percent: 5,
        detail: `${this.gpuProfile.label} 감지 · 스튜디오 SSAA 모드로 자동 촬영합니다…`,
      });
    }
    if (
      options.qualityMode === 'pathtrace' &&
      this.config.qualityTier !== 'mobile' &&
      this.gpuProfile.pathtraceSupported
    ) {
      let fellBackToRaster = false;
      try {
        this.activeRoom?.updateForCamera(this.camera.position);
        const mod = this.pathtracerModule ?? (await import('./pathtracerSnapshot'));
        this.pathtracerModule = mod;
        const canvas = await mod.capturePathtracedSnapshot(
          {
            renderer: this.renderer,
            scene: this.scene,
            camera: this.camera,
            target: this.controls.target,
            config: this.config,
            gpuProfile: this.gpuProfile,
            hideObjects: [
              this.backdropDome,
              this.contactShadowMesh,
              this.mateMarkerRoot,
              this.airflowRoot,
            ],
            rasterLights: [this.hemiLight, this.keyLight, this.fillLight, this.rimLight],
            roomRoot: this.roomRoot,
          },
          width,
          height,
          options,
          onProgress,
          signal
        );
        return canvas;
      } catch (err) {
        // Never fall back to raster SSAA on user cancel or lost WebGL context (M1)
        if (
          (err instanceof DOMException && err.name === 'AbortError') ||
          this.renderer.getContext().isContextLost() ||
          (err instanceof Error && err.name === 'PathTraceContextLostError')
        ) {
          throw err;
        }
        fellBackToRaster = true;
        console.warn('[StudioEngine] GPU path tracer failed, falling back to Studio SSAA:', err);
        onProgress?.({
          phase: 'preparing',
          percent: 5,
          detail: 'GPU 패스트레이싱 불가 · 스튜디오 SSAA 모드로 자동 전환합니다…',
        });
      } finally {
        if (!fellBackToRaster) {
          this.isCapturing = false;
          this.controls.enabled = !this.config.cameraLocked;
          this.activeRoom?.updateForCamera(this.camera.position);
          this.markShadowDirty();
          this.invalidate();
        }
      }
    }

    const prevSize = new THREE.Vector2();
    this.renderer.getSize(prevSize);
    const prevScissorTest = this.renderer.getScissorTest();
    const prevPixelRatio = this.renderer.getPixelRatio();
    const prevAspect = this.camera.aspect;
    const prevPos = this.camera.position.clone();
    const prevQuat = this.camera.quaternion.clone();
    const prevKeyPos = this.keyLight.position.clone();
    const prevFillPos = this.fillLight.position.clone();
    const prevRimPos = this.rimLight.position.clone();
    const prevShadowEnabled = this.renderer.shadowMap.enabled;
    const prevKeyCastShadow = this.keyLight.castShadow;
    const prevShadowW = this.keyLight.shadow.mapSize.x;
    const prevShadowH = this.keyLight.shadow.mapSize.y;
    const prevShadowRadius = this.keyLight.shadow.radius;
    const prevClearColor = new THREE.Color();
    this.renderer.getClearColor(prevClearColor);
    const prevClearAlpha = this.renderer.getClearAlpha();
    const prevDomeVis = this.backdropDome.visible;
    const prevRoomVis = this.roomRoot.visible;
    const prevContactVis = this.contactShadowMesh.visible;
    const prevMateVis = this.mateMarkerRoot.visible;

    const preset = STUDIO_PRESETS[this.config.preset];
    const isMobile = this.config.qualityTier === 'mobile';
    const isDarkPreset =
      this.config.preset === 'black-studio' ||
      this.config.preset === 'dark-gaming' ||
      this.config.preset === 'product-rim';

    const sampleCount =
      options.qualityMode === 'ultra'
        ? isMobile
          ? 6
          : 12
        : options.qualityMode === 'studio' || options.qualityMode === 'pathtrace'
          ? isMobile
            ? 4
            : 6
          : 1;

    const ssaa =
      options.qualityMode === 'ultra'
        ? isMobile
          ? 1.5
          : 2
        : options.qualityMode === 'studio' || options.qualityMode === 'pathtrace'
          ? 1.5
          : 1;

    const logicalTileSize = isMobile ? 384 : 512;
    const effectiveTransparent = options.includeBuildCard ? false : options.transparentBg;

    const out = document.createElement('canvas');
    out.width = width;
    out.height = height;
    const outCtx = out.getContext('2d', { willReadFrequently: true });
    if (!outCtx) {
      this.isCapturing = false;
      this.controls.enabled = !this.config.cameraLocked;
      throw new Error('Could not create 2D snapshot canvas');
    }
    outCtx.imageSmoothingEnabled = true;
    outCtx.imageSmoothingQuality = 'high';

    const tileReadCanvas = document.createElement('canvas');
    let tileReadCtx: CanvasRenderingContext2D | null = null;
    let accumBuf: Float32Array | null = null;

    try {
      onProgress?.({
        phase: 'preparing',
        percent: 2,
        detail: '시점 고정 · 4K 스튜디오 광원 및 고해상도 섀도우 준비 중...',
      });
      await nextAnimationFrame();

      if (signal?.aborted) {
        throw new Error('촬영이 취소되었습니다.');
      }

      // Match PCF shadow blur to sample spacing so area-light jitter forms a silky continuous penumbra (Opus audit H2)
      if (options.qualityMode !== 'fast') {
        const targetShadowRes = isMobile ? 1024 : 2048;
        this.renderer.shadowMap.enabled = true;
        this.keyLight.castShadow = true;
        if (prevShadowW !== targetShadowRes) {
          this.keyLight.shadow.mapSize.set(targetShadowRes, targetShadowRes);
          this.keyLight.shadow.map?.dispose();
          this.keyLight.shadow.map = null;
        }
        this.keyLight.shadow.radius = options.qualityMode === 'ultra' ? 4.8 : 6.0;
        this.renderer.shadowMap.needsUpdate = true;
      }

      // Match camera aspect to target export aspect (prevents horizontal stretch)
      const targetAspect = width / height;
      this.camera.aspect = targetAspect;

      const baseCamPos = prevPos.clone();
      if (targetAspect < prevAspect) {
        const aspectScale = prevAspect / targetAspect;
        const offset = prevPos
          .clone()
          .sub(this.controls.target)
          .multiplyScalar(Math.min(1.45, Math.sqrt(aspectScale)));
        baseCamPos.copy(this.controls.target).add(offset);
      }

      // Build orthonormal bases for softbox area-light disk & optional DoF lens aperture
      const keyDir = prevKeyPos.clone().sub(this.controls.target).normalize();
      const upRef = Math.abs(keyDir.y) > 0.9 ? new THREE.Vector3(1, 0, 0) : new THREE.Vector3(0, 1, 0);
      const keyRight = new THREE.Vector3().crossVectors(upRef, keyDir).normalize();
      const keyUp = new THREE.Vector3().crossVectors(keyDir, keyRight).normalize();

      const camViewDir = this.controls.target.clone().sub(baseCamPos).normalize();
      const camUpRef =
        Math.abs(camViewDir.y) > 0.98
          ? new THREE.Vector3(1, 0, 0)
          : new THREE.Vector3(0, 1, 0);
      const camRight = new THREE.Vector3().crossVectors(camViewDir, camUpRef).normalize();
      const camUp = new THREE.Vector3().crossVectors(camRight, camViewDir).normalize();
      const dofApertureRadius = options.enableDof
        ? 0.0075 * (this.config.focalLengthMm / 85)
        : 0;

      this.mateMarkerRoot.visible = false;
      if (effectiveTransparent) {
        this.backdropDome.visible = false;
        this.roomRoot.visible = false;
        this.contactShadowMesh.visible = false;
        this.renderer.setClearColor(0x000000, 0);
      } else {
        this.activeRoom?.updateForCamera(baseCamPos);
      }

      this.renderer.setScissorTest(false);
      this.renderer.setPixelRatio(1);

      const fullW = Math.round(width * ssaa);
      const fullH = Math.round(height * ssaa);
      const tilesX = Math.ceil(width / logicalTileSize);
      const tilesY = Math.ceil(height / logicalTileSize);
      const totalTiles = tilesX * tilesY;
      let tileIndex = 0;

      for (let ty = 0; ty < height; ty += logicalTileSize) {
        const th = Math.min(logicalTileSize, height - ty);
        const py = Math.round(ty * ssaa);
        const ph = Math.max(1, Math.round((ty + th) * ssaa) - py);

        for (let tx = 0; tx < width; tx += logicalTileSize) {
          if (signal?.aborted) {
            throw new Error('촬영이 취소되었습니다.');
          }
          if (this.renderer.getContext().isContextLost()) {
            throw new Error('렌더링 중 WebGL 컨텍스트가 손실되었습니다.');
          }

          tileIndex++;
          const tw = Math.min(logicalTileSize, width - tx);
          const px = Math.round(tx * ssaa);
          const pw = Math.max(1, Math.round((tx + tw) * ssaa) - px);

          if (this.renderer.domElement.width !== pw || this.renderer.domElement.height !== ph) {
            this.renderer.setSize(pw, ph, false);
          }

          if (sampleCount === 1) {
            this.camera.position.copy(baseCamPos);
            this.camera.lookAt(this.controls.target);
            this.camera.setViewOffset(fullW, fullH, px, py, pw, ph);
            this.camera.updateProjectionMatrix();
            this.renderer.render(this.scene, this.camera);
            outCtx.drawImage(this.renderer.domElement, 0, 0, pw, ph, tx, ty, tw, th);
          } else {
            if (tileReadCanvas.width !== pw || tileReadCanvas.height !== ph) {
              tileReadCanvas.width = pw;
              tileReadCanvas.height = ph;
              tileReadCtx = tileReadCanvas.getContext('2d', { willReadFrequently: true });
            }
            if (!tileReadCtx) {
              throw new Error('Could not acquire 2D tile accumulation context');
            }
            const neededLen = pw * ph * 4;
            if (!accumBuf || accumBuf.length !== neededLen) {
              accumBuf = new Float32Array(neededLen);
            } else {
              accumBuf.fill(0);
            }

            for (let s = 0; s < sampleCount; s++) {
              // Sub-pixel Halton AA jitter
              const jx = halton(s + 1, 2) - 0.5;
              const jy = halton(s + 1, 3) - 0.5;

              // Area-light softbox jitter matched to PCF blur radius for seamless penumbra (Opus audit H2)
              const [ldx, ldy] = sampleDisk(halton(s + 1, 5), halton(s + 1, 7));
              const softR = preset.keySoftboxRadiusM * 0.65;
              this.keyLight.position
                .copy(prevKeyPos)
                .addScaledVector(keyRight, ldx * softR)
                .addScaledVector(keyUp, ldy * softR);
              if (this.renderer.shadowMap.enabled) {
                this.renderer.shadowMap.needsUpdate = true;
              }

              // Subtle fill & rim wrap jitter
              this.fillLight.position
                .copy(prevFillPos)
                .addScaledVector(keyRight, -ldx * softR * 0.6);
              this.rimLight.position
                .copy(prevRimPos)
                .addScaledVector(keyUp, -ldy * softR * 0.5);

              // Optional optical DoF aperture jitter focused on subject center
              if (dofApertureRadius > 0) {
                const [cdx, cdy] = sampleDisk(halton(s + 1, 11), halton(s + 1, 13));
                this.camera.position
                  .copy(baseCamPos)
                  .addScaledVector(camRight, cdx * dofApertureRadius)
                  .addScaledVector(camUp, cdy * dofApertureRadius);
              } else {
                this.camera.position.copy(baseCamPos);
              }
              this.camera.lookAt(this.controls.target);

              this.camera.setViewOffset(fullW, fullH, px + jx, py + jy, pw, ph);
              this.camera.updateProjectionMatrix();
              this.renderer.render(this.scene, this.camera);

              tileReadCtx.clearRect(0, 0, pw, ph);
              tileReadCtx.drawImage(this.renderer.domElement, 0, 0, pw, ph);
              const imgData = tileReadCtx.getImageData(0, 0, pw, ph).data;

              // Premultiplied linear-light accumulation prevents dark transparent fringes & gamma errors (Opus audit H1 + M3)
              for (let i = 0; i < neededLen; i += 4) {
                const a = imgData[i + 3] / 255;
                if (a > 0) {
                  accumBuf[i] += SRGB_TO_LINEAR[imgData[i]] * a;
                  accumBuf[i + 1] += SRGB_TO_LINEAR[imgData[i + 1]] * a;
                  accumBuf[i + 2] += SRGB_TO_LINEAR[imgData[i + 2]] * a;
                  accumBuf[i + 3] += a;
                }
              }
            }

            const outTileImg = tileReadCtx.createImageData(pw, ph);
            const dst = outTileImg.data;
            const invN = 1 / sampleCount;
            for (let i = 0; i < neededLen; i += 4) {
              const sumA = accumBuf[i + 3];
              if (sumA > 1e-6) {
                const invA = 1 / sumA;
                dst[i] = linearToSrgbByte(accumBuf[i] * invA);
                dst[i + 1] = linearToSrgbByte(accumBuf[i + 1] * invA);
                dst[i + 2] = linearToSrgbByte(accumBuf[i + 2] * invA);
                dst[i + 3] = Math.round(Math.min(1, sumA * invN) * 255);
              } else {
                dst[i] = 0;
                dst[i + 1] = 0;
                dst[i + 2] = 0;
                dst[i + 3] = 0;
              }
            }
            tileReadCtx.putImageData(outTileImg, 0, 0);
            outCtx.drawImage(tileReadCanvas, 0, 0, pw, ph, tx, ty, tw, th);
          }

          const pct = Math.round(5 + (tileIndex / totalTiles) * 85);
          onProgress?.({
            phase: 'rendering',
            percent: pct,
            detail: `시점 고정 · 타일 ${tileIndex}/${totalTiles} (${sampleCount}× 소프트박스 샘플링 · ${ssaa}× SSAA)`,
          });
          await nextAnimationFrame();
        }
      }

      // Photographic finishing pass (optical highlight bloom, lens vignette, micro grain)
      if (options.qualityMode !== 'fast' || options.enableOpticalBloom) {
        onProgress?.({
          phase: 'finishing',
          percent: 94,
          detail: '광학 블룸 · 렌즈 비네팅 · 미세 필름 그레인 후처리 중...',
        });
        await nextAnimationFrame();

        applyPhotographicFinish(out, {
          enableBloom: options.enableOpticalBloom,
          transparentBg: effectiveTransparent,
          isDarkPreset,
        });
      }

      onProgress?.({
        phase: 'finishing',
        percent: 100,
        detail: '스냅샷 인코딩 완료',
      });

      if (this.renderer.getContext().isContextLost()) {
        throw new Error('렌더링 중 WebGL 컨텍스트가 손실되었습니다.');
      }
      return out;
    } catch (err) {
      out.width = 0;
      out.height = 0;
      throw err;
    } finally {
      tileReadCanvas.width = 0;
      tileReadCanvas.height = 0;
      accumBuf = null;

      // Restore lights, shadows, camera, backdrop, and controls
      this.keyLight.position.copy(prevKeyPos);
      this.fillLight.position.copy(prevFillPos);
      this.rimLight.position.copy(prevRimPos);
      this.renderer.shadowMap.enabled = prevShadowEnabled;
      this.keyLight.castShadow = prevKeyCastShadow;
      this.keyLight.shadow.radius = prevShadowRadius;
      if (
        this.keyLight.shadow.mapSize.x !== prevShadowW ||
        this.keyLight.shadow.mapSize.y !== prevShadowH
      ) {
        this.keyLight.shadow.mapSize.set(prevShadowW, prevShadowH);
        this.keyLight.shadow.map?.dispose();
        this.keyLight.shadow.map = null;
      }
      this.renderer.shadowMap.needsUpdate = true;

      this.camera.clearViewOffset();
      this.camera.aspect = prevAspect;
      this.camera.position.copy(prevPos);
      this.camera.quaternion.copy(prevQuat);
      this.camera.updateProjectionMatrix();

      this.backdropDome.visible = prevDomeVis;
      this.roomRoot.visible = prevRoomVis;
      this.contactShadowMesh.visible = prevContactVis;
      this.mateMarkerRoot.visible = prevMateVis;
      this.activeRoom?.updateForCamera(prevPos);
      this.renderer.setClearColor(prevClearColor, prevClearAlpha);
      this.renderer.setPixelRatio(prevPixelRatio);
      this.renderer.setScissorTest(prevScissorTest);
      this.renderer.setSize(prevSize.x, prevSize.y, false);

      this.isCapturing = false;
      this.controls.enabled = !this.config.cameraLocked;
      // Re-read current container dimensions in case window resized during capture (Opus audit M1)
      this.handleResize();
      this.invalidate();
    }
  }

  private updateOrbitDistanceLimits(focalLengthMm: StudioConfig['focalLengthMm']): void {
    const scale = focalLengthMm / 50;
    this.controls.minDistance = 0.22 * scale;
    this.controls.maxDistance = 2.6 * scale;
  }

  private applyQualityTier(tier: QualityTier): void {
    if (tier === 'high') {
      this.keyLight.shadow.mapSize.set(2048, 2048);
    } else if (tier === 'standard') {
      this.keyLight.shadow.mapSize.set(1024, 1024);
    } else {
      this.keyLight.shadow.mapSize.set(512, 512);
    }
    this.syncEffectivePixelRatio();

    if (this.keyLight.shadow.map) {
      this.keyLight.shadow.map.dispose();
      this.keyLight.shadow.map = null;
    }
    this.renderer.shadowMap.needsUpdate = true;
  }

  private getOrBuildEnvMap(presetId: StudioConfig['preset'], colorTempK: number): THREE.Texture {
    const bucketK = Math.round(colorTempK / 200) * 200;
    const key = `${presetId}:${bucketK}`;
    let rt = this.envCache.get(key);
    if (!rt) {
      if (this.envCache.size >= 10) {
        const oldestKey = this.envCache.keys().next().value;
        if (oldestKey) {
          this.envCache.get(oldestKey)?.dispose();
          this.envCache.delete(oldestKey);
        }
      }
      rt = buildStudioEnvMap(this.pmremGenerator, STUDIO_PRESETS[presetId], bucketK);
      this.envCache.set(key, rt);
    }
    return rt.texture;
  }

  private getOrBuildFloorSurface(style: FloorMaterialStyle): SurfaceTextureSet {
    let set = this.floorSurfaceCache.get(style);
    if (!set) {
      const maxAniso = Math.min(16, this.renderer.capabilities.getMaxAnisotropy());
      set = createFloorSurfaceTextures(style, maxAniso);
      this.floorSurfaceCache.set(style, set);
    }
    return set;
  }

  private scheduleEnvRebuild(): void {
    if (this.envRebuildTimer !== null) {
      window.clearTimeout(this.envRebuildTimer);
    }
    this.envRebuildTimer = window.setTimeout(() => {
      this.envRebuildTimer = null;
      if (this.disposed || this.isCapturing) return;
      this.scene.environment = this.getOrBuildEnvMap(this.config.preset, this.config.colorTempK);
      this.invalidate();
    }, 90);
  }

  private applyPreset(presetId: StudioConfig['preset']): void {
    const preset = STUDIO_PRESETS[presetId];

    // Photographic cyclorama dome with studio spotlight pools
    this.backdropTex?.dispose();
    this.backdropTex = createBackdropGradientTexture(
      preset.backdropTopHex,
      preset.backdropMidHex,
      preset.backdropBottomHex,
      preset.backdropSpotHex
    );
    this.backdropMat.map = this.backdropTex;
    this.backdropMat.needsUpdate = true;

    // Cached procedural studio softbox PMREM env map
    this.scene.environment = this.getOrBuildEnvMap(presetId, this.config.colorTempK);
    this.scene.environmentIntensity = preset.envIntensity;

    // Rebuild 3D physical studio/room space for this preset
    const surface = this.getOrBuildFloorSurface(preset.floorStyle);
    if (this.activeRoom) {
      this.roomRoot.remove(this.activeRoom.root);
      this.activeRoom.dispose();
      this.activeRoom = null;
    }
    this.activeRoom = buildStudioRoom(presetId, preset, surface, this.config.rgbEnabled);
    this.roomRoot.add(this.activeRoom.root);
    this.activeRoom.updateForCamera(this.camera.position);

    // Lights
    this.hemiLight.color.set(preset.hemiSky);
    this.hemiLight.groundColor.set(preset.hemiGround);
    this.hemiLight.intensity = preset.hemiIntensity;

    this.keyLight.position.set(...preset.keyLight.position);
    this.keyLight.intensity = preset.keyLight.intensity;

    this.fillLight.position.set(...preset.fillLight.position);
    this.fillLight.intensity = preset.fillLight.intensity;

    this.rimLight.position.set(...preset.rimLight.position);
    this.rimLight.intensity = preset.rimLight.intensity;

    this.applyColorTemperature(this.config.colorTempK);
    this.markShadowDirty();
    this.invalidate();
  }

  private applyColorTemperature(kelvin: number): void {
    const preset = STUDIO_PRESETS[this.config.preset];
    const [tr, tg, tb] = kelvinToTintRgb(kelvin);
    const tint = new THREE.Color(tr, tg, tb);

    this.keyLight.color.set(preset.keyLight.color).multiply(tint);
    this.fillLight.color.set(preset.fillLight.color).multiply(tint);
    this.rimLight.color.set(preset.rimLight.color).multiply(tint);
  }

  private applyFocalLength(
    nextMm: StudioConfig['focalLengthMm'],
    prevMm: StudioConfig['focalLengthMm']
  ): void {
    const ratio = nextMm / prevMm;
    this.updateOrbitDistanceLimits(nextMm);

    this.activeCameraLerp = null;
    const offset = this.camera.position.clone().sub(this.controls.target);
    offset.multiplyScalar(ratio);
    this.camera.position.copy(this.controls.target).add(offset);

    this.camera.fov = focalLengthToVerticalFovDeg(nextMm);
    this.camera.updateProjectionMatrix();
    this.controls.update();
  }

  private applyCaseFinish(finishId: StudioConfig['caseFinish']): void {
    const finish = resolveCaseFinish(this.caseDef.id, finishId);
    for (const entry of this.materialRegistry) {
      if (!(entry.material instanceof THREE.MeshStandardMaterial)) continue;
      if (entry.role === 'fixed') continue;
      if (entry.role === 'alu' || entry.role === 'frost') {
        // Primary body (also T1 Perf Top)
        entry.material.color.set(finish.albedoHex);
        entry.material.metalness = finish.metalness;
        entry.material.roughness = finish.roughness;
      } else if (entry.role === 'carbon') {
        // Secondary body (also T1 Perf Bottom; T1 Perf Side is 'fixed' black)
        entry.material.color.set(finish.secondaryHex);
        entry.material.metalness = entry.perf
          ? Math.min(finish.metalness, 0.7)
          : finish.metalness;
        entry.material.roughness = finish.roughness;
      } else if (entry.role === 'rail') {
        entry.material.color.set(finish.railHex);
      }
    }
  }

  private applyCaseOpacity(opacity: number, forceShaderUpdate: boolean): void {
    const nextIsXray = opacity < 0.99;
    const crossedThreshold = forceShaderUpdate || nextIsXray !== this.isCurrentlyXray;
    this.isCurrentlyXray = nextIsXray;

    for (const entry of this.materialRegistry) {
      if (entry.role === 'glass') continue;
      const mat = entry.material;
      // Avoid Three's separate back/front transparent draws on the X-ray shell.
      mat.forceSinglePass = nextIsXray || entry.origSinglePass;
      if (nextIsXray) {
        const targetOpacity =
          entry.bucket === 'chassis' ? Math.min(1, opacity + 0.25) : opacity;
        mat.transparent = true;
        mat.opacity = targetOpacity;
        mat.depthWrite = false;
      } else {
        mat.transparent = entry.origTransparent;
        mat.opacity = entry.origOpacity;
        mat.depthWrite = entry.origDepthWrite;
      }
      if (crossedThreshold) {
        mat.needsUpdate = true;
      }
    }
  }

  private applyRgbToggle(enabled: boolean): void {
    this.activeRoom?.setAccentLightsEnabled(enabled);
    for (const entry of this.mountedHardware.values()) {
      entry.group.traverse((obj) => {
        if (!(obj instanceof THREE.Mesh)) return;
        const mats = Array.isArray(obj.material) ? obj.material : [obj.material];
        for (const m of mats) {
          if (m instanceof THREE.MeshStandardMaterial && m.userData?.isRgb) {
            const origIntensity = Number(m.userData.rgbIntensity ?? 2.0);
            if (m.userData.isRealGlbRgb) {
              const emissiveHex = String(m.userData.rgbEmissiveHex ?? '#ffffff');
              m.emissive.set(enabled ? emissiveHex : '#000000');
              m.emissiveIntensity = enabled ? origIntensity : 0;
            } else {
              const hex = String(m.userData.rgbColor ?? '#38bdf8');
              m.color.set(enabled ? hex : '#3a4250');
              m.emissive.set(enabled ? hex : '#000000');
              m.emissiveIntensity = enabled ? origIntensity : 0;
            }
          }
        }
      });
    }
  }

  private updateExplodeAndPanelOffsets(dtSec: number): boolean {
    const targetExplode = this.config.explodeAmount;
    const targetSideOpen = this.config.sidePanelOpen ? 1 : 0;
    const explodeDiff = Math.abs(this.currentExplode - targetExplode);
    const sideDiff = Math.abs(this.currentSideOpen - targetSideOpen);
    const spineDiff = Math.abs(this.currentSpineDeltaX - this.targetSpineDeltaX);

    if (!this.layoutDirty && explodeDiff <= 0.0005 && sideDiff <= 0.0005 && spineDiff <= 0.00002) {
      return false;
    }
    this.layoutDirty = false;

    const lerpRate = Math.min(1, dtSec * 10);
    this.currentExplode =
      explodeDiff > 0.0008
        ? this.currentExplode + (targetExplode - this.currentExplode) * lerpRate
        : targetExplode;
    this.currentSideOpen =
      sideDiff > 0.0008
        ? this.currentSideOpen + (targetSideOpen - this.currentSideOpen) * lerpRate
        : targetSideOpen;
    this.currentSpineDeltaX =
      spineDiff > 0.00004
        ? this.currentSpineDeltaX + (this.targetSpineDeltaX - this.currentSpineDeltaX) * lerpRate
        : this.targetSpineDeltaX;

    // position = base + spine slide + explode travel + side-panel slide, recomputed from scratch every frame
    // (never accumulated, so base positions and the spine offset can never be overwritten or dropped)
    const sidePanels = this.caseDef.sidePanelGroups;
    for (const node of this.caseNodes) {
      node.object.position.copy(node.basePosition);
      if (node.spineFactor) {
        node.object.position.x += this.currentSpineDeltaX * node.spineFactor;
      }
      if (this.currentExplode > 0) {
        node.object.position.addScaledVector(node.travelMeters, this.currentExplode);
      }
      const panel = sidePanels.find((p) => p.group === node.partGroup);
      if (panel && this.currentSideOpen > 0 && this.currentExplode < 0.05) {
        node.object.position.x += panel.dirX * this.caseDef.sidePanelTravelM * this.currentSideOpen;
        node.object.visible =
          !node.userHidden &&
          this.currentSideOpen < 0.96 &&
          (!this.isolatedUuid || this.isolatedUuid === node.object.uuid);
      } else if (panel && !this.isolatedUuid) {
        node.object.visible = !node.userHidden;
      }
    }

    for (const sock of this.sockets.values()) {
      sock.anchor.position.copy(sock.basePosition);
      if (sock.spineFactor) {
        sock.anchor.position.x += this.currentSpineDeltaX * sock.spineFactor;
      }
      if (this.currentExplode > 0) {
        const followed = sock.followPartPrefix
          ? this.caseNodes.find((n) => n.label.startsWith(sock.followPartPrefix!))
          : undefined;
        if (followed) {
          sock.anchor.position.addScaledVector(followed.travelMeters, this.currentExplode);
        }
        sock.anchor.position.addScaledVector(sock.extraTravel, this.currentExplode);
      }
    }

    const spineStillMoving =
      Math.abs(this.currentSpineDeltaX - this.targetSpineDeltaX) > 0.00002;
    const spineJustSettled = this.spineAnimating && !spineStillMoving;
    this.spineAnimating = spineStillMoving;
    if (spineJustSettled) {
      // Cable routes depend on the final spine offset: rebuild once the slide has finished
      this.rebuildPowerCables();
      this.recomputeHardwareMetrics();
    }

    this.syncCableVisibility();
    this.markShadowDirty();
    if (this.airflow.showArrows || this.airflow.showParticles) {
      this.rebuildAirflow();
    }
    if (this.config.showMatePoints) {
      this.rebuildMateMarkers();
    }

    const bottomTravelMm = this.caseDef.fallbackGroupTravelMm?.[3]?.[1] ?? -125;
    const floorDrop = bottomTravelMm * 0.001 * this.currentExplode;
    this.roomRoot.position.y = this.feetBottomY + floorDrop;
    this.contactShadowMesh.position.y = this.feetBottomY + 0.0006 + floorDrop;
    const contactMat = this.contactShadowMesh.material as THREE.MeshBasicMaterial;
    contactMat.opacity = 0.56 * (1 - 0.75 * this.currentExplode);

    return (
      Math.abs(this.currentExplode - targetExplode) > 0.0005 ||
      Math.abs(this.currentSideOpen - targetSideOpen) > 0.0005 ||
      spineStillMoving
    );
  }

  private onDoubleClick = (e: MouseEvent): void => {
    if (this.isCapturing || this.config.cameraLocked) return;
    if (this.isolatedUuid) {
      this.isolatePart(null);
      return;
    }
    const rect = this.renderer.domElement.getBoundingClientRect();
    const ndc = new THREE.Vector2(
      ((e.clientX - rect.left) / rect.width) * 2 - 1,
      -((e.clientY - rect.top) / rect.height) * 2 + 1
    );
    this.raycaster.setFromCamera(ndc, this.camera);
    const visibleObjects = this.caseNodes
      .filter((n) => n.object.visible)
      .map((n) => n.object);

    const hits = this.raycaster
      .intersectObjects(visibleObjects, true)
      .filter((h) => !h.object.userData?._isGlass);
    if (hits.length === 0) return;

    let hitObj: THREE.Object3D | null = hits[0].object;
    while (hitObj && hitObj.parent !== this.caseRoot) {
      hitObj = hitObj.parent;
    }
    if (hitObj) {
      this.isolatePart(hitObj.uuid);
    }
  };

  private onContextLost = (e: Event): void => {
    this.releaseAirflowCache();
    this.pathtracerModule?.disposeCachedPathTracer(this.renderer);
    e.preventDefault();
    if (this.rafId !== null) {
      cancelAnimationFrame(this.rafId);
      this.rafId = null;
    }
    this.callbacks.onContextLost?.(true);
  };

  private onContextRestored = (): void => {
    for (const rt of this.envCache.values()) rt.dispose();
    this.envCache.clear();
    this.markShadowDirty();
    this.applyPreset(this.config.preset);
    this.callbacks.onContextLost?.(false);
    this.invalidate();
  };

  private handleResize(): void {
    if (this.isCapturing) return;
    const width = Math.max(1, this.container.clientWidth);
    const height = Math.max(1, this.container.clientHeight);
    this.camera.aspect = width / height;
    this.camera.updateProjectionMatrix();
    this.releaseAirflowCache();
    this.renderer.setSize(width, height, false);
    this.invalidate();
  }

  private tick = (now: number): void => {
    // Keep the current RAF id during controls.update: change events must not queue a second loop.
    if (this.disposed || !this.isVisibleInViewport || this.isCapturing) {
      this.rafId = null;
      return;
    }

    const dtSec = Math.min(0.05, Math.max(0.001, (now - this.lastTickTime) / 1000));
    this.lastTickTime = now;

    let animating = false;

    if (this.activeCameraLerp) {
      const elapsed = now - this.activeCameraLerp.startTime;
      const t = Math.min(1, elapsed / this.activeCameraLerp.durationMs);
      const ease = 1 - Math.pow(1 - t, 3);
      this.camera.position.lerpVectors(
        this.activeCameraLerp.startPos,
        this.activeCameraLerp.endPos,
        ease
      );
      this.controls.target.lerpVectors(
        this.activeCameraLerp.startTarget,
        this.activeCameraLerp.endTarget,
        ease
      );
      if (t >= 1) {
        this.activeCameraLerp = null;
      }
      animating = true;
    }

    if (this.controlsMoving || animating) {
      this.controlsMoving = this.controls.update(dtSec);
      animating ||= this.controlsMoving;
    }

    if (this.updateExplodeAndPanelOffsets(dtSec)) {
      animating = true;
    }

    const moving = animating || this.viewChanged;
    this.viewChanged = false;
    const airflowActive = Boolean(this.airflow.showParticles && this.airflowParticleSystem);
    let shouldRender = this.needsRender || animating;

    if (airflowActive && this.airflowParticleSystem) {
      const elapsedMs = now - this.lastAirflowRenderTime;
      const targetIntervalMs = Math.round(1000 / Math.max(10, this.gpuProfile.airflowMaxFps));
      if (shouldRender || elapsedMs >= targetIntervalMs) {
        // Cap airflow cadence per hardware/OS profile (15fps software CPU, 24fps tablet/mobile, 30fps desktop idle)
        const airflowDt =
          this.lastAirflowRenderTime > 0 ? Math.min(0.15, elapsedMs / 1000) : dtSec;
        this.airflowParticleSystem.update(airflowDt, this.airflow.fanRpm);
        this.lastAirflowRenderTime = now;
        shouldRender = true;
      }
      animating = true;
    } else {
      this.lastAirflowRenderTime = 0;
    }

    if (shouldRender) {
      if (moving || this.needsRender) {
        this.activeRoom?.updateForCamera(this.camera.position);
        this.airflowCache?.invalidate();
      }
      // During orbit the next frame cannot reuse the bake. Avoid the MSAA resolve and copy.
      if (airflowActive && this.airflowParticleSystem) {
        const hideContacts = this.currentExplode === 0 && (moving || this.needsRender);
        if (hideContacts) for (const contact of this.dimmContacts) contact.visible = false;
        try {
          if (moving) {
            this.renderer.render(this.scene, this.camera);
          } else {
            this.airflowCache ??= new AirflowFrameCache(this.renderer);
            this.airflowCache.render(
              this.renderer, this.scene, this.camera, this.airflowParticleSystem, this.mateMarkerRoot
            );
          }
        } finally {
          if (hideContacts) for (const contact of this.dimmContacts) contact.visible = true;
        }
      } else {
        this.renderer.render(this.scene, this.camera);
      }
      this.needsRender = false;
      this.frameCounter++;
    }

    if (now - this.lastFpsSample >= 800) {
      const elapsedSec = (now - this.lastFpsSample) / 1000;
      const nextFps = Math.round(this.frameCounter / elapsedSec);
      if (nextFps !== this.metrics.fps) {
        this.metrics.fps = nextFps;
        this.callbacks.onMetricsUpdate?.({ ...this.metrics });
      }
      this.frameCounter = 0;
      this.lastFpsSample = now;
    }

    this.rafId = null;
    if (animating || this.needsRender) {
      this.rafId = requestAnimationFrame(this.tick);
    }
  };

  private clearCaseNodes(): void {
    for (const node of this.caseNodes) {
      this.caseRoot.remove(node.object);
      disposeObject3D(node.object, this.sharedEngineTextures);
    }
    this.caseNodes = [];
    this.materialRegistry = [];
  }

  public dispose(): void {
    this.disposed = true;
    if (this.rafId !== null) {
      cancelAnimationFrame(this.rafId);
      this.rafId = null;
    }
    if (this.envRebuildTimer !== null) {
      window.clearTimeout(this.envRebuildTimer);
      this.envRebuildTimer = null;
    }
    this.resizeObserver.disconnect();
    this.intersectionObserver.disconnect();
    this.renderer.domElement.removeEventListener('dblclick', this.onDoubleClick);
    this.renderer.domElement.removeEventListener('webglcontextlost', this.onContextLost);
    this.renderer.domElement.removeEventListener('webglcontextrestored', this.onContextRestored);
    this.releaseAirflowCache();
    this.pathtracerModule?.disposeCachedPathTracer(this.renderer);
    this.pathtracerModule = null;
    this.controls.dispose();
    this.clearSandboxPreview();
    this.clearMountedHardware();
    for (const pooledGroup of this.glbHardwarePool.values()) {
      disposeObject3D(pooledGroup, this.sharedEngineTextures);
    }
    this.glbHardwarePool.clear();
    this.glbLoadingPromises.clear();
    this.clearCaseNodes();
    disposeObject3D(this.cableRoot, this.sharedEngineTextures);
    disposeObject3D(this.aioTubeRoot, this.sharedEngineTextures);
    if (this.epdmSleeveTex) {
      this.sharedEngineTextures.delete(this.epdmSleeveTex);
      this.epdmSleeveTex.dispose();
      this.epdmSleeveTex = null;
    }
    disposeObject3D(this.airflowRoot, this.sharedEngineTextures);
    disposeObject3D(this.mateMarkerRoot, this.sharedEngineTextures);

    for (const rt of this.envCache.values()) rt.dispose();
    this.envCache.clear();
    this.pmremGenerator.dispose();
    this.ktx2Loader.dispose();

    if (this.activeRoom) {
      this.roomRoot.remove(this.activeRoom.root);
      this.activeRoom.dispose();
      this.activeRoom = null;
    }

    for (const surface of this.floorSurfaceCache.values()) surface.dispose();
    this.floorSurfaceCache.clear();
    this.aluGrain.dispose();
    for (const set of this.perfTextureCache.values()) set.dispose();
    this.perfTextureCache.clear();

    this.backdropTex?.dispose();
    this.backdropDome.geometry.dispose();
    this.backdropMat.dispose();

    this.contactTex.dispose();
    this.contactShadowMesh.geometry.dispose();
    (this.contactShadowMesh.material as THREE.Material).dispose();
    this.keyLight.shadow.dispose();

    this.renderer.dispose();
    this.renderer.forceContextLoss();
    if (this.renderer.domElement.parentElement === this.container) {
      this.container.removeChild(this.renderer.domElement);
    }
  }
}

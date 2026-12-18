import { batchStaticMeshes } from './meshBatcher';
import { layoutCases, type CompareSlot } from './multiCaseCompare';
import { configureGlass, InteriorRgbLighting } from './interiorLighting';
import { AirflowFrameCache } from './AirflowFrameCache';
import { assetUrl } from './assetUrl';
import { blenderMmToThree, countTriangles, ensureBoxUVs } from './geometryUtils';
import {
  analyzeVolumetricInterferences,
  buildInterferenceOverlayGroup,
  disposeInterferenceOverlay,
  type MountedVolumeEntry,
} from './volumetricInterference';
import { disposeObject3D, stripSandboxLightsAndCameras } from './disposeThree';
import {
  applyCaseFinish,
  resolveEffectiveCaseFinish,
  disposeCaseModel,
  isNearBlack,
  prepareCaseMaterials,
  reclassifyCaseMaterials,
  type CaseMaterials,
} from './caseMaterials';
import { QUALITY_SETTINGS, detectGpuOsProfile, type GpuOsProfile } from './gpuProfile';
import { applyRailOffset, chooseMount, seatPart, openMoodPanel, type Adapter } from './variableMounting';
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
import { buildAirflowArrows, buildProceduralPart, buildSocketCpuMount, type ProceduralKind } from './proceduralHardware';
import { AirflowParticleSystem } from './airflowParticles';
import { buildPowerCables, caseLocalGeometryBounds, collectCableObstacles, type PowerCableSceneContext } from './powerCables';
import { FanAnimator, fanHostKindFromSocket, type FanScanHost } from './fanAnimator';
import { RgbController, type RgbDriveState, type RgbHost } from './rgbController';
import {
  PowerButtonController,
  applyPowerLedMaterials,
  collectPowerLedMaterials,
  discoverOrAttachPowerButton,
  objectIsPowerButton,
} from './systemPowerAndRgb';
import {
  AIO_PORT_BLOCK_1,
  AIO_PORT_BLOCK_2,
  AIO_PORT_RAD_1,
  AIO_PORT_RAD_2,
  buildAioCoolantTubes,
  createEpdmSleeveTexture,
  isAioCooler,
} from './aioBuilder';
import { getCatalogItem, setRuntimeCatalog, ridgeStockFansFit } from './hardwareCatalog';
import {
  CASE_REGISTRY,
  getCaseDefinition,
  getCaseFixedParts,
  getSpineDeltaX,
  resolveCaseFinish,
  type CaseDefinition,
} from './caseRegistry';
import {
  CATEGORY_SOCKET_PREFIX,
  MATE_NODE,
  MOUNT_INTERFACES,
  RAD_SOCKET_PREFIX,
  categoryOfSocket,
  composeChildFrame,
  deriveMountInterface,
  extractSocketFrames,
  matchSockets,
  mountToSocket,
  socketFramesByPrefix,
  type SocketFrame,
} from './matingSystem';
import { BOARD_SOCKET_DEFAULTS } from './datumDefaults';
import { SocketOverlayManager, formatSocketLabel, type SocketPinState } from './socketOverlay';
import type {
  AirflowConfig,
  BuildSelection,
  CameraAngleId,
  CameraPose,
  CaseId,
  CasePartInfo,
  HardwareCatalogItem,
  PartCategory,
  QualityTier,
  SceneMetrics,
  SnapshotOptions,
  RgbZoneId,
  SnapshotProgress,
  SocketId,
  SocketMarkerInfo,
  SpineSlotMode,
  StudioConfig,
  VolumetricInterferenceItem,
} from './types';

export { blenderMmToThree } from './geometryUtils';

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
  /** Socket frame as authored in its parent GLB (case space for case sockets, board space for board sockets) */
  frame: SocketFrame;
  /** Case-space rest position without spine / explode offsets (case sockets only) */
  basePosition: THREE.Vector3;
  /** Name of the case socket this one is authored relative to (`socket_mobo_itx` for board sockets) */
  parentSocket?: SocketId;
}

/** One part instance the current selection needs on one socket. */
interface PlannedMount {
  adapter?: Adapter;
  item: HardwareCatalogItem;
  kind: ProceduralKind;
  socketId: SocketId;
  isAioRadiator: boolean;
}

/** Board-local explode offset of a child socket, in the parent anchor's axes. */
export function boardLocalExplodeDelta(
  parentQuaternion: THREE.Quaternion,
  extraTravel: readonly [number, number, number],
  explode: number,
): THREE.Vector3 {
  return new THREE.Vector3(extraTravel[0], extraTravel[1], extraTravel[2])
    .multiplyScalar(explode)
    .applyQuaternion(parentQuaternion);
}

export interface StudioEngineCallbacks {
  onLoaded?: (parts: CasePartInfo[], metrics: SceneMetrics) => void;
  onHardwareLoadingChange?: (loadingCount: number) => void;
  /** Parts that could not be mounted because no socket accepts their `mountInterface` (empty = all mounted) */
  onMountWarnings?: (warnings: string[]) => void;
  /** Volumetric (AABB sub-mesh) assembly clashes and case-shell protrusions; fired only when the result changes. */
  onInterferences?: (items: VolumetricInterferenceItem[]) => void;
  onMetricsUpdate?: (metrics: SceneMetrics) => void;
  onPartSelected?: (part: CasePartInfo | null) => void;
  onSandboxPreviewCleared?: () => void;
  onContextLost?: (lost: boolean) => void;
  onError?: (err: Error) => void;
  /** Fired when the 3D power button toggles chassis power. */
  onPowerToggle?: (powerOn: boolean) => void;
  /** A 3D socket pin was clicked (info) or the selection was cleared by clicking elsewhere (null). */
  onSocketSelect?: (info: SocketMarkerInfo | null) => void;
  /** Pointer entered / left a 3D socket pin. */
  onSocketHover?: (info: SocketMarkerInfo | null) => void;
  /** Screen-space anchor update for the active / hovered socket pin during camera orbit or layout shifts. */
  onSocketAnchorMove?: (positions: {
    selected?: { x: number; y: number } | null;
    hovered?: { x: number; y: number } | null;
  }) => void;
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

function findPort(root: THREE.Object3D, legacy: string, standard: string) {
  let hit: THREE.Object3D | undefined;
  root.traverse(node => {
    const name = node.name.toLowerCase();
    if (!hit && (name === legacy || name === standard)) hit = node;
  });
  return hit;
}

const earlyCaseBuffers = new Map<string, Promise<ArrayBuffer>>();

export function contactShadowScales(width: number, depth: number) {
  return { core: [width * 1.16, depth * 1.16, 1], soft: [width * 1.72, depth * 1.55, 1] } as const;
}

export class StudioEngine {
  /** Kick off high-priority case GLB fetch before WebGL/PMREM init so network overlaps GPU setup. */
  public static preloadCaseGlb(glbUrl: string): void {
    const url = assetUrl(glbUrl);
    if (earlyCaseBuffers.has(url)) return;
    const pending = fetch(url, { priority: 'high' } as RequestInit)
      .then((res) => {
        if (!res.ok) throw new Error(`Failed to fetch ${glbUrl}: ${res.status} ${res.statusText}`);
        return res.arrayBuffer();
      })
      .catch((err) => {
        earlyCaseBuffers.delete(url);
        throw err;
      });
    pending.catch(() => {});
    earlyCaseBuffers.set(url, pending);
  }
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

  private contactCore: THREE.Mesh<THREE.PlaneGeometry, THREE.MeshBasicMaterial>;
  private caseBatches: { batch: THREE.Mesh; sources: THREE.Mesh[]; anchor: TrackedNode }[] = [];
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
  /** `socket_*` frames authored in the loaded case GLB (priority over the board's) */
  private caseSocketFrames = new Map<SocketId, SocketFrame>();
  /** `socket_*` frames of the mounted motherboard (or the datum defaults while none is mounted) */
  private boardSocketFrames = new Map<SocketId, SocketFrame>();
  private mountWarnings: string[] = [];
  private mountMeta = new Map<SocketId, { category: PartCategory | 'aio_radiator'; label: string; partId: string; partName: string }>();
  private interferenceRoot = new THREE.Group();
  private interferenceOverlay: THREE.Group | null = null;
  private socketOverlay = new SocketOverlayManager();
  private socketMarkersVisible = false;
  private hoveredSocketId: SocketId | null = null;
  private selectedSocketId: SocketId | null = null;
  private pointerDownPos: THREE.Vector2 | null = null;
  private volumetricInterferences: VolumetricInterferenceItem[] = [];
  private showInterferenceOverlay = true;
  private mountedHardware = new Map<SocketId, { group: THREE.Group; pooled: boolean; plate?: THREE.Group }>();
  private fanAnimator!: FanAnimator;
  private interiorLighting: InteriorRgbLighting;
  private rgbController!: RgbController;
  private powerClick!: PowerButtonController;
  private powerLedFactor = 1;
  private powerHover = false;
  private powerLedMaterials: THREE.MeshStandardMaterial[] = [];
  private fallbackPowerButton: THREE.Group | null = null;
  private readonly dimmContacts: THREE.Object3D[] = [];
  private glbHardwarePool = new Map<string, THREE.Group>();
  private glbLoadingPromises = new Map<string, Promise<THREE.Group>>();
  private selectionVersion = 0;
  private caseMaterials: CaseMaterials | null = null;
  private caseAppearanceDirty = false;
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
    callbacks: StudioEngineCallbacks = {},
    private readonly owner?: StudioEngine
  ) {
    this.container = container;
    this.callbacks = callbacks;
    this.config = { ...DEFAULT_STUDIO_CONFIG, ...initialConfig };
    this.fanAnimator = new FanAnimator();
    this.rgbController = new RgbController(this.config.systemPowerOn ? 1 : 0);
    this.powerLedFactor = this.config.systemPowerOn ? 1 : 0;
    this.powerClick = new PowerButtonController(this.config.systemPowerOn, (powerOn) => {
      this.config = { ...this.config, systemPowerOn: powerOn };
      this.paintPowerLed();
      this.callbacks.onPowerToggle?.(powerOn);
      this.invalidate();
    });
    this.caseDef = getCaseDefinition(this.config.caseId);
    this.targetSpineDeltaX = getSpineDeltaX(this.config.caseId, this.config.spineSlotMode);
    this.currentSpineDeltaX = this.targetSpineDeltaX;

    // Additional builds own only their assembly and hardware pool. One renderer,
    // one animation loop and one texture cache serve the entire row.
    if (owner) {
      this.renderer = owner.renderer;
      this.scene = owner.scene;
      this.camera = owner.camera;
      this.controls = owner.controls;
      this.gpuProfile = owner.gpuProfile;
      this.gltfLoader = owner.gltfLoader;
      this.ktx2Loader = owner.ktx2Loader;
      this.pmremGenerator = owner.pmremGenerator;
      this.aluGrain = owner.aluGrain;
      this.sharedEngineTextures = owner.sharedEngineTextures;
      this.backdropDome = owner.backdropDome;
      this.backdropMat = owner.backdropMat;
      this.roomRoot = owner.roomRoot;
      this.hemiLight = owner.hemiLight;
      this.keyLight = owner.keyLight;
      this.fillLight = owner.fillLight;
      this.rimLight = owner.rimLight;
      this.perfTextureCache = owner.perfTextureCache;
      this.communityCaseUrls = owner.communityCaseUrls;
    } else {
      // Renderer (PCFShadowMap enables shadow.radius softness; AgX matches Blender reference)
      this.renderer = new THREE.WebGLRenderer({
        antialias: true,
        alpha: true,
        powerPreference: 'high-performance',
      });
      this.renderer.outputColorSpace = THREE.SRGBColorSpace;
      this.renderer.toneMapping = THREE.AgXToneMapping;
      this.renderer.toneMappingExposure = this.config.exposure;
      this.renderer.shadowMap.enabled = this.config.qualityTier !== 'mobile';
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
      const touch = navigator.maxTouchPoints > 0;
      this.controls.dampingFactor = touch ? 0.12 : 0.08;
      this.controls.touches.ONE = THREE.TOUCH.ROTATE;
      this.controls.touches.TWO = THREE.TOUCH.DOLLY_PAN;
      if (touch) {
        this.controls.rotateSpeed = 0.72;
        this.controls.zoomSpeed = 0.85;
      }
      this.controls.maxPolarAngle = Math.PI * 0.495;
      this.updateOrbitDistanceLimits(this.config.focalLengthMm);
      this.controls.addEventListener('change', () => {
        this.viewChanged = true;
        this.controlsMoving = true;
        this.emitSocketAnchorMove();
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

    }

    // Contact shadow grounding plane
    this.contactTex = createContactShadowTexture();
    const contactMat = new THREE.MeshBasicMaterial({
      map: this.contactTex,
      transparent: true,
      opacity: 0.56,
      depthWrite: false,
      fog: false,
    });
    this.contactShadowMesh = new THREE.Mesh(new THREE.PlaneGeometry(1, 1), contactMat);
    const coreMat = contactMat.clone();
    coreMat.map = createContactShadowTexture(true);
    this.contactCore = new THREE.Mesh(this.contactShadowMesh.geometry as THREE.PlaneGeometry, coreMat);
    this.contactCore.position.z = .0001;
    this.contactShadowMesh.add(this.contactCore);
    this.contactShadowMesh.rotation.x = -Math.PI / 2;
    this.contactShadowMesh.position.set(0, this.feetBottomY + 0.0006, 0);
    this.scene.add(this.contactShadowMesh);

    // Scene hierarchy
    this.caseRoot = new THREE.Group();
    this.caseRoot.name = 'case_root';
    this.scene.add(this.caseRoot);
    this.interferenceRoot.name = 'volumetric_interference_root';
    this.interferenceRoot.visible = false;
    this.scene.add(this.interferenceRoot);
    if (!this.owner) {
      this.socketOverlay.root.visible = false;
      this.scene.add(this.socketOverlay.root);
    }
    this.interiorLighting = new InteriorRgbLighting(this.caseRoot);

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

    if (this.owner) {
      this.resizeObserver = this.owner.resizeObserver;
      this.intersectionObserver = this.owner.intersectionObserver;
      return;
    }

    // Listeners
    this.renderer.domElement.addEventListener('dblclick', this.onDoubleClick);
    this.renderer.domElement.addEventListener('pointerdown', this.onPointerDown);
    this.renderer.domElement.addEventListener('pointermove', this.onPointerMove);
    this.renderer.domElement.addEventListener('pointerup', this.onPointerUp);
    this.renderer.domElement.addEventListener('pointerleave', this.onPointerLeave);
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
    this.initSockets(new Map());
    this.setBuildSelection(this.selection);
  }

  public getRenderStats() {
    const { render, memory } = this.renderer.info;
    return { calls: render.calls, triangles: render.triangles, geometries: memory.geometries, textures: memory.textures };
  }

  public getSceneMetrics(): SceneMetrics & { drawCalls: number } {
    return { ...this.metrics, drawCalls: this.getRenderStats().calls };
  }

  private peers: StudioEngine[] = [];
  private shellBounds = new THREE.Box3();
  private compareKey = '';
  private compareFocus?: (index: number) => void;
  private press?: THREE.Vector2;

  public compareWarnings(index: number) {
    const unit = index ? this.peers[index - 1] : this;
    return unit?.caseRoot.visible ? unit.getMountWarnings() : undefined;
  }

  public syncComparison(slots: CompareSlot[], focus: (index: number) => void, changed: () => void) {
    this.compareFocus = focus;
    if (!slots.length) {
      // No-op when not leaving an active multi-case comparison (prevents resetting camera on normal edits)
      if (!this.peers.length && !this.compareKey) return;
      this.compareKey = '';
      for (const peer of this.peers.splice(0)) peer.dispose();
      this.caseRoot.position.set(0,0,0);
      this.shellBounds.getCenter(this.contactShadowMesh.position);
      this.contactShadowMesh.position.y = this.feetBottomY + .0006;
      this.roomRoot.position.y = this.feetBottomY;
      this.layoutDirty = true;
      this.updateOrbitDistanceLimits(this.config.focalLengthMm);
      this.setCameraAngle('hero', false);
      this.markShadowDirty();
      this.recomputeVolumetricInterferences();
      this.invalidate();
      return;
    }
    this.hoveredSocketId = null;
    this.selectedSocketId = null;
    this.refreshSocketOverlay();
    const key = slots.map(s => s.caseId).join(',');
    const reframe = this.compareKey !== key;
    this.compareKey = key;
    for (const peer of this.peers.splice(Math.max(0, slots.length - 1))) peer.dispose();
    slots.forEach(({ selection, ...settings }, i) => {
      const slotSettings = { ...settings, customFinish: settings.customFinish };
      let unit = i ? this.peers[i-1] : this;
      if (!unit) {
        unit = new StudioEngine(this.container, { ...this.config, ...slotSettings }, {
          onMountWarnings: changed, onLoaded: changed, onError: this.callbacks.onError,
        }, this);
        this.peers.push(unit);
        this.recomputeVolumetricInterferences();
        this.refreshSocketOverlay();
      }
      const different = JSON.stringify(selection) !== JSON.stringify(unit.selection);
      if (unit.requestedCaseId !== slotSettings.caseId) {
        unit.config = { ...unit.config, ...slotSettings };
        unit.selection = { ...selection };
        unit.caseRoot.visible = false;
        unit.contactShadowMesh.visible = false;
        void unit.loadCaseById(slotSettings.caseId).catch(() => {});
      } else {
        unit.updateConfig(slotSettings);
        if (different) unit.setBuildSelection(selection);
      }
    });
    this.positionComparison();
    if (reframe) this.frameComparison();
  }

  private positionComparison() {
    if (!this.peers.length) return;
    const units = [this, ...this.peers];
    const gap = 90 + 420 * this.config.explodeAmount + (this.config.sidePanelOpen ? 180 : 0);
    layoutCases(units.map(u => u.config.caseId), gap).forEach(({x,z,d}, i) => {
      const unit = units[i];
      const box = unit.shellBounds;
      if (box.isEmpty()) return;
      unit.caseRoot.position.set(x/1000 - (box.min.x + box.max.x)/2, -box.min.y, (z+d/2)/1000 - box.max.z);
      unit.contactShadowMesh.position.set(x/1000, .0006, z/1000);
    });
    this.roomRoot.position.y = 0;
    this.markShadowDirty();
    this.invalidate();
  }

  private frameComparison(direction = new THREE.Vector3(.18,.32,1)) {
    if (!this.peers.length) return;
    const bounds = new THREE.Box3();
    for (const unit of [this, ...this.peers]) {
      if (unit.caseRoot.visible) bounds.union(unit.shellBounds.clone().translate(unit.caseRoot.position));
    }
    if (bounds.isEmpty()) return;
    bounds.expandByScalar(.21 * this.config.explodeAmount + (this.config.sidePanelOpen ? .09 : 0));
    this.activeCameraLerp = null;
    bounds.getCenter(this.controls.target);
    const half = THREE.MathUtils.degToRad(this.camera.getEffectiveFOV()/2);
    const angle = Math.min(half, Math.atan(Math.tan(half)*this.camera.aspect));
    const distance = bounds.getBoundingSphere(new THREE.Sphere()).radius * 1.08 / Math.sin(angle);
    this.controls.maxDistance = Math.max(this.controls.maxDistance, distance*1.3);
    this.camera.position.copy(this.controls.target).addScaledVector(direction.normalize(), distance);
    this.controls.update();
    this.invalidate();
  }

  public invalidate(): void {
    if (this.owner) return this.owner.invalidate();
    if (this.disposed || this.isCapturing) return;
    this.airflowCache?.invalidate();
    this.needsRender = true;
    if (this.rafId === null && this.isVisibleInViewport) {
      this.lastTickTime = performance.now();
      this.rafId = requestAnimationFrame(this.tick);
    }
  }

  private communityCaseUrls = new Map<CaseId, string>();
  private requestedCaseId?: CaseId;

  public setCommunityCases(cases: ReadonlyArray<{ id: CaseId; glbUrl?: string | null }>): void {
    const current = this.requestedCaseId;
    const previous = current && this.communityCaseUrls.get(current);
    this.communityCaseUrls.clear();
    for (const item of cases) {
      if (item.glbUrl?.startsWith('/api/studio/assets/community/')) {
        this.communityCaseUrls.set(item.id, item.glbUrl);
      }
    }
    if (current && previous !== this.communityCaseUrls.get(current)) {
      // loadCase reports errors through the engine callbacks.
      void this.loadCaseById(current).catch(() => {});
    }
  }

  public async loadCaseById(caseId: CaseId): Promise<void> {
    this.requestedCaseId = caseId;
    await this.loadCase(this.communityCaseUrls.get(caseId) ?? getCaseDefinition(caseId).glbUrl, caseId);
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
      const fullUrl = assetUrl(glbUrl);
      const preloaded = earlyCaseBuffers.get(fullUrl);
      if (preloaded) earlyCaseBuffers.delete(fullUrl);
      const buffer = await (preloaded ?? fetch(fullUrl, { priority: 'high' } as RequestInit).then((response) => {
        if (!response.ok) {
          throw new Error(`Failed to fetch ${glbUrl}: ${response.status} ${response.statusText}`);
        }
        return response.arrayBuffer();
      }));
      if (this.disposed || loadVersion !== this.caseLoadVersion) return;

      const gltf = await this.gltfLoader.parseAsync(buffer, '');
      if (this.disposed || loadVersion !== this.caseLoadVersion) {
        disposeObject3D(gltf.scene, this.sharedEngineTextures);
        return;
      }

      this.caseDef = getCaseDefinition(resolvedId);
      this.config = { ...this.config, caseId: resolvedId };
      this.targetSpineDeltaX = getSpineDeltaX(resolvedId, this.config.spineSlotMode);
      this.currentSpineDeltaX = this.targetSpineDeltaX;
      this.spineAnimating = false;
      this.isolatedUuid = null;
      this.clearCaseNodes();

      // Read the case's 6-DoF `socket_*` Empties (datum v2) BEFORE reparenting the shell groups
      gltf.scene.updateMatrixWorld(true);
      const caseFrames = extractSocketFrames(gltf.scene);
      if (resolvedId === 'lp-p8') {
        caseFrames.set('socket_gpu_vertical', {
          name: 'socket_gpu_vertical', mountInterface: 'gpu.vertical.v1', compatibleInterfaces: [],
          position: new THREE.Vector3(-.018, .009, -.082), quaternion: new THREE.Quaternion(),
          spineFactor: 0, extraTravel: [-.04, 0, 0],
        });
      }

      let triCount = 0;
      let meshCount = 0;
      const children = [...gltf.scene.children];
      const spinePrefixes = this.caseDef.spine?.partPrefixes ?? [];

      for (const child of children) {
        if (child.name.startsWith('socket_') || child.name === MATE_NODE) continue;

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

      this.caseMaterials = prepareCaseMaterials(
        this.caseNodes,
        resolvedId,
        (variant) => this.getPerfTextures(variant),
        this.sharedEngineTextures,
        this.config.qualityTier
      );

      this.caseRoot.position.set(0,0,0);
      this.caseRoot.updateMatrixWorld(true);
      const caseBox = new THREE.Box3();
      for (const node of this.caseNodes) {
        caseBox.expandByObject(node.object);
      }
      if (!caseBox.isEmpty()) {
        const { x, z } = caseBox.getSize(new THREE.Vector3());
        const scales = contactShadowScales(x, z);
        this.contactShadowMesh.scale.set(...scales.soft);
        this.contactCore.scale.set(...scales.core).divide(this.contactShadowMesh.scale);
        caseBox.getCenter(this.contactShadowMesh.position);
        this.feetBottomY = caseBox.min.y;
        this.roomRoot.position.y = this.feetBottomY;
        this.contactShadowMesh.position.y = this.feetBottomY + 0.0006;
      }

      this.initSockets(caseFrames);
      this.layoutDirty = true;
      this.setBuildSelection(this.selection);

      this.applyCurrentCaseAppearance();
      this.installCasePowerAndAccents(caseBox);
      this.shellBounds.copy(caseBox);
      const tracked = new Map(this.caseNodes.map(n => [n.object, n]));
      batchStaticMeshes(this.caseRoot, {
        motionKey: child => {
          const n = tracked.get(child);
          if (n) return [n.partGroup, n.spineFactor, ...n.travelMeters.toArray()].join(',');
        },
        onBatch: (batch, sources) => {
          let part: THREE.Object3D = sources[0];
          while (part.parent !== this.caseRoot) part = part.parent!;
          this.caseBatches.push({ batch, sources, anchor: tracked.get(part)! });
        },
      });
      this.caseRoot.visible = this.contactShadowMesh.visible = true;
      const host = this.owner ?? this;
      host.positionComparison();
      host.frameComparison();

      this.metrics = {
        ...this.metrics,
        caseTriangles: Math.round(triCount),
        caseMeshes: meshCount,
        totalTriangles: Math.round(triCount) + this.metrics.hardwareTriangles,
        loadTimeMs: Math.round(performance.now() - startMs),
        glbBytes: buffer.byteLength,
      };

      this.recomputeVolumetricInterferences();
      this.invalidate();
      this.callbacks.onLoaded?.(this.getCaseParts(), { ...this.metrics });
    } catch (err) {
      if (this.disposed || loadVersion !== this.caseLoadVersion) return;
      const error = err instanceof Error ? err : new Error(String(err));
      this.callbacks.onError?.(error);
      throw error;
    }
  }

  private initSockets(caseFrames: ReadonlyMap<string, SocketFrame>): void {
    this.clearSandboxPreview();
    this.clearMountedHardware();
    for (const sock of this.sockets.values()) {
      this.socketRoot.remove(sock.anchor);
    }
    this.sockets.clear();
    this.caseSocketFrames = new Map(caseFrames);
    this.boardSocketFrames = this.defaultBoardFrames();
    this.syncSocketAnchors();
  }

  /** Frames a board brings when no board GLB is mounted: the datum defaults every B850-I.glb also embeds. */
  private defaultBoardFrames(): Map<SocketId, SocketFrame> {
    const frames = new Map<SocketId, SocketFrame>();
    for (const def of BOARD_SOCKET_DEFAULTS) {
      frames.set(def.name, {
        name: def.name,
        mountInterface: def.mountInterface,
        compatibleInterfaces: [],
        exclusiveGroup: def.exclusiveGroup,
        spineFactor: 0,
        extraTravel: [...def.extraTravel],
        position: new THREE.Vector3(...def.position),
        quaternion: new THREE.Quaternion(...def.quaternion).normalize(),
      });
    }
    return frames;
  }

  /**
   * Adopts the `socket_cooler_*` / `socket_dimm_*` / `socket_gpu_*` Empties of the mounted board (or the datum
   * defaults when `board` is null). A socket of the same name in the case GLB (e.g. T1's riser) keeps priority.
   */
  private setBoardFrames(board: THREE.Object3D | null): void {
    const own = board ? extractSocketFrames(board) : new Map<string, SocketFrame>();
    const inherited = new Map<SocketId, SocketFrame>();
    for (const [name, frame] of own) {
      if (name !== 'socket_mobo_itx') inherited.set(name, frame);
    }
    this.boardSocketFrames = inherited.size > 0 ? inherited : this.defaultBoardFrames();
    this.syncSocketAnchors();
    this.layoutDirty = true;
  }

  /** (Re)creates one anchor per case socket plus the board sockets the case does not override. */
  private syncSocketAnchors(): void {
    const wanted = new Map<SocketId, { frame: SocketFrame; parentSocket?: SocketId }>();
    for (const [name, frame] of this.caseSocketFrames) wanted.set(name, { frame });
    const hasBoardAnchor = this.caseSocketFrames.has('socket_mobo_itx');
    for (const [name, frame] of this.boardSocketFrames) {
      if (!wanted.has(name) && hasBoardAnchor) wanted.set(name, { frame, parentSocket: 'socket_mobo_itx' });
    }
    for (const [id, sock] of [...this.sockets]) {
      if (wanted.has(id)) continue;
      sock.anchor.parent?.remove(sock.anchor);
      this.sockets.delete(id);
    }
    for (const [id, { frame, parentSocket }] of wanted) {
      let sock = this.sockets.get(id);
      if (!sock) {
        const anchor = new THREE.Group();
        anchor.name = id;
        this.socketRoot.add(anchor);
        sock = { id, anchor, frame, basePosition: frame.position.clone(), parentSocket };
        this.sockets.set(id, sock);
      }
      sock.anchor.userData.rearFanDepthMm = frame.rearFanDepthMm;
      sock.frame = frame;
      sock.parentSocket = parentSocket;
      sock.basePosition.copy(frame.position);
    }
    this.layoutSocketAnchors(0);
  }

  /**
   * Poses every socket anchor in `socketRoot` space: case sockets = authored pose + spine slide + explode travel;
   * board sockets = the mobo anchor's pose composed with their board-local frame (+ board-local explode travel).
   */
  private layoutSocketAnchors(explode: number): void {
    for (const sock of this.sockets.values()) {
      if (sock.parentSocket) continue;
      const { frame, anchor } = sock;
      anchor.position.copy(sock.basePosition);
      applyRailOffset(anchor.position, frame, this.config.mountOptions.fanRailOffsetMm);
      anchor.quaternion.copy(frame.quaternion);
      if (frame.spineFactor) anchor.position.x += this.currentSpineDeltaX * frame.spineFactor;
      if (explode > 0) {
        const followed = frame.followPartPrefix
          ? this.caseNodes.find((n) => n.object.name.startsWith(frame.followPartPrefix!) || n.label.startsWith(frame.followPartPrefix!))
          : undefined;
        if (followed) anchor.position.addScaledVector(followed.travelMeters, explode);
        anchor.position.add(new THREE.Vector3(...frame.extraTravel).multiplyScalar(explode));
      }
    }
    for (const sock of this.sockets.values()) {
      if (!sock.parentSocket) continue;
      const parent = this.sockets.get(sock.parentSocket);
      if (!parent) continue;
      const pose = composeChildFrame(parent.anchor.position, parent.anchor.quaternion, sock.frame);
      sock.anchor.position.copy(pose.position);
      sock.anchor.quaternion.copy(pose.quaternion);
      if (explode > 0) {
        sock.anchor.position.add(boardLocalExplodeDelta(parent.anchor.quaternion, sock.frame.extraTravel, explode));
      }
    }
    this.refreshSocketOverlay();
  }

  private async loadPooledHardwareGlb(
    item: HardwareCatalogItem,
    opts?: { urlOverride?: string; isAioRadiator?: boolean }
  ): Promise<THREE.Group> {
    const url = opts?.urlOverride ?? item.glbUrl!;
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
        // Datum v2: the GLB origin IS its `mate_primary`, so the scene is used exactly as authored.
        this.prepareRealHardwareMaterials(inner);
        wrapper.add(inner);

        // Attach dynamic coolant tube port markers for real GLB AIO blocks and radiators
        if (isAioRadiator) {
          const radPorts = [AIO_PORT_RAD_1, AIO_PORT_RAD_2] as const;
          for (let i = 0; i < 2; i++) {
            if (findPort(inner, radPorts[i], `port_rad_${i + 1}`)) continue;
            // Datum rad frame: +Y = into the case, +Z = front tank (long axis)
            const marker = new THREE.Object3D();
            marker.name = radPorts[i];
            marker.position.set(i === 0 ? -0.016 : 0.016, 0.031, 0.129);
            wrapper.add(marker);
          }
        } else if (isAioCooler(item) && (
          !findPort(inner, AIO_PORT_BLOCK_1, 'port_tube_1') ||
          !findPort(inner, AIO_PORT_BLOCK_2, 'port_tube_2')
        )) {
          const fittingMat = new THREE.MeshStandardMaterial({
            color: '#2b313c',
            metalness: 0.85,
            roughness: 0.25,
            fog: false,
          });
          const blockPorts = [AIO_PORT_BLOCK_1, AIO_PORT_BLOCK_2] as const;
          // Datum cooler frame: +Y = away from the IHS, -Z = exhaust side
          const xOffsets = [0.011, -0.011];
          for (let i = 0; i < 2; i++) {
            if (findPort(inner, blockPorts[i], `port_tube_${i + 1}`)) continue;
            const collar = new THREE.Mesh(
              new THREE.CylinderGeometry(0.006, 0.0064, 0.014, 14),
              fittingMat
            );
            collar.rotation.x = Math.PI / 2;
            collar.position.set(xOffsets[i], 0.024, -0.043);
            collar.castShadow = true;
            wrapper.add(collar);

            const marker = new THREE.Object3D();
            marker.name = blockPorts[i];
            marker.position.set(xOffsets[i], 0.024, -0.05);
            wrapper.add(marker);
          }
        }

        if (this.disposed) {
          disposeObject3D(wrapper, this.sharedEngineTextures);
          throw new Error('Engine disposed while loading hardware GLB');
        }
        // Slim-fan substitution needs the original per-screw bounds.
        if (!gltf.animations.length && !inner.getObjectByName('SickleFlow_frame')) batchStaticMeshes(inner, { rigidHardware: true });
        this.glbHardwarePool.set(url, wrapper);
        return wrapper;
      })().finally(() => {
        this.glbLoadingPromises.delete(url);
      });
      this.glbLoadingPromises.set(url, pending);
    }

    return pending;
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
          // Preserve mirror polish and its authored reflection sharpness.
          !matName.startsWith('SFF_Alu_Anodized_Mirror_') &&
          !m.roughnessMap &&
          !m.bumpMap
        ) {
          m.roughnessMap = this.aluGrain.roughnessMap;
          m.bumpMap = this.aluGrain.bumpMap;
          m.bumpScale = 0.00008;
          m.roughness = THREE.MathUtils.clamp(m.roughness, 0.2, 0.42);
        } else if (matName.startsWith('SFF_Plastic_Matte_')) {
          m.metalness = Math.min(m.metalness, 0.08);
          m.roughness = THREE.MathUtils.clamp(m.roughness, 0.45, 0.72);
        }

        if (!hasEmissive && !m.metalnessMap && !/mirror/i.test(matName)) {
          if (/copper|heat.?pipe|구리|^Cu$/i.test(matName) && !m.roughnessMap) {
            m.metalness = .96;
            m.roughness = .21;
            m.envMapIntensity = 1.24;
          } else if (/pcb|solder.?mask/i.test(matName) && !m.roughnessMap) {
            m.metalness = .05;
            m.roughness = .64;
            m.envMapIntensity = .88;
          } else if (/SFF_Heatsink_Fin_|anodized|^aluminium fins/i.test(matName)) {
            m.metalness = /fin/i.test(matName) ? .94 : .84;
            m.envMapIntensity = 1.22;
          }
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

  /**
   * Decides which sockets the selection occupies. Sockets are matched on `mountInterface`: a part whose interface
   * no socket of its family accepts (e.g. an ATX PSU on an SFX bracket) is reported and left unmounted.
   */
  private planMounts(selection: BuildSelection): { mounts: PlannedMount[]; warnings: string[] } {
    const frames = new Map<SocketId, SocketFrame>();
    for (const [id, sock] of this.sockets) frames.set(id, sock.frame);
    const mounts: PlannedMount[] = [];
    const warnings: string[] = [];

    const claim = (
      item: HardwareCatalogItem,
      prefix: string,
      mountInterface: string,
      kind: ProceduralKind,
      limit = Number.POSITIVE_INFINITY,
      isAioRadiator = false
    ) => {
      // The optional side PSU bracket shares the radiator bay.
      const sideOccupied = aioActive && item.category === 'psu' && this.config.mountOptions.psuPosition === 'side'
        && frames.has('socket_psu_sfx_side') && frames.get('socket_rad_top')?.exclusiveGroup === 'side_bay';
      if (sideOccupied) warnings.push('측면 라디에이터와 간섭을 피하기 위해 전면 SFX 브래킷을 사용합니다.');
      const choice = sideOccupied ? undefined : chooseMount(frames, item, mountInterface, this.config.mountOptions);
      if (choice) {
        mounts.push({ item, kind, isAioRadiator, ...choice });
        return;
      }
      const family = socketFramesByPrefix(frames, prefix);
      if (family.length === 0) return; // the case simply has no such slot
      const hosts = matchSockets(frames, prefix, mountInterface).slice(0, limit);
      if (hosts.length === 0) {
        const accepted = [...new Set(family.flatMap((f) => [f.mountInterface, ...f.compatibleInterfaces]))];
        warnings.push(
          `${item.name}(${mountInterface})은(는) ${this.caseDef.name}의 소켓(${accepted.join(', ')})과 ` +
            '인터페이스가 맞지 않아 장착되지 않았습니다'
        );
        return;
      }
      for (const host of hosts) mounts.push({ item, kind, socketId: host.name, isAioRadiator });
    };

    const cooler = getCatalogItem(selection.cooler);
    const aioActive = isAioCooler(cooler);
    const categories: PartCategory[] = ['mobo', 'ram', 'gpu', 'psu', 'cooler', 'fan_top', 'fan_rear'];
    for (const category of categories) {
      const item = getCatalogItem(selection[category]);
      if (!item) continue;
      if (selection.mobo && !mounts.some(m => m.kind === 'mobo') &&
          (category === 'cooler' || category === 'ram' ||
           (category === 'gpu' && !this.caseSocketFrames.has('socket_gpu_pcie') &&
            this.config.mountOptions.gpuMountMode === 'horizontal'))) continue;
      // When an AIO is active, the top sockets belong to its radiator, not to a standalone fan
      if (category === 'fan_top' && aioActive) continue;
      const mountInterface = item.mountInterface ?? deriveMountInterface(category, item.formFactor ?? item.specs.formFactor);
      const limit = category === 'ram' || category === 'fan_top' ? Number.POSITIVE_INFINITY
        : category === 'fan_rear' ? Math.max(1, item.fanCount ?? 1) : 1;
      claim(item, CATEGORY_SOCKET_PREFIX[category], mountInterface, category, limit);
    }
    if (aioActive && cooler && mounts.some(m => m.kind === 'cooler')) {
      claim(cooler, RAD_SOCKET_PREFIX, MOUNT_INTERFACES.rad, 'aio_radiator', 1, true);
    }
    return { mounts, warnings };
  }

  private updateMountWarnings(warnings: string[]): void {
    const changed = warnings.length !== this.mountWarnings.length || warnings.some((w, i) => w !== this.mountWarnings[i]);
    this.mountWarnings = warnings;
    if (changed) this.callbacks.onMountWarnings?.([...warnings]);
  }

  public getMountWarnings(): readonly string[] {
    return this.mountWarnings;
  }

  private seatHardware(mount: PlannedMount, socket: SocketAnchor, group: THREE.Group, pooled: boolean) {
    const plate = mount.adapter && this.glbHardwarePool.get(mount.adapter.glbUrl);
    if (mount.isAioRadiator) mountToSocket(socket.anchor, group);
    else seatPart(socket.anchor, group, mount.item, this.config.mountOptions,
      isAioCooler(mount.item), mount.adapter, plate);
    this.mountedHardware.set(mount.socketId, { group, pooled, plate });
    this.mountMeta.set(mount.socketId, {
      category: mount.isAioRadiator ? 'aio_radiator' : mount.item.category,
      label: mount.isAioRadiator ? `${mount.item.name} 라디에이터` : mount.item.name,
      partId: mount.item.id,
      partName: mount.item.name,
    });
  }

  private mountProcedural(mount: PlannedMount): void {
    const socket = this.sockets.get(mount.socketId);
    if (!socket || this.mountedHardware.has(mount.socketId)) return;
    const group = buildProceduralPart(
      mount.kind,
      mount.item,
      this.config.rgbEnabled,
      this.config.partFinishes,
      getCatalogItem(this.selection.fan_top)
    );
    this.seatHardware(mount, socket, group, false);
    if (mount.kind === 'mobo') {
      this.setBoardFrames(group);
      this.attachSocketCpu(group, mount.item);
    }
  }

  /** Mounts a pooled GLB; a second socket needing the same part (DIMM, fan, ...) gets a clone sharing its GPU data. */
  private mountPooledGlb(mount: PlannedMount, pooled: THREE.Group): void {
    const socket = this.sockets.get(mount.socketId);
    if (!socket || this.mountedHardware.has(mount.socketId)) return;
    const inUse = new Set<THREE.Object3D>();
    for (const entry of this.mountedHardware.values()) inUse.add(entry.group);
    // Keep the stock fan pair intact in the cache when fitting a slim replacement.
    const replaceFan = mount.isAioRadiator && socket.frame.rearFanDepthMm != null;
    const group = replaceFan || inUse.has(pooled) ? pooled.clone(true) : pooled;
    this.seatHardware(mount, socket, group, true);
    if (mount.kind === 'mobo') {
      this.setBoardFrames(group);
      this.attachSocketCpu(group, mount.item);
    }
    if (this.sandboxPreview && this.sandboxPreview.socketId === mount.socketId) {
      group.visible = false;
      this.sandboxPreview.hiddenGroup = group;
    }
  }

  /**
   * Seats a socket-standard CPU on the mounted board, IHS flush with the cooler datum.
   * Explode travel is half the cooler's so the package lifts between the board and the coldplate.
   */
  private attachSocketCpu(board: THREE.Object3D, item: HardwareCatalogItem): void {
    const previous = this.mountedHardware.get('socket_cpu');
    if (previous) {
      this.sockets.get('socket_cpu')?.anchor.remove(previous.group);
      if (!previous.pooled) disposeObject3D(previous.group, this.sharedEngineTextures);
      this.mountedHardware.delete('socket_cpu');
    }
    this.boardSocketFrames.delete('socket_cpu');
    const cooler = this.boardSocketFrames.get('socket_cooler_cpu');
    if (!cooler) {
      this.syncSocketAnchors();
      return;
    }
    const built = buildSocketCpuMount(board, item, cooler);
    this.boardSocketFrames.set('socket_cpu', {
      name: 'socket_cpu',
      mountInterface: built.mountInterface,
      compatibleInterfaces: [],
      exclusiveGroup: 'cpu_package',
      spineFactor: 0,
      extraTravel: built.extraTravel,
      position: built.position,
      quaternion: built.quaternion,
    });
    this.syncSocketAnchors();
    const sock = this.sockets.get('socket_cpu');
    if (!sock) {
      disposeObject3D(built.mesh, this.sharedEngineTextures);
      return;
    }
    mountToSocket(sock.anchor, built.mesh);
    this.mountedHardware.set('socket_cpu', { group: built.mesh, pooled: false });
    this.layoutDirty = true;
  }

  public setBuildSelection(selection: BuildSelection): void {
    this.selection = { ...selection };
    const version = ++this.selectionVersion;
    this.clearSandboxPreview();
    this.clearMountedHardware();
    this.setBoardFrames(null);

    const { mounts, warnings } = this.planMounts(this.selection);
    this.updateMountWarnings(warnings);
    const options = this.config.mountOptions;
    this.airflow.top = options.fanTopDirection;
    this.airflow.rear = options.fanRearDirection;
    this.releaseAirflowCache();
    if (this.caseDef.id === 'fractal-design-mood') {
      const stock = this.caseRoot.getObjectByName('F01_Dynamic_180');
      const replaced = mounts.some(m => m.socketId === 'socket_fan_top_1');
      stock?.children.forEach(mesh => { mesh.visible = !replaced; });
    }
    if (this.caseDef.id === 'fractal-design-ridge') {
      const gpu = mounts.find(m => m.kind === 'gpu')?.item;
      const plug = this.caseRoot.getObjectByName('Ridge_AC_plug');
      if (plug) {
        // The inlet centers differ on the SF1000 and Loki. Coordinates are local mm.
        const loki = selection.psu === 'loki-1000-sfxl';
        plug.visible = !!selection.psu && !options.psuFlip;
        plug.position.set(loki ? 10 : 6.75, loki ? 37.2 : 37.89, 54);
      }
      const fans = this.caseRoot.getObjectByName('F01_RidgeFans');
      const showFans = ridgeStockFansFit(gpu, mounts.some(m => m.isAioRadiator));
      fans?.children.forEach(mesh => { mesh.visible = showFans; });
      const occupied = gpu ? Math.ceil(gpu.specs.slots ?? (gpu.specs.heightMm ?? 40) / 20.32) : 0;
      for (let i = 0; i < 3; i++) {
        const cover = this.caseRoot.getObjectByName('Ridge_slot_' + i);
        if (cover) cover.visible = i < 3 - occupied;
      }
    }
    const bay = mounts.find(m => m.kind === 'psu')?.socketId;
    const bracket = bay === 'socket_psu_atx' ? 'ATX' : bay === 'socket_psu_sfx_side' ? 'Side' : 'SFX';
    for (const node of this.caseNodes) {
      if (/^S01_(ATX|Side|SFX)_Bracket/.test(node.label)) {
        for (const mesh of node.object.children) mesh.visible = node.label.startsWith('S01_' + bracket);
      }
    }
    const glbUrlOf = (m: PlannedMount) => (m.isAioRadiator ? m.item.radiatorGlbUrl : m.item.glbUrl);

    // 1. Mount synchronous procedural parts and already-cached GLBs immediately (no flicker on part swaps).
    //    The board goes first so its own `socket_*` frames are adopted before RAM / cooler / GPU are seated.
    const order: Record<ProceduralKind, number> = {
      mobo: 0, ram: 1, gpu: 1, psu: 1, cooler: 1, aio_radiator: 1, fan_top: 1, fan_rear: 1,
    };
    const toFetch: PlannedMount[] = [];
    for (const mount of [...mounts].sort((x, y) => order[x.kind] - order[y.kind])) {
      const url = glbUrlOf(mount);
      if (mount.adapter && !this.glbHardwarePool.has(mount.adapter.glbUrl)) {
        toFetch.push(mount);
        continue;
      }
      if (!url || this.glbFailedIds.has(mount.item.id)) {
        this.mountProcedural(mount);
        continue;
      }
      const cached = this.glbHardwarePool.get(url);
      if (cached) this.mountPooledGlb(mount, cached);
      else toFetch.push(mount);
    }

    this.applyRgbToggle(this.config.rgbEnabled);
    this.refreshMotionAndLights();
    this.rebuildPowerCables();
    this.recomputeHardwareMetrics();
    this.rebuildAirflow();
    this.recomputeVolumetricInterferences();
    this.invalidate();

    if (toFetch.length === 0) {
      this.callbacks.onHardwareLoadingChange?.(0);
      return;
    }

    let remaining = toFetch.length;
    this.callbacks.onHardwareLoadingChange?.(remaining);

    for (const mount of toFetch) {
      const url = glbUrlOf(mount);
      const adapter = mount.adapter;
      void Promise.all([
        url ? this.loadPooledHardwareGlb(mount.item, { urlOverride: url, isAioRadiator: mount.isAioRadiator }) : null,
        adapter ? this.loadPooledHardwareGlb({ ...mount.item, id: adapter.mountInterface }, { urlOverride: adapter.glbUrl }) : null,
      ])
        .then(([group]) => {
          if (this.disposed || this.selectionVersion !== version) return;
          if (group) this.mountPooledGlb(mount, group);
          else this.mountProcedural(mount);
          this.applyRgbToggle(this.config.rgbEnabled);
          this.refreshMotionAndLights();
          this.rebuildPowerCables();
          this.recomputeHardwareMetrics();
          this.recomputeVolumetricInterferences();
          this.invalidate();
        })
        .catch((err) => {
          if (this.disposed || this.selectionVersion !== version) return;
          if (adapter && !this.glbHardwarePool.get(adapter.glbUrl)?.getObjectByName(adapter.childSocket)) {
            this.updateMountWarnings([...warnings, adapter.glbUrl + ' 장착 실패']);
            this.callbacks.onError?.(err instanceof Error ? err : new Error(String(err)));
            return;
          }
          this.glbFailedIds.add(mount.item.id);
          for (const sibling of mounts) {
            if (sibling.item.id === mount.item.id && sibling.isAioRadiator === mount.isAioRadiator) {
              this.mountProcedural(sibling);
            }
          }
          this.applyRgbToggle(this.config.rgbEnabled);
          this.refreshMotionAndLights();
          this.rebuildPowerCables();
          this.recomputeHardwareMetrics();
          this.recomputeVolumetricInterferences();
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

  public getSandboxProtectedTextures(): ReadonlySet<THREE.Texture> {
    const textures = new Set(this.sharedEngineTextures);
    for (const target of this.envCache.values()) textures.add(target.texture);
    for (const { map, roughnessMap, bumpMap } of this.floorSurfaceCache.values()) {
      textures.add(map);
      textures.add(roughnessMap);
      textures.add(bumpMap);
    }
    const { environment, background } = this.scene;
    if (environment) textures.add(environment);
    if (background instanceof THREE.Texture) textures.add(background);
    if (this.backdropTex) textures.add(this.backdropTex);
    textures.add(this.contactTex);
    textures.add(this.contactCore.material.map!);
    return textures;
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
    // The preview shows the contributor's GLB exactly where a datum-v2 part of that category would sit.
    const frames = new Map<SocketId, SocketFrame>();
    for (const [id, sock] of this.sockets) frames.set(id, sock.frame);
    const host = socketFramesByPrefix(frames, CATEGORY_SOCKET_PREFIX[category])[0];
    const socketId = host?.name;
    const socket = socketId ? this.sockets.get(socketId) : undefined;
    if (!socketId || !socket) return false;

    if (this.isolatedUuid !== null) {
      this.isolatePart(null);
    }

    this.clearSandboxPreview(false);

    const existing = this.mountedHardware.get(socketId)?.group ?? null;
    if (existing) existing.visible = false;

    stripSandboxLightsAndCameras(sourceGroup);
    sourceGroup.traverse((obj) => {
      if (obj instanceof THREE.Mesh) {
        obj.castShadow = true;
        obj.receiveShadow = true;
      }
    });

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

  private get showPowerCables(): boolean {
    return this.caseDef.supportsPowerCables !== false && this.config.showPowerCables;
  }

  private rebuildPowerCables(): void {
    while (this.cableRoot.children.length > 0) {
      const ch = this.cableRoot.children[0];
      this.cableRoot.remove(ch);
      disposeObject3D(ch, this.sharedEngineTextures);
    }
    const moving = this.currentExplode > 0.00001 || this.spineAnimating;
    this.cableRoot.userData.routesPending = this.showPowerCables && moving;
    if (!moving && this.caseNodes.length && (this.showPowerCables || isAioCooler(getCatalogItem(this.selection.cooler)))) {
      this.caseRoot.updateMatrixWorld(true);
      const inverse = this.caseRoot.matrixWorld.clone().invert();
      const caseBox = new THREE.Box3();
      for (const node of this.caseNodes) {
        const box = caseLocalGeometryBounds(node.object, inverse);
        if (box.isEmpty()) continue;
        // Keep the routing envelope in the closed case when the panels slide open.
        const settled = node.basePosition.clone();
        if (node.spineFactor) settled.x += this.currentSpineDeltaX * node.spineFactor;
        caseBox.union(box.translate(settled.sub(node.object.position)));
      }
      caseBox.expandByScalar(-0.006);
      const hardware = new Map<string, THREE.Object3D>();
      for (const [socket, { group }] of this.mountedHardware) {
        const key = categoryOfSocket(socket) ?? socket;
        hardware.set(hardware.has(key) ? socket : key, group);
      }
      const context: PowerCableSceneContext = { caseRoot: this.caseRoot, caseBox, mountedHardware: hardware };
      context.obstacles = collectCableObstacles(context);
      this.rebuildAioTubes(context);
      if (this.showPowerCables) {
        this.cableRoot.add(buildPowerCables(
          this.selection, this.config.cableStyle, undefined, undefined, 0, context
        ));
      }
    } else {
      this.clearAioTubes();
      this.aioTubesDirty = moving && isAioCooler(getCatalogItem(this.selection.cooler));
    }
    this.syncCableVisibility();
  }

  private clearAioTubes(): void {
    while (this.aioTubeRoot.children.length > 0) {
      const ch = this.aioTubeRoot.children[0];
      this.aioTubeRoot.remove(ch);
      disposeObject3D(ch, this.sharedEngineTextures);
    }
  }

  private rebuildAioTubes(context: PowerCableSceneContext): void {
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
    if (!this.epdmSleeveTex) {
      this.epdmSleeveTex = createEpdmSleeveTexture();
      this.sharedEngineTextures.add(this.epdmSleeveTex);
    }
    const isWhiteAio = Boolean(
      cooler && (cooler.id.includes('white') || cooler.name.toLowerCase().includes('white'))
    );
    const tubes = buildAioCoolantTubes(
      context,
      this.config.cableStyle,
      this.epdmSleeveTex,
      isWhiteAio
    );
    context.previous = tubes.children.flatMap(child => child.userData.route ? [child.userData.route] : []);
    if (tubes.children.length) this.aioTubeRoot.add(tubes);
    this.aioTubesDirty = false;
  }

  private syncCableVisibility(): void {
    const canShow =
      this.isolatedUuid === null && !this.spineAnimating && this.currentExplode <= 0.03;
    if (canShow && this.currentExplode <= 0.00001 && this.aioTubesDirty) {
      this.rebuildPowerCables();
      this.recomputeHardwareMetrics();
    }
    if (canShow && this.currentExplode <= 0.00001 && this.cableRoot.userData.routesPending) {
      this.rebuildPowerCables();
    }
    this.cableRoot.visible = this.showPowerCables && canShow && this.currentExplode <= 0.00001;
    this.aioTubeRoot.visible = canShow && this.aioTubeRoot.children.length > 0;
  }

  private recomputeHardwareMetrics(): void {
    // The two Trident Z5 contact strips (135,936 triangles) sit inside the
    // B850-I slots. Keep them for exploded views and all other combinations.
    this.dimmContacts.length = 0;
    if (this.mountedHardware.get('socket_mobo_itx')?.group.name === 'glb_rog-b850i') {
      for (const [socketId, { group: ram }] of this.mountedHardware) {
        if (!socketId.startsWith(CATEGORY_SOCKET_PREFIX.ram) || ram.name !== 'glb_trident-z5-rgb') continue;
        ram.traverse(obj => {
          if (obj.visible && obj.name.endsWith('__288_contacts')) {
            this.dimmContacts.push(obj);
          }
        });
      }
    }
    let hwTris = 0;
    for (const entry of this.mountedHardware.values()) {
      hwTris += countTriangles(entry.plate ?? entry.group).triangles;
    }
    if (this.showPowerCables && this.cableRoot.children.length > 0) {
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

  private fitShadowCamera() {
    const light = this.keyLight;
    const cam = light.shadow.camera;
    light.updateMatrixWorld();
    light.target.updateMatrixWorld();
    light.shadow.updateMatrices(light);
    const bounds = new THREE.Box3();
    const lightDir = new THREE.Vector3()
      .subVectors(light.target.position, light.position)
      .normalize();
    const corner = new THREE.Vector3();
    for (const unit of [this, ...this.peers]) {
      if (!unit.caseRoot.visible || unit.shellBounds.isEmpty()) continue;
      const box = unit.shellBounds.clone().translate(unit.caseRoot.position);
      box.expandByScalar(.024 + .24 * unit.currentExplode + unit.currentSideOpen * unit.caseDef.sidePanelTravelM);
      bounds.union(box.clone().applyMatrix4(cam.matrixWorldInverse));
      // Extend cam.far to cover the floor-projected shadow of tall ATX & compare builds without widening X/Y
      if (lightDir.y < -0.05) {
        const floorY = this.peers.length ? 0 : this.feetBottomY;
        const t = Math.max(0, (floorY - box.max.y) / lightDir.y);
        for (const x of [box.min.x, box.max.x]) {
          for (const z of [box.min.z, box.max.z]) {
            corner.set(x + lightDir.x * t, floorY, z + lightDir.z * t).applyMatrix4(cam.matrixWorldInverse);
            bounds.expandByPoint(corner);
          }
        }
      }
    }
    if (bounds.isEmpty()) return;
    cam.left = bounds.min.x;
    cam.right = bounds.max.x;
    cam.bottom = bounds.min.y;
    cam.top = bounds.max.y;
    cam.near = Math.max(.005, -bounds.max.z - 0.02);
    cam.far = Math.max(cam.near + .1, -bounds.min.z + 0.06);
    cam.updateProjectionMatrix();
    const texel = Math.max(cam.right - cam.left, cam.top - cam.bottom) / light.shadow.mapSize.x;
    light.shadow.normalBias = THREE.MathUtils.clamp(texel * 1.5, .00025, .0014);
    light.shadow.bias = -.18 * texel / (cam.far - cam.near);
    light.shadow.radius = THREE.MathUtils.clamp(.00085 / texel, 1.4, 3.2);
  }

  private markShadowDirty(): void {
    if (this.renderer.shadowMap.enabled) {
      this.renderer.shadowMap.needsUpdate = true;
    }
  }

  private syncEffectivePixelRatio(): void {
    const dpr = window.devicePixelRatio || 1;
    const tierMax = QUALITY_SETTINGS[this.config.qualityTier].dprCap;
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

    if (this.airflow.showArrows) {
      const arrows = buildAirflowArrows(
        this.airflow,
        this.selection,
        posMap,
        this.caseDef.id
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
    for (const entry of this.mountedHardware.values()) {
      entry.group.removeFromParent();
      entry.plate?.removeFromParent();
      // Replacement geometry is local to the mount. Materials belong to the pool.
      for (const child of entry.group.children) {
        if (child.userData.replacementFan) child.traverse(n => {
          if (n instanceof THREE.Mesh) n.geometry.dispose();
        });
      }
      // Only dispose procedural hardware; pooled real GLBs stay cached until engine.dispose()
      if (!entry.pooled) {
        disposeObject3D(entry.group, this.sharedEngineTextures);
      }
    }
    this.mountedHardware.clear();
    this.mountMeta.clear();
    this.clearInterferenceOverlay();
    if (this.volumetricInterferences.length) {
      this.volumetricInterferences = [];
      this.callbacks.onInterferences?.([]);
    }
  }

  private clearInterferenceOverlay(): void {
    if (!this.interferenceOverlay) return;
    this.interferenceRoot.remove(this.interferenceOverlay);
    disposeInterferenceOverlay(this.interferenceOverlay);
    this.interferenceOverlay = null;
  }

  public getVolumetricInterferences(): readonly VolumetricInterferenceItem[] {
    return this.volumetricInterferences;
  }

  public setShowInterferenceOverlay(show: boolean): void {
    this.showInterferenceOverlay = show;
    this.interferenceRoot.visible = show && !this.isCapturing && this.canAnalyzeInterference();
    this.invalidate();
  }

  /** Smoothly re-aims the orbit target at an interference box, keeping the current viewing direction. */
  public focusInterference(id: string): void {
    const item = this.volumetricInterferences.find(i => i.id === id);
    if (!item || this.disposed || this.isCapturing) return;
    const endTarget = new THREE.Vector3(...item.boxMin).add(new THREE.Vector3(...item.boxMax)).multiplyScalar(0.5);
    const offset = this.camera.position.clone().sub(this.controls.target);
    this.activeCameraLerp = {
      startPos: this.camera.position.clone(),
      endPos: endTarget.clone().add(offset),
      startTarget: this.controls.target.clone(),
      endTarget,
      startTime: performance.now(),
      durationMs: 420,
    };
    this.invalidate();
  }

  private canAnalyzeInterference(): boolean {
    return !this.owner && this.peers.length === 0 && this.currentExplode <= 0.01;
  }

  private recomputeVolumetricInterferences(): void {
    this.analyzeVolumetricInterferences();
    this.refreshSocketOverlay();
  }

  /** Evaluated against the assembled shell (`shellBounds`), so open side panels never shrink the envelope. */
  private analyzeVolumetricInterferences(): void {
    if (this.disposed) return;
    if (!this.canAnalyzeInterference()) {
      this.interferenceRoot.visible = false;
      if ((this.owner || this.peers.length) && this.volumetricInterferences.length) {
        this.clearInterferenceOverlay();
        this.volumetricInterferences = [];
        this.callbacks.onInterferences?.([]);
      }
      return;
    }
    const entries: MountedVolumeEntry[] = [];
    for (const [socketId, entry] of this.mountedHardware) {
      const meta = this.mountMeta.get(socketId);
      if (meta) entries.push({ socketId, category: meta.category, label: meta.label, root: entry.group });
    }
    const items = analyzeVolumetricInterferences(entries, this.shellBounds.isEmpty() ? null : this.shellBounds);
    const same = items.length === this.volumetricInterferences.length &&
      items.every((it, i) => {
        const prev = this.volumetricInterferences[i];
        return it.id === prev.id &&
          it.message === prev.message &&
          it.boxMin.every((v, k) => Math.abs(v - prev.boxMin[k]) < 0.0005) &&
          it.boxMax.every((v, k) => Math.abs(v - prev.boxMax[k]) < 0.0005);
      });
    if (same) {
      this.interferenceRoot.visible = this.showInterferenceOverlay && !this.isCapturing;
      return;
    }
    this.volumetricInterferences = items;
    this.clearInterferenceOverlay();
    if (items.length) {
      this.interferenceOverlay = buildInterferenceOverlayGroup(items);
      this.interferenceRoot.add(this.interferenceOverlay);
    }
    this.interferenceRoot.visible = this.showInterferenceOverlay && !this.isCapturing && items.length > 0;
    this.callbacks.onInterferences?.([...items]);
    this.invalidate();
  }

  // ---- 3D socket pins -------------------------------------------------------------------------------------

  private socketsInteractive(): boolean {
    return Boolean(this.socketMarkersVisible && !this.isCapturing && !this.owner && !this.peers?.length);
  }

  /** Sockets that get a pin: user-mountable ones (board sockets only once a board is mounted). */
  private pinnableSockets(): { id: SocketId; sock: SocketAnchor; category: PartCategory }[] {
    const hasBoard = [...(this.mountedHardware?.keys() ?? [])].some((id) => id.startsWith('socket_mobo_'));
    const aioActive = isAioCooler(getCatalogItem(this.selection?.cooler ?? null));
    const hasRadSocket = [...(this.sockets?.keys() ?? [])].some((id) => id.startsWith(RAD_SOCKET_PREFIX));
    const out: { id: SocketId; sock: SocketAnchor; category: PartCategory }[] = [];
    for (const [id, sock] of this.sockets ?? []) {
      if (id === 'socket_cpu') continue;
      const category = categoryOfSocket(id);
      if (!category || (sock.parentSocket && !hasBoard)) continue;
      // Standalone top fan sockets are superseded by the radiator while an AIO is mounted.
      if (category === 'fan_top' && aioActive && hasRadSocket) continue;
      out.push({ id, sock, category });
    }
    return out;
  }

  private interferingSocketIds(): Set<SocketId> {
    const ids = new Set<SocketId>();
    for (const item of this.volumetricInterferences ?? []) {
      ids.add(item.socketA);
      if (item.socketB !== 'case_shell') ids.add(item.socketB);
    }
    return ids;
  }

  private socketWorldPosition(sock: SocketAnchor, target = new THREE.Vector3()): THREE.Vector3 {
    sock.anchor.updateWorldMatrix(true, false);
    return sock.anchor.getWorldPosition(target);
  }

  /** Pushes pin visibility, world positions and colour states into the overlay. */
  private refreshSocketOverlay(): void {
    const overlay = this.socketOverlay;
    if (!overlay) return;
    const visible = this.socketsInteractive();
    overlay.root.visible = visible;
    if (!visible) return;
    this.caseRoot.updateWorldMatrix(true, false);
    const interfering = this.interferingSocketIds();
    const entries: SocketPinState[] = this.pinnableSockets().map(({ id, sock }) => ({
      socketId: id,
      position: this.socketWorldPosition(sock),
      occupied: this.mountedHardware.has(id),
      hasInterference: interfering.has(id),
      hovered: id === this.hoveredSocketId,
      selected: id === this.selectedSocketId,
    }));
    overlay.sync(entries);
    overlay.updateBillboards(this.camera.quaternion);
    this.emitSocketAnchorMove();
  }

  private emitSocketAnchorMove(): void {
    if (!this.socketsInteractive() || (!this.selectedSocketId && !this.hoveredSocketId)) return;
    const cb = this.callbacks?.onSocketAnchorMove;
    if (!cb) return;
    cb({
      ...(this.selectedSocketId ? { selected: this.projectSocketToScreen(this.selectedSocketId) } : {}),
      ...(this.hoveredSocketId ? { hovered: this.projectSocketToScreen(this.hoveredSocketId) } : {}),
    });
  }

  public setSocketMarkersVisible(visible: boolean): void {
    this.socketMarkersVisible = visible;
    if (!visible) {
      this.hoveredSocketId = null;
      this.selectedSocketId = null;
      if (this.renderer) this.renderer.domElement.style.cursor = '';
    }
    this.refreshSocketOverlay();
    this.invalidate();
  }

  public getSocketMarkersVisible(): boolean {
    return Boolean(this.socketMarkersVisible);
  }

  public setSelectedSocket(socketId: SocketId | null): void {
    this.selectedSocketId = socketId;
    this.refreshSocketOverlay();
    this.invalidate();
  }

  public projectSocketToScreen(socketId: SocketId): { x: number; y: number } | null {
    const sock = this.sockets.get(socketId);
    if (!sock) return null;
    const ndc = this.socketWorldPosition(sock).project(this.camera);
    if (ndc.z > 1 || ndc.z < -1) return null;
    const width = this.container.clientWidth;
    const height = this.container.clientHeight;
    return { x: (ndc.x * 0.5 + 0.5) * width, y: (-ndc.y * 0.5 + 0.5) * height };
  }

  public getSocketInfos(): SocketMarkerInfo[] {
    const interfering = this.interferingSocketIds();
    const infos: SocketMarkerInfo[] = [];
    for (const { id, sock, category } of this.pinnableSockets()) {
      const meta = this.mountMeta.get(id);
      infos.push({
        socketId: id,
        category,
        label: formatSocketLabel(id, this.caseDef.id),
        mountInterface: sock.frame.mountInterface,
        compatibleInterfaces: sock.frame.compatibleInterfaces,
        occupied: this.mountedHardware.has(id),
        mountedPartId: meta?.partId ?? null,
        mountedPartName: meta?.partName ?? null,
        isRadiatorSocket: id.startsWith(RAD_SOCKET_PREFIX),
        hasRail: Boolean(sock.frame.rail),
        railRange: sock.frame.rail ? [sock.frame.rail.min, sock.frame.rail.max] : undefined,
        hasInterference: interfering.has(id),
        screenPos: this.projectSocketToScreen(id) ?? { x: 0, y: 0 },
      });
    }
    return infos;
  }

  private getSocketInfo(socketId: SocketId): SocketMarkerInfo | null {
    return this.getSocketInfos().find((info) => info.socketId === socketId) ?? null;
  }

  private clearHoveredSocket(): void {
    if (!this.hoveredSocketId) return;
    this.hoveredSocketId = null;
    if (this.renderer) this.renderer.domElement.style.cursor = '';
    this.refreshSocketOverlay();
    this.callbacks?.onSocketHover?.(null);
    this.invalidate();
  }

  private pickSocket(event: Pick<MouseEvent, 'clientX' | 'clientY'>): SocketId | null {
    const rect = this.renderer.domElement.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) return null;
    this.raycaster.setFromCamera(
      new THREE.Vector2(
        ((event.clientX - rect.left) / rect.width) * 2 - 1,
        -((event.clientY - rect.top) / rect.height) * 2 + 1,
      ),
      this.camera,
    );
    return this.socketOverlay.pick(this.raycaster);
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
    const safePatch: Partial<StudioConfig> = { ...patch };
    if (safePatch.preset !== undefined && !(safePatch.preset in STUDIO_PRESETS)) {
      delete safePatch.preset;
    }
    this.config = { ...this.config, ...safePatch };

    if (this.peers?.length) {
      const { caseId, caseFinish, customFinish, partFinishes, mountOptions, spineSlotMode, preset, colorTempK,
        focalLengthMm, qualityTier, exposure, ...visual } = patch;
      if (Object.keys(visual).length) for (const peer of this.peers) peer.updateConfig(visual);
      if (patch.explodeAmount !== undefined || patch.sidePanelOpen !== undefined) {
        this.positionComparison();
        this.frameComparison();
      }
    }
    if (safePatch.qualityTier && safePatch.qualityTier !== prev.qualityTier) {
      this.applyQualityTier(safePatch.qualityTier);
    }
    if (safePatch.preset && safePatch.preset !== prev.preset) {
      this.applyPreset(safePatch.preset);
    }
    if (safePatch.caseFinish && safePatch.caseFinish !== prev.caseFinish) {
      this.applyCaseFinish(safePatch.caseFinish);
    }
    if ('customFinish' in patch
      && JSON.stringify(patch.customFinish) !== JSON.stringify(prev.customFinish)) {
      this.applyCaseFinish(this.config.caseFinish);
      this.markShadowDirty();
      this.invalidate();
    }
    if (safePatch.caseId && safePatch.caseId !== this.caseDef.id) {
      void this.loadCaseById(safePatch.caseId).catch(() => {});
    }
    if (patch.spineSlotMode !== undefined && patch.spineSlotMode !== prev.spineSlotMode) {
      this.setSpineSlotMode(patch.spineSlotMode);
    }
    if (
      (patch.mountOptions && JSON.stringify(patch.mountOptions) !== JSON.stringify(prev.mountOptions)) ||
      (patch.partFinishes && JSON.stringify(patch.partFinishes) !== JSON.stringify(prev.partFinishes))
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
    if (patch.systemPowerOn !== undefined && this.powerClick) {
      this.powerClick.setPower(this.config.systemPowerOn);
    }
    if (patch.rgbEnabled !== undefined && patch.rgbEnabled !== prev.rgbEnabled) {
      this.applyRgbToggle(this.config.rgbEnabled);
    }
    if (patch.rgbConfig || patch.systemPowerOn !== undefined || (patch.rgbEnabled !== undefined && patch.rgbEnabled === prev.rgbEnabled)) {
      this.rgbController?.update(0, this.rgbDriveState());
    }
    if (patch.systemPowerOn !== undefined || patch.rgbEnabled !== undefined || patch.rgbConfig) {
      this.paintPowerLed();
    }
    if (patch.caseOpacity !== undefined || patch.rtLightingEnabled !== undefined) {
      this.applyCaseOpacity(this.config.caseOpacity, false);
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
    if (this.isCapturing) return;

    const preset = CAMERA_PRESETS[angleId];
    if (this.peers.length) return this.frameComparison(new THREE.Vector3(...preset.direction));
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
    const overlayWasVisible = this.interferenceRoot.visible;
    const pinsWereVisible = this.socketOverlay?.root.visible ?? false;
    this.interferenceRoot.visible = false;
    if (this.socketOverlay) this.socketOverlay.root.visible = false;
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
    } finally {
      this.interferenceRoot.visible = overlayWasVisible;
      if (this.socketOverlay) this.socketOverlay.root.visible = pinsWereVisible;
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

    if (this.isCapturing) throw new Error('스냅샷 촬영이 이미 진행 중입니다.');
    const previousLerp = this.activeCameraLerp;
    const previousControlsEnabled = this.controls.enabled;
    const captureStarted = performance.now();
    const { clientWidth, clientHeight } = this.container;
    try {
      // Cancel any interactive loop & freeze viewpoint immediately
      this.isCapturing = true;
      this.interferenceRoot.visible = false;
      this.refreshSocketOverlay();
      this.releaseAirflowCache();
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
          console.warn('[StudioEngine] GPU path tracer failed, falling back to Studio SSAA:', err);
          onProgress?.({
            phase: 'preparing',
            percent: 5,
            detail: 'GPU 패스트레이싱 불가 · 스튜디오 SSAA 모드로 자동 전환합니다…',
          });
        }
      }

      return await this.captureRasterSnapshot(width, height, options, onProgress, signal);
    } finally {
      this.isCapturing = false;
      if (!this.disposed) {
        this.refreshSocketOverlay();
        this.interferenceRoot.visible = this.showInterferenceOverlay && this.volumetricInterferences.length > 0 && this.canAnalyzeInterference();
        this.controls.enabled = previousControlsEnabled;
        if (previousLerp && !this.activeCameraLerp) {
          previousLerp.startTime += performance.now() - captureStarted;
          this.activeCameraLerp = previousLerp;
        }
        this.activeRoom?.updateForCamera(this.camera.position);
        if (this.caseAppearanceDirty) this.refreshCaseAppearance();
        this.markShadowDirty();
        if (clientWidth !== this.container.clientWidth || clientHeight !== this.container.clientHeight) {
          this.handleResize();
        }
        this.invalidate();
      }
    }
  }

  private async captureRasterSnapshot(
    width: number,
    height: number,
    options: SnapshotOptions,
    onProgress?: (progress: SnapshotProgress) => void,
    signal?: AbortSignal
  ): Promise<HTMLCanvasElement> {
    const prevSize = new THREE.Vector2();
    this.renderer.getSize(prevSize);
    const prevScissorTest = this.renderer.getScissorTest();
    const prevViewport = this.renderer.getViewport(new THREE.Vector4());
    const prevScissor = this.renderer.getScissor(new THREE.Vector4());
    const prevPixelRatio = this.renderer.getPixelRatio();
    const prevAspect = this.camera.aspect;
    const prevView = this.camera.view ? { ...this.camera.view } : null;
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

      this.camera.view = prevView;
      this.camera.aspect = prevAspect;
      this.camera.position.copy(prevPos);
      this.camera.quaternion.copy(prevQuat);
      this.camera.updateProjectionMatrix();

      this.backdropDome.visible = prevDomeVis;
      this.roomRoot.visible = prevRoomVis;
      this.contactShadowMesh.visible = prevContactVis;
      this.renderer.setClearColor(prevClearColor, prevClearAlpha);
      this.renderer.setPixelRatio(prevPixelRatio);
      this.renderer.setScissorTest(prevScissorTest);
      this.renderer.setSize(prevSize.x, prevSize.y, false);
      this.renderer.setViewport(prevViewport);
      this.renderer.setScissor(prevScissor);
    }
  }

  private updateOrbitDistanceLimits(focalLengthMm: StudioConfig['focalLengthMm']): void {
    const scale = focalLengthMm / 50;
    this.controls.minDistance = 0.22 * scale;
    this.controls.maxDistance = 2.6 * scale;
  }

  private applyQualityTier(tier: QualityTier): void {
    const { shadowMapSize } = QUALITY_SETTINGS[tier];
    this.keyLight.shadow.mapSize.setScalar(shadowMapSize);
    // Real-time shadows: always on for high/standard, always off on the mobile tier.
    const shadowsOn = tier !== 'mobile';
    this.renderer.shadowMap.enabled = shadowsOn;
    this.keyLight.castShadow = shadowsOn;
    this.renderer.transmissionResolutionScale = tier === 'mobile' ? 0.75 : 1;
    this.applyCaseOpacity(this.config.caseOpacity, true);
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
    if (!preset) return;

    // Photographic cyclorama dome with studio spotlight pools
    const nextBackdropTex = createBackdropGradientTexture(
      preset.backdropTopHex,
      preset.backdropMidHex,
      preset.backdropBottomHex,
      preset.backdropSpotHex
    );
    this.backdropTex?.dispose();
    this.backdropTex = nextBackdropTex;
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

  public refreshCaseAppearance(): void {
    if (this.disposed) return;
    if (this.isCapturing) {
      this.caseAppearanceDirty = true;
      return;
    }
    this.applyCurrentCaseAppearance();
    this.markShadowDirty();
    this.invalidate();
  }

  private applyCurrentCaseAppearance(): void {
    this.caseAppearanceDirty = false;
    if (!this.caseMaterials) return;
    reclassifyCaseMaterials(this.caseMaterials.entries, getCaseFixedParts(this.caseDef.id), this.aluGrain);
    this.applyCaseFinish(this.config.caseFinish);
    this.applyCaseOpacity(this.config.caseOpacity, true);
  }

  private applyCaseFinish(finishId: StudioConfig['caseFinish']): void {
    applyCaseFinish(
      this.caseMaterials?.entries ?? [],
      resolveEffectiveCaseFinish(resolveCaseFinish(this.caseDef.id, finishId), this.config.customFinish),
    );
  }

  private applyCaseOpacity(opacity: number, forceShaderUpdate: boolean): void {
    const nextIsXray = opacity < 0.99;
    const crossedThreshold = forceShaderUpdate || nextIsXray !== this.isCurrentlyXray;
    this.isCurrentlyXray = nextIsXray;

    for (const entry of this.caseMaterials?.entries ?? []) {
      if (entry.role === 'glass' && entry.material instanceof THREE.MeshPhysicalMaterial) {
        configureGlass(entry.material, this.config.qualityTier, opacity, this.config.rtLightingEnabled);
        continue;
      }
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
    this.rgbController?.update(0, this.rgbDriveState());
  }

  private rgbDriveState(): RgbDriveState {
    return {
      powerOn: this.config.systemPowerOn,
      rgbEnabled: this.config.rgbEnabled,
      rgb: this.config.rgbConfig,
    };
  }

  private rgbZoneForSocket(socketId: string): RgbZoneId | null {
    if (socketId.includes('fan_')) return 'fans';
    if (socketId.includes('rad') || socketId.includes('cooler')) return 'cooler';
    if (socketId.includes('gpu')) return 'gpu';
    if (socketId.includes('dimm') || socketId.includes('ram')) return 'ram';
    if (socketId.includes('mobo')) return 'case_interior';
    return null;
  }

  private refreshMotionAndLights(): void {
    if (!this.fanAnimator || !this.rgbController) return;
    const fanHosts: FanScanHost[] = [];
    const rgbHosts: RgbHost[] = [];
    for (const [socketId, entry] of this.mountedHardware) {
      const kind = fanHostKindFromSocket(socketId);
      if (kind) fanHosts.push({ object: entry.group, kind, socketId });
      rgbHosts.push({ object: entry.group, zone: this.rgbZoneForSocket(socketId) });
    }
    this.fanAnimator.rescan(fanHosts);
    this.rgbController.sync(rgbHosts);
    this.rgbController.update(0, this.rgbDriveState());
  }

  private installCasePowerAndAccents(caseBox: THREE.Box3): void {
    if (!this.rgbController) return;
    this.fallbackPowerButton?.removeFromParent();
    if (this.fallbackPowerButton) disposeObject3D(this.fallbackPowerButton, this.sharedEngineTextures);
    this.fallbackPowerButton = discoverOrAttachPowerButton(this.caseRoot, caseBox);
    this.powerLedMaterials = collectPowerLedMaterials(this.caseRoot);
    this.rgbController.attachCaseAccents(this.caseRoot, caseBox);
    this.refreshMotionAndLights();
    this.paintPowerLed();
  }

  private paintPowerLed(): void {
    const factor = this.powerLedFactor ?? (this.config.systemPowerOn ? 1 : 0);
    applyPowerLedMaterials(this.powerLedMaterials ?? [], factor, Boolean(this.powerHover));
  }

  private pointerHitsPower(event: PointerEvent): boolean {
    const rect = this.renderer.domElement.getBoundingClientRect();
    if (rect.width <= 0 || rect.height <= 0) return false;
    this.raycaster.setFromCamera(
      new THREE.Vector2(
        ((event.clientX - rect.left) / rect.width) * 2 - 1,
        -((event.clientY - rect.top) / rect.height) * 2 + 1,
      ),
      this.camera,
    );
    const targets: THREE.Object3D[] = [];
    this.caseRoot.traverse((node) => {
      if (node.userData?.isPowerButton || /^case_power_button$/i.test(node.name)) targets.push(node);
    });
    if (targets.length === 0) return false;
    return this.raycaster.intersectObjects(targets, true).some((hit) => objectIsPowerButton(hit.object));
  }

  private onPointerDown = (event: PointerEvent): void => {
    if (event.button !== 0 || this.isCapturing) return;
    if (event.pointerType === 'touch' && !event.isPrimary) {
      this.powerClick?.cancel();
      return;
    }
    this.pointerDownPos = new THREE.Vector2(event.clientX, event.clientY);
    if (this.peers.length) this.press = new THREE.Vector2(event.clientX, event.clientY);
    this.powerClick?.pointerDown(event.clientX, event.clientY);
  };

  private onPointerMove = (event: PointerEvent): void => {
    if (event.pointerType === 'touch' || this.isCapturing || !this.powerClick) return;
    if (this.socketsInteractive()) {
      const socketHit = this.pickSocket(event);
      if (socketHit) {
        if (this.powerHover) {
          this.powerHover = false;
          this.paintPowerLed();
        }
        this.renderer.domElement.style.cursor = 'pointer';
        if (socketHit !== this.hoveredSocketId) {
          this.hoveredSocketId = socketHit;
          this.refreshSocketOverlay();
          this.callbacks.onSocketHover?.(this.getSocketInfo(socketHit));
          this.invalidate();
        }
        return;
      }
      this.clearHoveredSocket();
    }
    const hit = this.pointerHitsPower(event);
    if (hit === this.powerHover) return;
    this.powerHover = hit;
    this.renderer.domElement.style.cursor = hit ? 'pointer' : '';
    this.paintPowerLed();
    this.invalidate();
  };

  private onPointerUp = (event: PointerEvent): void => {
    if (!this.powerClick || this.isCapturing || event.button !== 0) return;
    const press = this.press;
    this.press = undefined;
    if (press && this.peers.length && press.distanceTo(new THREE.Vector2(event.clientX,event.clientY)) < 5) {
      const rect = this.renderer.domElement.getBoundingClientRect();
      this.raycaster.setFromCamera(new THREE.Vector2(
        (event.clientX-rect.left)*2/rect.width-1, 1-(event.clientY-rect.top)*2/rect.height), this.camera);
      const roots = [this, ...this.peers].map(unit => unit.caseRoot);
      let obj: THREE.Object3D | null = this.raycaster.intersectObjects(roots, true)[0]?.object;
      while (obj && obj.parent !== this.scene) obj = obj.parent;
      if (obj?.visible) this.compareFocus?.(roots.indexOf(obj as THREE.Group));
    }
    const down = this.pointerDownPos;
    this.pointerDownPos = null;
    const clicked = Boolean(down && down.distanceTo(new THREE.Vector2(event.clientX, event.clientY)) < 5);
    if (clicked && this.socketsInteractive()) {
      const socketHit = this.pickSocket(event);
      if (socketHit) {
        this.powerClick.cancel();
        this.setSelectedSocket(socketHit);
        this.callbacks.onSocketSelect?.(this.getSocketInfo(socketHit));
        return;
      }
    }
    const toggled = this.powerClick.pointerUp(event.clientX, event.clientY, this.pointerHitsPower(event));
    if (toggled) this.paintPowerLed();
    else if (clicked && this.socketsInteractive() && this.selectedSocketId) {
      this.setSelectedSocket(null);
      this.callbacks.onSocketSelect?.(null);
    }
  };

  private onPointerLeave = (): void => {
    this.powerClick?.cancel();
    this.pointerDownPos = null;
    this.clearHoveredSocket();
    if (!this.powerHover) return;
    this.powerHover = false;
    this.renderer.domElement.style.cursor = '';
    this.paintPowerLed();
    this.invalidate();
  };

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
    const wasExploded = this.currentExplode > 0.01;
    this.currentExplode =
      explodeDiff > 0.0008
        ? this.currentExplode + (targetExplode - this.currentExplode) * lerpRate
        : targetExplode;
    const isExploded = this.currentExplode > 0.01;
    if (isExploded) this.interferenceRoot.visible = false;
    else if (wasExploded) this.recomputeVolumetricInterferences();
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
        if (this.caseDef.id === 'fractal-design-mood') {
          openMoodPanel(node.object.position, panel.group, this.currentSideOpen);
        } else {
          node.object.position.x += panel.dirX * this.caseDef.sidePanelTravelM * this.currentSideOpen;
        }
        node.object.visible =
          !node.userHidden &&
          this.currentSideOpen < 0.96 &&
          (!this.isolatedUuid || this.isolatedUuid === node.object.uuid);
      } else if (panel && !this.isolatedUuid) {
        node.object.visible = !node.userHidden;
      }
    }

    this.layoutSocketAnchors(this.currentExplode);

    const spineStillMoving =
      Math.abs(this.currentSpineDeltaX - this.targetSpineDeltaX) > 0.00002;
    const spineJustSettled = this.spineAnimating && !spineStillMoving;
    this.spineAnimating = spineStillMoving;
    if (spineJustSettled) {
      // Cable routes depend on the final spine offset: rebuild once the slide has finished
      this.rebuildPowerCables();
      this.recomputeHardwareMetrics();
      this.recomputeVolumetricInterferences();
    }

    this.syncCableVisibility();
    this.markShadowDirty();
    if (this.airflow.showArrows || this.airflow.showParticles) {
      this.rebuildAirflow();
    }

    const bottomTravelMm = this.caseDef.fallbackGroupTravelMm?.[3]?.[1] ?? -125;
    const floorDrop = bottomTravelMm * 0.001 * this.currentExplode;
    const ground = this.owner || this.peers?.length ? 0 : this.feetBottomY;
    if (!this.owner) this.roomRoot.position.y = ground + floorDrop;
    this.contactShadowMesh.position.y = ground + 0.0006 + floorDrop;
    const contactMat = this.contactShadowMesh.material as THREE.MeshBasicMaterial;
    this.contactCore.material.opacity = contactMat.opacity = 0.56 * (1 - 0.75 * this.currentExplode);

    return (
      Math.abs(this.currentExplode - targetExplode) > 0.0005 ||
      Math.abs(this.currentSideOpen - targetSideOpen) > 0.0005 ||
      spineStillMoving
    );
  }

  private onDoubleClick = (e: MouseEvent): void => {
    if (this.isCapturing) return;
    if (this.socketsInteractive() && this.pickSocket(e)) return;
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
      .filter((h) => !h.object.userData?._isGlass && !objectIsPowerButton(h.object));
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
    this.frameComparison();
    this.invalidate();
  }

  private animateBuild(dtSec: number) {
    let animating = false;
    if (this.updateExplodeAndPanelOffsets(dtSec)) {
      animating = true;
    }

    if (this.fanAnimator) {
      const fansLive = this.fanAnimator.update(dtSec, this.config.systemPowerOn, this.config.mountOptions);
      if (fansLive) animating = true;
    }
    if (this.rgbController) {
      const lightsLive = this.rgbController.update(dtSec, this.rgbDriveState());
      const { systemPowerOn: powerOn, rgbEnabled, rtLightingEnabled, qualityTier } = this.config;
      const samples = powerOn && rgbEnabled && rtLightingEnabled
        ? this.rgbController.getActiveInteriorRgbColors() : [];
      const fading = this.interiorLighting.sync(samples, { powerOn, rgbEnabled, rtLightingEnabled, qualityTier }, dtSec);
      if (lightsLive || fading) animating = true;
    }
    if (this.powerClick) {
      const target = this.config.systemPowerOn ? 1 : 0;
      const duration = target > this.powerLedFactor ? 0.55 : 0.8;
      const step = dtSec / Math.max(0.05, duration);
      if (this.powerLedFactor < target) this.powerLedFactor = Math.min(target, this.powerLedFactor + step);
      else if (this.powerLedFactor > target) this.powerLedFactor = Math.max(target, this.powerLedFactor - step);
      this.paintPowerLed();
      if (Math.abs(this.powerLedFactor - target) > 0.001) animating = true;
    }

    return animating;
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

    if (this.animateBuild(dtSec)) animating = true;
    for (const peer of this.peers) if (peer.animateBuild(dtSec)) animating = true;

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
      if (this.renderer.shadowMap.needsUpdate) this.fitShadowCamera();
      if (this.socketOverlay?.root.visible) this.socketOverlay.updateBillboards(this.camera.quaternion);
      // Substitute only during rasterization. Picking, snapshots and layout see authored nodes.
      const active = [];
      for (const unit of [this, ...this.peers]) {
        if (!unit.caseRoot.visible || unit.isolatedUuid || unit.isCurrentlyXray) continue;
        for (const entry of unit.caseBatches) {
          const { batch, sources, anchor } = entry;
          if (!sources.every(m => {
            for (let n: THREE.Object3D | null = m; n !== unit.caseRoot; n = n.parent) {
              if (!n?.visible) return false;
            }
            return true;
          })) continue;
          batch.position.subVectors(anchor.object.position, anchor.basePosition);
          unit.caseRoot.add(batch);
          sources.forEach(m => { m.visible = false; });
          active.push(entry);
        }
      }
      try {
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
                this.renderer, this.scene, this.camera, this.airflowParticleSystem
              );
            }
          } finally {
            if (hideContacts) for (const contact of this.dimmContacts) contact.visible = true;
          }
        } else {
          this.renderer.render(this.scene, this.camera);
        }
      } finally {
        for (const { batch, sources } of active) {
          batch.removeFromParent();
          sources.forEach(m => { m.visible = true; });
        }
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

  private disposeContactTextures() {
    this.contactTex.dispose();
    this.contactCore.material.map?.dispose();
    this.contactCore.material.dispose();
  }

  private clearCaseNodes(): void {
    for (const { batch } of this.caseBatches) batch.geometry.dispose();
    this.caseBatches = [];
    this.fallbackPowerButton?.removeFromParent();
    if (this.fallbackPowerButton) disposeObject3D(this.fallbackPowerButton, this.sharedEngineTextures);
    this.fallbackPowerButton = null;
    this.powerLedMaterials = [];
    this.rgbController?.detachAccents();
    const retiredCase = new THREE.Group();
    for (const node of this.caseNodes) retiredCase.add(node.object);
    disposeCaseModel(retiredCase, this.caseMaterials, this.sharedEngineTextures);
    this.caseNodes = [];
    this.caseMaterials = null;
  }

  private disposeBuild() {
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

  }

  public dispose(): void {
    if (this.disposed) return;
    this.disposed = true;
    for (const peer of this.peers.splice(0)) peer.dispose();
    this.clearInterferenceOverlay();
    this.interferenceRoot.removeFromParent();
    this.socketOverlay?.dispose();
    if (this.owner) {
      this.caseRoot.removeFromParent();
      this.contactShadowMesh.removeFromParent();
      this.disposeContactTextures();
      this.contactShadowMesh.geometry.dispose();
      (this.contactShadowMesh.material as THREE.Material).dispose();
      this.disposeBuild();
      return;
    }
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
    this.renderer.domElement.removeEventListener('pointerdown', this.onPointerDown);
    this.renderer.domElement.removeEventListener('pointermove', this.onPointerMove);
    this.renderer.domElement.removeEventListener('pointerup', this.onPointerUp);
    this.renderer.domElement.removeEventListener('pointerleave', this.onPointerLeave);
    this.renderer.domElement.removeEventListener('webglcontextlost', this.onContextLost);
    this.renderer.domElement.removeEventListener('webglcontextrestored', this.onContextRestored);
    this.releaseAirflowCache();
    this.pathtracerModule?.disposeCachedPathTracer(this.renderer);
    this.pathtracerModule = null;
    this.controls.dispose();
    this.disposeBuild();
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

    this.disposeContactTextures();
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

import type { CompareSlot } from './domain/multiCaseCompare';
import { ComparisonCoordinator, type ComparePeerUnit, type ComparisonHost } from './core/comparisonCoordinator';
import { EnvironmentController } from './rendering/environmentController';
import { CavityLighting, cavityEnvironmentFactor } from './rendering/interiorLighting';
import { blurSourceMaterial } from './simulation/fanBlurDisc';
import { PostProcessPipeline, supportsHdrPostProcess } from './rendering/postProcessPipeline';
import { computeDeskCaseOffset, isDeskStudioPreset } from './rendering/studioRooms';
import { AirflowAndMotionController } from './simulation/airflowAndMotionController';
import type { ThermalSimulationConfig, ThermalSimulationSnapshot } from '../experimental/thermal/thermalTypes';
import type { AirflowAnalysis } from './simulation/airflowAnalyzer';
import { PointerInteractionController, type Disposable } from './core/pointerController';
import { RenderLoopController } from './core/renderLoopController';
import { InteractiveManipulationController, type InteractiveControllerHost } from './core/interactiveController';
import { EMPTY_INTERACTIVE_SNAPSHOT, type InteractiveSnapshot } from './domain/interactionTypes';
import { disposeObject3D } from './core/disposeThree';
import {
  applyCaseFinish,
  applyCaseOpacity,
  describeCavity,
  hasTwoToneZones,
  resolveEffectiveCaseFinish,
  supportsTwoTonePaint,
  prepareCaseMaterials,
  reclassifyCaseMaterials,
  type CaseMaterials,
} from './rendering/caseMaterials';
import { normalizeQualityTier, QUALITY_SETTINGS, resolvePostProcessMode, type GpuOsProfile } from './core/gpuProfile';
import * as THREE from 'three';
import type { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import type { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import type { KTX2Loader } from 'three/addons/loaders/KTX2Loader.js';
import {
  CAMERA_PRESETS,
  DEFAULT_BUILD_SELECTION,
  DEFAULT_STUDIO_CONFIG,
  STUDIO_PRESETS,
  focalLengthToVerticalFovDeg,
} from './domain/presets';
import type { AluminumGrainSet, PerforatedMeshTextureSet, PerforatedVariant } from './rendering/pbrTextures';
import { fitShadowCamera } from './rendering/studioLighting';
import type { PowerCableSceneContext } from './assembly/powerCables';
import {
  buildAioTubeGroup,
  buildCableSceneContext,
  buildInternalCables,
  collectHiddenDimmContacts,
  countHardwareTriangles,
  disposeChildren,
  withSettledCaseNodes,
} from './assembly/cableAssembly';
import { buildExternalDeskCables } from './assembly/externalDeskCables';
import type { ChassisSwaps } from './assembly/riserCableBuilder';
import { resolveCableDensity, syncCablePatch } from './domain/cableDensity';
import { sameCableLengths } from './domain/cableLengths';
import { addGroup, createContactShadow, createRoomRoot, createStudioScene } from './core/sceneSetup';
import { objectIsPowerButton } from './simulation/systemPowerAndRgb';
import {
  applyAioTubeFinish,
  createEpdmSleeveTexture,
  isAioCooler,
} from './assembly/aioBuilder';
import { resolvePartFinish } from './domain/partFinishes';
import { getCatalogItem, setRuntimeCatalog } from './domain/hardwareCatalog';
import {
  getCaseDefinition,
  getCaseFinishes,
  getCaseFixedParts,
  getSpineDeltaX,
  resolveCaseFinish,
  type CaseDefinition,
} from './domain/caseRegistry';
import { CATEGORY_SOCKET_PREFIX, type SocketFrame } from './assembly/matingSystem';
import {
  adoptCaseNodes,
  batchCaseNodes,
  contactShadowScales,
  disposeCaseNodes,
  extractCaseSocketFrames,
  fetchCaseGlb,
  getPerforatedTextures,
  measureCaseBounds,
  preloadCaseGlb as preloadCaseGlbBuffer,
  resolveCaseIdForUrl,
  type CaseBatch,
} from './assembly/caseLoader';
import { explodeFloorDrop, poseCaseNodes, stepExplodeState, type ExplodeState } from './simulation/explodeAnimator';
import {
  applyCaseHardwareVisibility,
  applySandboxTransform,
  attachSandboxPreview,
  clearMountedHardware,
  detachSandboxPreview,
  findSandboxSocket,
  glbUrlOf,
  loadPooledHardwareGlb,
  mountAvailable,
  mountPooledGlb,
  mountProcedural,
  planMounts,
  type HardwareMountHost,
} from './assembly/hardwareMounter';
import { captureSnapshotCanvas, captureThumbnail, type SnapshotCaptureContext } from './rendering/snapshotCapture';
import {
  emitSocketAnchorMove,
  getSocketInfos,
  initSocketAnchors,
  layoutSocketAnchors,
  pickSocket,
  projectSocketToScreen,
  refreshSocketOverlay,
  setBoardFrames,
  syncSocketAnchors,
  type SocketAnchorHost,
  type SocketPinHost,
} from './assembly/socketManager';
import type {
  MountMeta,
  MountedHardwareEntry,
  PlannedMount,
  SandboxPreview,
  SocketAnchor,
  TrackedNode,
} from './core/engineInternals';
import { SocketOverlayManager } from './assembly/socketOverlay';
import type {
  AirflowConfig,
  BuildSelection,
  CableDensity,
  CameraAngleId,
  CameraPose,
  CaseId,
  CasePartInfo,
  HardwareCatalogItem,
  MountOptions,
  PartCategory,
  PowerCableResult,
  QualityTier,
  SceneMetrics,
  SnapshotOptions,
  SnapshotProgress,
  SocketId,
  SocketMarkerInfo,
  SpineSlotMode,
  StudioConfig,
} from './domain/types';

export { blenderMmToThree } from './core/geometryUtils';

export interface StudioEngineCallbacks {
  onLoaded?: (parts: CasePartInfo[], metrics: SceneMetrics) => void;
  onHardwareLoadingChange?: (loadingCount: number) => void;
  /** Parts that could not be mounted because no socket accepts their `mountInterface` (empty = all mounted) */
  onMountWarnings?: (warnings: string[]) => void;
  onPowerReport?: (report: PowerCableResult[] | null) => void;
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
  onThermalSnapshot?: (snapshot: ThermalSimulationSnapshot | null) => void;
  /** Airflow analysis recomputed (fan topology / selection changed). */
  onAirflowAnalysis?: (analysis: AirflowAnalysis) => void;
  /** Screen-space anchor update for the active / hovered socket pin during camera orbit or layout shifts. */
  onSocketAnchorMove?: (positions: {
    selected?: { x: number; y: number } | null;
    hovered?: { x: number; y: number } | null;
  }) => void;
  /** Direct-manipulation state (hover / selection / drag / detached panels) changed. */
  onInteractiveStateChange?: (snapshot: InteractiveSnapshot) => void;
  /** A direct-manipulation gesture committed mount options (rail offset, snap, rotation). */
  onInteractiveMountOptionsPatch?: (patch: Partial<MountOptions>) => void;
}

export { boardLocalExplodeDelta } from './assembly/socketManager';
export { contactShadowScales } from './assembly/caseLoader';

/** Pause after the last fan-rail change before cables are routed again. */
const CABLE_SETTLE_MS = 160;

/** Maps comparison units back to the engine that owns them (peers & primary). */
const engineOfUnit = new WeakMap<ComparePeerUnit, StudioEngine>();

export class StudioEngine {
  /** Kick off high-priority case GLB fetch before WebGL/PMREM init so network overlaps GPU setup. */
  public static preloadCaseGlb(glbUrl: string): void {
    preloadCaseGlbBuffer(glbUrl);
  }

  private container: HTMLElement;
  private callbacks: StudioEngineCallbacks;
  private config: StudioConfig;
  private selection: BuildSelection = { ...DEFAULT_BUILD_SELECTION };
  private pathtracerModule: typeof import('./rendering/pathtracerSnapshot') | null = null;
  private gpuProfile: GpuOsProfile;

  private renderer: THREE.WebGLRenderer;
  private scene: THREE.Scene;
  private camera: THREE.PerspectiveCamera;
  private controls: OrbitControls;

  private gltfLoader: GLTFLoader;
  private ktx2Loader: KTX2Loader;
  private pmremGenerator: THREE.PMREMGenerator;
  private aluGrain: AluminumGrainSet;
  private sharedEngineTextures: Set<THREE.Texture>;

  private backdropDome: THREE.Mesh;
  private backdropMat: THREE.MeshBasicMaterial;

  private contactCore: THREE.Mesh<THREE.PlaneGeometry, THREE.MeshBasicMaterial>;
  private caseBatches: CaseBatch[] = [];
  private contactTex: THREE.CanvasTexture;

  private roomRoot: THREE.Group;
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
  /** AC cord and display cable behind the PC; lives in the room so it hides and moves with the desk. */
  private externalCableRoot?: THREE.Group;
  private externalCableKey = '';
  /** Riser meshes modelled into the chassis, hidden or trimmed while the routed one is shown. */
  private riserSwaps: ChassisSwaps = new Map();
  /** Authored geometry of the meshes currently trimmed. */
  private readonly untrimmed = new Map<THREE.Mesh, THREE.BufferGeometry>();
  private cableRebuildTimer: ReturnType<typeof setTimeout> | null = null;
  /** Parts still streaming in. Riser and leads wait for the last one; only the main power leads follow along. */
  private hardwarePending = 0;
  private aioTubesDirty = false;
  private epdmSleeveTex: THREE.CanvasTexture | null = null;
  private sandboxPreview: SandboxPreview | null = null;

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
  private mountMeta = new Map<SocketId, MountMeta>();
  private socketOverlay = new SocketOverlayManager();
  private socketMarkersVisible = false;
  private hoveredSocketId: SocketId | null = null;
  private selectedSocketId: SocketId | null = null;
  private mountedHardware = new Map<SocketId, MountedHardwareEntry>();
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
  /** Held by an in-flight direct-manipulation drag; kept apart from the capture lock. */
  private interactiveControlsLocked = false;
  private disposed = false;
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
  private readonly disposables: Disposable[] = [];
  private pointerController?: PointerInteractionController;
  private renderLoop?: RenderLoopController;
  private postProcess: PostProcessPipeline | null = null;
  /** Unsupported or failed on this context. Retried after a quality change or a context restore. */
  private postProcessDisabled = false;
  private cavityLighting?: CavityLighting;
  private cavityShell = { perforated: false, glazed: false };
  private cavityDirty = true;
  private comparison?: ComparisonCoordinator;
  private envController?: EnvironmentController;
  private motionController?: AirflowAndMotionController;
  private compareUnit?: ComparePeerUnit;
  private interactiveController?: InteractiveManipulationController;

  constructor(
    container: HTMLElement,
    initialConfig: Partial<StudioConfig> = {},
    callbacks: StudioEngineCallbacks = {},
    private readonly owner?: StudioEngine
  ) {
    this.container = container;
    this.callbacks = callbacks;
    this.config = { ...DEFAULT_STUDIO_CONFIG, ...initialConfig };
    this.config.qualityTier = normalizeQualityTier(this.config.qualityTier ?? DEFAULT_STUDIO_CONFIG.qualityTier);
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
      const res = createStudioScene(container, this.config, initialConfig?.qualityTier === undefined);
      this.renderer = res.renderer;
      this.gpuProfile = res.gpuProfile;
      this.aluGrain = res.aluGrain;
      this.sharedEngineTextures = res.sharedEngineTextures;
      this.ktx2Loader = res.ktx2Loader;
      this.gltfLoader = res.gltfLoader;
      this.pmremGenerator = res.pmremGenerator;
      this.scene = res.scene;
      this.backdropMat = res.backdropMat;
      this.backdropDome = res.backdropDome;
      this.camera = res.camera;
      this.controls = res.controls;
      this.hemiLight = res.hemiLight;
      this.keyLight = res.keyLight;
      this.fillLight = res.fillLight;
      this.rimLight = res.rimLight;

      this.renderLoop = this.createRenderLoop();
      this.disposables.push(this.renderLoop);

      this.updateOrbitDistanceLimits(this.config.focalLengthMm);
      this.controls.addEventListener('change', () => {
        this.renderLoop?.markViewChanged();
        this.renderLoop?.markControlsMoving();
        this.emitSocketAnchorMove();
        this.invalidate();
      });
      this.controls.addEventListener('start', () => {
        this.renderLoop?.cancelCameraLerp();
        this.invalidate();
      });

      // Apply quality tier AFTER lights exist
      this.applyQualityTier(this.config.qualityTier);

      this.roomRoot = createRoomRoot(this.feetBottomY);
      this.scene.add(this.roomRoot);
    }

    // Contact shadow grounding plane
    ({ contactTex: this.contactTex, contactShadowMesh: this.contactShadowMesh, contactCore: this.contactCore } =
      createContactShadow(this.feetBottomY));
    this.scene.add(this.contactShadowMesh);

    // Scene hierarchy
    this.caseRoot = addGroup(this.scene, 'case_root');
    if (!this.owner) {
      this.socketOverlay.root.visible = false;
      this.scene.add(this.socketOverlay.root);
    }
    this.socketRoot = addGroup(this.caseRoot, 'socket_root');
    this.cableRoot = addGroup(this.caseRoot, 'cable_root');
    this.aioTubeRoot = addGroup(this.caseRoot, 'aio_tube_root');
    if (!this.owner) this.externalCableRoot = addGroup(this.roomRoot, 'external_cable_root');
    this.initSubsystems();

    if (this.owner) {
      this.resizeObserver = this.owner.resizeObserver;
      this.intersectionObserver = this.owner.intersectionObserver;
      return;
    }

    // Listeners
    this.renderer.domElement.addEventListener('dblclick', this.onDoubleClick);
    this.pointerController = this.createPointerController();
    this.pointerController.attach();
    this.disposables.push(this.pointerController);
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
      this.syncRoomPosition();
      this.envController?.applyPreset(this.config.preset);
      this.setCameraAngle('hero', false);
    this.initSockets(new Map());
    this.setBuildSelection(this.selection);
  }

  /**
   * Creates the subsystem controllers. Peers get only motion/airflow; the owning engine also
   * coordinates comparisons and the studio environment. Requires caseRoot (and for owners the
   * scene/lights/roomRoot) to exist.
   */
  private initSubsystems(motionDeps?: ConstructorParameters<typeof AirflowAndMotionController>[1]): void {
    this.motionController = new AirflowAndMotionController(this.createMotionHost(), motionDeps);
    this.disposables.push(this.motionController);
    if (this.owner) return;
    this.comparison = new ComparisonCoordinator(this.createComparisonHost());
    this.disposables.push(this.comparison);
    this.envController = new EnvironmentController(this.createEnvironmentHost());
    this.disposables.push(this.envController);
    this.interactiveController = new InteractiveManipulationController(this.createInteractiveHost());
    // Headless fixtures may build the engine without a scene; the overlay is then simply detached.
    this.scene?.add(this.interactiveController.overlay.root);
    this.disposables.push(this.interactiveController);
  }

  private createInteractiveHost(): InteractiveControllerHost {
    let detachedCount = 0;
    const e = this;
    return {
      // Headless fixtures run without a renderer; the controller treats a missing canvas as "no cursor".
      get domElement() { return e.renderer?.domElement; },
      get camera() { return e.camera; },
      get raycaster() { return e.raycaster; },
      get socketRoot() { return e.socketRoot; },
      getCaseDef: () => e.caseDef,
      getCaseNodes: () => e.caseNodes,
      getShellBounds: () => e.shellBounds,
      getCaseOpacity: () => e.config.caseOpacity,
      getSockets: () => e.sockets,
      getMountedHardware: () => e.mountedHardware,
      getMountMeta: () => e.mountMeta,
      getMountOptions: () => e.config.mountOptions,
      getPartFinishes: () => e.config.partFinishes,
      getSelection: () => e.selection,
      isInteractiveAllowed: () => !e.isCapturing && !e.comparison?.hasPeers() && !e.sandboxPreview,
      isSidePanelOpen: () => e.currentSideOpen > 0.01 || e.config.sidePanelOpen,
      setControlsEnabled: (enabled) => {
        e.interactiveControlsLocked = !enabled;
        e.syncControlsEnabled();
      },
      commitMountOptions: (patch) => {
        e.updateConfig({ mountOptions: { ...e.config.mountOptions, ...patch } });
        e.callbacks.onInteractiveMountOptionsPatch?.(patch);
      },
      markLayoutDirty: () => { e.layoutDirty = true; },
      onStateChange: (snapshot) => {
        if (snapshot.detachedPanels.length !== detachedCount) {
          detachedCount = snapshot.detachedPanels.length;
          e.motionController?.refreshThermalGeometry();
        }
        e.callbacks.onInteractiveStateChange?.(snapshot);
      },
      invalidate: () => e.invalidate(),
    };
  }

  /** OrbitControls run only when neither a capture nor a manipulation drag holds them. */
  private syncControlsEnabled(): void {
    if (this.controls) this.controls.enabled = !this.isCapturing && !this.interactiveControlsLocked;
  }

  private createMotionHost(): ConstructorParameters<typeof AirflowAndMotionController>[0] {
    const e = this;
    return {
      get caseRoot() { return e.caseRoot; },
      get hardwareRoot() { return e.socketRoot; },
      get sockets() { return e.sockets; },
      get mountedHardware() { return e.mountedHardware; },
      get mountMeta() { return e.mountMeta; },
      get sharedEngineTextures() { return e.sharedEngineTextures; },
      getCaseId: () => e.caseDef.id,
      getCaseDef: () => e.caseDef,
      getCaseMaterials: () => e.caseMaterials,
      getShellBounds: () => e.shellBounds,
      getConfig: () => e.config,
      getSelection: () => e.selection,
      getGpuProfile: () => e.gpuProfile,
      isPowerHovered: () => e.pointerController?.isPowerHovered() ?? false,
      onPowerToggle: (next) => {
        e.config = { ...e.config, systemPowerOn: next };
        e.callbacks.onPowerToggle?.(next);
        e.invalidate();
      },
      onThermalSnapshot: (snapshot) => e.callbacks.onThermalSnapshot?.(snapshot),
      getDetachedPanelCount: () => e.interactiveController?.getSnapshot().detachedPanels.length ?? 0,
      onAirflowAnalysis: (analysis) => e.callbacks.onAirflowAnalysis?.(analysis),
      releaseAirflowCache: () => e.renderLoop?.releaseAirflowCache(),
      invalidate: () => e.invalidate(),
      getSpineDeltaX: () => e.currentSpineDeltaX,
      onAirflowVisibilityChange: (showAny, particlesToggled) => {
        if (showAny) e.camera.layers.enable(1);
        else e.camera.layers.disable(1);
        if (particlesToggled) e.syncEffectivePixelRatio();
      },
      setRoomAccentLightsEnabled: (enabled) => e.envController?.getActiveRoom()?.setAccentLightsEnabled(enabled),
    };
  }

  private createComparisonHost(): ComparisonHost {
    const e = this;
    return {
      get primary() { return e.asCompareUnit(); },
      get roomRoot() { return e.roomRoot; },
      get camera() { return e.camera; },
      get controls() { return e.controls; },
      getFeetBottomY: () => e.feetBottomY,
      createPeer: (config, onChanged) => new StudioEngine(e.container, config, {
        onMountWarnings: onChanged, onLoaded: onChanged, onError: e.callbacks.onError,
      }, e).asCompareUnit(),
      clearSocketInteraction: () => {
        e.hoveredSocketId = null;
        e.selectedSocketId = null;
      },
      refreshSocketOverlay: () => e.refreshSocketOverlay(),
      syncRoomLayout: () => {
        e.envController?.setDeskPeripheralsVisible(!e.comparison?.hasPeers());
        e.syncRoomPosition();
        e.envController?.updateForCamera(e.camera.position);
      },
      markLayoutDirty: () => { e.layoutDirty = true; },
      cancelCameraLerp: () => { e.renderLoop?.cancelCameraLerp(); },
      updateOrbitDistanceLimits: (focal) => e.updateOrbitDistanceLimits(focal),
      setCameraAngle: (angle, animate) => e.setCameraAngle(angle, animate),
      markShadowDirty: () => e.markShadowDirty(),
      invalidate: () => e.invalidate(),
    };
  }

  private createEnvironmentHost(): ConstructorParameters<typeof EnvironmentController>[0] {
    const e = this;
    return {
      get renderer() { return e.renderer; },
      get scene() { return e.scene; },
      get roomRoot() { return e.roomRoot; },
      get backdropMat() { return e.backdropMat; },
      get pmremGenerator() { return e.pmremGenerator; },
      get hemiLight() { return e.hemiLight; },
      get keyLight() { return e.keyLight; },
      get fillLight() { return e.fillLight; },
      get rimLight() { return e.rimLight; },
      get contactShadowMesh() { return e.contactShadowMesh; },
      get contactCore() { return e.contactCore; },
      get sharedEngineTextures() { return e.sharedEngineTextures; },
      get gltfLoader() { return e.gltfLoader; },
      getConfig: () => e.config,
      getCameraPosition: () => e.camera.position,
      isDisposed: () => e.disposed,
      isCapturing: () => e.isCapturing,
      isComparing: () => e.comparison?.hasPeers() ?? false,
      markShadowDirty: () => e.markShadowDirty(),
      invalidate: () => e.invalidate(),
    };
  }

  /** Live comparison-unit view of this engine (memoized; reads fields lazily). */
  private asCompareUnit(): ComparePeerUnit {
    if (this.compareUnit) return this.compareUnit;
    const e = this;
    const unit: ComparePeerUnit = {
      get caseRoot() { return e.caseRoot; },
      get contactShadowMesh() { return e.contactShadowMesh; },
      get shellBounds() { return e.shellBounds; },
      get config() { return e.config; },
      set config(config) { e.config = config; },
      get requestedCaseId() { return e.requestedCaseId; },
      get selection() { return e.selection; },
      set selection(selection) { e.selection = selection; },
      getMountWarnings: () => e.getMountWarnings(),
      loadCaseById: (caseId) => e.loadCaseById(caseId),
      updateConfig: (patch) => e.updateConfig(patch),
      setBuildSelection: (selection) => e.setBuildSelection(selection),
      animateBuild: (dtSec) => e.animateBuild(dtSec),
      dispose: () => e.dispose(),
    };
    engineOfUnit.set(unit, this);
    return (this.compareUnit = unit);
  }

  /** This engine plus any comparison peers (real engines only). */
  private compareEngines(): StudioEngine[] {
    const units = this.comparison?.getAllUnits();
    if (!units) return [this];
    return units.map((u) => engineOfUnit.get(u)).filter((x): x is StudioEngine => !!x);
  }

  /** Lazily (re)built for the current tier; null keeps the direct single-pass render. */
  private getPostProcess(): PostProcessPipeline | null {
    const mode = resolvePostProcessMode(this.config.qualityTier, this.gpuProfile);
    if (this.postProcess && this.postProcess.mode !== mode) this.releasePostProcess();
    if (mode === 'off' || this.postProcessDisabled) return null;
    if (this.postProcess) return this.postProcess;
    try {
      if (supportsHdrPostProcess(this.renderer)) {
        this.postProcess = new PostProcessPipeline(this.renderer, this.scene, this.camera, mode);
      } else {
        this.postProcessDisabled = true;
      }
    } catch (err) {
      this.failPostProcess(err);
    }
    return this.postProcess;
  }

  private failPostProcess(err: unknown): void {
    console.warn('Post-processing failed; rendering directly instead:', err);
    this.postProcessDisabled = true;
    this.releasePostProcess();
  }

  private releasePostProcess(): void {
    this.postProcess?.dispose();
    this.postProcess = null;
  }

  private createRenderLoop(): RenderLoopController {
    return new RenderLoopController({
      renderer: this.renderer,
      scene: this.scene,
      camera: this.camera,
      controls: this.controls,
      isDisposed: () => this.disposed,
      isCapturing: () => this.isCapturing,
      isVisibleInViewport: () => this.isVisibleInViewport,
      getAirflowMaxFps: () => this.gpuProfile.airflowMaxFps,
      getAirflowParticleSystem: () => this.motionController?.getAirflowParticleSystem() ?? null,
      isAirflowParticlesEnabled: () => this.motionController?.getAirflowConfig().showParticles ?? false,
      getAirflowFanRpm: () => this.motionController?.getAirflowConfig().fanRpm ?? 1200,
      getCurrentExplode: () => this.currentExplode,
      getDimmContacts: () => this.dimmContacts,
      getBatchUnits: () =>
        this.compareEngines().map((u) => ({
          caseRoot: u.caseRoot,
          isolatedUuid: u.isolatedUuid,
          isCurrentlyXray: u.isCurrentlyXray,
          caseBatches: u.caseBatches,
          hasCustomPanelMotion: u.interactiveController?.hasCustomPanelMotion() ?? false,
        })),
      animateBuilds: (dtSec) => {
        let animating = false;
        for (const unit of this.comparison?.getAllUnits() ?? [this.asCompareUnit()]) {
          if (unit.animateBuild(dtSec)) animating = true;
        }
        return animating;
      },
      isRotorOnlyMotion: () => this.compareEngines().every((unit) => !unit.layoutMotion),
      updateRotorMatrices: () => {
        for (const unit of this.compareEngines()) unit.motionController?.updateMovingMatrices();
      },
      updateActiveRoom: () => this.envController?.updateForCamera(this.camera.position),
      fitShadowCamera: () => this.fitShadowCamera(),
      updateSocketBillboards: () => {
        if (this.socketOverlay?.root.visible) this.socketOverlay.updateBillboards(this.camera.quaternion);
        this.interactiveController?.updateBillboards(this.camera.quaternion);
      },
      getPostProcess: () => this.getPostProcess(),
      onPostProcessFailure: (err) => this.failPostProcess(err),
      getOverlayRoots: () => [
        ...this.compareEngines().flatMap((unit) => [
          unit.motionController?.getThermalOverlayRoot(), unit.motionController?.getAirflowRoot(),
        ]),
        this.socketOverlay?.root,
        this.interactiveController?.overlay.root,
      ].filter((root): root is NonNullable<typeof root> => !!root),
      onFpsSample: (fps) => {
        this.metrics.fps = fps;
        this.callbacks.onMetricsUpdate?.({ ...this.metrics });
      },
    });
  }

  private createPointerController(): PointerInteractionController {
    return new PointerInteractionController({
      domElement: this.renderer.domElement,
      camera: this.camera,
      scene: this.scene,
      raycaster: this.raycaster,
      isCapturing: () => this.isCapturing,
      getCaseRoot: () => this.caseRoot,
      getCompareRoots: () => this.comparison?.getCompareRoots() ?? [],
      getPowerClick: () => this.motionController?.getPowerClick() ?? null,
      paintPowerLed: (hover) => this.motionController?.applyPowerLed(hover),
      socketsInteractive: () => this.socketsInteractive(),
      pickSocket: (event) => this.pickSocket(event),
      getHoveredSocketId: () => this.hoveredSocketId,
      setHoveredSocket: (id) => {
        this.hoveredSocketId = id;
        this.refreshSocketOverlay();
        this.callbacks.onSocketHover?.(id ? this.getSocketInfo(id) : null);
      },
      clearHoveredSocket: () => this.clearHoveredSocket(),
      getSelectedSocketId: () => this.selectedSocketId,
      selectSocket: (id) => {
        this.setSelectedSocket(id);
        this.callbacks.onSocketSelect?.(id ? this.getSocketInfo(id) : null);
      },
      onCompareFocus: (index) => this.comparison?.focusSlot(index),
      invalidate: () => this.invalidate(),
      getInteractive: () => this.interactiveController ?? null,
    });
  }

  public getRenderStats() {
    const { render, memory } = this.renderer.info;
    return { calls: render.calls, triangles: render.triangles, geometries: memory.geometries, textures: memory.textures };
  }

  public getSceneMetrics(): SceneMetrics & { drawCalls: number } {
    return { ...this.metrics, drawCalls: this.getRenderStats().calls };
  }

  private shellBounds = new THREE.Box3();

  public compareWarnings(index: number): readonly string[] | undefined {
    return this.comparison?.compareWarnings(index);
  }

  public syncComparison(slots: CompareSlot[], focus: (index: number) => void, changed: () => void): void {
    // Direct manipulation is single-case only: leave it before peers appear.
    if (slots.length > 1) {
      this.interactiveController?.resetAllImmediate();
      this.interactiveController?.setEnabled(false);
    }
    this.comparison?.syncComparison(slots, focus, changed);
  }

  public invalidate(): void {
    if (this.owner) return this.owner.invalidate();
    if (this.disposed || this.isCapturing) return;
    this.renderLoop?.invalidate();
  }

  private communityCaseUrls = new Map<CaseId, string>();
  private requestedCaseId?: CaseId;
  /** Last case id whose load completed; failed loads roll `requestedCaseId` back to it. */
  private loadedCaseId?: CaseId;

  public setCommunityCases(cases: ReadonlyArray<{ id: CaseId; glbUrl?: string | null }>): void {
    const current = this.requestedCaseId;
    const previous = current && this.communityCaseUrls.get(current);
    this.communityCaseUrls.clear();
    for (const item of cases) {
      if (item.glbUrl?.startsWith('/api/studio/assets/community/') ||
          item.glbUrl?.startsWith('https://models.sffwiki.org/community/')) {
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

  /** The case being loaded, or the loaded one; `getCaseId` lags behind it while a load is in flight. */
  public getRequestedCaseId(): CaseId {
    return this.requestedCaseId ?? this.caseDef.id;
  }

  private getPerfTextures(variant: PerforatedVariant): PerforatedMeshTextureSet {
    return getPerforatedTextures(this.perfTextureCache, this.sharedEngineTextures, variant);
  }

  public async loadCase(glbUrl: string, caseId?: CaseId): Promise<void> {
    const startMs = performance.now();
    const loadVersion = ++this.caseLoadVersion;
    const resolvedId = resolveCaseIdForUrl(glbUrl, caseId, this.config.caseId);
    try {
      const buffer = await fetchCaseGlb(glbUrl);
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
      this.loadedCaseId = undefined;

      const caseFrames = extractCaseSocketFrames(gltf.scene, resolvedId);
      const { nodes, triCount, meshCount, caseDef } = adoptCaseNodes(gltf.scene, this.caseDef, this.caseRoot);
      this.caseDef = caseDef;
      this.caseNodes.push(...nodes);

      this.caseMaterials = prepareCaseMaterials(
        this.caseNodes,
        resolvedId,
        (variant) => this.getPerfTextures(variant),
        this.sharedEngineTextures,
        this.config.qualityTier
      );

      this.caseRoot.position.set(0,0,0);
      this.caseRoot.updateMatrixWorld(true);
      const caseBox = measureCaseBounds(this.caseNodes);
      if (!caseBox.isEmpty()) {
        const { x, z } = caseBox.getSize(new THREE.Vector3());
        const scales = contactShadowScales(x, z);
        this.contactShadowMesh.scale.set(...scales.soft);
        this.contactCore.scale.set(...scales.core).divide(this.contactShadowMesh.scale);
        caseBox.getCenter(this.contactShadowMesh.position);
        this.feetBottomY = caseBox.min.y;
        this.contactShadowMesh.position.y = this.feetBottomY + 0.0006;
      }

      this.shellBounds.copy(caseBox);
      if (!this.owner) {
        this.syncRoomPosition();
        this.envController?.updateForCamera(this.camera.position);
      }
      this.initSockets(caseFrames);
      this.layoutDirty = true;
      this.setBuildSelection(this.selection);

      this.applyCurrentCaseAppearance();
      this.motionController?.installCasePowerAndAccents(caseBox);
      this.caseBatches.push(...batchCaseNodes(this.caseRoot, this.caseNodes));
      this.caseRoot.visible = this.contactShadowMesh.visible = true;
      const coordinator = (this.owner ?? this).comparison;
      coordinator?.positionComparison();
      coordinator?.frameComparison();

      this.metrics = {
        ...this.metrics,
        caseTriangles: Math.round(triCount),
        caseMeshes: meshCount,
        totalTriangles: Math.round(triCount) + this.metrics.hardwareTriangles,
        loadTimeMs: Math.round(performance.now() - startMs),
        glbBytes: buffer.byteLength,
      };

      this.interactiveController?.onCaseChanged();
      this.refreshSocketOverlay();
      this.invalidate();
      this.loadedCaseId = resolvedId;
      if (!this.owner) {
        this.envController?.scheduleWarmOtherPresets();
      }
      this.callbacks.onLoaded?.(this.getCaseParts(), { ...this.metrics });
    } catch (err) {
      if (this.disposed || loadVersion !== this.caseLoadVersion) return;
      // Let the next syncComparison/config patch retry this case instead of treating it as loaded.
      this.requestedCaseId = this.loadedCaseId;
      if (this.loadedCaseId !== undefined && this.loadedCaseId !== null) {
        // Previous case is still in caseRoot; never leave it hidden after a failed switch.
        this.caseRoot.visible = true;
        this.contactShadowMesh.visible = true;
        this.invalidate();
      }
      const error = err instanceof Error ? err : new Error(String(err));
      this.callbacks.onError?.(error);
      throw error;
    }
  }

  private initSockets(caseFrames: ReadonlyMap<string, SocketFrame>): void {
    this.clearSandboxPreview();
    this.clearMountedHardware();
    initSocketAnchors(this.anchorHost, caseFrames);
  }


  private setBoardFrames(board: THREE.Object3D | null): void {
    setBoardFrames(this.anchorHost, board);
  }

  private syncSocketAnchors(): void {
    syncSocketAnchors(this.anchorHost);
  }

  private layoutSocketAnchors(explode: number): void {
    layoutSocketAnchors(this.anchorHost, explode);
    // Exactly once per layout pass: rail / pull-out offsets ride on top of the freshly laid-out anchors.
    this.interactiveController?.applyAnchorOffsets();
  }

  /** Live view of the socket anchor state (reads fields lazily so partially built engines still work). */
  private get anchorHost(): SocketAnchorHost {
    const e = this;
    return {
      get sockets() { return e.sockets; },
      get socketRoot() { return e.socketRoot; },
      get caseNodes() { return e.caseNodes; },
      get mountOptions() { return e.config.mountOptions; },
      get currentSpineDeltaX() { return e.currentSpineDeltaX; },
      get caseSocketFrames() { return e.caseSocketFrames; },
      set caseSocketFrames(frames) { e.caseSocketFrames = frames; },
      get boardSocketFrames() { return e.boardSocketFrames; },
      set boardSocketFrames(frames) { e.boardSocketFrames = frames; },
      get layoutDirty() { return e.layoutDirty; },
      set layoutDirty(dirty) { e.layoutDirty = dirty; },
      get mountMeta() { return e.mountMeta; },
      get mountedHardware() { return e.mountedHardware; },
      refreshSocketOverlay: () => e.refreshSocketOverlay(),
    };
  }

  private loadPooledHardwareGlb(
    item: HardwareCatalogItem,
    opts?: { urlOverride?: string; isAioRadiator?: boolean }
  ): Promise<THREE.Group> {
    const e = this;
    return loadPooledHardwareGlb({
      get gltfLoader() { return e.gltfLoader; },
      get glbHardwarePool() { return e.glbHardwarePool; },
      get glbLoadingPromises() { return e.glbLoadingPromises; },
      get aluGrain() { return e.aluGrain; },
      get sharedEngineTextures() { return e.sharedEngineTextures; },
      get disposed() { return e.disposed; },
    }, item, opts);
  }


  private planMounts(selection: BuildSelection): { mounts: PlannedMount[]; warnings: string[] } {
    return planMounts(selection, this.sockets, this.caseSocketFrames, this.config.mountOptions, this.caseDef.name);
  }

  private updateMountWarnings(warnings: string[]): void {
    const changed = warnings.length !== this.mountWarnings.length || warnings.some((w, i) => w !== this.mountWarnings[i]);
    this.mountWarnings = warnings;
    if (changed) this.callbacks.onMountWarnings?.([...warnings]);
  }

  public getMountWarnings(): readonly string[] {
    return this.mountWarnings;
  }


  private mountProcedural(mount: PlannedMount): void {
    mountProcedural(this.mountHost, mount);
  }

  private mountPooledGlb(mount: PlannedMount, pooled: THREE.Group): void {
    this.releaseCavityLighting();
    mountPooledGlb(this.mountHost, mount, pooled);
  }

  /** Live view of the mounting state (reads fields lazily so partially built engines still work). */
  private get mountHost(): HardwareMountHost {
    const e = this;
    return {
      get sockets() { return e.sockets; },
      get mountedHardware() { return e.mountedHardware; },
      get mountMeta() { return e.mountMeta; },
      get glbHardwarePool() { return e.glbHardwarePool; },
      get boardSocketFrames() { return e.boardSocketFrames; },
      get mountOptions() { return e.config.mountOptions; },
      get rgbEnabled() { return e.config.rgbEnabled; },
      get partFinishes() { return e.config.partFinishes; },
      get fanTopItem() { return getCatalogItem(e.selection.fan_top); },
      get sharedEngineTextures() { return e.sharedEngineTextures; },
      get sandboxPreview() { return e.sandboxPreview; },
      get layoutDirty() { return e.layoutDirty; },
      set layoutDirty(dirty) { e.layoutDirty = dirty; },
      setBoardFrames: (board) => e.setBoardFrames(board),
      syncSocketAnchors: () => e.syncSocketAnchors(),
    };
  }


  /** Offset-only fast path: anchors slide along their rails, mounted parts ride along without a remount. */
  private relayoutFanRailOffsets(): void {
    this.layoutSocketAnchors(this.currentExplode);
    this.refreshSocketOverlay();
    this.interactiveController?.onMountOptionsChanged();
    this.motionController?.refreshThermalGeometry();
    this.markShadowDirty();
    const airflow = this.motionController?.getAirflowConfig();
    if (airflow && (airflow.showArrows || airflow.showParticles)) this.rebuildAirflow();
    this.scheduleCableRebuild();
    this.invalidate();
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
    this.motionController?.setFanDirections(options.fanTopDirection, options.fanRearDirection, false);
    this.renderLoop?.releaseAirflowCache();
    applyCaseHardwareVisibility(this.caseDef, this.caseRoot, this.caseNodes, mounts, selection, options);
    const toFetch = mountAvailable(this.mountHost, mounts, this.glbFailedIds);

    this.hardwarePending = toFetch.length;
    this.applyRgbToggle(this.config.rgbEnabled);
    this.refreshMotionAndLights();
    this.rebuildPowerCables();
    this.recomputeHardwareMetrics();
    this.rebuildAirflow();
    this.refreshSocketOverlay();
    this.motionController?.refreshThermalGeometry();
    this.interactiveController?.onSelectionChanged();
    this.invalidate();

    if (toFetch.length === 0) {
      this.callbacks.onHardwareLoadingChange?.(0);
      return;
    }

    let remaining = toFetch.length;
    let finished = false;
    this.callbacks.onHardwareLoadingChange?.(remaining);

    for (const mount of toFetch) {
      const url = glbUrlOf(mount);
      const adapter = mount.adapter;
      // Counted off once per mount and before its cables are rebuilt, so the last one builds the full set right away.
      let left: number | undefined;
      const settle = () => {
        if (left !== undefined) return left;
        left = remaining = Math.max(0, remaining - 1);
        this.hardwarePending = remaining;
        return left;
      };
      void Promise.all([
        url ? this.loadPooledHardwareGlb(mount.item, { urlOverride: url, isAioRadiator: mount.isAioRadiator }) : null,
        adapter ? this.loadPooledHardwareGlb({ ...mount.item, id: adapter.mountInterface }, { urlOverride: adapter.glbUrl }) : null,
      ])
        .then(([group]) => {
          if (this.disposed || this.selectionVersion !== version) return;
          this.motionController?.releaseFanBlur();
          if (group) this.mountPooledGlb(mount, group);
          else this.mountProcedural(mount);
          settle();
          this.applyRgbToggle(this.config.rgbEnabled);
          this.refreshMotionAndLights();
          this.rebuildPowerCables();
          this.recomputeHardwareMetrics();
          this.refreshSocketOverlay();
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
          settle();
          this.applyRgbToggle(this.config.rgbEnabled);
          this.refreshMotionAndLights();
          this.rebuildPowerCables();
          this.recomputeHardwareMetrics();
          this.refreshSocketOverlay();
          this.invalidate();
          const error = err instanceof Error ? err : new Error(String(err));
          this.callbacks.onError?.(error);
        })
        .finally(() => {
          if (this.disposed || this.selectionVersion !== version) return;
          // Async mount finished (GLB, procedural fallback, or adapter failure): re-sync manipulation state.
          this.interactiveController?.onSelectionChanged();
          const pending = settle();
          if (!remaining && !finished) {
            finished = true;
            this.motionController?.refreshThermalGeometry();
            if (this.cableRoot.userData.preview) {
              this.rebuildPowerCables();
              this.recomputeHardwareMetrics();
            }
          }
          this.callbacks.onHardwareLoadingChange?.(pending);
        });
    }
  }

  /** Replaces the part catalog (backend/DB items) and re-mounts the current (or reconciled) selection. null restores the fallback. */
  public setCatalog(items: HardwareCatalogItem[] | null, nextSelection?: BuildSelection): void {
    setRuntimeCatalog(items);
    this.glbFailedIds.clear();
    // Catalog specs may change under the same part IDs; force airflow analysis to republish.
    this.motionController?.invalidateAnalysis();
    this.setBuildSelection(nextSelection ?? this.selection);
  }

  public getKtx2Loader(): KTX2Loader {
    return this.ktx2Loader;
  }

  public getSandboxProtectedTextures(): ReadonlySet<THREE.Texture> {
    const textures = new Set(this.sharedEngineTextures);
    this.envController?.collectTextures(textures);
    const { environment, background } = this.scene;
    if (environment) textures.add(environment);
    if (background instanceof THREE.Texture) textures.add(background);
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
    transform?: { rotDeg: [number, number, number]; offsetMm: [number, number, number] },
    radiator = false,
  ): boolean {
    if (this.disposed || this.isCapturing) return false;
    // The preview shows the contributor's GLB exactly where a datum-v2 part of that category would sit.
    const target = findSandboxSocket(this.sockets, category, radiator);
    if (!target) return false;
    this.interactiveController?.resetAllImmediate();
    this.interactiveController?.setEnabled(false);

    if (this.isolatedUuid !== null) {
      this.isolatePart(null);
    }

    this.clearSandboxPreview(false);
    this.sandboxPreview = attachSandboxPreview(target.socketId, target.socket, this.mountedHardware, sourceGroup, transform);

    this.markShadowDirty();
    this.invalidate();
    return true;
  }

  public updateSandboxPreviewTransform(
    rotDeg: [number, number, number],
    offsetMm: [number, number, number]
  ): void {
    if (!this.sandboxPreview || this.isCapturing) return;
    applySandboxTransform(this.sandboxPreview.wrapper, rotDeg, offsetMm);
    this.markShadowDirty();
    this.invalidate();
  }

  public clearSandboxPreview(notify = true): void {
    if (!this.sandboxPreview) return;
    detachSandboxPreview(this.sandboxPreview);
    this.sandboxPreview = null;
    if (notify) {
      this.callbacks.onSandboxPreviewCleared?.();
    }
    this.markShadowDirty();
    this.invalidate();
  }

  private get cableDensity(): CableDensity {
    return this.caseDef.supportsPowerCables === false ? 'off' : resolveCableDensity(this.config);
  }

  private get showPowerCables(): boolean {
    return this.cableDensity !== 'off';
  }

  private rebuildPowerCables(): void {
    this.cavityDirty = true;
    disposeChildren(this.cableRoot, this.sharedEngineTextures);
    this.cancelCableRebuild();
    this.dropRiserSwaps();
    if (this.externalCableRoot) disposeChildren(this.externalCableRoot, this.sharedEngineTextures);
    this.externalCableKey = '';
    const moving = this.currentExplode > 0.00001 || this.spineAnimating;
    const preview = this.hardwarePending > 0;
    this.cableRoot.userData.preview = preview && this.showPowerCables;
    this.cableRoot.userData.routesPending = this.showPowerCables && moving;
    let report: PowerCableResult[] | null = null;
    if (!moving && this.caseNodes.length && (this.showPowerCables || isAioCooler(getCatalogItem(this.selection.cooler)))) {
      // Open or detached panels must not move the chassis the cables are routed against.
      withSettledCaseNodes(this.caseRoot, this.caseNodes, this.currentSpineDeltaX, () => {
        const context = buildCableSceneContext(this.caseRoot, this.caseNodes, this.currentSpineDeltaX, this.mountedHardware);
        context.cableStudy = this.config.cableStudy;
        if (context.cableStudy) context.cableLengthsMm = this.config.cableLengthsMm;
        this.rebuildAioTubes(context);
        if (!this.showPowerCables) return;
        const cables = buildInternalCables({
          selection: this.selection,
          cableStyle: this.config.cableStyle,
          density: this.cableDensity,
          preview,
          context,
          mountedHardware: this.mountedHardware,
          caseParts: this.caseNodes.map(node => node.object),
        });
        this.riserSwaps = cables.userData.swaps;
        if (context.cableStudy && !preview) report = cables.userData.powerReport;
        this.cableRoot.add(cables);
      });
    } else {
      this.clearAioTubes();
      this.aioTubesDirty = moving && isAioCooler(getCatalogItem(this.selection.cooler));
    }
    this.callbacks?.onPowerReport?.(report);
    this.syncCableVisibility();
  }

  /**
   * Swaps the modelled-in riser pieces for the routed riser, or back. Only meshes are touched: the chassis parts they
   * belong to keep their own visibility state.
   */
  private applyRiserSwaps(routed: boolean): void {
    for (const [mesh, rest] of this.riserSwaps ?? []) {
      if (!rest) {
        mesh.visible = !routed;
      } else if (routed && !this.untrimmed.has(mesh)) {
        this.untrimmed.set(mesh, mesh.geometry);
        mesh.geometry = rest;
      } else if (!routed && this.untrimmed.has(mesh)) {
        mesh.geometry = this.untrimmed.get(mesh)!;
        this.untrimmed.delete(mesh);
      }
    }
  }

  private dropRiserSwaps(): void {
    this.applyRiserSwaps(false);
    // Trimmed geometries are cached and shared between rebuilds; they are freed with the authored one.
    this.riserSwaps = new Map();
  }

  /** Re-routes once a run of changes (a dragged slider) settles: routing is too slow to follow every step. */
  private scheduleCableRebuild(): void {
    this.cancelCableRebuild();
    this.cableRebuildTimer = setTimeout(() => this.flushCableRebuild(), CABLE_SETTLE_MS);
  }

  /** Runs a scheduled re-route right away, so nothing is captured with leads at their old positions. */
  private flushCableRebuild(): void {
    if (!this.cableRebuildTimer) return;
    // Never swap geometry under a running capture.
    if (this.isCapturing) return this.scheduleCableRebuild();
    this.cancelCableRebuild();
    if (this.disposed) return;
    this.rebuildPowerCables();
    this.recomputeHardwareMetrics();
    this.invalidate();
  }

  private cancelCableRebuild(): void {
    if (this.cableRebuildTimer) clearTimeout(this.cableRebuildTimer);
    this.cableRebuildTimer = null;
  }

  /** Shows the desk cables only for an assembled, single PC on a desk preset, rebuilding them when anything moved. */
  private syncExternalCables(): void {
    const root = this.externalCableRoot;
    if (!root) return;
    // The triangle count includes these cables only while they are shown.
    const counted = () => (root.visible ? [...root.children] : []);
    const before = counted();
    this.updateExternalCables(root);
    const after = counted();
    if (before.length !== after.length || before.some((child, i) => child !== after[i])) this.recomputeHardwareMetrics();
  }

  private updateExternalCables(root: THREE.Group): void {
    const wanted = this.cableDensity === 'full' && this.caseNodes.length > 0 && isDeskStudioPreset(this.config.preset);
    // Exploding, comparing or isolating only hides them; a setting that rules them out frees them.
    if (!wanted) {
      disposeChildren(root, this.sharedEngineTextures);
      this.externalCableKey = '';
    }
    root.visible = wanted && this.cableRoot.visible && !this.hardwarePending && !(this.comparison?.hasPeers() ?? false);
    if (!root.visible) return;
    const key = [this.config.preset, ...this.roomRoot.position.toArray().map(n => n.toFixed(5))].join();
    if (key === this.externalCableKey) return;
    this.externalCableKey = key;
    disposeChildren(root, this.sharedEngineTextures);
    const byCategory = (prefix: string) => [...this.mountedHardware].find(([socket]) => socket.startsWith(prefix))?.[1].group;
    const cables = withSettledCaseNodes(this.caseRoot, this.caseNodes, this.currentSpineDeltaX, () => buildExternalDeskCables({
      preset: this.config.preset,
      caseId: this.caseDef.id,
      caseRoot: this.caseRoot,
      deskRoot: this.roomRoot,
      caseParts: this.caseNodes.map(node => node.object),
      psu: byCategory(CATEGORY_SOCKET_PREFIX.psu),
      gpu: byCategory(CATEGORY_SOCKET_PREFIX.gpu),
    }));
    if (cables) root.add(cables);
    this.markShadowDirty();
  }

  private clearAioTubes(): void {
    disposeChildren(this.aioTubeRoot, this.sharedEngineTextures);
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
    const tubes = buildAioTubeGroup(context, cooler, this.config.cableStyle, this.epdmSleeveTex);
    if (tubes) {
      applyAioTubeFinish(tubes, resolvePartFinish(cooler, this.config.partFinishes.cooler), this.config.cableStyle);
      this.aioTubeRoot.add(tubes);
    }
    this.aioTubesDirty = false;
  }

  private syncCableVisibility(): void {
    const displaced = this.interactiveController?.hasDisplacedParts() ?? false;
    const canShow =
      this.isolatedUuid === null && !this.spineAnimating && this.currentExplode <= 0.03 && !displaced;
    if (canShow && this.currentExplode <= 0.00001 && this.aioTubesDirty) {
      this.rebuildPowerCables();
      this.recomputeHardwareMetrics();
    }
    if (canShow && this.currentExplode <= 0.00001 && this.cableRoot.userData.routesPending) {
      this.rebuildPowerCables();
    }
    this.cableRoot.visible = this.showPowerCables && canShow && this.currentExplode <= 0.00001;
    this.aioTubeRoot.visible = canShow && this.aioTubeRoot.children.length > 0;
    this.applyRiserSwaps(this.cableRoot.visible);
    this.syncExternalCables();
  }

  private recomputeHardwareMetrics(): void {
    collectHiddenDimmContacts(this.mountedHardware, this.dimmContacts);
    const hwTris = countHardwareTriangles(this.mountedHardware, this.showPowerCables ? this.cableRoot : null, this.aioTubeRoot,
      this.externalCableRoot?.visible ? this.externalCableRoot : null);
    this.metrics.hardwareTriangles = hwTris;
    this.metrics.totalTriangles = this.metrics.caseTriangles + hwTris;
    this.markShadowDirty();
    this.callbacks.onMetricsUpdate?.({ ...this.metrics });
  }

  private syncRoomPosition(floorDrop = explodeFloorDrop(this.caseDef, this.currentExplode)): void {
    if (this.owner || !this.roomRoot) return;
    const comparing = this.comparison?.hasPeers() ?? false;
    const ground = comparing ? 0 : this.feetBottomY;
    if (!comparing && isDeskStudioPreset(this.config.preset)) {
      const [fallbackW, fallbackD] = this.caseDef.summary.dimensionsMm ?? [170, 330, 260];
      const measured = !this.shellBounds.isEmpty() ? this.shellBounds.getSize(new THREE.Vector3()) : null;
      const caseW = measured && measured.x > 0.05 ? measured.x : fallbackW / 1000;
      const caseD = measured && measured.z > 0.05 ? measured.z : fallbackD / 1000;
      const { x, z } = computeDeskCaseOffset(caseW, caseD);
      this.roomRoot.position.set(-x, ground + floorDrop, -z);
    } else {
      this.roomRoot.position.set(0, ground + floorDrop, 0);
    }
    this.syncExternalCables();
  }

  private fitShadowCamera() {
    const units = this.compareEngines().map((unit) => ({
      root: unit.caseRoot,
      bounds: unit.shellBounds,
      padding: .024 + .24 * unit.currentExplode + unit.currentSideOpen * unit.caseDef.sidePanelTravelM,
    }));
    const activeRoom = this.envController?.getActiveRoom();
    if (
      !this.comparison?.hasPeers() &&
      activeRoom?.peripheralShadowBounds &&
      activeRoom.peripheralsMount?.visible
    ) {
      units.push({
        root: this.roomRoot,
        bounds: activeRoom.peripheralShadowBounds,
        padding: 0.03,
      });
    }
    fitShadowCamera(
      this.keyLight,
      units,
      this.comparison?.hasPeers() ? 0 : this.feetBottomY,
    );
  }


  private markShadowDirty(): void {
    if (this.renderer?.shadowMap.enabled) {
      this.renderer.shadowMap.needsUpdate = true;
    }
  }

  private syncEffectivePixelRatio(): void {
    const dpr = window.devicePixelRatio || 1;
    const tierMax = QUALITY_SETTINGS[this.config.qualityTier].dprCap;
    const baseDpr = Math.min(dpr, tierMax);
    // Cap pixel ratio during continuous airflow animation to cut fragment fill-rate by ~60% on Retina displays
    const effective = this.motionController?.getAirflowConfig().showParticles ? Math.min(baseDpr, 1.25) : baseDpr;
    if (Math.abs(this.renderer.getPixelRatio() - effective) > 0.01) {
      this.renderLoop?.releaseAirflowCache();
      this.releasePostProcess();
      this.renderer.setPixelRatio(effective);
    }
  }

  public setThermalConfig(config: ThermalSimulationConfig): void {
    this.motionController?.setThermalConfig(config);
  }

  public resetThermalSimulation(): void {
    this.motionController?.resetThermalSimulation();
  }

  public seekThermalSimulation(targetSec: number): void {
    this.motionController?.seekThermalSimulation(targetSec);
  }

  public jumpThermalToSteadyState(): void {
    this.motionController?.jumpThermalToSteadyState();
  }

  public getThermalSnapshot(): ThermalSimulationSnapshot | null {
    return this.motionController?.getThermalSnapshot() ?? null;
  }

  public setAirflowConfig(airflow: AirflowConfig): void {
    this.motionController?.setAirflowConfig(airflow);
  }

  private rebuildAirflow(): void {
    this.motionController?.rebuildAirflow();
  }

  private applyRgbToggle(enabled: boolean): void {
    this.motionController?.applyRgbToggle(enabled);
  }

  private refreshMotionAndLights(): void {
    this.cavityDirty = true;
    this.motionController?.refreshMotionAndLights();
  }

  private clearMountedHardware(): void {
    this.motionController?.releaseFanBlur();
    this.releaseCavityLighting();
    clearMountedHardware(this.mountedHardware, this.mountMeta, this.sharedEngineTextures);
  }

  // ---- 3D socket pins -------------------------------------------------------------------------------------

  private socketsInteractive(): boolean {
    return Boolean(this.socketMarkersVisible && !this.isCapturing && !this.owner && !this.comparison?.hasPeers());
  }



  /** Pushes pin visibility, world positions and colour states into the overlay. */
  private refreshSocketOverlay(): void {
    refreshSocketOverlay(this.pinHost);
  }

  /** Live view of the socket pin state (reads fields lazily so partially built engines still work). */
  private get pinHost(): SocketPinHost {
    const e = this;
    return {
      get overlay() { return e.socketOverlay; },
      get interactive() { return e.socketsInteractive(); },
      get sockets() { return e.sockets; },
      get mountedSocketIds() { return e.mountedHardware; },
      get mountMeta() { return e.mountMeta; },
      get mountOptions() { return e.config.mountOptions; },
      get coolerId() { return e.selection?.cooler ?? null; },
      get caseId() { return e.caseDef.id; },
      get caseRoot() { return e.caseRoot; },
      get camera() { return e.camera; },
      get container() { return e.container; },
      get hoveredSocketId() { return e.hoveredSocketId; },
      get selectedSocketId() { return e.selectedSocketId; },
      get onSocketAnchorMove() { return e.callbacks?.onSocketAnchorMove; },
    };
  }

  private emitSocketAnchorMove(): void {
    emitSocketAnchorMove(this.pinHost);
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
    return projectSocketToScreen(this.pinHost, socketId);
  }

  public getSocketInfos(): SocketMarkerInfo[] {
    return getSocketInfos(this.pinHost);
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
    return pickSocket(this.socketOverlay, this.raycaster, this.renderer.domElement, this.camera, event);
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

  public updateConfig(update: Partial<StudioConfig>): void {
    const prev = this.config;
    const patch = syncCablePatch(prev, update);
    const safePatch: Partial<StudioConfig> = { ...patch };
    if (safePatch.preset !== undefined && !(safePatch.preset in STUDIO_PRESETS)) {
      delete safePatch.preset;
    }
    if (safePatch.qualityTier !== undefined) safePatch.qualityTier = normalizeQualityTier(safePatch.qualityTier);
    this.config = { ...this.config, ...safePatch };

    if (this.comparison?.hasPeers()) {
      const { caseId, caseFinish, customFinish, partFinishes, mountOptions, spineSlotMode, preset, colorTempK,
        focalLengthMm, qualityTier, exposure, ...visual } = patch;
      if (Object.keys(visual).length) for (const peer of this.comparison.getPeers()) peer.updateConfig(visual);
      if (patch.explodeAmount !== undefined || patch.sidePanelOpen !== undefined) {
        this.comparison.positionComparison();
        this.comparison.frameComparison();
      }
    }
    if (safePatch.qualityTier && safePatch.qualityTier !== prev.qualityTier) {
      this.applyQualityTier(safePatch.qualityTier);
    }
    if (safePatch.preset && safePatch.preset !== prev.preset) {
      this.syncRoomPosition();
      this.envController?.applyPreset(safePatch.preset);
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
    if (this.config.sidePanelOpen !== prev.sidePanelOpen || this.config.qualityTier !== prev.qualityTier) {
      this.motionController?.refreshThermalGeometry();
    }
    const mountOptionsChanged =
      !!patch.mountOptions && JSON.stringify(patch.mountOptions) !== JSON.stringify(prev.mountOptions);
    const partFinishesChanged =
      !!patch.partFinishes && JSON.stringify(patch.partFinishes) !== JSON.stringify(prev.partFinishes);
    if (mountOptionsChanged && !partFinishesChanged
      && isFanRailOffsetOnlyChange(prev.mountOptions, this.config.mountOptions)) {
      // Rail offsets only move socket anchors: re-lay them out instead of remounting every part.
      this.relayoutFanRailOffsets();
    } else if (mountOptionsChanged || partFinishesChanged) {
      this.setBuildSelection(this.selection);
    }
    if (patch.exposure !== undefined) {
      this.renderer.toneMappingExposure = this.config.exposure;
    }
    if (patch.colorTempK !== undefined && patch.colorTempK !== prev.colorTempK) {
      this.envController?.applyColorTemperature(this.config.colorTempK);
      this.envController?.scheduleEnvRebuild();
    }
    if (patch.focalLengthMm && patch.focalLengthMm !== prev.focalLengthMm) {
      this.applyFocalLength(patch.focalLengthMm, prev.focalLengthMm);
    }
    if (patch.systemPowerOn !== undefined) {
      this.motionController?.setPower(this.config.systemPowerOn);
    }
    if (patch.rgbEnabled !== undefined && patch.rgbEnabled !== prev.rgbEnabled) {
      this.applyRgbToggle(this.config.rgbEnabled);
    }
    if (patch.rgbConfig || patch.systemPowerOn !== undefined || (patch.rgbEnabled !== undefined && patch.rgbEnabled === prev.rgbEnabled)) {
      this.motionController?.syncRgbNow();
    }
    if (patch.systemPowerOn !== undefined || patch.rgbEnabled !== undefined || patch.rgbConfig) {
      this.motionController?.paintPowerLed();
    }
    if (patch.caseOpacity !== undefined || patch.rtLightingEnabled !== undefined) {
      this.applyCaseOpacity(this.config.caseOpacity, false);
    }
    if (
      (patch.cableDensity !== undefined && patch.cableDensity !== resolveCableDensity(prev)) ||
      (patch.cableStudy !== undefined && patch.cableStudy !== prev.cableStudy) ||
      (this.config.cableStudy && !sameCableLengths(this.config.cableLengthsMm, prev.cableLengthsMm)) ||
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
    this.renderLoop?.cancelCameraLerp();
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
    if (this.comparison?.hasPeers()) return this.comparison.frameComparison(new THREE.Vector3(...preset.direction));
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
      this.renderLoop?.cancelCameraLerp();
      this.controls.target.copy(target);
      this.camera.position.copy(endPos);
      this.controls.update();
      this.invalidate();
      return;
    }

    this.renderLoop?.startCameraLerp({
      startPos: this.camera.position.clone(),
      endPos,
      startTarget: this.controls.target.clone(),
      endTarget: target,
      startTime: performance.now(),
      durationMs: 420,
    });
    this.invalidate();
  }

  /** Toggles direct-manipulation mode (no-op on peers / while comparing). */
  public setInteractiveMode(enabled: boolean): void {
    this.interactiveController?.setEnabled(enabled);
  }

  public getInteractiveState(): InteractiveSnapshot {
    return this.interactiveController?.getSnapshot() ?? { ...EMPTY_INTERACTIVE_SNAPSHOT };
  }

  public selectInteractivePart(socketId: SocketId | null): void {
    this.interactiveController?.selectPart(socketId);
  }

  public toggleSelectedPartPullOut(): boolean {
    return this.interactiveController?.toggleSelectedPullOut() ?? false;
  }

  public rotateSelectedPart(): boolean {
    return this.interactiveController?.rotateSelectedPart() ?? false;
  }

  public setSelectedFanRailOffsetMm(offsetMm: number): boolean {
    return this.interactiveController?.setSelectedFanOffsetMm(offsetMm) ?? false;
  }

  public detachSelectedInteractivePart(): boolean {
    return this.interactiveController?.detachSelectedPart() ?? false;
  }

  public restoreDetachedPanel(uuid: string): boolean {
    return this.interactiveController?.restorePanel(uuid) ?? false;
  }

  public restoreAllDetachedPanels(): void {
    this.interactiveController?.restoreAllPanels();
  }

  public resetAllInteractiveManipulation(): void {
    this.interactiveController?.resetAll();
  }

  public resetAllPartVisibility(): void {
    this.interactiveController?.restoreAllPanels();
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
    this.applyRiserSwaps(false);
    this.syncExternalCables();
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
    this.flushCableRebuild();
    for (const unit of this.compareEngines()) unit.updateCavityLighting();
    const interactiveRoot = this.interactiveController?.overlay.root;
    const interactiveWasVisible = interactiveRoot?.visible ?? false;
    if (interactiveRoot) interactiveRoot.visible = false;
    for (const unit of this.compareEngines()) unit.motionController?.setCaptureMode(true);
    try {
      return captureThumbnail({ ...this.snapshotContext(), overlayRoot: this.socketOverlay?.root ?? null }, width, height);
    } finally {
      if (interactiveRoot) interactiveRoot.visible = interactiveWasVisible;
      for (const unit of this.compareEngines()) unit.motionController?.setCaptureMode(false);
      // The capture drew over the live canvas without post-processing.
      this.invalidate();
    }
  }

  private snapshotContext(): SnapshotCaptureContext {
    return {
      renderer: this.renderer,
      scene: this.scene,
      camera: this.camera,
      controls: this.controls,
      hemiLight: this.hemiLight,
      keyLight: this.keyLight,
      fillLight: this.fillLight,
      rimLight: this.rimLight,
      backdropDome: this.backdropDome,
      roomRoot: this.roomRoot,
      contactShadowMesh: this.contactShadowMesh,
      airflowRoot: this.motionController?.getAirflowRoot() ?? new THREE.Group(),
      activeRoom: this.envController?.getActiveRoom() ?? null,
      config: this.config,
      gpuProfile: this.gpuProfile,
      loadPathtracer: async () => (this.pathtracerModule ??= await import('./rendering/pathtracerSnapshot')),
    };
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
    this.flushCableRebuild();
    for (const unit of this.compareEngines()) unit.updateCavityLighting();
    const previousLerp = this.renderLoop?.cancelCameraLerp() ?? null;
    const captureStarted = performance.now();
    const { clientWidth, clientHeight } = this.container;
    const interactiveRoot = this.interactiveController?.overlay.root;
    const interactiveWasVisible = interactiveRoot?.visible ?? false;
    try {
      // Cancel any interactive loop & freeze viewpoint immediately (drop an in-flight drag first)
      this.interactiveController?.onPointerCancel();
      this.isCapturing = true;
      if (interactiveRoot) interactiveRoot.visible = false;
      this.refreshSocketOverlay();
      this.renderLoop?.releaseAirflowCache();
      this.releasePostProcess();
      for (const unit of this.compareEngines()) unit.motionController?.setCaptureMode(true);
      this.controls.enabled = false;
      this.renderLoop?.cancelFrame();

      return await captureSnapshotCanvas(this.snapshotContext(), width, height, options, onProgress, signal);
    } finally {
      this.isCapturing = false;
      if (interactiveRoot) interactiveRoot.visible = interactiveWasVisible;
      if (!this.disposed) {
        for (const unit of this.compareEngines()) unit.motionController?.setCaptureMode(false);
        this.refreshSocketOverlay();
        this.syncControlsEnabled();
        if (previousLerp) {
          const current = this.renderLoop?.cancelCameraLerp() ?? null;
          if (!current) previousLerp.startTime += performance.now() - captureStarted;
          this.renderLoop?.restoreCameraLerp(current ?? previousLerp);
        }
        this.envController?.updateForCamera(this.camera.position);
        if (this.caseAppearanceDirty) this.refreshCaseAppearance();
        this.markShadowDirty();
        if (clientWidth !== this.container.clientWidth || clientHeight !== this.container.clientHeight) {
          this.handleResize();
        }
        this.invalidate();
      }
    }
  }


  private updateOrbitDistanceLimits(focalLengthMm: StudioConfig['focalLengthMm']): void {
    const scale = focalLengthMm / 50;
    this.controls.minDistance = 0.22 * scale;
    this.controls.maxDistance = 3.2 * scale;
  }

  private applyQualityTier(tier: QualityTier): void {
    this.postProcessDisabled = false;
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

  private applyFocalLength(
    nextMm: StudioConfig['focalLengthMm'],
    prevMm: StudioConfig['focalLengthMm']
  ): void {
    const ratio = nextMm / prevMm;
    this.updateOrbitDistanceLimits(nextMm);

    this.renderLoop?.cancelCameraLerp();
    const offset = this.camera.position.clone().sub(this.controls.target);
    offset.multiplyScalar(ratio);
    this.camera.position.copy(this.controls.target).add(offset);

    this.camera.fov = focalLengthToVerticalFovDeg(nextMm);
    this.camera.updateProjectionMatrix();
    this.controls.update();
  }

  /** Whether the shell loaded in compare slot `index` (0 = primary) has separate primary / secondary paint zones. */
  public hasTwoToneZones(index = 0): boolean {
    return hasTwoToneZones(this.compareEngines()[index]?.caseMaterials?.entries ?? []);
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
    const entries = this.caseMaterials?.entries ?? [];
    const twoTone = supportsTwoTonePaint(getCaseFinishes(this.caseDef.id), entries);
    applyCaseFinish(
      entries,
      resolveEffectiveCaseFinish(resolveCaseFinish(this.caseDef.id, finishId), this.config.customFinish, twoTone),
    );
    // Some colorways change the glass tint, which is only read when the glass is configured.
    this.applyCaseOpacity(this.config.caseOpacity, false);
    this.markShadowDirty();
  }

  private applyCaseOpacity(opacity: number, forceShaderUpdate: boolean): void {
    const nextIsXray = opacity < 0.99;
    const crossedThreshold = forceShaderUpdate || nextIsXray !== this.isCurrentlyXray;
    this.isCurrentlyXray = nextIsXray;
    applyCaseOpacity(this.caseMaterials?.entries ?? [], opacity, crossedThreshold, this.config.qualityTier, this.config.rtLightingEnabled);
  }


  private updateExplodeAndPanelOffsets(dtSec: number): boolean {
    const target: ExplodeState = {
      explode: this.config.explodeAmount,
      sideOpen: this.config.sidePanelOpen ? 1 : 0,
      spineDeltaX: this.targetSpineDeltaX,
    };
    const next = stepExplodeState(
      { explode: this.currentExplode, sideOpen: this.currentSideOpen, spineDeltaX: this.currentSpineDeltaX },
      target,
      dtSec,
      this.layoutDirty,
    );
    if (!next) return false;
    this.layoutDirty = false;
    this.currentExplode = next.explode;
    this.currentSideOpen = next.sideOpen;
    this.currentSpineDeltaX = next.spineDeltaX;

    poseCaseNodes(this.caseNodes, this.caseDef, next, this.isolatedUuid, this.interactiveController?.getPanelDetachStates());
    this.layoutSocketAnchors(this.currentExplode);

    const spineStillMoving =
      Math.abs(this.currentSpineDeltaX - this.targetSpineDeltaX) > 0.00002;
    const spineJustSettled = this.spineAnimating && !spineStillMoving;
    this.spineAnimating = spineStillMoving;
    if (spineJustSettled) {
      // Cable routes depend on the final spine offset: rebuild once the slide has finished
      this.motionController?.refreshThermalGeometry();
      this.rebuildPowerCables();
      this.recomputeHardwareMetrics();
      this.refreshSocketOverlay();
    }

    this.syncCableVisibility();
    this.markShadowDirty();
    const airflow = this.motionController?.getAirflowConfig();
    if (airflow && (airflow.showArrows || airflow.showParticles)) {
      this.rebuildAirflow();
    }

    const floorDrop = explodeFloorDrop(this.caseDef, this.currentExplode);
    const ground = this.owner || this.comparison?.hasPeers() ? 0 : this.feetBottomY;
    if (!this.owner) this.syncRoomPosition(floorDrop);
    this.contactShadowMesh.position.y = ground + 0.0006 + floorDrop;
    const contactMat = this.contactShadowMesh.material as THREE.MeshBasicMaterial;
    this.contactCore.material.opacity = contactMat.opacity = 0.56 * (1 - 0.75 * this.currentExplode);

    const stillMoving =
      Math.abs(this.currentExplode - target.explode) > 0.0005 ||
      Math.abs(this.currentSideOpen - target.sideOpen) > 0.0005 ||
      spineStillMoving;
    this.layoutStepped = true;
    // The frame that snaps into place reports no more motion, but it still has to be drawn, and in full.
    if (!stillMoving) this.invalidate();
    return stillMoving;
  }

  private onDoubleClick = (e: MouseEvent): void => {
    if (this.isCapturing) return;
    // Direct manipulation owns clicks: never isolate a part from a double-click in that mode.
    if (this.interactiveController?.isEnabled()) return;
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
    this.renderLoop?.releaseAirflowCache();
    this.releasePostProcess();
    this.pathtracerModule?.disposeCachedPathTracer(this.renderer);
    e.preventDefault();
    this.renderLoop?.cancelFrame();
    this.callbacks.onContextLost?.(true);
  };

  private onContextRestored = (): void => this.restoreContext();

  private restoreContext(): void {
    this.postProcessDisabled = false;
    this.envController?.clearEnvMapCache();
    this.markShadowDirty();
    this.envController?.applyPreset(this.config.preset);
    for (const unit of this.compareEngines()) unit.updateCavityLighting();
    this.callbacks.onContextLost?.(false);
    this.invalidate();
  }

  private handleResize(): void {
    if (this.isCapturing) return;
    const width = Math.max(1, this.container.clientWidth);
    const height = Math.max(1, this.container.clientHeight);
    this.camera.aspect = width / height;
    this.camera.updateProjectionMatrix();
    this.renderLoop?.releaseAirflowCache();
    this.renderer.setSize(width, height, false);
    this.comparison?.frameComparison();
    this.invalidate();
  }

  /** The last `animateBuild` moved parts other than fan rotors (panels, explode, pull-outs, thermal). */
  private layoutMotion = false;
  /** The current `animateBuild` re-posed the layout, which includes the final settling frame. */
  private layoutStepped = false;

  private animateBuild(dtSec: number) {
    let animating = false;
    this.layoutStepped = false;
    // Must run before the layout pass so a `layoutDirty` it raises is applied this same frame.
    if (this.interactiveController?.animate(dtSec)) animating = true;
    if (this.updateExplodeAndPanelOffsets(dtSec)) {
      animating = true;
    }

    this.layoutMotion = animating || this.layoutStepped;
    // Before the fans: blurred blades copy the reflections of their source materials.
    this.updateCavityLighting();
    if (this.motionController?.animate(dtSec)) animating = true;
    this.layoutMotion ||= this.motionController?.hasLayoutMotion ?? false;
    if (this.motionController?.takeShadowChange()) this.markShadowDirty();

    return animating;
  }

  /** Gives every material its authored reflections back, so a mount never clones a dimmed one. Redone next frame. */
  private releaseCavityLighting(): void {
    this.cavityLighting?.setMaterials([]);
    this.cavityDirty = true;
  }

  /** Dims studio reflections on enclosed hardware, inner chassis and cables; opening the case restores them. */
  private updateCavityLighting(): void {
    if (!this.scene) return;
    this.cavityLighting ??= new CavityLighting();
    if (this.cavityDirty) {
      this.cavityDirty = false;
      const { materials, ...shell } = describeCavity(this.caseMaterials?.entries ?? []);
      this.cavityShell = shell;
      const enclosed = new Set<THREE.Material>(materials);
      const roots = [...this.mountedHardware.values()].map((entry) => entry.group);
      for (const root of [...roots, this.cableRoot, this.aioTubeRoot]) {
        root.traverse((node) => {
          if (!(node instanceof THREE.Mesh) || node.userData.isFanBlur) return;
          for (const material of Array.isArray(node.material) ? node.material : [node.material]) {
            enclosed.add(blurSourceMaterial(material));
          }
        });
      }
      this.cavityLighting.setMaterials(enclosed);
    }
    let panelDetach = 0;
    for (const { current } of this.interactiveController?.getPanelDetachStates().values() ?? []) {
      panelDetach = Math.max(panelDetach, current);
    }
    const factor = cavityEnvironmentFactor({
      ...this.cavityShell,
      sideOpen: this.currentSideOpen,
      panelDetach,
      explode: this.currentExplode,
      unenclosed: this.isCurrentlyXray || this.isolatedUuid !== null || this.caseNodes.length === 0,
    });
    this.cavityLighting.update(factor, this.scene.environment, this.scene.environmentIntensity);
  }

  private disposeContactTextures() {
    this.contactTex.dispose();
    this.contactCore.material.map?.dispose();
    this.contactCore.material.dispose();
  }

  private clearCaseNodes(): void {
    this.cancelCableRebuild();
    this.dropRiserSwaps();
    this.motionController?.clearCasePowerAndAccents();
    disposeCaseNodes(this.caseBatches, this.caseNodes, this.caseMaterials, this.sharedEngineTextures);
    this.caseBatches = [];
    this.caseNodes = [];
    this.caseMaterials = null;
  }

  private disposeBuild() {
    this.cavityLighting?.dispose();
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
    if (this.externalCableRoot) disposeObject3D(this.externalCableRoot, this.sharedEngineTextures);
    if (this.epdmSleeveTex) {
      this.sharedEngineTextures.delete(this.epdmSleeveTex);
      this.epdmSleeveTex.dispose();
      this.epdmSleeveTex = null;
    }
  }

  public dispose(): void {
    if (this.disposed) return;
    this.disposed = true;
    this.socketOverlay?.dispose();
    if (this.owner) {
      for (const sub of this.disposables.splice(0)) sub.dispose();
      this.caseRoot.removeFromParent();
      this.contactShadowMesh.removeFromParent();
      this.disposeContactTextures();
      this.contactShadowMesh.geometry.dispose();
      (this.contactShadowMesh.material as THREE.Material).dispose();
      this.disposeBuild();
      return;
    }
    for (const sub of this.disposables.splice(0)) sub.dispose();
    this.resizeObserver.disconnect();
    this.intersectionObserver.disconnect();
    this.renderer.domElement.removeEventListener('dblclick', this.onDoubleClick);
    this.renderer.domElement.removeEventListener('webglcontextlost', this.onContextLost);
    this.renderer.domElement.removeEventListener('webglcontextrestored', this.onContextRestored);
    this.pathtracerModule?.disposeCachedPathTracer(this.renderer);
    this.pathtracerModule = null;
    this.releasePostProcess();
    this.controls.dispose();
    this.disposeBuild();
    this.pmremGenerator.dispose();
    this.ktx2Loader.dispose();

    this.aluGrain.dispose();
    for (const set of this.perfTextureCache.values()) set.dispose();
    this.perfTextureCache.clear();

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

const FAN_RAIL_INVARIANT_KEYS = [
  'psuPosition', 'psuFlip', 'gpuMountMode', 'gpuSocketId', 'fanTopDirection', 'fanRearDirection',
  'aioHoseOrientationDeg', 'coolerOrientationDeg',
] as const satisfies readonly (keyof MountOptions)[];

/**
 * `true` when `prev → next` only moves fans along their rails (`fanRailOffsetMm` / `fanSlots[id].railOffsetMm`):
 * every other mount option and each slot's `partId` / `direction` / `finishId` are unchanged.
 */
export function isFanRailOffsetOnlyChange(prev: MountOptions, next: MountOptions): boolean {
  if (FAN_RAIL_INVARIANT_KEYS.some((key) => prev[key] !== next[key])) return false;
  const prevSlots = prev.fanSlots ?? {};
  const nextSlots = next.fanSlots ?? {};
  for (const id of new Set([...Object.keys(prevSlots), ...Object.keys(nextSlots)])) {
    const a = prevSlots[id];
    const b = nextSlots[id];
    if (a?.partId !== b?.partId || a?.direction !== b?.direction || a?.finishId !== b?.finishId) return false;
  }
  return true;
}

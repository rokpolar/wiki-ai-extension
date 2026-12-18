import { layoutCases, type CompareSlot } from './domain/multiCaseCompare';
import { InteriorRgbLighting } from './rendering/interiorLighting';
import { PointerInteractionController, type Disposable } from './core/pointerController';
import { RenderLoopController } from './core/renderLoopController';
import { disposeObject3D } from './core/disposeThree';
import {
  applyCaseFinish,
  applyCaseOpacity,
  resolveEffectiveCaseFinish,
  prepareCaseMaterials,
  reclassifyCaseMaterials,
  type CaseMaterials,
} from './rendering/caseMaterials';
import { QUALITY_SETTINGS, type GpuOsProfile } from './core/gpuProfile';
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
import {
  createFloorSurfaceTextures,
  type AluminumGrainSet,
  type PerforatedMeshTextureSet,
  type PerforatedVariant,
  type FloorMaterialStyle,
  type SurfaceTextureSet,
} from './rendering/pbrTextures';
import {
  applyColorTemperature,
  applyPresetLights,
  fitShadowCamera,
  createPresetBackdropTexture,
  getOrBuildEnvMap,
  type StudioLightRig,
} from './rendering/studioLighting';
import { buildStudioRoom, type StudioRoomHandle } from './rendering/studioRooms';
import { buildAirflowArrows } from './assembly/proceduralHardware';
import { AirflowParticleSystem } from './simulation/airflowParticles';
import type { PowerCableSceneContext } from './assembly/powerCables';
import {
  buildAioTubeGroup,
  buildCableSceneContext,
  buildPowerCableGroup,
  collectHiddenDimmContacts,
  countHardwareTriangles,
  disposeChildren,
} from './assembly/cableAssembly';
import { addGroup, createContactShadow, createRoomRoot, createStudioScene } from './core/sceneSetup';
import { FanAnimator, fanHostKindFromSocket, type FanScanHost } from './simulation/fanAnimator';
import { RgbController, type RgbDriveState, type RgbHost } from './simulation/rgbController';
import {
  PowerButtonController,
  applyPowerLedMaterials,
  collectPowerLedMaterials,
  discoverOrAttachPowerButton,
  objectIsPowerButton,
} from './simulation/systemPowerAndRgb';
import {
  createEpdmSleeveTexture,
  isAioCooler,
} from './assembly/aioBuilder';
import { getCatalogItem, setRuntimeCatalog } from './domain/hardwareCatalog';
import {
  getCaseDefinition,
  getCaseFixedParts,
  getSpineDeltaX,
  resolveCaseFinish,
  type CaseDefinition,
} from './domain/caseRegistry';
import {
  type SocketFrame,
} from './assembly/matingSystem';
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
} from './domain/types';

export { blenderMmToThree } from './core/geometryUtils';

export interface StudioEngineCallbacks {
  onLoaded?: (parts: CasePartInfo[], metrics: SceneMetrics) => void;
  onHardwareLoadingChange?: (loadingCount: number) => void;
  /** Parts that could not be mounted because no socket accepts their `mountInterface` (empty = all mounted) */
  onMountWarnings?: (warnings: string[]) => void;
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

export { boardLocalExplodeDelta } from './assembly/socketManager';
export { contactShadowScales } from './assembly/caseLoader';

export class StudioEngine {
  /** Kick off high-priority case GLB fetch before WebGL/PMREM init so network overlaps GPU setup. */
  public static preloadCaseGlb(glbUrl: string): void {
    preloadCaseGlbBuffer(glbUrl);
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
  private airflowElapsedSec = 0;
  private pathtracerModule: typeof import('./rendering/pathtracerSnapshot') | null = null;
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
  private caseBatches: CaseBatch[] = [];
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
  private sandboxPreview: SandboxPreview | null = null;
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
  private mountMeta = new Map<SocketId, MountMeta>();
  private socketOverlay = new SocketOverlayManager();
  private socketMarkersVisible = false;
  private hoveredSocketId: SocketId | null = null;
  private selectedSocketId: SocketId | null = null;
  private mountedHardware = new Map<SocketId, MountedHardwareEntry>();
  private fanAnimator!: FanAnimator;
  private interiorLighting: InteriorRgbLighting;
  private rgbController!: RgbController;
  private powerClick!: PowerButtonController;
  private powerLedFactor = 1;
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
    this.interiorLighting = new InteriorRgbLighting(this.caseRoot);
    this.socketRoot = addGroup(this.caseRoot, 'socket_root');
    this.cableRoot = addGroup(this.caseRoot, 'cable_root');
    this.aioTubeRoot = addGroup(this.caseRoot, 'aio_tube_root');
    this.airflowRoot = addGroup(this.caseRoot, 'airflow_root');
    this.airflowRoot.layers.set(1);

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
    this.applyPreset(this.config.preset);
    this.setCameraAngle('hero', false);
    this.initSockets(new Map());
    this.setBuildSelection(this.selection);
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
      getAirflowParticleSystem: () => this.airflowParticleSystem,
      isAirflowParticlesEnabled: () => this.airflow.showParticles,
      getAirflowFanRpm: () => this.airflow.fanRpm,
      getCurrentExplode: () => this.currentExplode,
      getDimmContacts: () => this.dimmContacts,
      getBatchUnits: () =>
        [this, ...this.peers].map((u) => ({
          caseRoot: u.caseRoot,
          isolatedUuid: u.isolatedUuid,
          isCurrentlyXray: u.isCurrentlyXray,
          caseBatches: u.caseBatches,
        })),
      animateBuilds: (dtSec) => {
        let animating = this.animateBuild(dtSec);
        for (const peer of this.peers) if (peer.animateBuild(dtSec)) animating = true;
        return animating;
      },
      updateActiveRoom: () => this.activeRoom?.updateForCamera(this.camera.position),
      fitShadowCamera: () => this.fitShadowCamera(),
      updateSocketBillboards: () => {
        if (this.socketOverlay?.root.visible) this.socketOverlay.updateBillboards(this.camera.quaternion);
      },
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
      getCompareRoots: () => (this.peers.length ? [this, ...this.peers].map((u) => u.caseRoot) : []),
      getPowerClick: () => this.powerClick ?? null,
      paintPowerLed: (hover) => this.applyPowerLed(hover),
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
      onCompareFocus: (index) => this.compareFocus?.(index),
      invalidate: () => this.invalidate(),
    });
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
      this.refreshSocketOverlay();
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
    this.renderLoop?.cancelCameraLerp();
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
    this.renderLoop?.invalidate();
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

      const caseFrames = extractCaseSocketFrames(gltf.scene, resolvedId);
      const { nodes, triCount, meshCount } = adoptCaseNodes(gltf.scene, this.caseDef, this.caseRoot);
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
        this.roomRoot.position.y = this.feetBottomY;
        this.contactShadowMesh.position.y = this.feetBottomY + 0.0006;
      }

      this.initSockets(caseFrames);
      this.layoutDirty = true;
      this.setBuildSelection(this.selection);

      this.applyCurrentCaseAppearance();
      this.installCasePowerAndAccents(caseBox);
      this.shellBounds.copy(caseBox);
      this.caseBatches.push(...batchCaseNodes(this.caseRoot, this.caseNodes));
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

      this.refreshSocketOverlay();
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
    this.renderLoop?.releaseAirflowCache();
    applyCaseHardwareVisibility(this.caseDef, this.caseRoot, this.caseNodes, mounts, selection, options);
    const toFetch = mountAvailable(this.mountHost, mounts, this.glbFailedIds);

    this.applyRgbToggle(this.config.rgbEnabled);
    this.refreshMotionAndLights();
    this.rebuildPowerCables();
    this.recomputeHardwareMetrics();
    this.rebuildAirflow();
    this.refreshSocketOverlay();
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
    const target = findSandboxSocket(this.sockets, category);
    if (!target) return false;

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

  private get showPowerCables(): boolean {
    return this.caseDef.supportsPowerCables !== false && this.config.showPowerCables;
  }

  private rebuildPowerCables(): void {
    disposeChildren(this.cableRoot, this.sharedEngineTextures);
    const moving = this.currentExplode > 0.00001 || this.spineAnimating;
    this.cableRoot.userData.routesPending = this.showPowerCables && moving;
    if (!moving && this.caseNodes.length && (this.showPowerCables || isAioCooler(getCatalogItem(this.selection.cooler)))) {
      const context = buildCableSceneContext(this.caseRoot, this.caseNodes, this.currentSpineDeltaX, this.mountedHardware);
      this.rebuildAioTubes(context);
    if (this.showPowerCables) {
        this.cableRoot.add(buildPowerCableGroup(this.selection, this.config.cableStyle, context));
      }
    } else {
      this.clearAioTubes();
      this.aioTubesDirty = moving && isAioCooler(getCatalogItem(this.selection.cooler));
    }
    this.syncCableVisibility();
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
    if (tubes) this.aioTubeRoot.add(tubes);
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
    collectHiddenDimmContacts(this.mountedHardware, this.dimmContacts);
    const hwTris = countHardwareTriangles(this.mountedHardware, this.showPowerCables ? this.cableRoot : null, this.aioTubeRoot);
    this.metrics.hardwareTriangles = hwTris;
    this.metrics.totalTriangles = this.metrics.caseTriangles + hwTris;
    this.markShadowDirty();
    this.callbacks.onMetricsUpdate?.({ ...this.metrics });
  }

  private fitShadowCamera() {
    fitShadowCamera(
      this.keyLight,
      [this, ...this.peers].map((unit) => ({
        root: unit.caseRoot,
        bounds: unit.shellBounds,
        padding: .024 + .24 * unit.currentExplode + unit.currentSideOpen * unit.caseDef.sidePanelTravelM,
      })),
      this.peers.length ? 0 : this.feetBottomY,
    );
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
      this.renderLoop?.releaseAirflowCache();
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
        this.renderLoop?.releaseAirflowCache();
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
    disposeChildren(this.airflowRoot, this.sharedEngineTextures);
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
    clearMountedHardware(this.mountedHardware, this.mountMeta, this.sharedEngineTextures);
  }

  // ---- 3D socket pins -------------------------------------------------------------------------------------

  private socketsInteractive(): boolean {
    return Boolean(this.socketMarkersVisible && !this.isCapturing && !this.owner && !this.peers?.length);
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
    return captureThumbnail({ ...this.snapshotContext(), overlayRoot: this.socketOverlay?.root ?? null }, width, height);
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
      airflowRoot: this.airflowRoot,
      activeRoom: this.activeRoom,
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
    const previousLerp = this.renderLoop?.cancelCameraLerp() ?? null;
    const previousControlsEnabled = this.controls.enabled;
    const captureStarted = performance.now();
    const { clientWidth, clientHeight } = this.container;
    try {
      // Cancel any interactive loop & freeze viewpoint immediately
      this.isCapturing = true;
      this.refreshSocketOverlay();
      this.renderLoop?.releaseAirflowCache();
      this.controls.enabled = false;
      this.renderLoop?.cancelFrame();

      return await captureSnapshotCanvas(this.snapshotContext(), width, height, options, onProgress, signal);
    } finally {
      this.isCapturing = false;
      if (!this.disposed) {
        this.refreshSocketOverlay();
        this.controls.enabled = previousControlsEnabled;
        if (previousLerp) {
          const current = this.renderLoop?.cancelCameraLerp() ?? null;
          if (!current) previousLerp.startTime += performance.now() - captureStarted;
          this.renderLoop?.restoreCameraLerp(current ?? previousLerp);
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
    return getOrBuildEnvMap(this.envCache, this.pmremGenerator, presetId, colorTempK);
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
    const nextBackdropTex = createPresetBackdropTexture(presetId);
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

    applyPresetLights(this.lightRig, presetId);
    this.applyColorTemperature(this.config.colorTempK);
    this.markShadowDirty();
    this.invalidate();
  }

  private applyColorTemperature(kelvin: number): void {
    applyColorTemperature(this.lightRig, this.config.preset, kelvin);
  }

  private get lightRig(): StudioLightRig {
    return { hemiLight: this.hemiLight, keyLight: this.keyLight, fillLight: this.fillLight, rimLight: this.rimLight };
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
    applyCaseOpacity(this.caseMaterials?.entries ?? [], opacity, crossedThreshold, this.config.qualityTier, this.config.rtLightingEnabled);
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
    this.applyPowerLed(this.pointerController?.isPowerHovered() ?? false);
  }

  private applyPowerLed(hover: boolean): void {
    const factor = this.powerLedFactor ?? (this.config.systemPowerOn ? 1 : 0);
    applyPowerLedMaterials(this.powerLedMaterials ?? [], factor, hover);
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

    poseCaseNodes(this.caseNodes, this.caseDef, next, this.isolatedUuid);
    this.layoutSocketAnchors(this.currentExplode);

    const spineStillMoving =
      Math.abs(this.currentSpineDeltaX - this.targetSpineDeltaX) > 0.00002;
    const spineJustSettled = this.spineAnimating && !spineStillMoving;
    this.spineAnimating = spineStillMoving;
    if (spineJustSettled) {
      // Cable routes depend on the final spine offset: rebuild once the slide has finished
      this.rebuildPowerCables();
      this.recomputeHardwareMetrics();
      this.refreshSocketOverlay();
    }

    this.syncCableVisibility();
    this.markShadowDirty();
    if (this.airflow.showArrows || this.airflow.showParticles) {
      this.rebuildAirflow();
    }

    const floorDrop = explodeFloorDrop(this.caseDef, this.currentExplode);
    const ground = this.owner || this.peers?.length ? 0 : this.feetBottomY;
    if (!this.owner) this.roomRoot.position.y = ground + floorDrop;
    this.contactShadowMesh.position.y = ground + 0.0006 + floorDrop;
    const contactMat = this.contactShadowMesh.material as THREE.MeshBasicMaterial;
    this.contactCore.material.opacity = contactMat.opacity = 0.56 * (1 - 0.75 * this.currentExplode);

    return (
      Math.abs(this.currentExplode - target.explode) > 0.0005 ||
      Math.abs(this.currentSideOpen - target.sideOpen) > 0.0005 ||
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
    this.renderLoop?.releaseAirflowCache();
    this.pathtracerModule?.disposeCachedPathTracer(this.renderer);
    e.preventDefault();
    this.renderLoop?.cancelFrame();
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
    this.renderLoop?.releaseAirflowCache();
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

  private disposeContactTextures() {
    this.contactTex.dispose();
    this.contactCore.material.map?.dispose();
    this.contactCore.material.dispose();
  }

  private clearCaseNodes(): void {
    this.fallbackPowerButton?.removeFromParent();
    if (this.fallbackPowerButton) disposeObject3D(this.fallbackPowerButton, this.sharedEngineTextures);
    this.fallbackPowerButton = null;
    this.powerLedMaterials = [];
    this.rgbController?.detachAccents();
    disposeCaseNodes(this.caseBatches, this.caseNodes, this.caseMaterials, this.sharedEngineTextures);
    this.caseBatches = [];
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
    for (const sub of this.disposables.splice(0)) sub.dispose();
    if (this.envRebuildTimer !== null) {
      window.clearTimeout(this.envRebuildTimer);
      this.envRebuildTimer = null;
    }
    this.resizeObserver.disconnect();
    this.intersectionObserver.disconnect();
    this.renderer.domElement.removeEventListener('dblclick', this.onDoubleClick);
    this.renderer.domElement.removeEventListener('webglcontextlost', this.onContextLost);
    this.renderer.domElement.removeEventListener('webglcontextrestored', this.onContextRestored);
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

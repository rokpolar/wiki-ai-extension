import * as THREE from 'three';
import { afterEach, describe, expect, it, vi } from 'vitest';

vi.mock('../../src/engine/rendering/snapshotCapture', async (importOriginal) => ({
  ...(await importOriginal<object>()),
  captureSnapshotCanvas: vi.fn(),
}));
vi.mock('../../src/engine/simulation/systemPowerAndRgb', async (importOriginal) => ({
  ...(await importOriginal<object>()),
  objectIsPowerButton: vi.fn(() => false),
}));

import {
  PointerInteractionController,
  type PointerControllerHost,
} from '../../src/engine/core/pointerController';
import {
  InteractiveManipulationController,
  type InteractiveControllerHost,
} from '../../src/engine/core/interactiveController';
import type { SocketFrame } from '../../src/engine/assembly/matingSystem';
import { boardLocalExplodeDelta, layoutSocketAnchors, type SocketAnchorHost } from '../../src/engine/assembly/socketManager';
import { computeEffectiveFanRail, moveFanBetweenSockets, patchFanSlot } from '../../src/engine/assembly/fanSlotLayout';
import { AirflowAndMotionController, type MotionSystemHost } from '../../src/engine/simulation/airflowAndMotionController';
import { analyzeAirflow, type AirflowAnalysis, type ResolvedFanMount } from '../../src/engine/simulation/airflowAnalyzer';
import { planMounts } from '../../src/engine/assembly/hardwareMounter';
import { fanHostKindFromSocket } from '../../src/engine/simulation/fanAnimator';
import type { MountedHardwareEntry, MountMeta, SocketAnchor, TrackedNode } from '../../src/engine/core/engineInternals';
import type { ComparisonCoordinator } from '../../src/engine/core/comparisonCoordinator';
import { getCaseDefinition } from '../../src/engine/domain/caseRegistry';
import { DEFAULT_STUDIO_CONFIG } from '../../src/engine/domain/presets';
import type { AirflowConfig, BuildSelection, MountOptions, SocketId, StudioConfig } from '../../src/engine/domain/types';
import type { InteractiveSnapshot } from '../../src/engine/domain/interactionTypes';
import type { CompareSlot } from '../../src/engine/domain/multiCaseCompare';
import { captureSnapshotCanvas } from '../../src/engine/rendering/snapshotCapture';
import { poseCaseNodes, type ExplodeState } from '../../src/engine/simulation/explodeAnimator';
import { createHeadlessStudioEngine } from './studioEngineFixture';

const WIDTH = 800;
const HEIGHT = 600;
const PART_SIZE = 0.04;
const FRONT_Z = PART_SIZE / 2;
const caseDef = getCaseDefinition('ncase-m2-round');
type Vec3 = [number, number, number];

const PSU_POS: Vec3 = [0.12, 0, 0];

const frame = (name: string, position: Vec3, over: Partial<SocketFrame> = {}): SocketFrame => ({
  name,
  mountInterface: '',
  compatibleInterfaces: [],
  spineFactor: 0,
  extraTravel: [0, 0, 0],
  position: new THREE.Vector3(...position),
  quaternion: new THREE.Quaternion(),
  ...over,
});

function makeCamera(): THREE.PerspectiveCamera {
  const camera = new THREE.PerspectiveCamera(50, WIDTH / HEIGHT, 0.01, 10);
  camera.position.set(0, 0, 1);
  camera.lookAt(0, 0, 0);
  camera.updateMatrixWorld(true);
  return camera;
}

function makeCanvas() {
  type Handler = (e: Partial<PointerEvent>) => void;
  const handlers = new Map<string, Set<Handler>>();
  const el = {
    style: { cursor: '' },
    addEventListener: (t: string, h: Handler) => {
      if (!handlers.has(t)) handlers.set(t, new Set());
      handlers.get(t)!.add(h);
    },
    removeEventListener: (t: string, h: Handler) => handlers.get(t)?.delete(h),
    getBoundingClientRect: () => ({ left: 0, top: 0, width: WIDTH, height: HEIGHT }),
  };
  const fire = (t: string, e: Partial<PointerEvent> = {}) =>
    handlers.get(t)?.forEach((h) => h({ button: 0, pointerType: 'mouse', isPrimary: true, clientX: 0, clientY: 0, ...e }));
  return { el: el as unknown as HTMLCanvasElement, fire };
}

/** Projected client coordinates of a part's camera-facing front face. */
function clientAt(camera: THREE.Camera, at: Vec3, delta: Vec3 = [0, 0, 0]) {
  const ndc = new THREE.Vector3(at[0] + delta[0], at[1] + delta[1], FRONT_Z + delta[2]).project(camera);
  return { clientX: ((ndc.x + 1) / 2) * WIDTH, clientY: ((1 - ndc.y) / 2) * HEIGHT };
}

function addSocket(sockets: Map<SocketId, SocketAnchor>, root: THREE.Group, id: SocketId, f: SocketFrame, parentSocket?: SocketId) {
  const anchor = new THREE.Group();
  anchor.name = id;
  anchor.position.copy(f.position);
  anchor.quaternion.copy(f.quaternion);
  root.add(anchor);
  const sock: SocketAnchor = { id, anchor, frame: f, basePosition: f.position.clone(), parentSocket };
  sockets.set(id, sock);
  return sock;
}

function mountPart(
  sockets: Map<SocketId, SocketAnchor>,
  mounted: Map<SocketId, MountedHardwareEntry>,
  meta: Map<SocketId, MountMeta>,
  socketId: SocketId,
  m: MountMeta,
  pooled = false,
): THREE.Group {
  mounted.get(socketId)?.group.removeFromParent();
  const group = new THREE.Group();
  group.name = `hw_${socketId}_${m.partId}`;
  group.add(new THREE.Mesh(new THREE.BoxGeometry(PART_SIZE, PART_SIZE, PART_SIZE), new THREE.MeshBasicMaterial()));
  sockets.get(socketId)!.anchor.add(group);
  mounted.set(socketId, { group, pooled });
  meta.set(socketId, m);
  return group;
}

const PSU_A: MountMeta = { category: 'psu', label: '파워', partId: 'sf1000', partName: 'SF1000' };
const PSU_B: MountMeta = { category: 'psu', label: '파워', partId: 'sf750', partName: 'SF750' };

const MOUNT_OPTIONS = {
  psuPosition: 'front', psuFlip: false, gpuMountMode: 'horizontal', fanTopDirection: 'exhaust',
  fanRearDirection: 'exhaust', fanRailOffsetMm: 0, aioHoseOrientationDeg: 0, coolerOrientationDeg: 0,
} as MountOptions;

/** Standalone manipulation controller wired to a fake engine (controls flag, sockets, case nodes). */
function makeInteractive(nodes: TrackedNode[] = []) {
  const domElement = makeCanvas();
  const camera = makeCamera();
  const socketRoot = new THREE.Group();
  const sockets = new Map<SocketId, SocketAnchor>();
  const mounted = new Map<SocketId, MountedHardwareEntry>();
  const meta = new Map<SocketId, MountMeta>();
  addSocket(sockets, socketRoot, 'socket_psu_sfx', frame('socket_psu_sfx', PSU_POS, { mountInterface: 'psu.sfx.v1' }));
  mountPart(sockets, mounted, meta, 'socket_psu_sfx', PSU_A);
  const controls = { enabled: true };
  const state = { sideOpen: false };
  const invalidate = vi.fn();
  const selection: BuildSelection = { mobo: null, ram: null, gpu: null, psu: 'sf1000', cooler: null, fan_top: null, fan_rear: null };
  const host: InteractiveControllerHost = {
    domElement: domElement.el,
    camera,
    raycaster: new THREE.Raycaster(),
    socketRoot,
    getCaseDef: () => caseDef,
    getCaseNodes: () => nodes,
    getShellBounds: () => new THREE.Box3(new THREE.Vector3(-0.25, -0.25, -0.2), new THREE.Vector3(0.25, 0.25, 0.2)),
    getCaseOpacity: () => 1,
    getSockets: () => sockets,
    getMountedHardware: () => mounted,
    getMountMeta: () => meta,
    getMountOptions: () => MOUNT_OPTIONS,
    getSelection: () => selection,
    isInteractiveAllowed: () => true,
    isSidePanelOpen: () => state.sideOpen,
    setControlsEnabled: (enabled) => { controls.enabled = enabled; },
    commitMountOptions: vi.fn(),
    markLayoutDirty: vi.fn(),
    onStateChange: vi.fn(),
    invalidate,
  };
  const ctrl = new InteractiveManipulationController(host);
  ctrl.setEnabled(true);
  /** Mirrors the engine: `layoutSocketAnchors(...)` resets anchors, then the offset post-pass runs once. */
  const relayout = () => {
    for (const sock of sockets.values()) sock.anchor.position.copy(sock.basePosition);
    ctrl.applyAnchorOffsets();
  };
  return { ctrl, host, controls, state, sockets, mounted, meta, socketRoot, camera, canvas: domElement, invalidate, relayout };
}

function settle(ctrl: InteractiveManipulationController, steps = 200): void {
  for (let i = 0; i < steps; i++) if (!ctrl.animate(1 / 30)) break;
}

function makeCaseNode(label: string, partGroup: number, visible = true): TrackedNode {
  const object = new THREE.Object3D();
  object.position.set(0.01, 0.02, 0.03);
  object.visible = visible;
  return {
    kind: 'case',
    object,
    basePosition: object.position.clone(),
    travelMeters: new THREE.Vector3(),
    partGroup,
    label,
    userHidden: false,
    spineFactor: 0,
  };
}

/** Three coplanar front fan sockets in a vertical bracket row (inferred rail, 120 mm pitch). */
const FAN_FRONT_IDS = ['socket_fan_front_1', 'socket_fan_front_2', 'socket_fan_front_3'] as const;
const FAN_FRONT_POS: Record<(typeof FAN_FRONT_IDS)[number], Vec3> = {
  socket_fan_front_1: [-0.12, 0, 0],
  socket_fan_front_2: [-0.12, 0.12, 0],
  socket_fan_front_3: [-0.12, 0.24, 0],
};
const FAN_PART = 'nf-a12x25-brown';
/** Fan datum +Y (airflow normal) faces the camera (+Z), so the row is coplanar on the front face. */
const FACING_FRONT = new THREE.Quaternion().setFromUnitVectors(new THREE.Vector3(0, 1, 0), new THREE.Vector3(0, 0, 1));
const fanMeta = (): MountMeta => ({ category: 'fan_top', label: '팬', partId: FAN_PART, partName: 'NF-A12x25' });

function addFrontFanSockets(sockets: Map<SocketId, SocketAnchor>, root: THREE.Group): void {
  for (const id of FAN_FRONT_IDS) {
    addSocket(sockets, root, id, frame(id, FAN_FRONT_POS[id], { mountInterface: 'fan.120.v1', quaternion: FACING_FRONT.clone() }));
  }
}

const caseFramesOf = (sockets: ReadonlyMap<SocketId, SocketAnchor>) =>
  new Map([...sockets].filter(([, s]) => !s.parentSocket).map(([id, s]) => [id, s.frame] as const));

type EngineSetup = (
  sockets: Map<SocketId, SocketAnchor>,
  socketRoot: THREE.Group,
  mounted: Map<SocketId, MountedHardwareEntry>,
  meta: Map<SocketId, MountMeta>,
) => void;

/** Headless StudioEngine with a real interactive controller and one PSU mounted in front of the camera. */
function makeEngine(setup?: EngineSetup) {
  const canvas = makeCanvas();
  const controls = { enabled: true };
  const socketRoot = new THREE.Group();
  const cableRoot = new THREE.Group();
  const aioTubeRoot = new THREE.Group();
  const caseRoot = new THREE.Group();
  caseRoot.add(socketRoot, cableRoot, aioTubeRoot);
  const sockets = new Map<SocketId, SocketAnchor>();
  const mountedHardware = new Map<SocketId, MountedHardwareEntry>();
  const mountMeta = new Map<SocketId, MountMeta>();
  addSocket(sockets, socketRoot, 'socket_psu_sfx', frame('socket_psu_sfx', PSU_POS, { mountInterface: 'psu.sfx.v1' }));
  mountPart(sockets, mountedHardware, mountMeta, 'socket_psu_sfx', PSU_A);
  setup?.(sockets, socketRoot, mountedHardware, mountMeta);
  const invalidate = vi.fn();
  const { engine, comparison } = createHeadlessStudioEngine({
    config: { mountOptions: { ...MOUNT_OPTIONS }, showPowerCables: true },
    caseRoot,
    socketRoot,
    cableRoot,
    aioTubeRoot,
    sockets,
    mountedHardware,
    mountMeta,
    camera: makeCamera(),
    raycaster: new THREE.Raycaster(),
    controls,
    renderer: { domElement: canvas.el, getContext: () => ({ isContextLost: () => false }) },
    container: { clientWidth: WIDTH, clientHeight: HEIGHT },
    shellBounds: new THREE.Box3(new THREE.Vector3(-0.25, -0.25, -0.2), new THREE.Vector3(0.25, 0.25, 0.2)),
    isCapturing: false,
    isolatedUuid: null,
    spineAnimating: false,
    aioTubesDirty: false,
    invalidate,
    refreshSocketOverlay: vi.fn(),
    markShadowDirty: vi.fn(),
    snapshotContext: vi.fn(() => ({})),
  });
  const internals = engine as unknown as {
    interactiveController: InteractiveManipulationController;
    envController: { updateForCamera(p: THREE.Vector3): void };
    syncCableVisibility(): void;
    isCapturing: boolean;
    config: { mountOptions: MountOptions };
    sockets: Map<SocketId, SocketAnchor>;
    layoutSocketAnchors(explode: number): void;
  };
  vi.spyOn(internals.envController, 'updateForCamera').mockImplementation(() => {});
  return { engine, internals, comparison: comparison as ComparisonCoordinator, controls, cableRoot, aioTubeRoot, invalidate };
}

afterEach(() => {
  vi.mocked(captureSnapshotCanvas).mockReset();
});

describe('interactive manipulation × engine integration', () => {
  it('1. multi-touch: a second finger cancels the part drag, re-enables controls and never clicks', () => {
    const f = makeInteractive();
    const powerClick = { cancel: vi.fn(), pointerDown: vi.fn(), pointerUp: vi.fn(() => false) };
    const pointerHost = {
      domElement: f.canvas.el,
      camera: f.camera,
      scene: new THREE.Scene(),
      raycaster: new THREE.Raycaster(),
      isCapturing: () => false,
      getCaseRoot: () => new THREE.Group(),
      getCompareRoots: () => [],
      getPowerClick: () => powerClick,
      paintPowerLed: vi.fn(),
      socketsInteractive: () => false,
      pickSocket: vi.fn(() => null),
      getHoveredSocketId: () => null,
      setHoveredSocket: vi.fn(),
      clearHoveredSocket: vi.fn(),
      getSelectedSocketId: () => null,
      selectSocket: vi.fn(),
      onCompareFocus: vi.fn(),
      invalidate: vi.fn(),
      getInteractive: () => f.ctrl,
    } satisfies PointerControllerHost;
    const pointer = new PointerInteractionController(pointerHost);
    pointer.attach();

    const onPart = clientAt(f.camera, PSU_POS);
    const touch = { pointerType: 'touch' as const };
    f.canvas.fire('pointerdown', { ...touch, pointerId: 1, ...onPart });
    expect(f.controls.enabled).toBe(false);

    f.canvas.fire('pointerdown', { ...touch, pointerId: 2, isPrimary: false, clientX: 10, clientY: 10 });
    expect(f.controls.enabled).toBe(true);
    expect(f.ctrl.getSnapshot().activeDrag).toBeNull();

    // The first finger keeps moving (pinch): no drag may restart.
    f.canvas.fire('pointermove', { ...touch, pointerId: 1, ...clientAt(f.camera, PSU_POS, [0, 0.05, 0]) });
    expect(f.ctrl.getSnapshot().activeDrag).toBeNull();
    expect(f.ctrl.hasDisplacedParts()).toBe(false);

    f.canvas.fire('pointerup', { ...touch, pointerId: 2, isPrimary: false, clientX: 10, clientY: 10 });
    f.canvas.fire('pointerup', { ...touch, pointerId: 1, ...onPart });
    expect(f.ctrl.getSnapshot().selectedPart).toBeNull();
    expect(pointerHost.selectSocket).not.toHaveBeenCalled();
    expect(powerClick.pointerUp).not.toHaveBeenCalled();
    expect(f.controls.enabled).toBe(true);

    // Once every finger is up, a fresh single tap selects again.
    f.canvas.fire('pointerdown', { ...touch, pointerId: 3, ...onPart });
    f.canvas.fire('pointerup', { ...touch, pointerId: 3, ...onPart });
    expect(f.ctrl.getSnapshot().selectedPart?.socketId).toBe('socket_psu_sfx');
    pointer.dispose();
  });

  it('2. capture overlapping a drag: controls come back enabled and mountOptions stay untouched', async () => {
    const { engine, internals, controls } = makeEngine();
    engine.setInteractiveMode(true);
    const ctrl = internals.interactiveController;
    const before = structuredClone(internals.config.mountOptions);
    const camera = (engine as unknown as { camera: THREE.Camera }).camera;
    const press = { ...clientAt(camera, PSU_POS), button: 0, pointerType: 'mouse', isPrimary: true, pointerId: 1 } as PointerEvent;

    expect(ctrl.onPointerDown(press)).toBe(true);
    ctrl.onPointerMove({ ...press, ...clientAt(camera, PSU_POS, [0, 0.05, 0]) } as PointerEvent);
    expect(ctrl.getSnapshot().activeDrag).not.toBeNull();
    expect(controls.enabled).toBe(false);

    let finish!: (c: HTMLCanvasElement) => void;
    vi.mocked(captureSnapshotCanvas).mockImplementation(
      () => new Promise<HTMLCanvasElement>((resolve) => { finish = resolve; }),
    );
    const capture = engine.captureStudioSnapshotAsync(WIDTH, HEIGHT, {} as never);
    expect(internals.isCapturing).toBe(true);
    expect(controls.enabled).toBe(false);
    expect(ctrl.getSnapshot().activeDrag).toBeNull();

    ctrl.onPointerUp({ ...press, ...clientAt(camera, PSU_POS, [0, 0.05, 0]) } as PointerEvent);
    finish({} as HTMLCanvasElement);
    await capture;

    expect(internals.isCapturing).toBe(false);
    expect(controls.enabled).toBe(true);
    expect(internals.config.mountOptions).toEqual(before);
    expect(ctrl.hasDisplacedParts()).toBe(false);
    expect(ctrl.getSnapshot().selectedPart).toBeNull();
  });

  it('3. DIMM under a 90°-rotated board pulls out along boardLocalExplodeDelta and returns exactly', () => {
    const f = makeInteractive();
    const boardQuat = new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(0, 0, 1), Math.PI / 2);
    addSocket(f.sockets, f.socketRoot, 'socket_mobo_itx', frame('socket_mobo_itx', [0.2, 0.2, -0.1], { quaternion: boardQuat }));
    const base: Vec3 = [0.2, 0.15, -0.1];
    const extraTravel: Vec3 = [0, 1, 0];
    addSocket(f.sockets, f.socketRoot, 'socket_dimm_b1', frame('socket_dimm_b1', base, { extraTravel }), 'socket_mobo_itx');
    mountPart(f.sockets, f.mounted, f.meta, 'socket_dimm_b1', { category: 'ram', label: 'RAM', partId: 'test-ram', partName: 'RAM' });

    f.ctrl.selectPart('socket_dimm_b1');
    expect(f.ctrl.toggleSelectedPullOut()).toBe(true);
    settle(f.ctrl);
    f.relayout();
    const anchor = f.sockets.get('socket_dimm_b1')!.anchor;
    const moved = anchor.position.clone().sub(new THREE.Vector3(...base));
    const expectedDir = boardLocalExplodeDelta(boardQuat, extraTravel, 1).normalize();
    expect(moved.length()).toBeGreaterThan(0.01);
    expect(moved.clone().normalize().dot(expectedDir)).toBeCloseTo(1, 5);

    expect(f.ctrl.toggleSelectedPullOut()).toBe(true);
    settle(f.ctrl);
    f.relayout();
    expect(anchor.position.distanceTo(new THREE.Vector3(...base))).toBeLessThan(1e-9);
    expect(f.ctrl.hasDisplacedParts()).toBe(false);
  });

  it('4. whole-case side opening + per-panel detach compose once; non-panel visibility is preserved', () => {
    const sidePanel = caseDef.sidePanelGroups[0];
    const side = makeCaseNode('Side_Panel', sidePanel.group);
    const acPlug = makeCaseNode('Ridge_AC_plug', 1, false);
    const nodes = [side, acPlug];
    const f = makeInteractive(nodes);
    const closed: ExplodeState = { explode: 0, sideOpen: 0, spineDeltaX: 0 };
    const opened: ExplodeState = { explode: 0, sideOpen: 1, spineDeltaX: 0 };
    const fullTravelX = side.basePosition.x + sidePanel.dirX * caseDef.sidePanelTravelM;

    expect(f.ctrl.togglePanelDetach(side.object.uuid)).toBe(true);
    settle(f.ctrl);
    poseCaseNodes(nodes, caseDef, closed, null, f.ctrl.getPanelDetachStates());
    expect(side.object.position.x).toBeCloseTo(fullTravelX, 9);
    expect(side.object.visible).toBe(false);

    f.state.sideOpen = true;
    poseCaseNodes(nodes, caseDef, opened, null, f.ctrl.getPanelDetachStates());
    expect(side.object.position.x).toBeCloseTo(fullTravelX, 9); // max(sideOpen, detach), not the sum

    expect(f.ctrl.restorePanel(side.object.uuid)).toBe(true);
    expect(side.object.visible).toBe(false);
    for (let i = 0; i < 200; i++) {
      const moving = f.ctrl.animate(1 / 30);
      poseCaseNodes(nodes, caseDef, opened, null, f.ctrl.getPanelDetachStates());
      expect(side.object.position.x).toBeCloseTo(fullTravelX, 9);
      expect(side.object.visible).toBe(false);
      expect(acPlug.object.visible).toBe(false);
      if (!moving) break;
    }
    expect(f.ctrl.getPanelDetachStates().size).toBe(0);

    // Closing the side again shows the panel; the AC plug keeps its own (hidden) visibility throughout.
    poseCaseNodes(nodes, caseDef, closed, null, f.ctrl.getPanelDetachStates());
    expect(side.object.position.x).toBeCloseTo(side.basePosition.x, 9);
    expect(side.object.visible).toBe(true);
    expect(acPlug.object.visible).toBe(false);
  });

  it('5. swapping a pulled-out PSU for a cached one on the same socket reseats the new part', () => {
    const f = makeInteractive();
    f.ctrl.selectPart('socket_psu_sfx');
    f.ctrl.toggleSelectedPullOut();
    settle(f.ctrl);
    expect(f.ctrl.hasDisplacedParts()).toBe(true);

    const cachedB = mountPart(f.sockets, f.mounted, f.meta, 'socket_psu_sfx', PSU_B, true);
    f.ctrl.onSelectionChanged();
    expect(f.ctrl.hasDisplacedParts()).toBe(false);
    expect(f.ctrl.getSnapshot().selectedPart).toMatchObject({ partId: 'sf750', pulledOut: false });
    f.relayout();
    expect(f.sockets.get('socket_psu_sfx')!.anchor.position.toArray()).toEqual(PSU_POS);
    expect(cachedB.parent).toBe(f.sockets.get('socket_psu_sfx')!.anchor);
  });

  it('6. last return frame invalidates, cables come back, and compare entry resets immediately', () => {
    const { engine, internals, comparison, cableRoot, aioTubeRoot, invalidate } = makeEngine();
    aioTubeRoot.add(new THREE.Group());
    engine.setInteractiveMode(true);
    const ctrl = internals.interactiveController;

    internals.syncCableVisibility();
    expect(cableRoot.visible).toBe(true);

    engine.selectInteractivePart('socket_psu_sfx');
    expect(engine.toggleSelectedPartPullOut()).toBe(true);
    settle(ctrl);
    internals.syncCableVisibility();
    expect(cableRoot.visible).toBe(false);
    expect(aioTubeRoot.visible).toBe(false);

    expect(engine.toggleSelectedPartPullOut()).toBe(true);
    let animating = true;
    for (let i = 0; i < 200 && animating; i++) {
      invalidate.mockClear();
      animating = ctrl.animate(1 / 30);
    }
    expect(animating).toBe(false);
    expect(invalidate).toHaveBeenCalled(); // the final snap frame still requests a render
    expect(ctrl.hasDisplacedParts()).toBe(false);
    internals.syncCableVisibility();
    expect(cableRoot.visible).toBe(true);
    expect(aioTubeRoot.visible).toBe(true);

    // Pull out again, then enter compare mode: everything snaps back without animating.
    engine.selectInteractivePart('socket_psu_sfx');
    engine.toggleSelectedPartPullOut();
    ctrl.animate(1 / 30);
    expect(ctrl.hasDisplacedParts()).toBe(true);
    const sync = vi.spyOn(comparison, 'syncComparison').mockImplementation(() => {});
    engine.syncComparison([{}, {}] as unknown as CompareSlot[], () => {}, () => {});
    expect(sync).toHaveBeenCalled();
    expect(ctrl.hasDisplacedParts()).toBe(false);
    expect(ctrl.isEnabled()).toBe(false);
    expect(ctrl.animate(1 / 30)).toBe(false);
    internals.syncCableVisibility();
    expect(cableRoot.visible).toBe(true);
  });

  it('7. all-zone fan slots: per-slot part, direction and offset only touch socket_fan_front_2', () => {
    const socketRoot = new THREE.Group();
    const sockets = new Map<SocketId, SocketAnchor>();
    addFrontFanSockets(sockets, socketRoot);
    const frames = caseFramesOf(sockets);
    const mountOptions: MountOptions = {
      ...MOUNT_OPTIONS,
      fanSlots: { socket_fan_front_2: { partId: FAN_PART, direction: 'exhaust', railOffsetMm: 25 } },
    };
    const selection: BuildSelection = { mobo: null, ram: null, gpu: null, psu: null, cooler: null, fan_top: null, fan_rear: null };

    const { mounts } = planMounts(selection, sockets, frames, mountOptions, caseDef.name);
    const fanMounts = mounts.filter((m) => m.socketId.startsWith('socket_fan_front_'));
    expect(fanMounts.map((m) => [m.socketId, m.item.id])).toEqual([['socket_fan_front_2', FAN_PART]]);

    const host = {
      sockets,
      socketRoot,
      caseNodes: [],
      mountOptions,
      currentSpineDeltaX: 0,
      caseSocketFrames: frames,
      boardSocketFrames: new Map(),
      layoutDirty: false,
      refreshSocketOverlay: vi.fn(),
    } satisfies SocketAnchorHost;
    layoutSocketAnchors(host, 0);
    const rail = computeEffectiveFanRail('socket_fan_front_2', frames)!;
    expect(rail).not.toBeNull();
    for (const id of FAN_FRONT_IDS) {
      const moved = sockets.get(id)!.anchor.position.clone().sub(new THREE.Vector3(...FAN_FRONT_POS[id]));
      if (id === 'socket_fan_front_2') {
        expect(moved.distanceTo(rail.axis.clone().multiplyScalar(0.025))).toBeLessThan(1e-9);
      } else {
        expect(moved.length()).toBeLessThan(1e-9);
      }
    }
    // Front fans spin (and reverse) with the standalone-fan animator path.
    expect(fanHostKindFromSocket('socket_fan_front_2')).toBe('fan_top');
  });

  it('8. offset-only mountOptions patches re-lay anchors without remounting; part/direction changes remount', () => {
    const { engine, internals } = makeEngine((sockets, root, mounted, meta) => {
      addFrontFanSockets(sockets, root);
      mountPart(sockets, mounted, meta, 'socket_fan_front_2', fanMeta());
    });
    // The fan already sits in front_2 (explicit slot pick); only its rail offset changes below.
    internals.config.mountOptions = { ...internals.config.mountOptions, fanSlots: { socket_fan_front_2: { partId: FAN_PART } } };
    const remount = vi.spyOn(engine, 'setBuildSelection').mockImplementation(() => {});
    const relayout = vi.spyOn(internals, 'layoutSocketAnchors');
    const prev = internals.config.mountOptions;
    const anchor = internals.sockets.get('socket_fan_front_2')!.anchor;
    const rail = computeEffectiveFanRail('socket_fan_front_2', caseFramesOf(internals.sockets))!;

    engine.updateConfig({
      mountOptions: { ...prev, fanSlots: { socket_fan_front_2: { partId: FAN_PART, railOffsetMm: 40 } } },
    });
    expect(remount).not.toHaveBeenCalled();
    expect(relayout).toHaveBeenCalledTimes(1);
    const moved = anchor.position.clone().sub(new THREE.Vector3(...FAN_FRONT_POS.socket_fan_front_2));
    expect(moved.distanceTo(rail.axis.clone().multiplyScalar(0.04))).toBeLessThan(1e-9);
    expect(internals.sockets.get('socket_fan_front_1')!.anchor.position.toArray()).toEqual(FAN_FRONT_POS.socket_fan_front_1);

    // A different offset on the same part is still the fast path.
    const withOffset = internals.config.mountOptions;
    engine.updateConfig({ mountOptions: { ...withOffset, fanRailOffsetMm: 10 } });
    expect(remount).not.toHaveBeenCalled();

    // Direction change → full remount (the fan is re-seated flipped).
    engine.updateConfig({
      mountOptions: { ...withOffset, fanSlots: { socket_fan_front_2: { partId: FAN_PART, direction: 'exhaust', railOffsetMm: 40 } } },
    });
    expect(remount).toHaveBeenCalledTimes(1);

    // Part change → full remount.
    engine.updateConfig({
      mountOptions: { ...withOffset, fanSlots: { socket_fan_front_2: { partId: null, direction: 'exhaust', railOffsetMm: 40 } } },
    });
    expect(remount).toHaveBeenCalledTimes(2);

    // Any non-fan option (e.g. PSU flip) → full remount.
    engine.updateConfig({ mountOptions: { ...internals.config.mountOptions, psuFlip: true } });
    expect(remount).toHaveBeenCalledTimes(3);
  });

  it('9. engine API: selected fan offset clamps against mounted neighbours; detach commits partId null', () => {
    const { engine, internals } = makeEngine((sockets, root, mounted, meta) => {
      addFrontFanSockets(sockets, root);
      mountPart(sockets, mounted, meta, 'socket_fan_front_1', fanMeta());
      mountPart(sockets, mounted, meta, 'socket_fan_front_2', fanMeta());
    });
    const remount = vi.spyOn(engine, 'setBuildSelection').mockImplementation(() => {});
    engine.setInteractiveMode(true);
    const ctrl = internals.interactiveController;
    const slot = () => internals.config.mountOptions.fanSlots?.socket_fan_front_2;

    // Nothing selected → no-op.
    expect(engine.setSelectedFanRailOffsetMm(30)).toBe(false);
    expect(engine.detachSelectedInteractivePart()).toBe(false);

    engine.selectInteractivePart('socket_fan_front_2');
    expect(engine.setSelectedFanRailOffsetMm(30)).toBe(true);
    expect(slot()?.railOffsetMm).toBe(30);

    // front_1 sits 120 mm below: two 120 mm fans can't overlap → min 0. front_3 is empty → rail max 120.
    expect(engine.setSelectedFanRailOffsetMm(-50)).toBe(true);
    expect(slot()?.railOffsetMm).toBeCloseTo(0, 9);
    expect(engine.setSelectedFanRailOffsetMm(500)).toBe(true);
    expect(slot()?.railOffsetMm).toBe(120);
    expect(remount).not.toHaveBeenCalled(); // offset-only commits take the fast path

    expect(engine.detachSelectedInteractivePart()).toBe(true);
    expect(slot()?.partId).toBeNull();
    expect(slot()?.railOffsetMm).toBe(120);
    expect(ctrl.getSnapshot().selectedPart).toBeNull();
    expect(remount).toHaveBeenCalledTimes(1); // partId change remounts
    expect(internals.config.mountOptions.fanSlots?.socket_fan_front_1).toBeUndefined();
  });

  // ── Astra review regressions ──────────────────────────────────────────

  const EMPTY_SELECTION: BuildSelection = { mobo: null, ram: null, gpu: null, psu: null, cooler: null, fan_top: null, fan_rear: null };
  const FAN_140 = 'nf-a14x25';
  const FACING_BACK = new THREE.Quaternion().setFromUnitVectors(new THREE.Vector3(0, 1, 0), new THREE.Vector3(0, 0, -1));
  const plan = (sockets: Map<SocketId, SocketAnchor>, selection: BuildSelection, mountOptions: MountOptions) =>
    planMounts(selection, sockets, caseFramesOf(sockets), mountOptions, caseDef.name);
  const fanMountsOf = (mounts: ReturnType<typeof planMounts>['mounts']) =>
    mounts.filter((m) => m.socketId.startsWith('socket_fan_')).map((m) => [m.socketId, m.item.id]);

  it('P1-3: 120/140mm fan sockets sharing an exclusiveGroup never both mount; the loser is warned', () => {
    const root = new THREE.Group();
    const sockets = new Map<SocketId, SocketAnchor>();
    // Alternative 120 / 140 mm side mounts on the same holes.
    addSocket(sockets, root, 'socket_fan_side_1', frame('socket_fan_side_1', [0.2, 0, 0], { mountInterface: 'fan.120.v1', exclusiveGroup: 'side_fan_mount' }));
    addSocket(sockets, root, 'socket_fan_side_2', frame('socket_fan_side_2', [0.2, 0, 0], { mountInterface: 'fan.140.v1', exclusiveGroup: 'side_fan_mount' }));

    const both = plan(sockets, EMPTY_SELECTION, {
      ...MOUNT_OPTIONS,
      fanSlots: { socket_fan_side_1: { partId: FAN_PART }, socket_fan_side_2: { partId: FAN_140 } },
    });
    expect(fanMountsOf(both.mounts)).toEqual([['socket_fan_side_1', FAN_PART]]);
    expect(both.warnings).toHaveLength(1);
    expect(both.warnings[0]).toContain('socket_fan_side_2');
    expect(both.warnings[0]).toContain('side_fan_mount');

    // With the 120 mm slot emptied, the 140 mm pick takes the shared mount without a warning.
    const only140 = plan(sockets, EMPTY_SELECTION, {
      ...MOUNT_OPTIONS,
      fanSlots: { socket_fan_side_1: { partId: null }, socket_fan_side_2: { partId: FAN_140 } },
    });
    expect(fanMountsOf(only140.mounts)).toEqual([['socket_fan_side_2', FAN_140]]);
    expect(only140.warnings).toEqual([]);
  });

  it('P1-4: a single rear fan removed from / moved off rear_1 is never respawned on rear_2', () => {
    const root = new THREE.Group();
    const sockets = new Map<SocketId, SocketAnchor>();
    for (const [id, pos] of [['socket_fan_rear_1', [0, 0.06, -0.2]], ['socket_fan_rear_2', [0.12, 0.06, -0.2]]] as const) {
      addSocket(sockets, root, id, frame(id, [...pos], { mountInterface: 'fan.120.v1', quaternion: FACING_BACK.clone() }));
    }
    addFrontFanSockets(sockets, root);
    const selection: BuildSelection = { ...EMPTY_SELECTION, fan_rear: FAN_PART }; // fanCount unset → 1 fan

    const base = plan(sockets, selection, MOUNT_OPTIONS);
    expect(fanMountsOf(base.mounts)).toEqual([['socket_fan_rear_1', FAN_PART]]);

    const removed = plan(sockets, selection, { ...MOUNT_OPTIONS, ...patchFanSlot(MOUNT_OPTIONS, 'socket_fan_rear_1', { partId: null }) });
    expect(fanMountsOf(removed.mounts)).toEqual([]);
    expect(removed.warnings).toEqual([]);

    const moved = plan(sockets, selection, {
      ...MOUNT_OPTIONS,
      ...moveFanBetweenSockets(MOUNT_OPTIONS, 'socket_fan_rear_1', 'socket_fan_front_1', FAN_PART, 'exhaust'),
    });
    expect(fanMountsOf(moved.mounts)).toEqual([['socket_fan_front_1', FAN_PART]]);
    expect(moved.mounts.some((m) => m.socketId === 'socket_fan_rear_2')).toBe(false);
  });

  it('P1-6: offset-only updateConfig refreshes the socket overlay and emits a snapshot with the new offset', () => {
    const { engine, internals } = makeEngine((sockets, root, mounted, meta) => {
      addFrontFanSockets(sockets, root);
      mountPart(sockets, mounted, meta, 'socket_fan_front_2', fanMeta());
    });
    internals.config.mountOptions = { ...internals.config.mountOptions, fanSlots: { socket_fan_front_2: { partId: FAN_PART } } };
    const remount = vi.spyOn(engine, 'setBuildSelection').mockImplementation(() => {});
    const onInteractiveStateChange = vi.fn<(snapshot: InteractiveSnapshot) => void>();
    (engine as unknown as { callbacks: { onInteractiveStateChange: typeof onInteractiveStateChange } }).callbacks = { onInteractiveStateChange };
    const refreshOverlay = (engine as unknown as { refreshSocketOverlay: ReturnType<typeof vi.fn> }).refreshSocketOverlay;

    engine.setInteractiveMode(true);
    engine.selectInteractivePart('socket_fan_front_2');
    expect(internals.interactiveController.getSnapshot().selectedPart?.railOffsetMm).toBe(0);
    refreshOverlay.mockClear();
    onInteractiveStateChange.mockClear();

    engine.updateConfig({
      mountOptions: { ...internals.config.mountOptions, fanSlots: { socket_fan_front_2: { partId: FAN_PART, railOffsetMm: 40 } } },
    });
    expect(remount).not.toHaveBeenCalled();
    expect(refreshOverlay).toHaveBeenCalled();
    expect(onInteractiveStateChange).toHaveBeenCalled();
    const last = onInteractiveStateChange.mock.calls.at(-1)![0];
    expect(last.selectedPart?.socketId).toBe('socket_fan_front_2');
    expect(last.selectedPart?.railOffsetMm).toBe(40);
    expect(internals.interactiveController.getSnapshot().selectedPart?.railOffsetMm).toBe(40);
  });

  it('P1-8: per-slot add / remove / flip reaches the motion controller airflow analysis (CFM + pressure)', () => {
    const root = new THREE.Group();
    const sockets = new Map<SocketId, SocketAnchor>();
    addSocket(sockets, root, 'socket_fan_top_1', frame('socket_fan_top_1', [-0.06, 0.2, 0], { mountInterface: 'fan.120.v1' }));
    addSocket(sockets, root, 'socket_fan_top_2', frame('socket_fan_top_2', [0.06, 0.2, 0], { mountInterface: 'fan.120.v1' }));
    addFrontFanSockets(sockets, root);
    const selection: BuildSelection = { ...EMPTY_SELECTION, fan_top: FAN_PART };
    const mountedHardware = new Map<SocketId, MountedHardwareEntry>();
    const mountMeta = new Map<SocketId, MountMeta>();
    const config: StudioConfig = { ...DEFAULT_STUDIO_CONFIG, systemPowerOn: false, mountOptions: { ...MOUNT_OPTIONS } };
    const analyses: AirflowAnalysis[] = [];
    const caseRoot = new THREE.Group();
    const host = {
      caseRoot,
      hardwareRoot: new THREE.Group(),
      sockets,
      mountedHardware,
      sharedEngineTextures: new Set<THREE.Texture>(),
      mountMeta,
      getCaseId: () => caseDef.id,
      getCaseDef: () => caseDef,
      getCaseMaterials: () => null,
      getShellBounds: () => new THREE.Box3(),
      getConfig: () => config,
      getSelection: () => selection,
      getGpuProfile: () => ({}) as ReturnType<MotionSystemHost['getGpuProfile']>,
      isPowerHovered: () => false,
      onPowerToggle: vi.fn(),
      onAirflowAnalysis: (analysis: AirflowAnalysis) => analyses.push(analysis),
      releaseAirflowCache: vi.fn(),
      invalidate: vi.fn(),
    } satisfies MotionSystemHost;
    const motion = new AirflowAndMotionController(host);

    /** fanSlots → planMounts → mounted hardware → motion controller analysis. */
    const apply = (mountOptions: MountOptions): AirflowAnalysis => {
      config.mountOptions = mountOptions;
      mountedHardware.clear();
      mountMeta.clear();
      for (const m of plan(sockets, selection, mountOptions).mounts) {
        mountedHardware.set(m.socketId, { group: new THREE.Group(), pooled: false });
        mountMeta.set(m.socketId, { ...fanMeta(), partId: m.item.id });
      }
      motion.rebuildAirflow();
      return analyses.at(-1)!;
    };
    const airflow: AirflowConfig = motion.getAirflowConfig();
    const oneFanCfm = analyzeAirflow(EMPTY_SELECTION, airflow, caseDef.id, [
      { socketId: 'socket_fan_front_1', zone: 'front', partId: FAN_PART, direction: 'intake' },
    ]).intakeCfm;
    expect(oneFanCfm).toBeGreaterThan(0);
    const expectAnalysis = (got: AirflowAnalysis, fans: ResolvedFanMount[]) => {
      const want = analyzeAirflow(selection, airflow, caseDef.id, fans);
      expect([got.intakeCfm, got.exhaustCfm, got.pressureState]).toEqual([want.intakeCfm, want.exhaustCfm, want.pressureState]);
    };

    // Baseline: two top exhaust fans from the zone selection.
    const base = apply({ ...MOUNT_OPTIONS });
    expect([base.intakeCfm, base.exhaustCfm, base.pressureState]).toEqual([0, 2 * oneFanCfm, 'negative']);

    // Add a single front intake fan via its slot.
    let opts: MountOptions = { ...MOUNT_OPTIONS, ...patchFanSlot(MOUNT_OPTIONS, 'socket_fan_front_1', { partId: FAN_PART }) };
    const withFront = apply(opts);
    expect([withFront.intakeCfm, withFront.exhaustCfm]).toEqual([oneFanCfm, 2 * oneFanCfm]);
    expectAnalysis(withFront, [
      { socketId: 'socket_fan_front_1', zone: 'front', partId: FAN_PART, direction: 'intake' },
      { socketId: 'socket_fan_top_1', zone: 'top', partId: FAN_PART, direction: 'exhaust' },
      { socketId: 'socket_fan_top_2', zone: 'top', partId: FAN_PART, direction: 'exhaust' },
    ]);

    // Remove top_2 individually → intake/exhaust balance.
    opts = { ...opts, ...patchFanSlot(opts, 'socket_fan_top_2', { partId: null }) };
    const removedTop = apply(opts);
    expect([removedTop.intakeCfm, removedTop.exhaustCfm, removedTop.pressureState]).toEqual([oneFanCfm, oneFanCfm, 'balanced']);

    // Flip top_1 alone to intake (zone default stays exhaust) → no exhaust left, positive pressure.
    opts = { ...opts, ...patchFanSlot(opts, 'socket_fan_top_1', { direction: 'intake' }) };
    expect(opts.fanTopDirection).toBe('exhaust');
    const flipped = apply(opts);
    expect([flipped.intakeCfm, flipped.exhaustCfm, flipped.pressureState]).toEqual([2 * oneFanCfm, 0, 'positive']);
    expect(flipped.diagnostics.some((d) => d.title.includes('배기 팬 부재'))).toBe(true);
    expectAnalysis(flipped, [
      { socketId: 'socket_fan_front_1', zone: 'front', partId: FAN_PART, direction: 'intake' },
      { socketId: 'socket_fan_top_1', zone: 'top', partId: FAN_PART, direction: 'intake' },
    ]);
    motion.dispose();
  });
});

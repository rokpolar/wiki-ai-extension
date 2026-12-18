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
import { boardLocalExplodeDelta } from '../../src/engine/assembly/socketManager';
import type { MountedHardwareEntry, MountMeta, SocketAnchor, TrackedNode } from '../../src/engine/core/engineInternals';
import type { ComparisonCoordinator } from '../../src/engine/core/comparisonCoordinator';
import { getCaseDefinition } from '../../src/engine/domain/caseRegistry';
import type { BuildSelection, MountOptions, SocketId } from '../../src/engine/domain/types';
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

/** Headless StudioEngine with a real interactive controller and one PSU mounted in front of the camera. */
function makeEngine() {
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
});


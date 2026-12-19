import * as THREE from 'three';
import { describe, expect, it, vi } from 'vitest';
import {
  InteractiveManipulationController,
  type InteractiveControllerHost,
} from '../../src/engine/core/interactiveController';
import type { MountedHardwareEntry, MountMeta, SocketAnchor, TrackedNode } from '../../src/engine/core/engineInternals';
import type { SocketFrame } from '../../src/engine/assembly/matingSystem';
import { getCaseDefinition } from '../../src/engine/domain/caseRegistry';
import type { InteractiveSnapshot } from '../../src/engine/domain/interactionTypes';
import type { BuildSelection, MountOptions, SocketId } from '../../src/engine/domain/types';

const WIDTH = 800;
const HEIGHT = 600;
const PART_SIZE = 0.04;
const FRONT_Z = PART_SIZE / 2;
const caseDef = getCaseDefinition('ncase-m2-round');

const frame = (name: string, position: [number, number, number], over: Partial<SocketFrame> = {}): SocketFrame => ({
  name,
  mountInterface: '',
  compatibleInterfaces: [],
  spineFactor: 0,
  extraTravel: [0, 0, 0],
  position: new THREE.Vector3(...position),
  quaternion: new THREE.Quaternion(),
  ...over,
});

const POS = {
  fan: [-0.12, 0, 0] as [number, number, number],
  psu: [0.12, 0, 0] as [number, number, number],
  psuSide: [0.12, 0.1, 0] as [number, number, number],
  ram: [0, -0.12, 0] as [number, number, number],
};

interface Fixture {
  ctrl: InteractiveManipulationController;
  host: InteractiveControllerHost;
  state: { opacity: number; mountOptions: MountOptions; allowed: boolean };
  sockets: Map<SocketId, SocketAnchor>;
  mounted: Map<SocketId, MountedHardwareEntry>;
  meta: Map<SocketId, MountMeta>;
  panel: TrackedNode;
  nodes: TrackedNode[];
  snapshots: InteractiveSnapshot[];
  invalidate: ReturnType<typeof vi.fn>;
  addSocket(id: SocketId, f: SocketFrame, parentSocket?: SocketId): SocketAnchor;
  mount(socketId: SocketId, m: MountMeta): THREE.Group;
  setControlsEnabled: ReturnType<typeof vi.fn>;
  commitMountOptions: ReturnType<typeof vi.fn>;
  markLayoutDirty: ReturnType<typeof vi.fn>;
  relayout(): void;
}

function makeFixture({ panelVisible = true, enabled = true } = {}): Fixture {
  const camera = new THREE.PerspectiveCamera(50, WIDTH / HEIGHT, 0.01, 10);
  camera.position.set(0, 0, 1);
  camera.lookAt(0, 0, 0);
  camera.updateMatrixWorld(true);

  const socketRoot = new THREE.Group();
  const sockets = new Map<SocketId, SocketAnchor>();
  const addSocket = (id: SocketId, f: SocketFrame, parentSocket?: SocketId): SocketAnchor => {
    const anchor = new THREE.Group();
    anchor.name = id;
    anchor.position.copy(f.position);
    anchor.quaternion.copy(f.quaternion);
    socketRoot.add(anchor);
    const sock: SocketAnchor = { id, anchor, frame: f, basePosition: f.position.clone(), parentSocket };
    sockets.set(id, sock);
    return sock;
  };
  addSocket('socket_fan_top_1', frame('socket_fan_top_1', POS.fan, {
    mountInterface: 'fan.120.v1',
    rail: { axis: new THREE.Vector3(0, 1, 0), min: -20, max: 30 },
  }));
  addSocket('socket_psu_sfx', frame('socket_psu_sfx', POS.psu, { mountInterface: 'psu.sfx.v1' }));
  addSocket('socket_psu_sfx_side', frame('socket_psu_sfx_side', POS.psuSide, { mountInterface: 'psu.sfx.v1' }));
  addSocket('socket_dimm_a1', frame('socket_dimm_a1', POS.ram, { mountInterface: 'dimm.ddr5.v1', extraTravel: [0, 1, 0] }));

  const mounted = new Map<SocketId, MountedHardwareEntry>();
  const meta = new Map<SocketId, MountMeta>();
  const mount = (socketId: SocketId, m: MountMeta) => {
    const group = new THREE.Group();
    group.name = `hw_${socketId}`;
    group.add(new THREE.Mesh(new THREE.BoxGeometry(PART_SIZE, PART_SIZE, PART_SIZE), new THREE.MeshBasicMaterial()));
    sockets.get(socketId)!.anchor.add(group);
    mounted.set(socketId, { group, pooled: false });
    meta.set(socketId, m);
    return group;
  };
  mount('socket_fan_top_1', { category: 'fan_top', label: '상단 팬', partId: 'test-fan', partName: 'Test Fan' });
  mount('socket_psu_sfx', { category: 'psu', label: '파워', partId: 'sf1000', partName: 'SF1000 Platinum (2024) ★' });
  mount('socket_dimm_a1', { category: 'ram', label: 'RAM', partId: 'test-ram', partName: 'Test RAM' });

  const panelMesh = new THREE.Mesh(new THREE.BoxGeometry(0.5, 0.5, 0.005), new THREE.MeshBasicMaterial());
  panelMesh.position.set(0, 0, 0.15);
  panelMesh.visible = panelVisible;
  const panel: TrackedNode = {
    kind: 'case',
    object: panelMesh,
    basePosition: panelMesh.position.clone(),
    travelMeters: new THREE.Vector3(),
    partGroup: caseDef.sidePanelGroups[0].group,
    label: 'Side_Panel',
    userHidden: false,
    spineFactor: 0,
  };
  const nodes: TrackedNode[] = [panel];

  const state = {
    opacity: 1,
    allowed: true,
    mountOptions: {
      psuPosition: 'front', psuFlip: false, gpuMountMode: 'horizontal', fanTopDirection: 'exhaust',
      fanRearDirection: 'exhaust', fanRailOffsetMm: 0, aioHoseOrientationDeg: 0, coolerOrientationDeg: 0,
    } as MountOptions,
  };
  const selection: BuildSelection = { mobo: null, ram: null, gpu: null, psu: 'sf1000', cooler: null, fan_top: null, fan_rear: null };
  const snapshots: InteractiveSnapshot[] = [];
  const setControlsEnabled = vi.fn();
  const commitMountOptions = vi.fn((patch: Partial<MountOptions>) => {
    state.mountOptions = { ...state.mountOptions, ...patch };
  });
  const markLayoutDirty = vi.fn();
  const invalidate = vi.fn();

  const domElement = {
    style: { cursor: '' },
    getBoundingClientRect: () => ({ left: 0, top: 0, width: WIDTH, height: HEIGHT }),
  } as unknown as HTMLCanvasElement;

  const host: InteractiveControllerHost = {
    domElement,
    camera,
    raycaster: new THREE.Raycaster(),
    socketRoot,
    getCaseDef: () => caseDef,
    getCaseNodes: () => nodes,
    getShellBounds: () => new THREE.Box3(new THREE.Vector3(-0.25, -0.25, -0.2), new THREE.Vector3(0.25, 0.25, 0.2)),
    getCaseOpacity: () => state.opacity,
    getSockets: () => sockets,
    getMountedHardware: () => mounted,
    getMountMeta: () => meta,
    getMountOptions: () => state.mountOptions,
    getSelection: () => selection,
    isInteractiveAllowed: () => state.allowed,
    setControlsEnabled,
    commitMountOptions,
    markLayoutDirty,
    onStateChange: (s) => snapshots.push(s),
    invalidate,
  };

  const ctrl = new InteractiveManipulationController(host);
  if (enabled) ctrl.setEnabled(true);

  /** Mirrors the engine: `layoutSocketAnchors(...)` resets anchors, then the offset post-pass runs once. */
  const relayout = () => {
    for (const sock of sockets.values()) sock.anchor.position.copy(sock.basePosition);
    ctrl.applyAnchorOffsets();
  };

  return {
    ctrl, host, state, sockets, mounted, meta, panel, nodes, snapshots, invalidate, addSocket, mount,
    setControlsEnabled, commitMountOptions, markLayoutDirty, relayout,
  };
}

function toClient(camera: THREE.Camera, world: THREE.Vector3): { clientX: number; clientY: number } {
  const ndc = world.clone().project(camera);
  return { clientX: ((ndc.x + 1) / 2) * WIDTH, clientY: ((1 - ndc.y) / 2) * HEIGHT };
}

/** Pointer event aimed at the camera-facing front face of a part (or at an offset from it, in world meters). */
function ev(f: Fixture, at: [number, number, number], delta: [number, number, number] = [0, 0, 0], over: Partial<PointerEvent> = {}) {
  const world = new THREE.Vector3(at[0] + delta[0], at[1] + delta[1], FRONT_Z + delta[2]);
  return { ...toClient(f.host.camera, world), button: 0, pointerType: 'mouse', isPrimary: true, pointerId: 1, ...over } as PointerEvent;
}

function settle(ctrl: InteractiveManipulationController, steps = 120): void {
  for (let i = 0; i < steps; i++) if (!ctrl.animate(1 / 30)) break;
}

describe('InteractiveManipulationController', () => {
  it('ignores pointer events while the manipulation mode is off (or blocked by the host)', () => {
    const f = makeFixture({ enabled: false });
    expect(f.ctrl.isEnabled()).toBe(false);
    expect(f.ctrl.onPointerDown(ev(f, POS.psu))).toBe(false);
    expect(f.ctrl.onPointerMove(ev(f, POS.psu, [0, 0.05, 0]))).toBe(false);
    expect(f.ctrl.onPointerUp(ev(f, POS.psu))).toBe(false);
    expect(f.setControlsEnabled).not.toHaveBeenCalled();

    f.ctrl.setEnabled(true);
    f.state.allowed = false;
    expect(f.ctrl.onPointerDown(ev(f, POS.psu))).toBe(false);
    f.state.allowed = true;
    f.state.opacity = 0.5;
    expect(f.ctrl.onPointerDown(ev(f, POS.psu, [0, 0, 0], { button: 2 }))).toBe(false);
    expect(f.ctrl.onPointerDown(ev(f, POS.psu, [0, 0, 0], { pointerType: 'touch', isPrimary: false }))).toBe(false);
    expect(f.setControlsEnabled).not.toHaveBeenCalled();
  });

  it('detaches a clicked case panel, animates it off, and restores visibility immediately on restore', () => {
    const f = makeFixture();
    const panelClick = ev(f, [0, 0.2, 0]);
    expect(f.ctrl.onPointerDown(panelClick)).toBe(false); // orbit keeps working on panels
    expect(f.setControlsEnabled).not.toHaveBeenCalled();
    expect(f.ctrl.onPointerUp(panelClick)).toBe(true);
    expect(f.ctrl.hasCustomPanelMotion()).toBe(true);
    expect(f.ctrl.getSnapshot().detachedPanels).toEqual([
      { uuid: f.panel.object.uuid, label: 'Side_Panel', partGroup: f.panel.partGroup },
    ]);

    expect(f.ctrl.animate(1 / 60)).toBe(true);
    settle(f.ctrl);
    f.ctrl.applyPanelOffsets(0, null);
    expect(f.panel.object.visible).toBe(false);
    expect(f.panel.object.position.x).not.toBeCloseTo(0);

    expect(f.ctrl.restorePanel(f.panel.object.uuid)).toBe(true);
    expect(f.panel.object.visible).toBe(true); // no waiting for a huge dtSec frame
    expect(f.ctrl.getSnapshot().detachedPanels).toEqual([]);
    expect(f.ctrl.hasCustomPanelMotion()).toBe(true); // still easing back
    settle(f.ctrl);
    expect(f.ctrl.hasCustomPanelMotion()).toBe(false);

    // restoreAllPanels path, mid-animation
    expect(f.ctrl.togglePanelDetach(f.panel.object.uuid)).toBe(true);
    f.ctrl.animate(10);
    f.ctrl.applyPanelOffsets(0, null);
    expect(f.panel.object.visible).toBe(false);
    f.ctrl.restoreAllPanels();
    expect(f.panel.object.visible).toBe(true);
    f.ctrl.animate(10);
    expect(f.ctrl.hasCustomPanelMotion()).toBe(false);
  });

  it('selects a mounted part on click and exposes its hardware info + selection box', () => {
    const f = makeFixture({ panelVisible: false });
    expect(f.ctrl.onPointerDown(ev(f, POS.psu))).toBe(true);
    expect(f.setControlsEnabled).toHaveBeenLastCalledWith(false);
    expect(f.ctrl.onPointerUp(ev(f, POS.psu))).toBe(true);
    expect(f.setControlsEnabled).toHaveBeenLastCalledWith(true);

    const selected = f.ctrl.getSnapshot().selectedPart!;
    expect(selected).toMatchObject({
      socketId: 'socket_psu_sfx',
      category: 'psu',
      partId: 'sf1000',
      pulledOut: false,
      canRotate: true,
      rotateLabel: 'PSU 팬 반전',
      hasRail: false,
    });
    expect(selected.snapTargets.map((t) => t.socketId)).toEqual(['socket_psu_sfx_side']);
    expect(f.ctrl.overlay.selectedBox.visible).toBe(true);
    expect(f.snapshots.at(-1)?.selectedPart?.socketId).toBe('socket_psu_sfx');

    // Clicking empty space clears the selection.
    const empty = ev(f, [0.3, 0.3, 0]);
    expect(f.ctrl.onPointerDown(empty)).toBe(false);
    expect(f.ctrl.onPointerUp(empty)).toBe(true);
    expect(f.ctrl.getSnapshot().selectedPart).toBeNull();
    expect(f.ctrl.overlay.selectedBox.visible).toBe(false);
  });

  it('pulls the selected part out through the anchor offset layer and returns it exactly', () => {
    const f = makeFixture({ panelVisible: false });
    f.ctrl.selectPart('socket_dimm_a1');
    expect(f.ctrl.hasDisplacedParts()).toBe(false);
    expect(f.ctrl.toggleSelectedPullOut()).toBe(true);
    expect(f.ctrl.hasDisplacedParts()).toBe(true);
    expect(f.ctrl.getSnapshot().selectedPart?.pulledOut).toBe(true);

    settle(f.ctrl);
    f.relayout();
    const anchor = f.sockets.get('socket_dimm_a1')!.anchor;
    expect(anchor.position.y).toBeCloseTo(POS.ram[1] + 0.095, 5);
    // the PSU anchor is untouched
    expect(f.sockets.get('socket_psu_sfx')!.anchor.position.toArray()).toEqual(POS.psu);

    expect(f.ctrl.toggleSelectedPullOut()).toBe(true);
    settle(f.ctrl);
    f.relayout();
    expect(anchor.position.toArray()).toEqual(POS.ram);
    expect(f.ctrl.hasDisplacedParts()).toBe(false);
  });

  it('rotates the selected part by committing the next mount-option patch', () => {
    const f = makeFixture({ panelVisible: false });
    expect(f.ctrl.rotateSelectedPart()).toBe(false);
    f.ctrl.selectPart('socket_psu_sfx');
    expect(f.ctrl.rotateSelectedPart()).toBe(true);
    expect(f.commitMountOptions).toHaveBeenLastCalledWith({ psuFlip: true });
    expect(f.ctrl.getSnapshot().selectedPart?.rotateLabel).toBe('PSU 팬 원위치');

    f.ctrl.selectPart('socket_fan_top_1');
    expect(f.ctrl.rotateSelectedPart()).toBe(true);
    // Fans flip per slot: only this socket's direction override changes.
    expect(f.commitMountOptions).toHaveBeenLastCalledWith({ fanSlots: { socket_fan_top_1: { direction: 'intake' } } });
    expect(f.ctrl.getSnapshot().selectedPart?.rotateLabel).toBe('배기로 반전');

    f.ctrl.selectPart('socket_dimm_a1');
    expect(f.ctrl.rotateSelectedPart()).toBe(false);
  });

  it('drags a rail-mounted fan, previews the anchor offset and commits its per-slot railOffsetMm on release', () => {
    const f = makeFixture({ panelVisible: false });
    expect(f.ctrl.onPointerDown(ev(f, POS.fan))).toBe(true);
    expect(f.setControlsEnabled).toHaveBeenLastCalledWith(false);

    expect(f.ctrl.onPointerMove(ev(f, POS.fan, [0, 0.05, 0]))).toBe(true);
    expect(f.ctrl.getSnapshot().activeDrag).toMatchObject({ kind: 'rail', socketId: 'socket_fan_top_1', railOffsetMm: 30 });
    expect(f.ctrl.overlay.railGuide.visible).toBe(true);
    expect(f.ctrl.hasDisplacedParts()).toBe(true);

    expect(f.ctrl.onPointerMove(ev(f, POS.fan, [0, 0.012, 0]))).toBe(true);
    expect(f.ctrl.getSnapshot().activeDrag?.railOffsetMm).toBe(12);
    f.relayout();
    expect(f.sockets.get('socket_fan_top_1')!.anchor.position.y).toBeCloseTo(0.012, 6);

    expect(f.ctrl.onPointerUp(ev(f, POS.fan, [0, 0.012, 0]))).toBe(true);
    expect(f.setControlsEnabled).toHaveBeenLastCalledWith(true);
    expect(f.commitMountOptions).toHaveBeenCalledWith({ fanSlots: { socket_fan_top_1: { railOffsetMm: 12 } } });
    expect(f.ctrl.getSnapshot().activeDrag).toBeNull();
    expect(f.ctrl.overlay.railGuide.visible).toBe(false);
    expect(f.markLayoutDirty).toHaveBeenCalled();
    // The drag offset is gone: the committed mount option now owns the position.
    f.relayout();
    expect(f.sockets.get('socket_fan_top_1')!.anchor.position.y).toBeCloseTo(0, 6);
  });

  it('snap-drags an SFX PSU onto the side bracket and commits psuPosition only when dropped on target', () => {
    const f = makeFixture({ panelVisible: false });
    const toSide: [number, number, number] = [0, POS.psuSide[1] - POS.psu[1], 0];

    expect(f.ctrl.onPointerDown(ev(f, POS.psu))).toBe(true);
    // Moving away from the side bracket (screen-space snap radius is 56px) stays unsnapped.
    f.ctrl.onPointerMove(ev(f, POS.psu, [0, -0.02, 0]));
    expect(f.ctrl.getSnapshot().activeDrag).toMatchObject({ kind: 'snap', snappedSocketId: null });
    expect(f.ctrl.overlay.snapTargetCount).toBe(1);

    f.ctrl.onPointerMove(ev(f, POS.psu, [0.01, toSide[1] - 0.01, 0]));
    expect(f.ctrl.getSnapshot().activeDrag?.snappedSocketId).toBe('socket_psu_sfx_side');
    f.relayout();
    expect(f.sockets.get('socket_psu_sfx')!.anchor.position.toArray().map((v) => +v.toFixed(6))).toEqual(POS.psuSide);

    expect(f.ctrl.onPointerUp(ev(f, POS.psu, toSide))).toBe(true);
    expect(f.commitMountOptions).toHaveBeenCalledWith({ psuPosition: 'side' });
    expect(f.ctrl.overlay.snapTargetCount).toBe(0);
    expect(f.setControlsEnabled).toHaveBeenLastCalledWith(true);

    // Dropping far from any target leaves the build alone and the part returns to its seat.
    f.relayout(); // engine re-lays out after markLayoutDirty (this mock host does not remount the PSU)
    expect(f.sockets.get('socket_psu_sfx')!.anchor.position.toArray()).toEqual(POS.psu);
    f.commitMountOptions.mockClear();
    expect(f.ctrl.onPointerDown(ev(f, POS.psu))).toBe(true);
    f.ctrl.onPointerMove(ev(f, POS.psu, [0, -0.1, 0]));
    expect(f.ctrl.getSnapshot().activeDrag?.snappedSocketId).toBeNull();
    f.ctrl.onPointerUp(ev(f, POS.psu, [0, -0.1, 0]));
    expect(f.commitMountOptions).not.toHaveBeenCalled();
    f.relayout();
    expect(f.sockets.get('socket_psu_sfx')!.anchor.position.toArray()).toEqual(POS.psu);
  });

  it('pull-out drags a single-socket part and latches it out past the threshold', () => {
    const f = makeFixture({ panelVisible: false });
    // Short drag: released below 0.45 → slides back in.
    f.ctrl.onPointerDown(ev(f, POS.ram));
    f.ctrl.onPointerMove(ev(f, POS.ram, [0, 0.02, 0]));
    expect(f.ctrl.getSnapshot().activeDrag).toMatchObject({ kind: 'pullout' });
    expect(f.ctrl.getSnapshot().activeDrag!.pullOutRatio!).toBeCloseTo(0.02 / 0.095, 3);
    f.ctrl.onPointerUp(ev(f, POS.ram, [0, 0.02, 0]));
    settle(f.ctrl);
    expect(f.ctrl.hasDisplacedParts()).toBe(false);

    // Long drag: latched out.
    f.ctrl.onPointerDown(ev(f, POS.ram));
    f.ctrl.onPointerMove(ev(f, POS.ram, [0, 0.06, 0]));
    f.relayout();
    expect(f.sockets.get('socket_dimm_a1')!.anchor.position.y).toBeCloseTo(POS.ram[1] + 0.06, 4);
    expect(f.ctrl.onPointerUp(ev(f, POS.ram, [0, 0.06, 0]))).toBe(true);
    expect(f.setControlsEnabled).toHaveBeenLastCalledWith(true);
    settle(f.ctrl);
    f.relayout();
    expect(f.sockets.get('socket_dimm_a1')!.anchor.position.y).toBeCloseTo(POS.ram[1] + 0.095, 5);
    expect(f.ctrl.hasDisplacedParts()).toBe(true);
    f.ctrl.selectPart('socket_dimm_a1');
    expect(f.ctrl.getSnapshot().selectedPart?.pulledOut).toBe(true);
  });

  it('always hands the camera back on pointer cancel / leave', () => {
    const f = makeFixture({ panelVisible: false });
    f.ctrl.onPointerDown(ev(f, POS.fan));
    f.ctrl.onPointerMove(ev(f, POS.fan, [0, 0.02, 0]));
    expect(f.ctrl.getSnapshot().activeDrag?.kind).toBe('rail');
    f.ctrl.onPointerCancel();
    expect(f.setControlsEnabled).toHaveBeenLastCalledWith(true);
    expect(f.ctrl.getSnapshot().activeDrag).toBeNull();
    expect(f.ctrl.overlay.railGuide.visible).toBe(false);
    expect(f.commitMountOptions).not.toHaveBeenCalled();
    // A stray pointerup after cancel does nothing.
    expect(f.ctrl.onPointerUp(ev(f, POS.fan, [0, 0.02, 0]))).toBe(false);

    f.setControlsEnabled.mockClear();
    f.ctrl.onPointerDown(ev(f, POS.psu));
    f.ctrl.onPointerMove(ev(f, POS.psu)); // hover only, no drag yet
    f.ctrl.onPointerLeave();
    expect(f.setControlsEnabled).toHaveBeenLastCalledWith(true);
    expect(f.ctrl.getSnapshot().hovered).toBeNull();
  });

  it('updates hover targets and cursor on mouse move', () => {
    const f = makeFixture();
    expect(f.ctrl.onPointerMove(ev(f, [0, 0.2, 0]))).toBe(false);
    expect(f.ctrl.getSnapshot().hovered).toMatchObject({ kind: 'panel', uuid: f.panel.object.uuid });
    expect(f.host.domElement.style.cursor).toBe('pointer');
    expect(f.ctrl.overlay.hoverBox.visible).toBe(true);

    f.panel.object.visible = false;
    f.ctrl.onPointerMove(ev(f, POS.psu));
    expect(f.ctrl.getSnapshot().hovered).toMatchObject({ kind: 'part', socketId: 'socket_psu_sfx', category: 'psu' });
    expect(f.host.domElement.style.cursor).toBe('grab');

    f.ctrl.onPointerMove(ev(f, [0.3, 0.3, 0]));
    expect(f.ctrl.getSnapshot().hovered).toBeNull();
    expect(f.host.domElement.style.cursor).toBe('');
  });

  it('clears stale state on case change and on build changes', () => {
    const f = makeFixture({ panelVisible: false });
    f.ctrl.togglePanelDetach(f.panel.object.uuid);
    f.ctrl.selectPart('socket_psu_sfx');
    f.ctrl.toggleSelectedPullOut();
    expect(f.ctrl.hasCustomPanelMotion()).toBe(true);
    expect(f.ctrl.hasDisplacedParts()).toBe(true);

    f.ctrl.onCaseChanged();
    const snap = f.ctrl.getSnapshot();
    expect(snap).toMatchObject({ enabled: true, hovered: null, selectedPart: null, detachedPanels: [], activeDrag: null });
    expect(f.ctrl.hasCustomPanelMotion()).toBe(false);
    expect(f.ctrl.hasDisplacedParts()).toBe(false);
    expect(f.ctrl.overlay.selectedBox.visible).toBe(false);

    f.ctrl.selectPart('socket_psu_sfx');
    f.ctrl.toggleSelectedPullOut();
    f.mounted.delete('socket_psu_sfx');
    f.meta.delete('socket_psu_sfx');
    f.ctrl.onSelectionChanged();
    expect(f.ctrl.getSnapshot().selectedPart).toBeNull();
    expect(f.ctrl.hasDisplacedParts()).toBe(false);

    // Selecting an unmounted socket is a no-op.
    f.ctrl.selectPart('socket_psu_sfx');
    expect(f.ctrl.getSnapshot().selectedPart).toBeNull();
  });

  it('picks through panels in X-ray mode but hits the panel first when the shell is opaque', () => {
    const f = makeFixture();
    f.state.opacity = 1;
    expect(f.ctrl.onPointerDown(ev(f, POS.psu))).toBe(false);
    expect(f.setControlsEnabled).not.toHaveBeenCalled();
    expect(f.ctrl.onPointerUp(ev(f, POS.psu))).toBe(true);
    expect(f.ctrl.getSnapshot().detachedPanels).toHaveLength(1);
    f.ctrl.restoreAllPanels();
    settle(f.ctrl);

    f.state.opacity = 0.5;
    expect(f.ctrl.onPointerDown(ev(f, POS.psu))).toBe(true);
    expect(f.setControlsEnabled).toHaveBeenLastCalledWith(false);
    expect(f.ctrl.onPointerUp(ev(f, POS.psu))).toBe(true);
    expect(f.ctrl.getSnapshot().selectedPart?.socketId).toBe('socket_psu_sfx');
    expect(f.ctrl.getSnapshot().detachedPanels).toHaveLength(0);
  });

  it('setEnabled(false) drops drag/hover/selection but keeps opened panels; resetAll restores everything', () => {
    const f = makeFixture({ panelVisible: false });
    f.ctrl.togglePanelDetach(f.panel.object.uuid);
    f.ctrl.selectPart('socket_dimm_a1');
    f.ctrl.toggleSelectedPullOut();
    f.ctrl.onPointerDown(ev(f, POS.fan));
    f.ctrl.onPointerMove(ev(f, POS.fan, [0, 0.02, 0]));

    f.ctrl.setEnabled(false);
    expect(f.setControlsEnabled).toHaveBeenLastCalledWith(true);
    expect(f.ctrl.getSnapshot()).toMatchObject({ enabled: false, selectedPart: null, activeDrag: null, hovered: null });
    expect(f.ctrl.getSnapshot().detachedPanels).toHaveLength(1);
    expect(f.ctrl.hasCustomPanelMotion()).toBe(true);

    f.ctrl.setEnabled(true);
    f.ctrl.resetAll();
    settle(f.ctrl);
    expect(f.ctrl.hasCustomPanelMotion()).toBe(false);
    expect(f.ctrl.hasDisplacedParts()).toBe(false);
    expect(f.panel.object.visible).toBe(true);
  });

  it('dispose() releases the overlay and guarantees the camera controls are re-enabled', () => {
    const f = makeFixture({ panelVisible: false });
    const parent = new THREE.Group();
    parent.add(f.ctrl.overlay.root);
    f.ctrl.onPointerDown(ev(f, POS.psu));
    expect(f.setControlsEnabled).toHaveBeenLastCalledWith(false);

    f.ctrl.dispose();
    expect(f.setControlsEnabled).toHaveBeenLastCalledWith(true);
    expect(f.ctrl.overlay.isDisposed).toBe(true);
    expect(f.ctrl.overlay.root.parent).toBeNull();
    expect(f.ctrl.isEnabled()).toBe(false);
    expect(f.ctrl.onPointerDown(ev(f, POS.psu))).toBe(false);
    expect(f.ctrl.animate(1)).toBe(false);
    expect(() => f.ctrl.dispose()).not.toThrow();
  });
  it('P1-2: a capture starting mid-drag cancels on pointerup without committing or selecting', () => {
    const f = makeFixture({ panelVisible: false });
    const toSide: [number, number, number] = [0, POS.psuSide[1] - POS.psu[1], 0];
    f.ctrl.onPointerDown(ev(f, POS.psu));
    f.ctrl.onPointerMove(ev(f, POS.psu, toSide));
    expect(f.ctrl.getSnapshot().activeDrag?.snappedSocketId).toBe('socket_psu_sfx_side');

    f.state.allowed = false; // capture / compare / sandbox kicked in
    expect(f.ctrl.onPointerUp(ev(f, POS.psu, toSide))).toBe(true);
    expect(f.commitMountOptions).not.toHaveBeenCalled();
    expect(f.setControlsEnabled).toHaveBeenLastCalledWith(true);
    expect(f.ctrl.getSnapshot().activeDrag).toBeNull();
    expect(f.ctrl.overlay.snapTargetCount).toBe(0);

    // A plain click (no drag) released during capture does not select either.
    f.state.allowed = true;
    f.ctrl.onPointerDown(ev(f, POS.psu));
    f.state.allowed = false;
    f.ctrl.onPointerUp(ev(f, POS.psu));
    expect(f.ctrl.getSnapshot().selectedPart).toBeNull();
    expect(f.setControlsEnabled).toHaveBeenLastCalledWith(true);
  });

  it('P1-3: pulls a board child socket out along the rotated parent board axis', () => {
    const f = makeFixture({ panelVisible: false });
    const boardQuat = new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(0, 0, 1), Math.PI / 2);
    f.addSocket('socket_mobo_itx', frame('socket_mobo_itx', [0.2, 0.2, -0.1], { quaternion: boardQuat }));
    const base: [number, number, number] = [0.2, 0.15, -0.1];
    f.addSocket('socket_dimm_b1', frame('socket_dimm_b1', base, { extraTravel: [0, 1, 0] }), 'socket_mobo_itx');
    f.mount('socket_dimm_b1', { category: 'ram', label: 'RAM B', partId: 'test-ram', partName: 'Test RAM' });

    f.ctrl.selectPart('socket_dimm_b1');
    expect(f.ctrl.toggleSelectedPullOut()).toBe(true);
    settle(f.ctrl);
    f.relayout();
    // Board +Y rotated 90° about Z → socket-root −X.
    const pos = f.sockets.get('socket_dimm_b1')!.anchor.position;
    expect(pos.x).toBeCloseTo(base[0] - 0.095, 5);
    expect(pos.y).toBeCloseTo(base[1], 5);
    expect(pos.z).toBeCloseTo(base[2], 5);
  });

  it('P1-4: snaps onto a target 120mm deeper in camera depth via screen-space projection', () => {
    const f = makeFixture({ panelVisible: false });
    const side = f.sockets.get('socket_psu_sfx_side')!;
    side.anchor.position.z = -0.12;
    side.basePosition.z = -0.12;

    const press = ev(f, POS.psu);
    expect(f.ctrl.onPointerDown(press)).toBe(true);
    const anchorPx = toClient(f.host.camera, new THREE.Vector3(...POS.psu));
    const targetPx = toClient(f.host.camera, new THREE.Vector3(POS.psuSide[0], POS.psuSide[1], -0.12));
    const offset = { x: anchorPx.clientX - press.clientX, y: anchorPx.clientY - press.clientY };
    const over = { ...press, clientX: targetPx.clientX - offset.x, clientY: targetPx.clientY - offset.y } as PointerEvent;

    // The old world-space probe would stay ≥120mm away from the target (outside the 75mm radius).
    f.ctrl.onPointerMove(over);
    expect(f.ctrl.getSnapshot().activeDrag).toMatchObject({ kind: 'snap', snappedSocketId: 'socket_psu_sfx_side' });
    expect(f.ctrl.onPointerUp(over)).toBe(true);
    expect(f.commitMountOptions).toHaveBeenCalledWith({ psuPosition: 'side' });
  });

  it('P1-6: swapping the part on a socket drops its pull-out state and re-targets the hover box', () => {
    const f = makeFixture({ panelVisible: false });
    f.ctrl.onPointerMove(ev(f, POS.ram));
    expect(f.ctrl.getSnapshot().hovered).toMatchObject({ kind: 'part', socketId: 'socket_dimm_a1' });
    f.ctrl.selectPart('socket_dimm_a1');
    f.ctrl.toggleSelectedPullOut();
    settle(f.ctrl);
    expect(f.ctrl.hasDisplacedParts()).toBe(true);

    // Same part re-announced: the pull-out survives.
    f.ctrl.onSelectionChanged();
    expect(f.ctrl.hasDisplacedParts()).toBe(true);

    // Cached part A → B on the same socket.
    const oldGroup = f.mounted.get('socket_dimm_a1')!.group;
    oldGroup.removeFromParent();
    const newGroup = f.mount('socket_dimm_a1', { category: 'ram', label: 'RAM', partId: 'test-ram-b', partName: 'Test RAM B' });
    f.ctrl.onSelectionChanged();
    expect(f.ctrl.hasDisplacedParts()).toBe(false);
    expect(f.ctrl.getSnapshot().selectedPart?.pulledOut).toBe(false);
    expect(f.ctrl.getSnapshot().hovered).toMatchObject({ socketId: 'socket_dimm_a1', partName: 'Test RAM B' });
    const hoverTarget = (f.ctrl.overlay as unknown as { hover: { target: THREE.Object3D | null } }).hover.target;
    expect(hoverTarget).toBe(newGroup);
    expect(hoverTarget).not.toBe(oldGroup);
  });

  it('P1-7: resetAllImmediate snaps panels and pulled-out parts back without animating', () => {
    const f = makeFixture({ panelVisible: false });
    f.panel.object.visible = true;
    f.ctrl.togglePanelDetach(f.panel.object.uuid);
    f.ctrl.selectPart('socket_dimm_a1');
    f.ctrl.toggleSelectedPullOut();
    settle(f.ctrl);
    f.ctrl.applyPanelOffsets(0, null);
    expect(f.panel.object.visible).toBe(false);
    f.ctrl.onPointerDown(ev(f, POS.fan));
    f.ctrl.onPointerMove(ev(f, POS.fan, [0, 0.02, 0]));

    f.ctrl.resetAllImmediate();
    expect(f.panel.object.visible).toBe(true);
    expect(f.ctrl.getPanelDetachStates().size).toBe(0);
    expect(f.ctrl.hasCustomPanelMotion()).toBe(false);
    expect(f.ctrl.hasDisplacedParts()).toBe(false);
    expect(f.ctrl.animate(1 / 60)).toBe(false); // nothing left to ease
    expect(f.setControlsEnabled).toHaveBeenLastCalledWith(true);
    expect(f.commitMountOptions).not.toHaveBeenCalled();
    expect(f.snapshots.at(-1)).toMatchObject({ selectedPart: null, hovered: null, detachedPanels: [], activeDrag: null });
    f.relayout();
    expect(f.sockets.get('socket_dimm_a1')!.anchor.position.toArray()).toEqual(POS.ram);
  });

  it('P1-5: restoring a panel keeps side panels hidden while the whole-case side opening is active', () => {
    const f = makeFixture();
    let sideOpen = true;
    f.host.isSidePanelOpen = () => sideOpen;
    f.ctrl.togglePanelDetach(f.panel.object.uuid);
    settle(f.ctrl);
    f.ctrl.applyPanelOffsets(0, null);
    expect(f.panel.object.visible).toBe(false);
    f.ctrl.restorePanel(f.panel.object.uuid);
    expect(f.panel.object.visible).toBe(false);

    sideOpen = false;
    f.ctrl.togglePanelDetach(f.panel.object.uuid);
    f.ctrl.restorePanel(f.panel.object.uuid);
    expect(f.panel.object.visible).toBe(true);
    expect(f.ctrl.getPanelDetachStates().get(f.panel.object.uuid)?.target).toBe(0);
  });

  it('P1-8: the final snap frame of an animation still invalidates the render', () => {
    const f = makeFixture({ panelVisible: false });
    f.ctrl.selectPart('socket_dimm_a1');
    f.ctrl.toggleSelectedPullOut();
    let animating = true;
    for (let i = 0; i < 200 && animating; i++) {
      f.invalidate.mockClear();
      animating = f.ctrl.animate(1 / 30);
    }
    expect(animating).toBe(false);
    expect(f.invalidate).toHaveBeenCalled();
  });

  it('P2-1: clicking a hovered panel off clears its hover box immediately', () => {
    const f = makeFixture();
    const panelClick = ev(f, [0, 0.2, 0]);
    f.ctrl.onPointerMove(panelClick);
    expect(f.ctrl.getSnapshot().hovered).toMatchObject({ kind: 'panel', uuid: f.panel.object.uuid });
    expect(f.ctrl.overlay.hoverBox.visible).toBe(true);

    f.ctrl.onPointerDown(panelClick);
    expect(f.ctrl.onPointerUp(panelClick)).toBe(true);
    expect(f.ctrl.getSnapshot().detachedPanels).toHaveLength(1);
    expect(f.ctrl.getSnapshot().hovered).toBeNull();
    expect(f.ctrl.overlay.hoverBox.visible).toBe(false);
    expect(f.host.domElement.style.cursor).toBe('');
  });

  it('P2-4: an opaque fixed frame blocks picks behind it; X-ray picks through', () => {
    const f = makeFixture({ panelVisible: false });
    const frameMesh = new THREE.Mesh(new THREE.BoxGeometry(0.1, 0.1, 0.005), new THREE.MeshBasicMaterial());
    frameMesh.position.set(POS.psu[0], POS.psu[1], 0.1);
    const frameNode: TrackedNode = {
      kind: 'case', object: frameMesh, basePosition: frameMesh.position.clone(), travelMeters: new THREE.Vector3(),
      partGroup: 1, label: 'Frame_Core', userHidden: false, spineFactor: 0,
    };
    f.nodes.push(frameNode);

    f.state.opacity = 1;
    expect(f.ctrl.onPointerDown(ev(f, POS.psu))).toBe(false);
    expect(f.setControlsEnabled).not.toHaveBeenCalled();
    expect(f.ctrl.onPointerUp(ev(f, POS.psu))).toBe(false);
    expect(f.ctrl.getSnapshot().selectedPart).toBeNull();
    expect(f.ctrl.getSnapshot().detachedPanels).toHaveLength(0); // the frame itself never detaches
    f.ctrl.onPointerMove(ev(f, POS.psu));
    expect(f.ctrl.getSnapshot().hovered).toBeNull();

    f.state.opacity = 0.5;
    expect(f.ctrl.onPointerDown(ev(f, POS.psu))).toBe(true);
    expect(f.ctrl.onPointerUp(ev(f, POS.psu))).toBe(true);
    expect(f.ctrl.getSnapshot().selectedPart?.socketId).toBe('socket_psu_sfx');
  });

  it('P2-5: a fan rail drag previews only the dragged fan (per-slot offsets, clamped to its own rail)', () => {
    const f = makeFixture({ panelVisible: false });
    const fan2Base: [number, number, number] = [-0.2, -0.15, 0];
    f.addSocket('socket_fan_top_2', frame('socket_fan_top_2', fan2Base, {
      mountInterface: 'fan.120.v1',
      rail: { axis: new THREE.Vector3(0, 1, 0), min: -10, max: 20 },
    }));

    f.ctrl.onPointerDown(ev(f, POS.fan));
    f.ctrl.onPointerMove(ev(f, POS.fan, [0, 0.012, 0]));
    expect(f.ctrl.getSnapshot().activeDrag?.railOffsetMm).toBe(12);
    f.relayout();
    expect(f.sockets.get('socket_fan_top_1')!.anchor.position.y).toBeCloseTo(0.012, 6);
    expect(f.sockets.get('socket_fan_top_2')!.anchor.position.y).toBeCloseTo(fan2Base[1], 6);

    f.ctrl.onPointerMove(ev(f, POS.fan, [0, 0.05, 0]));
    expect(f.ctrl.getSnapshot().activeDrag?.railOffsetMm).toBe(30);
    f.relayout();
    expect(f.sockets.get('socket_fan_top_1')!.anchor.position.y).toBeCloseTo(0.03, 6);
    expect(f.sockets.get('socket_fan_top_2')!.anchor.position.y).toBeCloseTo(fan2Base[1], 6);
  });

  describe('Fan-3A: per-slot fan offsets, hybrid drag and detach', () => {
    const FAN_ID = 'nf-a12x25-brown'; // 120mm catalog fan (fan.120.v1)
    const ROW_Y = 0.2;
    /** 3-fan front bracket, 130mm pitch along X, no authored `rail_*` datum. */
    const FRONT: Record<'f1' | 'f2' | 'f3', [number, number, number]> = {
      f1: [-0.13, ROW_Y, 0],
      f2: [0, ROW_Y, 0],
      f3: [0.13, ROW_Y, 0],
    };
    const BOTTOM: [number, number, number] = [0, 0.34, 0];
    const fanMeta = (label: string): MountMeta => ({ category: 'fan_top', label, partId: FAN_ID, partName: 'NF-A12x25' });

    function bracketFixture({ mountF1 = true, withBottom = false } = {}): Fixture {
      const f = makeFixture({ panelVisible: false });
      f.addSocket('socket_fan_front_1', frame('socket_fan_front_1', FRONT.f1, { mountInterface: 'fan.120.v1' }));
      f.addSocket('socket_fan_front_2', frame('socket_fan_front_2', FRONT.f2, { mountInterface: 'fan.120.v1' }));
      f.addSocket('socket_fan_front_3', frame('socket_fan_front_3', FRONT.f3, { mountInterface: 'fan.120.v1' }));
      if (withBottom) f.addSocket('socket_fan_bottom_1', frame('socket_fan_bottom_1', BOTTOM, { mountInterface: 'fan.120.v1' }));
      if (mountF1) f.mount('socket_fan_front_1', fanMeta('전면 팬 1'));
      f.mount('socket_fan_front_2', fanMeta('전면 팬 2'));
      return f;
    }

    it('slides the middle fan on an inferred bracket rail, clamped so it never overlaps a mounted neighbour', () => {
      const f = bracketFixture();
      f.ctrl.onPointerDown(ev(f, FRONT.f2));
      // 50mm left: the mounted 120mm fan 130mm away leaves only 10mm of travel.
      f.ctrl.onPointerMove(ev(f, FRONT.f2, [-0.05, 0, 0]));
      expect(f.ctrl.getSnapshot().activeDrag).toMatchObject({
        kind: 'rail',
        socketId: 'socket_fan_front_2',
        railOffsetMm: -10,
        railRange: [-10, 130],
      });
      f.relayout();
      expect(f.sockets.get('socket_fan_front_2')!.anchor.position.x).toBeCloseTo(-0.01, 6);
      // The neighbour stays put (per-slot preview).
      expect(f.sockets.get('socket_fan_front_1')!.anchor.position.x).toBeCloseTo(FRONT.f1[0], 6);

      f.ctrl.onPointerUp(ev(f, FRONT.f2, [-0.05, 0, 0]));
      expect(f.commitMountOptions).toHaveBeenLastCalledWith({ fanSlots: { socket_fan_front_2: { railOffsetMm: -10 } } });
      expect(f.state.mountOptions.fanRailOffsetMm).toBe(0); // the shared legacy offset is untouched
    });

    it('hybrid drag: a small slide commits an offset, dropping on an empty fan slot moves the fan there', () => {
      const f = bracketFixture({ withBottom: true });
      f.ctrl.onPointerDown(ev(f, FRONT.f2));
      f.ctrl.onPointerMove(ev(f, FRONT.f2, [0.02, 0, 0]));
      expect(f.ctrl.getSnapshot().activeDrag).toMatchObject({ kind: 'rail', railOffsetMm: 20 });
      // Empty fan slots are offered as snap targets; the occupied front_1 / top_1 are not.
      expect(f.ctrl.overlay.snapTargetCount).toBe(2);
      f.ctrl.onPointerUp(ev(f, FRONT.f2, [0.02, 0, 0]));
      expect(f.commitMountOptions).toHaveBeenLastCalledWith({ fanSlots: { socket_fan_front_2: { railOffsetMm: 20 } } });

      f.relayout();
      f.ctrl.onPointerDown(ev(f, FRONT.f2));
      const toBottom: [number, number, number] = [BOTTOM[0] - FRONT.f2[0], BOTTOM[1] - FRONT.f2[1], 0];
      f.ctrl.onPointerMove(ev(f, FRONT.f2, toBottom));
      expect(f.ctrl.getSnapshot().activeDrag).toMatchObject({
        kind: 'snap',
        socketId: 'socket_fan_front_2',
        snappedSocketId: 'socket_fan_bottom_1',
      });
      expect(f.ctrl.getSnapshot().selectedPart).toBeNull();
      f.relayout();
      const pos = f.sockets.get('socket_fan_front_2')!.anchor.position;
      expect(pos.x).toBeCloseTo(BOTTOM[0], 6);
      expect(pos.y).toBeCloseTo(BOTTOM[1], 6);

      f.ctrl.onPointerUp(ev(f, FRONT.f2, toBottom));
      expect(f.commitMountOptions).toHaveBeenLastCalledWith({
        fanSlots: {
          socket_fan_front_2: { partId: null },
          socket_fan_bottom_1: { partId: FAN_ID, direction: 'intake', railOffsetMm: 0 },
        },
      });
      expect(f.ctrl.overlay.snapTargetCount).toBe(0);
    });

    it('setSelectedFanOffsetMm clamps against mounted neighbours and commits a per-slot offset', () => {
      const f = bracketFixture();
      f.ctrl.selectPart('socket_fan_front_2');
      expect(f.ctrl.getSnapshot().selectedPart).toMatchObject({
        hasRail: true,
        canDetach: true,
        railRange: [-130, 130],
        railSafeRange: [-10, 130],
        railOffsetMm: 0,
      });

      expect(f.ctrl.setSelectedFanOffsetMm(-80.4)).toBe(true);
      expect(f.commitMountOptions).toHaveBeenLastCalledWith({ fanSlots: { socket_fan_front_2: { railOffsetMm: -10 } } });
      expect(f.ctrl.getSnapshot().selectedPart).toMatchObject({ railOffsetMm: -10, railSafeRange: [-10, 130] });

      expect(f.ctrl.setSelectedFanOffsetMm(45.6)).toBe(true);
      expect(f.state.mountOptions.fanSlots?.socket_fan_front_2).toEqual({ railOffsetMm: 46 });

      f.ctrl.selectPart('socket_psu_sfx');
      expect(f.ctrl.setSelectedFanOffsetMm(10)).toBe(false);
      expect(f.ctrl.getSnapshot().selectedPart).toMatchObject({ hasRail: false, canDetach: false });
    });

    it('detachSelectedPart clears a fan slot and the selection; non-fan parts are refused', () => {
      const f = bracketFixture();
      f.ctrl.selectPart('socket_psu_sfx');
      expect(f.ctrl.detachSelectedPart()).toBe(false);
      expect(f.commitMountOptions).not.toHaveBeenCalled();

      f.ctrl.selectPart('socket_fan_front_2');
      expect(f.ctrl.detachSelectedPart()).toBe(true);
      expect(f.commitMountOptions).toHaveBeenLastCalledWith({ fanSlots: { socket_fan_front_2: { partId: null } } });
      expect(f.ctrl.getSnapshot().selectedPart).toBeNull();
      expect(f.markLayoutDirty).toHaveBeenCalled();
      expect(f.ctrl.detachSelectedPart()).toBe(false); // nothing selected anymore
    });
  });
});

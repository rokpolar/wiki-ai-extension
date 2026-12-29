import * as THREE from 'three';
import { isAioCooler } from '../assembly/aioBuilder';
import {
  computeEffectiveFanRail,
  computeSafeRangeForMountedFan,
  getFanSizeMm,
  isFanSocket,
  patchFanSlot,
  resolveFanSlotOffsetMm,
  type EffectiveFanRail,
} from '../assembly/fanSlotLayout';
import { InteractionOverlayManager } from '../assembly/interactionOverlay';
import type { SocketFrame } from '../assembly/matingSystem';
import {
  computeNextRotateSpec,
  computePullOutVector,
  findNearestSnapTarget,
  findNearestSnapTargetScreen,
  findSnapTargetsForSocket,
  projectDragToRailOffsetMm,
} from '../assembly/partManipulationRules';
import { setRaycasterFromPointer } from '../assembly/socketManager';
import { formatSocketLabel } from '../assembly/socketOverlay';
import type { CaseDefinition } from '../domain/caseRegistry';
import { getCatalogItem } from '../domain/hardwareCatalog';
import type {
  ActiveDragInfo,
  InteractiveDragKind,
  InteractiveHoverTarget,
  InteractiveSnapshot,
  SelectedHardwareInfo,
  SnapTargetCandidate,
} from '../domain/interactionTypes';
import type { BuildSelection, MountOptions, SocketId, StudioConfig } from '../domain/types';
import {
  applyDetachedPanelOffsets,
  getDetachedPanelInfos,
  hasActivePanelDetach,
  isRemovableCasePanel,
  stepPanelDetachStates,
  type PanelDetachEntry,
} from '../simulation/panelInteraction';
import type { MountedHardwareEntry, MountMeta, SocketAnchor, TrackedNode } from './engineInternals';
import type { Disposable } from './pointerController';

/** Engine surface the interactive manipulation controller needs (injected so it runs without WebGL). */
export interface InteractiveControllerHost {
  domElement: HTMLCanvasElement;
  camera: THREE.PerspectiveCamera;
  raycaster: THREE.Raycaster;
  socketRoot: THREE.Group;
  getCaseDef(): CaseDefinition;
  getCaseNodes(): readonly TrackedNode[];
  getShellBounds(): THREE.Box3;
  getCaseOpacity(): number;
  getSockets(): ReadonlyMap<SocketId, SocketAnchor>;
  getMountedHardware(): ReadonlyMap<SocketId, MountedHardwareEntry>;
  getMountMeta(): ReadonlyMap<SocketId, MountMeta>;
  getMountOptions(): MountOptions;
  /** Category colors; without it a moved fan only keeps the color set on its own socket. */
  getPartFinishes?(): StudioConfig['partFinishes'];
  getSelection(): BuildSelection;
  /** `!isCapturing && !comparing && !sandboxPreview` */
  isInteractiveAllowed(): boolean;
  /** True while the whole-case side opening is active: side panels must stay hidden on per-panel restore. */
  isSidePanelOpen?: () => boolean;
  setControlsEnabled(enabled: boolean): void;
  commitMountOptions(patch: Partial<MountOptions>): void;
  markLayoutDirty(): void;
  onStateChange(snapshot: InteractiveSnapshot): void;
  invalidate(): void;
}

export const DRAG_THRESHOLD_PX = 6;
export const CLICK_SLOP_PX = 5;
/** Pull-out drags released at or beyond this ratio stay pulled out. */
export const PULL_OUT_LATCH_RATIO = 0.45;
/** Below this case opacity the shell is see-through: panels are skipped when picking. */
export const XRAY_OPACITY_THRESHOLD = 0.7;

const PULL_LERP_PER_SEC = 12;
const PULL_SNAP_EPSILON = 0.002;
const OFFSET_EPSILON = 1e-5;
const CPU_SOCKET: SocketId = 'socket_cpu';

interface PullOutEntry {
  /** Part mounted on the socket when the entry was created (a different part on the same socket drops it). */
  partId: string;
  target: 0 | 1;
  current: number;
  /** Full pull-out translation in socket-root space, frozen when the entry is created. */
  vector: THREE.Vector3;
}

type PickOwner =
  | { kind: 'panel'; node: TrackedNode }
  | { kind: 'part'; socketId: SocketId; entry: MountedHardwareEntry }
  | { kind: 'occluder' };

type PickTarget = Exclude<PickOwner, { kind: 'occluder' }>;

type PickHit = PickTarget & { point: THREE.Vector3 };

interface PendingDrag {
  pointerId: number | null;
  socketId: SocketId;
  partId: string;
  startClient: THREE.Vector2;
  startWorld: THREE.Vector3;
  plane: THREE.Plane;
  /** Anchor pose at press time (world / socket-root local). */
  anchorStartWorld: THREE.Vector3;
  anchorStartLocal: THREE.Vector3;
  /** Screen-space offset (px) from the press point to the projected anchor, for screen-space snapping. */
  anchorScreenOffsetPx?: { x: number; y: number };
  active: boolean;
  kind: InteractiveDragKind | null;
  /** Rail / snap offset (socket-root space) layered onto the anchor while dragging. */
  anchorOffset: THREE.Vector3;
  startRailOffsetMm: number;
  railOffsetMm: number;
  /** Rail the drag slides along (explicit `rail_*` datum or a rail inferred from a fan bracket row). */
  effectiveRail: EffectiveFanRail | null;
  /** Rail travel after neighbour-fan collision clamping, frozen at drag start. */
  safeRailRange: [number, number] | null;
  snapTargets: SnapTargetCandidate[];
  snappedTarget: SnapTargetCandidate | null;
  /** Snapped target's rotation in socket-root space (preview pose), or null when not snapped. */
  snappedLocalQuat: THREE.Quaternion | null;
  startPullOutRatio: number;
  pullOutRatio: number;
}

interface PendingClick {
  pointerId: number | null;
  start: THREE.Vector2;
}

type PointerLike = Pick<PointerEvent, 'clientX' | 'clientY'> &
  Partial<Pick<PointerEvent, 'button' | 'pointerType' | 'isPrimary' | 'pointerId'>>;

function isChainVisible(object: THREE.Object3D, stopAt: THREE.Object3D | null = null): boolean {
  let node: THREE.Object3D | null = object;
  while (node) {
    if (!node.visible) return false;
    if (node === stopAt) return true;
    node = node.parent;
  }
  return true;
}

/**
 * Direct manipulation of the case interior: detach panels one by one, select / rotate / pull out mounted
 * parts, slide rail-mounted fans and drag parts onto alternate sockets. Part motion is layered onto the
 * socket anchors (`applyAnchorOffsets` right after `layoutSocketAnchors`) so adapter plates move with their
 * part and restoring is exact; panel motion is layered after `poseCaseNodes` via `applyPanelOffsets`.
 */
export class InteractiveManipulationController implements Disposable {
  public readonly overlay: InteractionOverlayManager;

  private enabled = false;
  private disposed = false;
  private readonly panelStates = new Map<string, PanelDetachEntry>();
  private readonly pullOutStates = new Map<SocketId, PullOutEntry>();
  private selectedSocketId: SocketId | null = null;
  private hovered: InteractiveHoverTarget | null = null;
  private hoveredObject: THREE.Object3D | null = null;
  private pendingDrag: PendingDrag | null = null;
  private pendingPanel: (PendingClick & { uuid: string }) | null = null;
  private pendingEmptyClick: PendingClick | null = null;
  private lastEmittedKey = '';

  private readonly scratchA = new THREE.Vector3();
  private readonly scratchB = new THREE.Vector3();
  private readonly scratchQuat = new THREE.Quaternion();

  constructor(
    private readonly host: InteractiveControllerHost,
    overlay?: InteractionOverlayManager,
  ) {
    this.overlay = overlay ?? new InteractionOverlayManager();
  }

  // ── State queries ──────────────────────────────────────────────────────

  public isEnabled(): boolean {
    return this.enabled;
  }

  public setEnabled(enabled: boolean): void {
    if (this.disposed || this.enabled === enabled) return;
    this.enabled = enabled;
    if (!enabled) {
      // Detached panels / pulled-out parts stay put so the user can keep orbiting the opened build.
      this.cancelDrag();
      this.clearPointerPending();
      this.setHovered(null, null);
      this.selectedSocketId = null;
      this.overlay.setSelectedTarget(null);
      this.overlay.clearSnapTargets();
      this.overlay.clearRailGuide();
      this.setCursor('');
    }
    this.host.invalidate();
    this.emit(true);
  }

  public getSnapshot(): InteractiveSnapshot {
    return {
      enabled: this.enabled,
      hovered: this.hovered ? { ...this.hovered } : null,
      selectedPart: this.buildSelectedInfo(),
      detachedPanels: getDetachedPanelInfos(this.host.getCaseNodes(), this.panelStates),
      activeDrag: this.buildActiveDragInfo(),
    };
  }

  public getPanelDetachStates(): ReadonlyMap<string, PanelDetachEntry> {
    return this.panelStates;
  }

  /** True while any panel is (or is animating) off the case: the engine must bypass static batching. */
  public hasCustomPanelMotion(): boolean {
    return hasActivePanelDetach(this.panelStates);
  }

  /** True while any part sits away from its seat (pulled out or mid-drag): cables should be hidden. */
  public hasDisplacedParts(): boolean {
    if (this.pendingDrag?.active) return true;
    for (const entry of this.pullOutStates.values()) {
      if (entry.target === 1 || entry.current > PULL_SNAP_EPSILON) return true;
    }
    return false;
  }

  // ── Part commands ──────────────────────────────────────────────────────

  public selectPart(socketId: SocketId | null): void {
    if (this.disposed) return;
    const entry = socketId ? this.host.getMountedHardware().get(socketId) : undefined;
    const next = entry && socketId !== CPU_SOCKET ? socketId : null;
    this.selectedSocketId = next;
    this.overlay.setSelectedTarget(entry && next ? entry.group : null);
    this.host.invalidate();
    this.emit();
  }

  public toggleSelectedPullOut(): boolean {
    if (this.disposed || !this.selectedSocketId) return false;
    const entry = this.ensurePullOutEntry(this.selectedSocketId);
    if (!entry) return false;
    entry.target = entry.target === 1 ? 0 : 1;
    this.host.markLayoutDirty();
    this.host.invalidate();
    this.emit();
    return true;
  }

  public rotateSelectedPart(): boolean {
    if (this.disposed || !this.selectedSocketId) return false;
    const meta = this.host.getMountMeta().get(this.selectedSocketId);
    if (!meta) return false;
    const spec = computeNextRotateSpec(
      meta.category,
      getCatalogItem(meta.partId),
      this.host.getCaseDef().id,
      this.host.getMountOptions(),
      this.selectedSocketId,
      this.host.getSockets(),
    );
    if (!spec) return false;
    this.host.commitMountOptions(spec.patch);
    this.host.markLayoutDirty();
    this.host.invalidate();
    this.emit();
    return true;
  }

  /** Slides the selected fan to `offsetMm` on its rail (clamped against mounted neighbours) and commits it per slot. */
  public setSelectedFanOffsetMm(offsetMm: number): boolean {
    const socketId = this.selectedSocketId;
    if (this.disposed || !socketId || !isFanSocket(socketId) || !Number.isFinite(offsetMm)) return false;
    const rail = this.getEffectiveRail(socketId);
    if (!rail) return false;
    const [safeMin, safeMax] = this.getSafeFanRange(socketId, rail);
    const clamped = THREE.MathUtils.clamp(Math.round(offsetMm), safeMin, safeMax);
    this.host.commitMountOptions(patchFanSlot(this.host.getMountOptions(), socketId, { railOffsetMm: clamped }));
    this.host.markLayoutDirty();
    this.host.invalidate();
    this.emit();
    return true;
  }

  /** Removes the selected fan from its slot (`fanSlots[id].partId = null`). Other parts are not detachable here. */
  public detachSelectedPart(): boolean {
    const socketId = this.selectedSocketId;
    if (this.disposed || !socketId || !isFanSocket(socketId)) return false;
    this.host.commitMountOptions(patchFanSlot(this.host.getMountOptions(), socketId, {
      partId: null, finishId: undefined,
    }));
    this.selectPart(null);
    this.host.markLayoutDirty();
    this.host.invalidate();
    return true;
  }

  // ── Panel commands ─────────────────────────────────────────────────────

  public togglePanelDetach(uuid: string): boolean {
    if (this.disposed) return false;
    const node = this.findPanelNode(uuid);
    if (!node) return false;
    const entry = this.panelStates.get(uuid);
    if (entry?.target === 1) return this.restorePanel(uuid);
    this.panelStates.set(uuid, { target: 1, current: entry?.current ?? 0 });
    if (this.hovered?.kind === 'panel' && this.hovered.uuid === uuid) {
      // The panel is leaving: drop its hover box right away instead of chasing it off-screen.
      this.setHovered(null, null);
      this.setCursor('');
    }
    this.host.markLayoutDirty();
    this.host.invalidate();
    this.emit();
    return true;
  }

  public restorePanel(uuid: string): boolean {
    if (this.disposed) return false;
    const entry = this.panelStates.get(uuid);
    if (!entry || entry.target === 0) return false;
    entry.target = 0;
    this.restorePanelVisibility(uuid);
    this.host.markLayoutDirty();
    this.host.invalidate();
    this.emit();
    return true;
  }

  public restoreAllPanels(): void {
    if (this.disposed) return;
    let changed = false;
    for (const [uuid, entry] of this.panelStates) {
      if (entry.target === 0) continue;
      entry.target = 0;
      this.restorePanelVisibility(uuid);
      changed = true;
    }
    if (!changed) return;
    this.host.markLayoutDirty();
    this.host.invalidate();
    this.emit();
  }

  /** Cancel drags, clear hover/selection, slide every part back and re-seat every panel. */
  public resetAll(): void {
    if (this.disposed) return;
    this.cancelDrag();
    this.clearPointerPending();
    this.setHovered(null, null);
    this.selectedSocketId = null;
    this.overlay.setSelectedTarget(null);
    for (const entry of this.pullOutStates.values()) entry.target = 0;
    for (const [uuid, entry] of this.panelStates) {
      entry.target = 0;
      this.restorePanelVisibility(uuid);
    }
    this.setCursor('');
    this.host.markLayoutDirty();
    this.host.invalidate();
    this.emit();
  }

  /**
   * Snaps everything back without animation (compare mode / sandbox preview entry): drags and pointer gestures
   * are dropped, hover/selection cleared, pulled-out parts reseated and detached panels re-shown at once.
   */
  public resetAllImmediate(): void {
    if (this.disposed) return;
    this.cancelDrag();
    this.clearPointerPending();
    this.setHovered(null, null);
    this.selectedSocketId = null;
    this.pullOutStates.clear();
    for (const uuid of this.panelStates.keys()) this.restorePanelVisibility(uuid);
    this.panelStates.clear();
    this.overlay.clearAll();
    this.setCursor('');
    this.host.markLayoutDirty();
    this.host.invalidate();
    this.emit(true);
  }

  // ── Engine lifecycle hooks ─────────────────────────────────────────────

  /** The case model was swapped: every node uuid and socket id is stale. */
  public onCaseChanged(): void {
    if (this.disposed) return;
    this.cancelDrag();
    this.clearPointerPending();
    this.panelStates.clear();
    this.pullOutStates.clear();
    this.selectedSocketId = null;
    this.hovered = null;
    this.hoveredObject = null;
    this.overlay.clearAll();
    this.setCursor('');
    this.emit();
  }

  /** The build changed: drop state of sockets that no longer hold a part and re-target overlays. */
  public onSelectionChanged(): void {
    if (this.disposed) return;
    const mounted = this.host.getMountedHardware();
    const mountMeta = this.host.getMountMeta();
    const samePart = (socketId: SocketId, partId: string) =>
      mounted.has(socketId) && (mountMeta.get(socketId)?.partId ?? '') === partId;
    const drag = this.pendingDrag;
    if (drag && !samePart(drag.socketId, drag.partId)) this.cancelDrag();
    for (const [socketId, entry] of [...this.pullOutStates]) {
      if (!samePart(socketId, entry.partId)) this.pullOutStates.delete(socketId);
    }
    if (this.selectedSocketId && !mounted.has(this.selectedSocketId)) this.selectedSocketId = null;
    this.overlay.setSelectedTarget(this.selectedSocketId ? mounted.get(this.selectedSocketId)!.group : null);
    if (this.hovered?.kind === 'part') {
      const entry = mounted.get(this.hovered.socketId);
      if (!entry) {
        this.setHovered(null, null);
      } else {
        // Same socket, possibly a new part / pooled group: re-target the hover box and refresh its labels.
        this.setHovered(this.partHoverTarget(this.hovered.socketId), entry.group);
      }
    }
    this.host.markLayoutDirty();
    this.host.invalidate();
    this.emit();
  }

  /** Mount options changed outside a drag (e.g. rail offsets relaid out): refresh targets and the snapshot. */
  public onMountOptionsChanged(): void {
    if (this.disposed) return;
    this.overlay.refreshTargets();
    this.emit(true);
  }

  // ── Per-frame ──────────────────────────────────────────────────────────

  /** Eases panel detach + part pull-out. Returns true while anything is still moving. */
  public animate(dtSec: number): boolean {
    if (this.disposed) return false;
    const panels = stepPanelDetachStates(this.panelStates, dtSec);
    const pulls = this.stepPullOuts(dtSec);
    if (panels.changed || pulls.changed) {
      this.host.markLayoutDirty();
      this.overlay.refreshTargets();
      // The final snap frame reports animating=false: still request one more render to show it.
      this.host.invalidate();
    }
    return panels.animating || pulls.animating;
  }

  /** Post-pass after `poseCaseNodes(...)`. */
  public applyPanelOffsets(explode: number, isolatedUuid: string | null): void {
    if (this.disposed) return;
    applyDetachedPanelOffsets(this.host.getCaseNodes(), this.host.getCaseDef(), this.panelStates, explode, isolatedUuid);
  }

  /**
   * Post-pass right after `layoutSocketAnchors(...)`: adds pull-out and live drag offsets to the anchors.
   * Must run exactly once per layout pass (offsets are additive on the freshly laid-out pose).
   */
  public applyAnchorOffsets(): void {
    if (this.disposed) return;
    const offsets = new Map<SocketId, THREE.Vector3>();
    const add = (socketId: SocketId, v: THREE.Vector3, scale = 1) => {
      const cur = offsets.get(socketId) ?? new THREE.Vector3();
      offsets.set(socketId, cur.addScaledVector(v, scale));
    };
    const drag = this.pendingDrag?.active ? this.pendingDrag : null;
    for (const [socketId, entry] of this.pullOutStates) {
      const ratio = drag?.kind === 'pullout' && drag.socketId === socketId ? drag.pullOutRatio : entry.current;
      if (ratio > OFFSET_EPSILON) add(socketId, entry.vector, ratio);
    }
    if (drag?.kind === 'snap') add(drag.socketId, drag.anchorOffset);
    if (drag?.kind === 'rail' && (drag.snappedTarget || isFanSocket(drag.socketId))) {
      // Fans commit a per-slot offset (or move to another slot): preview only the dragged socket.
      add(drag.socketId, drag.anchorOffset);
    } else if (drag?.kind === 'rail') {
      // fanRailOffsetMm is shared by every non-fan rail socket: preview the slide on all of them, like the commit will.
      for (const [socketId, sock] of this.host.getSockets()) {
        const rail = sock.frame.rail;
        if (!rail) continue;
        const targetMm = THREE.MathUtils.clamp(drag.railOffsetMm, rail.min, rail.max);
        const baseMm = THREE.MathUtils.clamp(drag.startRailOffsetMm, rail.min, rail.max);
        const deltaM = (targetMm - baseMm) / 1000;
        if (deltaM !== 0) add(socketId, rail.axis, deltaM);
      }
    }

    if (offsets.size > 0) {
      for (const [socketId, sock] of this.host.getSockets()) {
        const own = offsets.get(socketId);
        const inherited = sock.parentSocket ? offsets.get(sock.parentSocket) : undefined;
        if (own) sock.anchor.position.add(own);
        if (inherited) sock.anchor.position.add(inherited);
      }
    }
    if (drag && drag.snappedTarget && drag.snappedLocalQuat) {
      // Preview the target slot's orientation; the next layoutSocketAnchors restores frame.quaternion.
      this.host.getSockets().get(drag.socketId)?.anchor.quaternion.copy(drag.snappedLocalQuat);
    }
    this.overlay.refreshTargets();
  }

  public updateBillboards(cameraQuaternion: THREE.Quaternion): void {
    if (this.disposed) return;
    this.overlay.updateBillboards(cameraQuaternion);
  }

  // ── Pointer state machine ──────────────────────────────────────────────

  public onPointerDown(event: PointerLike): boolean {
    if (!this.canInteract()) return false;
    if (event.pointerType === 'touch' && event.isPrimary === false) {
      // A second finger turns the gesture into pinch/rotate: give the camera back.
      this.cancelDrag();
      this.clearPointerPending();
      return false;
    }
    if ((event.button ?? 0) !== 0) return false;

    this.cancelDrag();
    this.clearPointerPending();
    const start = new THREE.Vector2(event.clientX, event.clientY);
    const pointerId = event.pointerId ?? null;
    const hit = this.pick(event);

    if (hit?.kind === 'part') {
      const sock = this.host.getSockets().get(hit.socketId);
      if (!sock) return false;
      this.host.setControlsEnabled(false);
      const normal = this.host.camera.getWorldDirection(new THREE.Vector3());
      sock.anchor.updateWorldMatrix(true, false);
      const anchorStartWorld = sock.anchor.getWorldPosition(new THREE.Vector3());
      const rect = this.host.domElement.getBoundingClientRect();
      let anchorScreenOffsetPx: { x: number; y: number } | undefined;
      if (rect.width > 0 && rect.height > 0) {
        const anchorPx = this.projectToViewportPx(anchorStartWorld, rect.width, rect.height);
        const pointerLocalPx = { x: event.clientX - rect.left, y: event.clientY - rect.top };
        anchorScreenOffsetPx = { x: anchorPx.x - pointerLocalPx.x, y: anchorPx.y - pointerLocalPx.y };
      }
      this.pendingDrag = {
        pointerId,
        socketId: hit.socketId,
        partId: this.host.getMountMeta().get(hit.socketId)?.partId ?? '',
        startClient: start,
        startWorld: hit.point.clone(),
        plane: new THREE.Plane().setFromNormalAndCoplanarPoint(normal, hit.point),
        anchorStartWorld,
        anchorStartLocal: sock.anchor.position.clone(),
        anchorScreenOffsetPx,
        active: false,
        kind: null,
        anchorOffset: new THREE.Vector3(),
        startRailOffsetMm: 0,
        railOffsetMm: 0,
        effectiveRail: null,
        safeRailRange: null,
        snapTargets: [],
        snappedTarget: null,
        snappedLocalQuat: null,
        startPullOutRatio: 0,
        pullOutRatio: 0,
      };
      this.setCursor('grabbing');
      return true;
    }
    if (hit?.kind === 'panel') {
      this.pendingPanel = { pointerId, start, uuid: hit.node.object.uuid };
      return false;
    }
    this.pendingEmptyClick = { pointerId, start };
    return false;
  }

  public onPointerMove(event: PointerLike): boolean {
    if (!this.canInteract()) return false;
    const drag = this.pendingDrag;
    if (drag) {
      if (!this.samePointer(drag.pointerId, event)) return true;
      const distance = drag.startClient.distanceTo(this.scratchClient(event));
      if (!drag.active) {
        if (distance < DRAG_THRESHOLD_PX) return true;
        if (!this.beginDrag(drag)) {
          this.cancelDrag();
          return true;
        }
      }
      this.updateDrag(drag, event);
      return true;
    }

    if (event.pointerType === 'touch' || this.pendingPanel || this.pendingEmptyClick) return false;
    const hit = this.pick(event);
    this.applyHover(hit);
    return false;
  }

  public onPointerUp(event: PointerLike): boolean {
    if (this.disposed) return false;
    const drag = this.pendingDrag;
    if (drag) {
      if (!this.samePointer(drag.pointerId, event)) return false;
      if (!this.canInteract()) {
        // Capture / compare / sandbox took over mid-gesture: drop the drag without committing or selecting.
        this.cancelDrag();
        this.host.markLayoutDirty();
        this.host.invalidate();
        this.emit();
        return true;
      }
      this.pendingDrag = null;
      this.host.setControlsEnabled(true);
      if (drag.active) this.finishDrag(drag);
      else this.selectPart(drag.socketId);
      this.overlay.clearSnapTargets();
      this.overlay.clearRailGuide();
      this.setCursor(this.hovered?.kind === 'part' ? 'grab' : this.hovered ? 'pointer' : '');
      this.host.markLayoutDirty();
      this.host.invalidate();
      this.emit();
      return true;
    }

    const up = this.scratchClient(event);
    const panel = this.pendingPanel;
    const empty = this.pendingEmptyClick;
    this.clearPointerPending();
    if (!this.canInteract()) return false;
    if (panel && this.samePointer(panel.pointerId, event) && panel.start.distanceTo(up) < CLICK_SLOP_PX) {
      return this.togglePanelDetach(panel.uuid);
    }
    if (
      empty &&
      this.samePointer(empty.pointerId, event) &&
      empty.start.distanceTo(up) < CLICK_SLOP_PX &&
      this.selectedSocketId
    ) {
      this.selectPart(null);
      return true;
    }
    return false;
  }

  public onPointerCancel(): void {
    this.abortGesture();
  }

  public onPointerLeave(): void {
    this.abortGesture();
  }

  public dispose(): void {
    if (this.disposed) return;
    this.pendingDrag = null;
    this.clearPointerPending();
    this.host.setControlsEnabled(true);
    this.setCursor('');
    this.panelStates.clear();
    this.pullOutStates.clear();
    this.selectedSocketId = null;
    this.hovered = null;
    this.hoveredObject = null;
    this.overlay.dispose();
    this.enabled = false;
    this.disposed = true;
  }

  // ── Drag internals ─────────────────────────────────────────────────────

  private beginDrag(drag: PendingDrag): boolean {
    const sock = this.host.getSockets().get(drag.socketId);
    const meta = this.host.getMountMeta().get(drag.socketId);
    if (!sock) return false;
    const rail = this.getEffectiveRail(drag.socketId);
    const snapTargets = meta ? this.computeSnapTargets(drag.socketId, meta) : [];
    drag.active = true;
    if (rail) {
      // Hybrid: slide along the rail, or hover another empty fan slot to move there.
      drag.kind = 'rail';
      drag.effectiveRail = rail;
      drag.snapTargets = snapTargets;
      const safeRange = this.getSafeFanRange(drag.socketId, rail);
      drag.safeRailRange = safeRange;
      const mountOptions = this.host.getMountOptions();
      const start = isFanSocket(drag.socketId)
        ? resolveFanSlotOffsetMm(drag.socketId, rail, mountOptions)
        : THREE.MathUtils.clamp(mountOptions.fanRailOffsetMm, rail.min, rail.max);
      drag.startRailOffsetMm = start;
      drag.railOffsetMm = start;
      const origin = drag.anchorStartLocal.clone().addScaledVector(rail.axis, -start / 1000);
      const root = this.host.socketRoot;
      root.updateWorldMatrix(true, false);
      const from = root.localToWorld(origin.clone().addScaledVector(rail.axis, safeRange[0] / 1000));
      const to = root.localToWorld(origin.clone().addScaledVector(rail.axis, safeRange[1] / 1000));
      this.overlay.setRailGuide(from, to);
      if (snapTargets.length > 0) this.overlay.setSnapTargets(snapTargets, null);
      return true;
    }
    if (snapTargets.length > 0) {
      drag.kind = 'snap';
      drag.snapTargets = snapTargets;
      this.overlay.setSnapTargets(snapTargets, null);
      return true;
    }
    const entry = this.ensurePullOutEntry(drag.socketId);
    if (!entry) {
      drag.active = false;
      return false;
    }
    drag.kind = 'pullout';
    drag.startPullOutRatio = entry.current;
    drag.pullOutRatio = entry.current;
    return true;
  }

  private updateDrag(drag: PendingDrag, event: PointerLike): void {
    const { raycaster, domElement, camera, socketRoot } = this.host;
    if (!setRaycasterFromPointer(raycaster, domElement, camera, event)) return;
    const current = raycaster.ray.intersectPlane(drag.plane, new THREE.Vector3());
    if (!current) return;
    socketRoot.updateWorldMatrix(true, false);
    const localDelta = socketRoot
      .worldToLocal(current.clone())
      .sub(socketRoot.worldToLocal(drag.startWorld.clone()));

    if (drag.kind === 'rail') {
      const rail = drag.effectiveRail;
      if (!rail) return;
      const snapped = drag.snapTargets.length > 0 ? this.updateSnappedTarget(drag, event, current) : null;
      if (snapped) {
        // Magnetic preview onto another empty fan slot.
        const targetLocal = socketRoot.worldToLocal(new THREE.Vector3().fromArray(snapped.position));
        drag.anchorOffset.copy(targetLocal).sub(drag.anchorStartLocal);
      } else {
        socketRoot.getWorldQuaternion(this.scratchQuat);
        const projected = projectDragToRailOffsetMm(drag.startWorld, current, drag.startRailOffsetMm, rail, this.scratchQuat);
        const [safeMin, safeMax] = drag.safeRailRange ?? [rail.min, rail.max];
        drag.railOffsetMm = THREE.MathUtils.clamp(projected, safeMin, safeMax);
        drag.anchorOffset.copy(rail.axis).multiplyScalar((drag.railOffsetMm - drag.startRailOffsetMm) / 1000);
      }
    } else if (drag.kind === 'snap') {
      const snapped = this.updateSnappedTarget(drag, event, current);
      if (snapped) {
        // Magnetic preview: park the anchor exactly on the candidate socket.
        const targetLocal = socketRoot.worldToLocal(new THREE.Vector3().fromArray(snapped.position));
        drag.anchorOffset.copy(targetLocal).sub(drag.anchorStartLocal);
      } else {
        drag.anchorOffset.copy(localDelta);
      }
    } else if (drag.kind === 'pullout') {
      const vector = this.pullOutStates.get(drag.socketId)?.vector;
      const lenSq = vector?.lengthSq() ?? 0;
      if (!vector || lenSq < 1e-12) return;
      drag.pullOutRatio = THREE.MathUtils.clamp(drag.startPullOutRatio + localDelta.dot(vector) / lenSq, 0, 1);
    }
    this.host.markLayoutDirty();
    this.host.invalidate();
    this.emit();
  }

  /** Screen-space (or world-space fallback) snap probe; keeps the overlay highlight in sync. */
  private updateSnappedTarget(drag: PendingDrag, event: PointerLike, current: THREE.Vector3): SnapTargetCandidate | null {
    const { domElement, camera } = this.host;
    const rect = domElement.getBoundingClientRect();
    let snapped: SnapTargetCandidate | null;
    if (rect.width > 0 && rect.height > 0) {
      // Screen-space: sockets at a different camera depth than the drag plane still snap when hovered.
      snapped = findNearestSnapTargetScreen({
        pointerPx: { x: event.clientX - rect.left, y: event.clientY - rect.top },
        anchorScreenOffsetPx: drag.anchorScreenOffsetPx,
        camera,
        viewportWidth: rect.width,
        viewportHeight: rect.height,
        candidates: drag.snapTargets,
      });
    } else {
      const worldDelta = this.scratchA.copy(current).sub(drag.startWorld);
      const probe = this.scratchB.copy(drag.anchorStartWorld).add(worldDelta);
      snapped = findNearestSnapTarget(probe, drag.snapTargets);
    }
    if (snapped?.socketId !== drag.snappedTarget?.socketId) {
      this.overlay.setSnapTargets(drag.snapTargets, snapped?.socketId ?? null);
    }
    drag.snappedTarget = snapped;
    if (snapped?.quaternion) {
      const { socketRoot } = this.host;
      socketRoot.updateWorldMatrix(true, false);
      const rootInv = socketRoot.getWorldQuaternion(new THREE.Quaternion()).invert();
      drag.snappedLocalQuat = rootInv.multiply(new THREE.Quaternion().fromArray(snapped.quaternion));
    } else {
      drag.snappedLocalQuat = null;
    }
    return snapped;
  }

  private finishDrag(drag: PendingDrag): void {
    switch (drag.kind) {
      case 'rail':
        if (drag.snappedTarget) {
          this.host.commitMountOptions(drag.snappedTarget.mountOptionPatch);
        } else if (drag.railOffsetMm !== drag.startRailOffsetMm) {
          if (isFanSocket(drag.socketId)) {
            this.host.commitMountOptions(
              patchFanSlot(this.host.getMountOptions(), drag.socketId, { railOffsetMm: drag.railOffsetMm }),
            );
          } else {
            this.host.commitMountOptions({ fanRailOffsetMm: drag.railOffsetMm });
          }
        }
        break;
      case 'snap':
        if (drag.snappedTarget) this.host.commitMountOptions(drag.snappedTarget.mountOptionPatch);
        break;
      case 'pullout': {
        const entry = this.pullOutStates.get(drag.socketId);
        if (entry) {
          entry.current = drag.pullOutRatio;
          entry.target = drag.pullOutRatio >= PULL_OUT_LATCH_RATIO ? 1 : 0;
        }
        break;
      }
      default:
        break;
    }
  }

  /** Drops an in-flight drag without committing; always hands the camera back. */
  private cancelDrag(): void {
    const drag = this.pendingDrag;
    if (!drag) return;
    this.pendingDrag = null;
    this.host.setControlsEnabled(true);
    this.overlay.clearSnapTargets();
    this.overlay.clearRailGuide();
    if (drag.active) {
      // Pull-out entries created by the drag snap back to their prior latch state.
      const entry = this.pullOutStates.get(drag.socketId);
      if (entry && entry.target === 0 && entry.current === 0) this.pullOutStates.delete(drag.socketId);
      this.host.markLayoutDirty();
    }
    this.setCursor('');
    this.host.invalidate();
  }

  private abortGesture(): void {
    if (this.disposed) return;
    const hadDrag = Boolean(this.pendingDrag);
    this.cancelDrag();
    this.clearPointerPending();
    const hadHover = Boolean(this.hovered);
    this.setHovered(null, null);
    this.setCursor('');
    if (hadDrag || hadHover) {
      this.host.invalidate();
      this.emit();
    }
  }

  private clearPointerPending(): void {
    this.pendingPanel = null;
    this.pendingEmptyClick = null;
  }

  // ── Picking / hover ────────────────────────────────────────────────────

  private pick(event: PointerLike): PickHit | null {
    const { raycaster, domElement, camera } = this.host;
    if (!setRaycasterFromPointer(raycaster, domElement, camera, event)) return null;
    const xray = this.host.getCaseOpacity() < XRAY_OPACITY_THRESHOLD;
    const owners = new Map<THREE.Object3D, PickOwner>();
    const targets: THREE.Object3D[] = [];

    if (!xray) {
      const caseDef = this.host.getCaseDef();
      for (const node of this.host.getCaseNodes()) {
        if (node.kind !== 'case' || !isChainVisible(node.object)) continue;
        // Opaque fixed frame pieces block picks behind them; they are never clicked off themselves.
        owners.set(node.object, isRemovableCasePanel(node, caseDef) ? { kind: 'panel', node } : { kind: 'occluder' });
        targets.push(node.object);
      }
    }
    for (const [socketId, entry] of this.host.getMountedHardware()) {
      if (socketId === CPU_SOCKET || !isChainVisible(entry.group)) continue;
      owners.set(entry.group, { kind: 'part', socketId, entry });
      targets.push(entry.group);
    }
    if (targets.length === 0) return null;
    // Anchors may have moved since the last render (layout / offset passes): pick against fresh matrices.
    for (const target of targets) target.updateWorldMatrix(true, true);

    for (const hit of raycaster.intersectObjects(targets, true)) {
      let node: THREE.Object3D | null = hit.object;
      while (node && !owners.has(node)) node = node.parent;
      if (!node || !isChainVisible(hit.object, node)) continue;
      const owner = owners.get(node)!;
      if (owner.kind === 'occluder') return null;
      return { ...owner, point: hit.point.clone() };
    }
    return null;
  }

  private applyHover(hit: PickHit | null): void {
    if (!hit) {
      this.setHovered(null, null);
      this.setCursor('');
    } else if (hit.kind === 'panel') {
      this.setHovered({ kind: 'panel', uuid: hit.node.object.uuid, label: hit.node.label }, hit.node.object);
      this.setCursor('pointer');
    } else {
      this.setHovered(this.partHoverTarget(hit.socketId), hit.entry.group);
      this.setCursor('grab');
    }
  }

  private partHoverTarget(socketId: SocketId): InteractiveHoverTarget {
    const meta = this.host.getMountMeta().get(socketId);
    return {
      kind: 'part',
      socketId,
      category: meta?.category ?? 'mobo',
      label: meta?.label ?? formatSocketLabel(socketId, this.host.getCaseDef().id),
      partName: meta?.partName ?? '',
    };
  }

  private setHovered(target: InteractiveHoverTarget | null, object: THREE.Object3D | null): void {
    const before = this.hoverKey(this.hovered);
    const nextKey = this.hoverKey(target);
    // Same target, same object: skip the overlay Box3 refit on every pointer move.
    if (before === nextKey && this.hoveredObject === object) {
      this.hovered = target;
      return;
    }
    this.hovered = target;
    this.hoveredObject = object;
    this.overlay.setHoverTarget(object, target?.kind ?? 'part');
    this.host.invalidate();
    this.emit();
  }

  private hoverKey(target: InteractiveHoverTarget | null): string {
    if (!target) return '';
    return target.kind === 'panel' ? `panel:${target.uuid}` : `part:${target.socketId}`;
  }

  // ── Helpers ────────────────────────────────────────────────────────────

  private canInteract(): boolean {
    return !this.disposed && this.enabled && this.host.isInteractiveAllowed();
  }

  private samePointer(pointerId: number | null, event: PointerLike): boolean {
    return pointerId === null || event.pointerId === undefined || event.pointerId === pointerId;
  }

  private scratchClient(event: PointerLike): THREE.Vector2 {
    return new THREE.Vector2(event.clientX, event.clientY);
  }

  private setCursor(cursor: string): void {
    const style = this.host.domElement?.style;
    if (style && style.cursor !== cursor) style.cursor = cursor;
  }

  private projectToViewportPx(world: THREE.Vector3, width: number, height: number): { x: number; y: number } {
    const camera = this.host.camera;
    camera.updateMatrixWorld();
    const ndc = this.scratchA.copy(world).project(camera);
    return { x: (ndc.x * 0.5 + 0.5) * width, y: (-ndc.y * 0.5 + 0.5) * height };
  }

  private findPanelNode(uuid: string): TrackedNode | null {
    const caseDef = this.host.getCaseDef();
    return this.host.getCaseNodes().find((n) => n.object.uuid === uuid && isRemovableCasePanel(n, caseDef)) ?? null;
  }

  private restorePanelVisibility(uuid: string): void {
    const node = this.host.getCaseNodes().find((n) => n.object.uuid === uuid);
    if (!node) return;
    const sideOpen = this.host.isSidePanelOpen?.() ?? false;
    // The whole-case side opening owns side panel visibility: don't pop them back in over it.
    if (sideOpen && this.host.getCaseDef().sidePanelGroups.some((p) => p.group === node.partGroup)) return;
    node.object.visible = !node.userHidden;
  }

  private ensurePullOutEntry(socketId: SocketId): PullOutEntry | null {
    const existing = this.pullOutStates.get(socketId);
    if (existing) return existing;
    const sock = this.host.getSockets().get(socketId);
    if (!sock) return null;
    const center = this.host.getShellBounds().getCenter(new THREE.Vector3());
    // Board sockets author extraTravel in board space: rotate it by the parent (board) anchor pose.
    const parentQuaternion = sock.parentSocket
      ? this.host.getSockets().get(sock.parentSocket)?.anchor.quaternion
      : undefined;
    const vector = computePullOutVector(sock.anchor, sock.frame, center, undefined, {
      parentQuaternion,
      socketRoot: this.host.socketRoot,
    });
    const entry: PullOutEntry = {
      partId: this.host.getMountMeta().get(socketId)?.partId ?? '',
      target: 0,
      current: 0,
      vector,
    };
    this.pullOutStates.set(socketId, entry);
    return entry;
  }

  private stepPullOuts(dtSec: number): { changed: boolean; animating: boolean } {
    const lerpRate = Math.min(1, Math.max(0, dtSec) * PULL_LERP_PER_SEC);
    let changed = false;
    let animating = false;
    for (const [socketId, entry] of this.pullOutStates) {
      if (this.pendingDrag?.active && this.pendingDrag.kind === 'pullout' && this.pendingDrag.socketId === socketId) {
        continue;
      }
      const before = entry.current;
      if (Math.abs(entry.current - entry.target) > PULL_SNAP_EPSILON) {
        entry.current += (entry.target - entry.current) * lerpRate;
      }
      if (Math.abs(entry.current - entry.target) <= PULL_SNAP_EPSILON) entry.current = entry.target;
      else animating = true;
      if (entry.current !== before) changed = true;
      if (entry.target === 0 && entry.current === 0) this.pullOutStates.delete(socketId);
    }
    return { changed, animating };
  }

  private computeSnapTargets(socketId: SocketId, meta: MountMeta): SnapTargetCandidate[] {
    const sockets = this.host.getSockets();
    const claimedExclusiveGroups = new Set<string>();
    for (const id of this.host.getMountedHardware().keys()) {
      if (id === socketId) continue;
      const group = sockets.get(id)?.frame.exclusiveGroup;
      if (group) claimedExclusiveGroups.add(group);
    }
    return findSnapTargetsForSocket({
      currentSocketId: socketId,
      category: meta.category,
      item: getCatalogItem(meta.partId),
      caseId: this.host.getCaseDef().id,
      sockets: this.host.getSockets(),
      mountOptions: this.host.getMountOptions(),
      aioActive: isAioCooler(getCatalogItem(this.host.getSelection().cooler)),
      occupiedSocketIds: new Set(this.host.getMountedHardware().keys()),
      mountedFanSizes: this.buildMountedFanSizes(),
      claimedExclusiveGroups,
      partFinishes: this.host.getPartFinishes?.(),
    });
  }

  /** Frame size (mm) of every fan currently mounted on a fan socket. */
  private buildMountedFanSizes(): Map<SocketId, number> {
    const sizes = new Map<SocketId, number>();
    const meta = this.host.getMountMeta();
    for (const id of this.host.getMountedHardware().keys()) {
      if (!isFanSocket(id)) continue;
      const partId = meta.get(id)?.partId;
      if (partId) sizes.set(id, getFanSizeMm(getCatalogItem(partId)));
    }
    return sizes;
  }

  /** Case-socket frames (board sockets excluded) for bracket-row rail inference. */
  private caseSocketFrames(): Map<SocketId, SocketFrame> {
    const frames = new Map<SocketId, SocketFrame>();
    for (const [id, s] of this.host.getSockets()) if (!s.parentSocket) frames.set(id, s.frame);
    return frames;
  }

  /** Fans: explicit or bracket-inferred rail. Other sockets: their authored `rail_*` datum, if any. */
  private getEffectiveRail(socketId: SocketId): EffectiveFanRail | null {
    if (isFanSocket(socketId)) return computeEffectiveFanRail(socketId, this.caseSocketFrames());
    const rail = this.host.getSockets().get(socketId)?.frame.rail;
    if (!rail) return null;
    return { axis: rail.axis.clone().normalize(), min: rail.min, max: rail.max, explicit: true, peerSocketIds: [] };
  }

  /** Rail travel the socket's part can use without overlapping mounted neighbour fans on the same rail. */
  private getSafeFanRange(socketId: SocketId, rail: EffectiveFanRail): [number, number] {
    if (!isFanSocket(socketId) || !this.host.getSockets().has(socketId)) return [rail.min, rail.max];
    return computeSafeRangeForMountedFan({
      socketId,
      frames: this.caseSocketFrames(),
      mountedFanSizes: this.buildMountedFanSizes(),
      options: this.host.getMountOptions(),
    }) ?? [rail.min, rail.max];
  }

  private buildSelectedInfo(): SelectedHardwareInfo | null {
    const socketId = this.selectedSocketId;
    if (!socketId) return null;
    const meta = this.host.getMountMeta().get(socketId);
    const sock = this.host.getSockets().get(socketId);
    if (!meta) return null;
    const caseId = this.host.getCaseDef().id;
    const mountOptions = this.host.getMountOptions();
    const rotate = computeNextRotateSpec(
      meta.category,
      getCatalogItem(meta.partId),
      caseId,
      mountOptions,
      socketId,
      this.host.getSockets(),
    );
    const rail = this.getEffectiveRail(socketId);
    const drag = this.pendingDrag?.active && this.pendingDrag.socketId === socketId ? this.pendingDrag : null;
    const info: SelectedHardwareInfo = {
      socketId,
      category: meta.category,
      partId: meta.partId,
      partName: meta.partName,
      socketLabel: formatSocketLabel(socketId, caseId, sock?.frame.label),
      pulledOut: this.pullOutStates.get(socketId)?.target === 1,
      canRotate: rotate !== null,
      rotateLabel: rotate?.label ?? null,
      hasRail: Boolean(rail),
      canDetach: isFanSocket(socketId),
      canSlideRail: Boolean(rail && isFanSocket(socketId)),
      snapTargets:
        drag?.kind === 'snap' || drag?.kind === 'rail'
          ? drag.snapTargets
          : sock
            ? this.computeSnapTargets(socketId, meta)
            : [],
    };
    if (rail) {
      info.railRange = [rail.min, rail.max];
      info.railSafeRange = this.getSafeFanRange(socketId, rail);
      info.railOffsetMm = drag?.kind === 'rail' && !drag.snappedTarget
        ? drag.railOffsetMm
        : isFanSocket(socketId)
          ? resolveFanSlotOffsetMm(socketId, rail, mountOptions)
          : THREE.MathUtils.clamp(mountOptions.fanRailOffsetMm, rail.min, rail.max);
    }
    return info;
  }

  private buildActiveDragInfo(): ActiveDragInfo | null {
    const drag = this.pendingDrag;
    if (!drag?.active || !drag.kind) return null;
    const partName = this.host.getMountMeta().get(drag.socketId)?.partName ?? '';
    if (drag.kind === 'rail' && drag.snappedTarget) {
      // Hovering another empty fan slot: present it as a snap so the UI shows the move hint.
      return {
        kind: 'snap',
        socketId: drag.socketId,
        partName,
        snappedSocketId: drag.snappedTarget.socketId,
        snappedLabel: drag.snappedTarget.label,
      };
    }
    const info: ActiveDragInfo = { kind: drag.kind, socketId: drag.socketId, partName };
    if (drag.kind === 'rail') {
      info.railOffsetMm = drag.railOffsetMm;
      info.railRange = drag.safeRailRange ?? undefined;
    }
    if (drag.kind === 'snap') {
      info.snappedSocketId = drag.snappedTarget?.socketId ?? null;
      info.snappedLabel = drag.snappedTarget?.label ?? null;
    }
    if (drag.kind === 'pullout') info.pullOutRatio = drag.pullOutRatio;
    return info;
  }

  /** Pushes the snapshot to the host when it actually changed (or when forced). */
  private emit(force = false): void {
    if (this.disposed) return;
    const snapshot = this.getSnapshot();
    const key = JSON.stringify(snapshot);
    if (!force && key === this.lastEmittedKey) return;
    this.lastEmittedKey = key;
    this.host.onStateChange(snapshot);
  }
}

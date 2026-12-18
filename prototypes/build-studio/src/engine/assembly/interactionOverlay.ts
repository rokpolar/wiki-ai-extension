import * as THREE from 'three';
import type { SnapTargetCandidate } from '../domain/interactionTypes';
import type { SocketId } from '../domain/types';

export const INTERACTION_OVERLAY_COLORS = {
  hoverPart: '#38bdf8',
  hoverPanel: '#fbbf24',
  selected: '#f24405',
  snapIdle: '#34d399',
  snapActive: '#f24405',
  railGuide: '#38bdf8',
} as const;

export type InteractionHoverKind = 'panel' | 'part';

/** Extra margin (meters) around a highlighted bounding box so edges don't z-fight with the target. */
const BOX_PADDING = 0.004;
const SNAP_ACTIVE_SCALE = 1.35;
const RENDER_ORDER = 20;

interface BoxHighlight {
  lines: THREE.LineSegments<THREE.EdgesGeometry, THREE.LineBasicMaterial>;
  target: THREE.Object3D | null;
}

interface SnapMarker {
  socketId: SocketId;
  group: THREE.Group;
  ring: THREE.Mesh<THREE.RingGeometry, THREE.MeshBasicMaterial>;
  core: THREE.Mesh<THREE.SphereGeometry, THREE.MeshBasicMaterial>;
}

const overlayLineMaterial = (color: string) =>
  new THREE.LineBasicMaterial({ color, toneMapped: false, depthTest: false, depthWrite: false, transparent: true });

const overlayMeshMaterial = (color: string) =>
  new THREE.MeshBasicMaterial({
    color, toneMapped: false, depthTest: false, depthWrite: false, transparent: true, side: THREE.DoubleSide,
  });

/** Unit-cube edges shared by both highlight boxes; the temporary source BoxGeometry is released immediately. */
function createUnitBoxEdges(): THREE.EdgesGeometry {
  const source = new THREE.BoxGeometry(1, 1, 1);
  const edges = new THREE.EdgesGeometry(source);
  source.dispose();
  return edges;
}

/**
 * True unless the target or any ancestor has `visible === false` (e.g. a detached panel or hidden part).
 * A standalone root (no parent) is still considered visible when its own flag is set.
 */
export function isObjectVisibleInHierarchy(target: THREE.Object3D): boolean {
  for (let node: THREE.Object3D | null = target; node; node = node.parent) {
    if (node.visible === false) return false;
  }
  return true;
}

/**
 * Non-destructive interaction overlays: hover/selection bounding boxes, compatible snap-target rings while
 * dragging, and a rail travel guide. Never touches the target objects' materials or geometry.
 */
export class InteractionOverlayManager {
  public readonly root = new THREE.Group();
  private readonly boxGeometry = createUnitBoxEdges();
  private readonly ringGeometry = new THREE.RingGeometry(0.014, 0.019, 28);
  private readonly coreGeometry = new THREE.SphereGeometry(0.005, 14, 10);
  private readonly hover: BoxHighlight;
  private readonly selected: BoxHighlight;
  private readonly snapMarkers: SnapMarker[] = [];
  private readonly railLine: THREE.Line<THREE.BufferGeometry, THREE.LineBasicMaterial>;
  private readonly scratchBox = new THREE.Box3();
  private readonly scratchVec = new THREE.Vector3();
  private disposed = false;

  constructor() {
    this.root.name = 'interaction_overlay';
    this.root.renderOrder = RENDER_ORDER;
    this.hover = this.createBox('interaction_hover_box', INTERACTION_OVERLAY_COLORS.hoverPart);
    this.selected = this.createBox('interaction_selected_box', INTERACTION_OVERLAY_COLORS.selected);

    const railGeometry = new THREE.BufferGeometry();
    railGeometry.setAttribute('position', new THREE.Float32BufferAttribute(new Float32Array(6), 3));
    this.railLine = new THREE.Line(railGeometry, overlayLineMaterial(INTERACTION_OVERLAY_COLORS.railGuide));
    this.railLine.name = 'interaction_rail_guide';
    this.railLine.renderOrder = RENDER_ORDER;
    this.railLine.visible = false;
    this.railLine.frustumCulled = false;
    this.root.add(this.railLine);
  }

  public get isDisposed(): boolean {
    return this.disposed;
  }

  public get hoverBox(): THREE.LineSegments<THREE.EdgesGeometry, THREE.LineBasicMaterial> {
    return this.hover.lines;
  }

  public get selectedBox(): THREE.LineSegments<THREE.EdgesGeometry, THREE.LineBasicMaterial> {
    return this.selected.lines;
  }

  public get railGuide(): THREE.Line<THREE.BufferGeometry, THREE.LineBasicMaterial> {
    return this.railLine;
  }

  public get snapTargetCount(): number {
    return this.snapMarkers.length;
  }

  public getSnapMarker(socketId: SocketId): THREE.Group | undefined {
    return this.snapMarkers.find((m) => m.socketId === socketId)?.group;
  }

  // ── Bounding box highlights ────────────────────────────────────────────

  public setHoverTarget(object: THREE.Object3D | null, kind: InteractionHoverKind = 'part'): void {
    if (this.disposed) return;
    this.hover.target = object;
    this.hover.lines.material.color.set(
      kind === 'panel' ? INTERACTION_OVERLAY_COLORS.hoverPanel : INTERACTION_OVERLAY_COLORS.hoverPart,
    );
    this.syncBox(this.hover);
  }

  public setSelectedTarget(object: THREE.Object3D | null): void {
    if (this.disposed) return;
    this.selected.target = object;
    this.syncBox(this.selected);
  }

  /** Re-fit both boxes to their targets (call while targets move or animate). */
  public refreshTargets(): void {
    if (this.disposed) return;
    this.syncBox(this.hover);
    this.syncBox(this.selected);
  }

  // ── Snap target rings ──────────────────────────────────────────────────

  public setSnapTargets(candidates: readonly SnapTargetCandidate[], activeSocketId: SocketId | null = null): void {
    if (this.disposed) return;
    while (this.snapMarkers.length > candidates.length) this.disposeSnapMarker(this.snapMarkers.pop()!);
    candidates.forEach((candidate, index) => {
      const marker = this.snapMarkers[index] ?? this.createSnapMarker();
      marker.socketId = candidate.socketId;
      marker.group.name = `interaction_snap_${candidate.socketId}`;
      marker.group.userData.socketId = candidate.socketId;
      marker.group.position.set(...candidate.position);
      const active = activeSocketId !== null && candidate.socketId === activeSocketId;
      marker.group.scale.setScalar(active ? SNAP_ACTIVE_SCALE : 1);
      const color = active ? INTERACTION_OVERLAY_COLORS.snapActive : INTERACTION_OVERLAY_COLORS.snapIdle;
      marker.ring.material.color.set(color);
      marker.core.material.color.set(color);
    });
  }

  public clearSnapTargets(): void {
    while (this.snapMarkers.length > 0) this.disposeSnapMarker(this.snapMarkers.pop()!);
  }

  /** Snap rings always face the viewer. */
  public updateBillboards(cameraQuaternion: THREE.Quaternion): void {
    for (const { ring } of this.snapMarkers) ring.quaternion.copy(cameraQuaternion);
  }

  // ── Rail guide ─────────────────────────────────────────────────────────

  public setRailGuide(startWorld: THREE.Vector3, endWorld: THREE.Vector3): void {
    if (this.disposed) return;
    const attr = this.railLine.geometry.getAttribute('position') as THREE.BufferAttribute;
    const start = this.toRootLocal(startWorld, this.scratchVec);
    attr.setXYZ(0, start.x, start.y, start.z);
    const end = this.toRootLocal(endWorld, this.scratchVec);
    attr.setXYZ(1, end.x, end.y, end.z);
    attr.needsUpdate = true;
    this.railLine.geometry.computeBoundingSphere();
    this.railLine.visible = true;
  }

  public clearRailGuide(): void {
    this.railLine.visible = false;
  }

  // ── Lifecycle ──────────────────────────────────────────────────────────

  public clearAll(): void {
    this.hover.target = null;
    this.hover.lines.visible = false;
    this.selected.target = null;
    this.selected.lines.visible = false;
    this.clearSnapTargets();
    this.clearRailGuide();
  }

  public dispose(): void {
    if (this.disposed) return;
    this.clearAll();
    this.hover.lines.material.dispose();
    this.selected.lines.material.dispose();
    this.railLine.material.dispose();
    this.railLine.geometry.dispose();
    this.boxGeometry.dispose();
    this.ringGeometry.dispose();
    this.coreGeometry.dispose();
    this.root.clear();
    this.root.removeFromParent();
    this.disposed = true;
  }

  // ── Internals ──────────────────────────────────────────────────────────

  private createBox(name: string, color: string): BoxHighlight {
    const lines = new THREE.LineSegments(this.boxGeometry, overlayLineMaterial(color));
    lines.name = name;
    lines.renderOrder = RENDER_ORDER;
    lines.visible = false;
    lines.frustumCulled = false;
    this.root.add(lines);
    return { lines, target: null };
  }

  private syncBox(box: BoxHighlight): void {
    const { target, lines } = box;
    if (!target || !isObjectVisibleInHierarchy(target)) {
      lines.visible = false;
      return;
    }
    target.updateWorldMatrix(true, true);
    const bounds = this.scratchBox.setFromObject(target);
    if (bounds.isEmpty()) {
      lines.visible = false;
      return;
    }
    const size = bounds.getSize(this.scratchVec);
    lines.scale.set(
      Math.max(size.x, 0) + BOX_PADDING,
      Math.max(size.y, 0) + BOX_PADDING,
      Math.max(size.z, 0) + BOX_PADDING,
    );
    lines.position.copy(this.toRootLocal(bounds.getCenter(this.scratchVec), this.scratchVec));
    lines.visible = true;
  }

  /** Converts a world-space point into root-local space (identity when the root sits at the scene origin). */
  private toRootLocal(world: THREE.Vector3, out: THREE.Vector3): THREE.Vector3 {
    out.copy(world);
    if (this.root.parent) {
      this.root.updateWorldMatrix(true, false);
      this.root.worldToLocal(out);
    }
    return out;
  }

  private createSnapMarker(): SnapMarker {
    const ring = new THREE.Mesh(this.ringGeometry, overlayMeshMaterial(INTERACTION_OVERLAY_COLORS.snapIdle));
    ring.renderOrder = RENDER_ORDER + 1;
    const core = new THREE.Mesh(this.coreGeometry, overlayMeshMaterial(INTERACTION_OVERLAY_COLORS.snapIdle));
    core.renderOrder = RENDER_ORDER + 2;
    const group = new THREE.Group();
    group.add(ring, core);
    this.root.add(group);
    const marker: SnapMarker = { socketId: '', group, ring, core };
    this.snapMarkers.push(marker);
    return marker;
  }

  private disposeSnapMarker(marker: SnapMarker): void {
    marker.group.removeFromParent();
    marker.ring.material.dispose();
    marker.core.material.dispose();
  }
}

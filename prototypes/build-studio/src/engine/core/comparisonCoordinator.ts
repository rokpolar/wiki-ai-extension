import * as THREE from 'three';
import type { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import { layoutCases, type CompareSlot } from '../domain/multiCaseCompare';
import type { BuildSelection, CameraAngleId, CaseId, StudioConfig } from '../domain/types';
import type { Disposable } from './pointerController';

/** One case unit participating in a multi-case comparison (primary engine or a peer). */
export interface ComparePeerUnit {
  readonly caseRoot: THREE.Group;
  readonly contactShadowMesh: THREE.Mesh;
  readonly shellBounds: THREE.Box3;
  /** Mutable so the coordinator can stage settings before an async case load. */
  config: StudioConfig;
  readonly requestedCaseId?: CaseId;
  selection: BuildSelection;
  getMountWarnings(): readonly string[];
  loadCaseById(caseId: CaseId): Promise<void>;
  updateConfig(patch: Partial<StudioConfig>): void;
  setBuildSelection(selection: BuildSelection): void;
  animateBuild(dtSec: number): boolean;
  dispose(): void;
}

/** Narrow view of the owning engine the coordinator needs. */
export interface ComparisonHost {
  readonly primary: ComparePeerUnit;
  readonly roomRoot: THREE.Group;
  readonly camera: THREE.PerspectiveCamera;
  readonly controls: OrbitControls;
  getFeetBottomY(): number;
  createPeer(config: StudioConfig, onChanged: () => void): ComparePeerUnit;
  clearSocketInteraction(): void;
  refreshSocketOverlay(): void;
  syncRoomLayout?(): void;
  markLayoutDirty(): void;
  cancelCameraLerp(): void;
  updateOrbitDistanceLimits(focalLengthMm: StudioConfig['focalLengthMm']): void;
  setCameraAngle(angleId: CameraAngleId, animate: boolean): void;
  markShadowDirty(): void;
  invalidate(): void;
}

export class ComparisonCoordinator implements Disposable {
  private peers: ComparePeerUnit[] = [];
  private compareKey = '';
  private compareFocus?: (index: number) => void;

  constructor(private readonly host: ComparisonHost) {}

  getPeers(): readonly ComparePeerUnit[] {
    return this.peers;
  }

  /** Test hook: inject peers without going through syncComparison. */
  setPeersForTest(peers: ComparePeerUnit[]): void {
    this.peers = peers;
  }

  hasPeers(): boolean {
    return this.peers.length > 0;
  }

  getAllUnits(): ComparePeerUnit[] {
    return [this.host.primary, ...this.peers];
  }

  getCompareRoots(): THREE.Group[] {
    return this.peers.length ? this.getAllUnits().map((u) => u.caseRoot) : [];
  }

  focusSlot(index: number): void {
    this.compareFocus?.(index);
  }

  compareWarnings(index: number): readonly string[] | undefined {
    const unit = index ? this.peers[index - 1] : this.host.primary;
    return unit?.caseRoot.visible ? unit.getMountWarnings() : undefined;
  }

  syncComparison(slots: CompareSlot[], focus: (index: number) => void, changed: () => void): void {
    const host = this.host;
    const primary = host.primary;
    this.compareFocus = focus;
    if (!slots.length) {
      // No-op when not leaving an active multi-case comparison (prevents resetting camera on normal edits)
      if (!this.peers.length && !this.compareKey) return;
      this.compareKey = '';
      for (const peer of this.peers.splice(0)) peer.dispose();
      const feetBottomY = host.getFeetBottomY();
      primary.caseRoot.position.set(0, 0, 0);
      primary.shellBounds.getCenter(primary.contactShadowMesh.position);
      primary.contactShadowMesh.position.y = feetBottomY + .0006;
      host.roomRoot.position.set(0, feetBottomY, 0);
      host.syncRoomLayout?.();
      host.markLayoutDirty();
      host.updateOrbitDistanceLimits(primary.config.focalLengthMm);
      host.setCameraAngle('hero', false);
      host.markShadowDirty();
      host.refreshSocketOverlay();
      host.invalidate();
      return;
    }
    host.clearSocketInteraction();
    host.refreshSocketOverlay();
    const key = slots.map((s) => s.caseId).join(',');
    const reframe = this.compareKey !== key;
    this.compareKey = key;
    for (const peer of this.peers.splice(Math.max(0, slots.length - 1))) peer.dispose();
    slots.forEach(({ selection, ...settings }, i) => {
      const slotSettings = { ...settings, customFinish: settings.customFinish };
      let unit = i ? this.peers[i - 1] : primary;
      if (!unit) {
        unit = host.createPeer({ ...primary.config, ...slotSettings }, changed);
        this.peers.push(unit);
        host.refreshSocketOverlay();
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

  positionComparison(): void {
    if (!this.peers.length) return;
    const host = this.host;
    const config = host.primary.config;
    const units = this.getAllUnits();
    const gap = 90 + 420 * config.explodeAmount + (config.sidePanelOpen ? 180 : 0);
    layoutCases(units.map((u) => u.config.caseId), gap).forEach(({ x, z, d }, i) => {
      const unit = units[i];
      const box = unit.shellBounds;
      if (box.isEmpty()) return;
      unit.caseRoot.position.set(x / 1000 - (box.min.x + box.max.x) / 2, -box.min.y, (z + d / 2) / 1000 - box.max.z);
      unit.contactShadowMesh.position.set(x / 1000, .0006, z / 1000);
    });
    host.roomRoot.position.set(0, 0, 0);
    host.syncRoomLayout?.();
    host.markShadowDirty();
    host.invalidate();
  }

  frameComparison(direction = new THREE.Vector3(.18, .32, 1)): void {
    if (!this.peers.length) return;
    const { camera, controls } = this.host;
    const config = this.host.primary.config;
    const bounds = new THREE.Box3();
    for (const unit of this.getAllUnits()) {
      if (unit.caseRoot.visible) bounds.union(unit.shellBounds.clone().translate(unit.caseRoot.position));
    }
    if (bounds.isEmpty()) return;
    bounds.expandByScalar(.21 * config.explodeAmount + (config.sidePanelOpen ? .09 : 0));
    this.host.cancelCameraLerp();
    bounds.getCenter(controls.target);
    const half = THREE.MathUtils.degToRad(camera.getEffectiveFOV() / 2);
    const angle = Math.min(half, Math.atan(Math.tan(half) * camera.aspect));
    const distance = bounds.getBoundingSphere(new THREE.Sphere()).radius * 1.08 / Math.sin(angle);
    controls.maxDistance = Math.max(controls.maxDistance, distance * 1.3);
    camera.position.copy(controls.target).addScaledVector(direction.normalize(), distance);
    controls.update();
    this.host.invalidate();
  }

  animatePeers(dtSec: number): boolean {
    let animating = false;
    for (const peer of this.peers) if (peer.animateBuild(dtSec)) animating = true;
    return animating;
  }

  dispose(): void {
    for (const peer of this.peers.splice(0)) peer.dispose();
    this.compareKey = '';
    this.compareFocus = undefined;
  }
}

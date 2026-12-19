import { describe, expect, it, vi } from 'vitest';
import * as THREE from 'three';
import {
  INTERACTION_OVERLAY_COLORS,
  InteractionOverlayManager,
  isObjectVisibleInHierarchy,
} from '../../src/engine/assembly/interactionOverlay';
import type { SnapTargetCandidate } from '../../src/engine/domain/interactionTypes';

const PAD = 0.004;
const hex = (color: THREE.Color) => `#${color.getHexString()}`;

function makeBoxMesh(size: [number, number, number], position: [number, number, number] = [0, 0, 0]) {
  const material = new THREE.MeshStandardMaterial({ color: '#123456' });
  const mesh = new THREE.Mesh(new THREE.BoxGeometry(...size), material);
  mesh.position.set(...position);
  return mesh;
}

const candidate = (socketId: string, position: [number, number, number]): SnapTargetCandidate => ({
  socketId, label: socketId, position, mountOptionPatch: {},
});

describe('InteractionOverlayManager', () => {
  it('exposes the overlay root and color contract', () => {
    const overlay = new InteractionOverlayManager();
    expect(overlay.root.name).toBe('interaction_overlay');
    expect(INTERACTION_OVERLAY_COLORS).toEqual({
      hoverPart: '#38bdf8', hoverPanel: '#fbbf24', selected: '#f24405',
      snapIdle: '#34d399', snapActive: '#f24405', railGuide: '#38bdf8',
    });
    const { material } = overlay.hoverBox;
    expect(material.depthTest).toBe(false);
    expect(material.toneMapped).toBe(false);
    expect(overlay.hoverBox.renderOrder).toBeGreaterThan(0);
    expect(overlay.hoverBox.visible).toBe(false);
    expect(overlay.selectedBox.visible).toBe(false);
    overlay.dispose();
  });

  it('fits the hover box to the target bounds with padding and switches part/panel colors', () => {
    const overlay = new InteractionOverlayManager();
    const target = makeBoxMesh([0.1, 0.2, 0.3], [0.5, 0.25, -0.1]);
    const originalMaterial = target.material;
    const originalColor = target.material.color.getHex();

    overlay.setHoverTarget(target);
    const box = overlay.hoverBox;
    expect(box.visible).toBe(true);
    expect(box.position.x).toBeCloseTo(0.5);
    expect(box.position.y).toBeCloseTo(0.25);
    expect(box.position.z).toBeCloseTo(-0.1);
    expect(box.scale.x).toBeCloseTo(0.1 + PAD);
    expect(box.scale.y).toBeCloseTo(0.2 + PAD);
    expect(box.scale.z).toBeCloseTo(0.3 + PAD);
    expect(hex(box.material.color)).toBe(INTERACTION_OVERLAY_COLORS.hoverPart);

    overlay.setHoverTarget(target, 'panel');
    expect(hex(box.material.color)).toBe(INTERACTION_OVERLAY_COLORS.hoverPanel);

    // Target is never mutated.
    expect(target.material).toBe(originalMaterial);
    expect(target.material.color.getHex()).toBe(originalColor);
    expect(target.parent).toBeNull();

    overlay.setHoverTarget(null);
    expect(box.visible).toBe(false);
    overlay.dispose();
  });

  it('shows a selected box in the selection color independent of hover', () => {
    const overlay = new InteractionOverlayManager();
    const target = makeBoxMesh([0.2, 0.2, 0.2], [1, 0, 0]);
    overlay.setSelectedTarget(target);
    expect(overlay.selectedBox.visible).toBe(true);
    expect(overlay.hoverBox.visible).toBe(false);
    expect(hex(overlay.selectedBox.material.color)).toBe(INTERACTION_OVERLAY_COLORS.selected);
    expect(overlay.selectedBox.position.x).toBeCloseTo(1);
    expect(overlay.selectedBox.scale.x).toBeCloseTo(0.2 + PAD);
    overlay.setSelectedTarget(null);
    expect(overlay.selectedBox.visible).toBe(false);
    overlay.dispose();
  });

  it('hides the box when the target has empty bounds', () => {
    const overlay = new InteractionOverlayManager();
    overlay.setHoverTarget(new THREE.Group());
    expect(overlay.hoverBox.visible).toBe(false);
    overlay.dispose();
  });

  it('uses world-space bounds for nested targets', () => {
    const overlay = new InteractionOverlayManager();
    const parent = new THREE.Group();
    parent.position.set(0, 1, 0);
    const child = makeBoxMesh([0.1, 0.1, 0.1], [0.2, 0, 0]);
    parent.add(child);
    overlay.setHoverTarget(child);
    expect(overlay.hoverBox.position.x).toBeCloseTo(0.2);
    expect(overlay.hoverBox.position.y).toBeCloseTo(1);
    overlay.dispose();
  });

  it('refreshTargets follows moving hover and selected targets', () => {
    const overlay = new InteractionOverlayManager();
    const hovered = makeBoxMesh([0.1, 0.1, 0.1]);
    const selected = makeBoxMesh([0.1, 0.1, 0.1]);
    overlay.setHoverTarget(hovered);
    overlay.setSelectedTarget(selected);

    hovered.position.set(0.3, 0, 0);
    selected.position.set(0, 0, -0.4);
    selected.scale.set(2, 1, 1);
    expect(overlay.hoverBox.position.x).toBeCloseTo(0);

    overlay.refreshTargets();
    expect(overlay.hoverBox.position.x).toBeCloseTo(0.3);
    expect(overlay.selectedBox.position.z).toBeCloseTo(-0.4);
    expect(overlay.selectedBox.scale.x).toBeCloseTo(0.2 + PAD);
    overlay.dispose();
  });

  it('hides boxes for hidden or detached targets on refresh and restores them when visible again', () => {
    const overlay = new InteractionOverlayManager();
    const parent = new THREE.Group();
    const hovered = makeBoxMesh([0.1, 0.1, 0.1], [0.2, 0, 0]);
    const selected = makeBoxMesh([0.1, 0.1, 0.1], [-0.2, 0, 0]);
    parent.add(hovered, selected);
    overlay.setHoverTarget(hovered, 'panel');
    overlay.setSelectedTarget(selected);
    expect(overlay.hoverBox.visible).toBe(true);
    expect(overlay.selectedBox.visible).toBe(true);

    // Target itself hidden (e.g. panel detached).
    hovered.visible = false;
    overlay.refreshTargets();
    expect(overlay.hoverBox.visible).toBe(false);
    expect(overlay.selectedBox.visible).toBe(true);
    hovered.visible = true;
    overlay.refreshTargets();
    expect(overlay.hoverBox.visible).toBe(true);
    expect(overlay.hoverBox.position.x).toBeCloseTo(0.2);

    // Ancestor group hidden hides both.
    parent.visible = false;
    overlay.refreshTargets();
    expect(overlay.hoverBox.visible).toBe(false);
    expect(overlay.selectedBox.visible).toBe(false);
    parent.visible = true;
    overlay.refreshTargets();
    expect(overlay.hoverBox.visible).toBe(true);
    expect(overlay.selectedBox.visible).toBe(true);
    expect(overlay.selectedBox.position.x).toBeCloseTo(-0.2);

    // Setting an already-hidden target never shows a box.
    selected.visible = false;
    overlay.setSelectedTarget(selected);
    expect(overlay.selectedBox.visible).toBe(false);
    overlay.dispose();
  });

  it('isObjectVisibleInHierarchy walks the parent chain and accepts standalone roots', () => {
    const root = new THREE.Group();
    const mid = new THREE.Group();
    const leaf = makeBoxMesh([0.1, 0.1, 0.1]);
    root.add(mid);
    mid.add(leaf);
    expect(isObjectVisibleInHierarchy(leaf)).toBe(true);
    expect(isObjectVisibleInHierarchy(makeBoxMesh([0.1, 0.1, 0.1]))).toBe(true);
    root.visible = false;
    expect(isObjectVisibleInHierarchy(leaf)).toBe(false);
    root.visible = true;
    mid.visible = false;
    expect(isObjectVisibleInHierarchy(leaf)).toBe(false);
    expect(isObjectVisibleInHierarchy(root)).toBe(true);
  });

  it('places snap rings, highlights the active socket, billboards and clears', () => {
    const overlay = new InteractionOverlayManager();
    overlay.setSnapTargets([
      candidate('socket_fan_top_1', [0.1, 0.2, 0.3]),
      candidate('socket_fan_top_2', [-0.1, 0.2, 0.3]),
    ], 'socket_fan_top_2');
    expect(overlay.snapTargetCount).toBe(2);

    const idle = overlay.getSnapMarker('socket_fan_top_1')!;
    const active = overlay.getSnapMarker('socket_fan_top_2')!;
    expect(idle.parent).toBe(overlay.root);
    expect(idle.position.x).toBeCloseTo(0.1);
    expect(idle.position.y).toBeCloseTo(0.2);
    expect(idle.position.z).toBeCloseTo(0.3);
    expect(idle.scale.x).toBe(1);
    expect(active.scale.x).toBeCloseTo(1.35);

    const [idleRing, idleCore] = idle.children as THREE.Mesh<THREE.BufferGeometry, THREE.MeshBasicMaterial>[];
    const [activeRing] = active.children as THREE.Mesh<THREE.BufferGeometry, THREE.MeshBasicMaterial>[];
    expect(idleRing.geometry).toBeInstanceOf(THREE.RingGeometry);
    expect(idleCore.geometry).toBeInstanceOf(THREE.SphereGeometry);
    expect(hex(idleRing.material.color)).toBe(INTERACTION_OVERLAY_COLORS.snapIdle);
    expect(hex(idleCore.material.color)).toBe(INTERACTION_OVERLAY_COLORS.snapIdle);
    expect(hex(activeRing.material.color)).toBe(INTERACTION_OVERLAY_COLORS.snapActive);
    expect(idleRing.material.depthTest).toBe(false);

    // Re-sync: active switches, count shrinks.
    overlay.setSnapTargets([candidate('socket_fan_top_1', [0, 0, 0])], 'socket_fan_top_1');
    expect(overlay.snapTargetCount).toBe(1);
    expect(overlay.getSnapMarker('socket_fan_top_2')).toBeUndefined();
    const reused = overlay.getSnapMarker('socket_fan_top_1')!;
    expect(reused.scale.x).toBeCloseTo(1.35);
    expect(hex((reused.children[0] as THREE.Mesh<THREE.BufferGeometry, THREE.MeshBasicMaterial>).material.color))
      .toBe(INTERACTION_OVERLAY_COLORS.snapActive);

    const q = new THREE.Quaternion().setFromEuler(new THREE.Euler(0.3, 1.1, -0.2));
    overlay.updateBillboards(q);
    expect((reused.children[0] as THREE.Mesh).quaternion.equals(q)).toBe(true);

    const ringMaterial = (reused.children[0] as THREE.Mesh<THREE.BufferGeometry, THREE.MeshBasicMaterial>).material;
    const disposeSpy = vi.spyOn(ringMaterial, 'dispose');
    overlay.clearSnapTargets();
    expect(overlay.snapTargetCount).toBe(0);
    expect(reused.parent).toBeNull();
    expect(disposeSpy).toHaveBeenCalled();
    overlay.dispose();
  });

  it('draws and clears the rail guide line', () => {
    const overlay = new InteractionOverlayManager();
    const rail = overlay.railGuide;
    expect(rail).toBeInstanceOf(THREE.Line);
    expect(rail.visible).toBe(false);

    overlay.setRailGuide(new THREE.Vector3(0, 0.1, 0), new THREE.Vector3(0, 0.1, 0.25));
    expect(rail.visible).toBe(true);
    expect(hex(rail.material.color)).toBe(INTERACTION_OVERLAY_COLORS.railGuide);
    const pos = rail.geometry.getAttribute('position');
    expect(pos.count).toBe(2);
    expect(pos.getY(0)).toBeCloseTo(0.1);
    expect(pos.getZ(0)).toBeCloseTo(0);
    expect(pos.getZ(1)).toBeCloseTo(0.25);

    overlay.clearRailGuide();
    expect(rail.visible).toBe(false);
    overlay.dispose();
  });

  it('clearAll hides every overlay', () => {
    const overlay = new InteractionOverlayManager();
    const target = makeBoxMesh([0.1, 0.1, 0.1]);
    overlay.setHoverTarget(target, 'panel');
    overlay.setSelectedTarget(target);
    overlay.setSnapTargets([candidate('socket_gpu_pcie', [0, 0, 0])]);
    overlay.setRailGuide(new THREE.Vector3(), new THREE.Vector3(0, 0, 1));

    overlay.clearAll();
    expect(overlay.hoverBox.visible).toBe(false);
    expect(overlay.selectedBox.visible).toBe(false);
    expect(overlay.snapTargetCount).toBe(0);
    expect(overlay.railGuide.visible).toBe(false);

    // Cleared targets no longer come back on refresh.
    overlay.refreshTargets();
    expect(overlay.hoverBox.visible).toBe(false);
    overlay.dispose();
  });

  it('dispose releases resources, detaches the root, and is idempotent', () => {
    const scene = new THREE.Scene();
    const overlay = new InteractionOverlayManager();
    scene.add(overlay.root);
    const target = makeBoxMesh([0.1, 0.1, 0.1]);
    const targetGeometrySpy = vi.spyOn(target.geometry, 'dispose');
    const targetMaterialSpy = vi.spyOn(target.material, 'dispose');
    overlay.setHoverTarget(target);
    overlay.setSnapTargets([candidate('socket_psu_sfx', [0, 0, 0])]);

    const boxGeometrySpy = vi.spyOn(overlay.hoverBox.geometry, 'dispose');
    const hoverMaterialSpy = vi.spyOn(overlay.hoverBox.material, 'dispose');
    const selectedMaterialSpy = vi.spyOn(overlay.selectedBox.material, 'dispose');
    const railGeometrySpy = vi.spyOn(overlay.railGuide.geometry, 'dispose');
    const railMaterialSpy = vi.spyOn(overlay.railGuide.material, 'dispose');
    const snapRing = overlay.getSnapMarker('socket_psu_sfx')!.children[0] as THREE.Mesh<THREE.BufferGeometry, THREE.MeshBasicMaterial>;
    const ringGeometrySpy = vi.spyOn(snapRing.geometry, 'dispose');
    const ringMaterialSpy = vi.spyOn(snapRing.material, 'dispose');

    overlay.dispose();
    expect(overlay.isDisposed).toBe(true);
    expect(overlay.root.parent).toBeNull();
    expect(scene.children).not.toContain(overlay.root);
    expect(overlay.root.children).toHaveLength(0);
    for (const spy of [boxGeometrySpy, hoverMaterialSpy, selectedMaterialSpy, railGeometrySpy, railMaterialSpy, ringGeometrySpy, ringMaterialSpy]) {
      expect(spy).toHaveBeenCalledTimes(1);
    }
    // Target resources are untouched.
    expect(targetGeometrySpy).not.toHaveBeenCalled();
    expect(targetMaterialSpy).not.toHaveBeenCalled();

    expect(() => overlay.dispose()).not.toThrow();
    expect(boxGeometrySpy).toHaveBeenCalledTimes(1);
    // Post-dispose calls are no-ops.
    expect(() => {
      overlay.setHoverTarget(target);
      overlay.setSelectedTarget(target);
      overlay.refreshTargets();
      overlay.setSnapTargets([candidate('socket_psu_sfx', [0, 0, 0])]);
      overlay.setRailGuide(new THREE.Vector3(), new THREE.Vector3(1, 0, 0));
      overlay.updateBillboards(new THREE.Quaternion());
      overlay.clearAll();
    }).not.toThrow();
    expect(overlay.snapTargetCount).toBe(0);
    expect(overlay.hoverBox.visible).toBe(false);
    expect(overlay.railGuide.visible).toBe(false);
  });
});

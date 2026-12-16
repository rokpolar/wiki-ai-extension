import * as THREE from 'three';
import { disposeObject3D } from './disposeThree';
import type { MountOptions } from './types';

export type FanSpinAxis = 'x' | 'y' | 'z';

export type FanHostKind = 'fan_top' | 'fan_rear' | 'cooler' | 'radiator' | 'gpu' | 'psu';

/** Case fans ~1200, CPU/AIO ~1500, GPU ~1350, PSU ~900. */
export const FAN_BASE_RPM: Record<FanHostKind, number> = {
  fan_top: 1200,
  fan_rear: 1200,
  cooler: 1500,
  radiator: 1500,
  gpu: 1350,
  psu: 900,
};

/** Full-speed 1200 RPM aliases at 60fps; this scale keeps blade motion readable. */
export const FAN_VISUAL_RPM_SCALE = 0.16;

export const FAN_SPIN_UP_SEC = 1.2;
export const FAN_COAST_DOWN_SEC = 1.8;

const AXIS_VECTOR: Record<FanSpinAxis, THREE.Vector3> = {
  x: new THREE.Vector3(1, 0, 0),
  y: new THREE.Vector3(0, 1, 0),
  z: new THREE.Vector3(0, 0, 1),
};

export interface SpinningFanHandle {
  node: THREE.Object3D;
  axis: FanSpinAxis;
  rpm: number;
  direction: 1 | -1;
  kind: FanHostKind;
}

export interface FanScanHost {
  object: THREE.Object3D;
  kind: FanHostKind;
  socketId: string;
}

export function fanHostKindFromSocket(socketId: string): FanHostKind | null {
  if (socketId.startsWith('socket_rad') || socketId.includes('radiator')) return 'radiator';
  if (socketId.includes('fan_top')) return 'fan_top';
  if (socketId.includes('fan_rear')) return 'fan_rear';
  if (socketId.includes('cooler')) return 'cooler';
  if (socketId.includes('gpu')) return 'gpu';
  if (socketId.includes('psu')) return 'psu';
  return null;
}

export function fanDirectionSign(
  kind: FanHostKind,
  mount: Pick<MountOptions, 'fanTopDirection' | 'fanRearDirection'>,
): 1 | -1 {
  if (kind === 'fan_top') return mount.fanTopDirection === 'intake' ? -1 : 1;
  if (kind === 'fan_rear') return mount.fanRearDirection === 'intake' ? -1 : 1;
  return 1;
}

export function stepRpmFactor(current: number, powerOn: boolean, dt: number): number {
  const target = powerOn ? 1 : 0;
  const duration = powerOn ? FAN_SPIN_UP_SEC : FAN_COAST_DOWN_SEC;
  if (current === target || duration <= 0) return target;
  const step = Math.max(0, dt) / duration;
  return current < target ? Math.min(target, current + step) : Math.max(target, current - step);
}

/** Angular step in radians. Proportional to `dt` at a constant rpm factor. */
export function stepFanAngle(
  rpm: number,
  rpmFactor: number,
  dt: number,
  direction: 1 | -1,
): number {
  const omega = (rpm * FAN_VISUAL_RPM_SCALE * Math.PI * 2) / 60;
  return omega * rpmFactor * dt * direction;
}

export function detectSpinAxis(node: THREE.Object3D): FanSpinAxis {
  const box = localBounds(node);
  if (box.isEmpty()) return 'z';
  const size = box.getSize(new THREE.Vector3());
  if (size.x <= size.y && size.x <= size.z) return 'x';
  if (size.y <= size.x && size.y <= size.z) return 'y';
  return 'z';
}

function isUnder(node: THREE.Object3D, ancestor: THREE.Object3D): boolean {
  let cursor: THREE.Object3D | null = node.parent;
  while (cursor) {
    if (cursor === ancestor) return true;
    cursor = cursor.parent;
  }
  return false;
}

/** Evaluate bounds in the host frame, independent of case orientation and explode transforms. */
function boundsInFrame(nodes: THREE.Object3D[], inverse: THREE.Matrix4): THREE.Box3 {
  const box = new THREE.Box3();
  const matrix = new THREE.Matrix4();
  for (const node of nodes) node.traverse(child => {
    if (!(child instanceof THREE.Mesh)) return;
    const geometry = child.geometry;
    if (!geometry.boundingBox) geometry.computeBoundingBox();
    matrix.multiplyMatrices(inverse, child.matrixWorld);
    box.union(geometry.boundingBox.clone().applyMatrix4(matrix));
  });
  return box;
}

export function collectRotorNodes(root: THREE.Object3D): THREE.Object3D[] {
  root.updateWorldMatrix(true, true);
  const inverse = root.matrixWorld.clone().invert();
  const clusters = new Map<string, THREE.Object3D[]>();
  const result: THREE.Object3D[] = [];
  function visit(node: THREE.Object3D) {
    if (node.userData.isFanOverlay) return;
    if (node.userData.isRotorPivot) {
      result.push(node);
      return;
    }
    const name = node.name;
    let key: string | undefined;
    if (/^(fan_rotor|(?:\d+__)?Rotor$|(?:Astral-)?Impeller-\d+$|Plastic_Matte_Impeller$)/i.test(name)) {
      key = node.uuid;
    } else if (/^\d+__Axial_fan_/i.test(name)) {
      key = name.replace(/(_-?1)_\d+$/, '$1');
    } else if (/^(?:10__Rotor_hub|11__Nine_swept_blades|Axial_blade|14__Rotor_)/i.test(name)) {
      key = 'single';
    } else if (/^(Opal_blade|Hub)\d*$/i.test(name)) {
      const center = boundsInFrame([node], inverse).getCenter(new THREE.Vector3());
      key = center.z < 0 ? 'rear' : 'front';
    }
    if (!key) return node.children.forEach(visit);
    const group = clusters.get(key) ?? [];
    group.push(node);
    clusters.set(key, group);
  }
  root.children.forEach(visit);
  for (const nodes of clusters.values()) {
    const bounds = boundsInFrame(nodes, inverse);
    const [depth, width, height] = bounds.getSize(new THREE.Vector3()).toArray().sort((a, b) => a - b);
    // Reject merged shrouds, connectors and isolated hub caps.
    if (nodes.every(n => /^(Hub\d*|10__Rotor_hub.*)$/i.test(n.name))) continue;
    if (width < .02 || width < .88 * height || depth > .55 * width) continue;
    const center = bounds.getCenter(new THREE.Vector3());
    const first = nodes[0];
    const origin = first.getWorldPosition(new THREE.Vector3()).applyMatrix4(inverse);
    if (nodes.length === 1 && origin.distanceTo(center) <= .001) {
      result.push(first);
      continue;
    }
    const pivot = new THREE.Group();
    pivot.name = 'pivot_' + first.name;
    pivot.userData.isRotorPivot = true;
    pivot.position.copy(center);
    root.add(pivot);
    for (const node of nodes) pivot.attach(node);
    result.push(pivot);
  }
  return result;
}

function localBounds(root: THREE.Object3D): THREE.Box3 {
  root.updateWorldMatrix(true, true);
  return boundsInFrame([root], root.matrixWorld.clone().invert());
}

function makeOverlayRotor(diameterM: number): THREE.Group {
  const rotor = new THREE.Group();
  rotor.userData.isFanOverlay = true;
  const bladeMat = new THREE.MeshStandardMaterial({
    color: '#2a313c',
    roughness: 0.42,
    metalness: 0.22,
    polygonOffset: true,
    polygonOffsetFactor: -2,
    polygonOffsetUnits: -2,
  });
  const hubMat = new THREE.MeshStandardMaterial({ color: '#14181e', roughness: 0.35, metalness: 0.45 });
  const thickness = Math.max(0.0011, diameterM * 0.035);
  const hub = new THREE.Mesh(
    new THREE.CylinderGeometry(diameterM * 0.12, diameterM * 0.12, thickness, 16),
    hubMat,
  );
  hub.rotation.x = Math.PI / 2;
  hub.userData.isFanOverlay = true;
  rotor.add(hub);
  const bladeGeo = new THREE.BoxGeometry(diameterM * 0.34, diameterM * 0.07, thickness * 0.7);
  for (let i = 0; i < 7; i++) {
    const pivot = new THREE.Group();
    pivot.rotation.z = (i / 7) * Math.PI * 2;
    pivot.userData.isFanOverlay = true;
    const blade = new THREE.Mesh(bladeGeo, bladeMat);
    blade.position.x = diameterM * 0.26;
    blade.rotation.x = 0.42;
    blade.userData.isFanOverlay = true;
    blade.castShadow = false;
    pivot.add(blade);
    rotor.add(pivot);
  }
  return rotor;
}

function removeOverlays(root: THREE.Object3D): void {
  const marked: THREE.Object3D[] = [];
  root.traverse((node) => {
    if (node !== root && node.userData?.isFanOverlay) marked.push(node);
  });
  const tops = marked.filter((node) => !marked.some((other) => other !== node && isUnder(node, other)));
  for (const node of tops) {
    node.removeFromParent();
    disposeObject3D(node);
  }
}

function attachFallbackRotors(root: THREE.Object3D, kind: FanHostKind): THREE.Object3D[] {
  // A merged tower exposes no safe exterior fan plane.
  if (kind === 'cooler') return [];
  const box = localBounds(root);
  if (box.isEmpty()) return [];
  const size = box.getSize(new THREE.Vector3());
  const center = box.getCenter(new THREE.Vector3());
  const axes: FanSpinAxis[] = ['x', 'y', 'z'];
  // GPU intakes and the SF1000 / Focus grille share the -Y datum.
  const intake = kind === 'gpu' || kind === 'psu';
  const spin = intake ? 'y' : axes.reduce((best, axis) => (size[axis] < size[best] ? axis : best));
  const inPlane = axes.filter((axis) => axis !== spin);
  const longAxis = size[inPlane[0]] >= size[inPlane[1]] ? inPlane[0] : inPlane[1];
  const span = size[longAxis];
  const face = Math.min(size[inPlane[0]], size[inPlane[1]]);
  let count = 1;
  if (kind === 'gpu') count = Math.max(1, Math.min(4, Math.round(span / Math.max(0.07, face * 0.85))));
  else if (kind === 'radiator') count = Math.max(1, Math.min(3, Math.round(span / 0.12)));
  else if (kind === 'fan_top' || kind === 'fan_rear') count = span > face * 1.75 ? 2 : 1;

  const diameter = Math.max(0.028, Math.min(face * 0.72, span / count * 0.86));
  const created: THREE.Object3D[] = [];
  for (let i = 0; i < count; i++) {
    const mount = new THREE.Group();
    mount.name = `fan_overlay_mount_${i + 1}`;
    mount.userData.isFanOverlay = true;
    const position = center.clone();
    position[spin] = intake ? box.min.y - 0.0006 : box.max[spin] + 0.0011;
    position[longAxis] = center[longAxis] + (i - (count - 1) / 2) * (span / (count + 0.4));
    mount.position.copy(position);
    if (spin === 'y') mount.rotation.x = (intake ? 1 : -1) * Math.PI / 2;
    else if (spin === 'x') mount.rotation.y = -Math.PI / 2;
    const rotor = makeOverlayRotor(diameter);
    rotor.name = `fan_rotor_overlay_${i + 1}`;
    mount.add(rotor);
    root.add(mount);
    created.push(rotor);
  }
  return created;
}

export class FanAnimator {
  private fans: SpinningFanHandle[] = [];
  rpmFactor = 0;

  get handles(): readonly SpinningFanHandle[] {
    return this.fans;
  }

  primeSpin(factor: number): void {
    this.rpmFactor = Math.max(0, Math.min(1, factor));
  }

  rescan(hosts: readonly FanScanHost[]): void {
    this.fans = [];
    for (const host of hosts) {
      removeOverlays(host.object);
      let rotors = collectRotorNodes(host.object);
      if (rotors.length === 0) rotors = attachFallbackRotors(host.object, host.kind);
      for (const node of rotors) {
        this.fans.push({
          node,
          axis: detectSpinAxis(node),
          rpm: FAN_BASE_RPM[host.kind],
          direction: 1,
          kind: host.kind,
        });
      }
    }
  }

  /**
   * Advances spin-up / coast-down and blade angle.
   * Returns whether the render loop should stay awake.
   */
  update(
    dt: number,
    powerOn: boolean,
    mount: Pick<MountOptions, 'fanTopDirection' | 'fanRearDirection'>,
  ): boolean {
    this.rpmFactor = stepRpmFactor(this.rpmFactor, powerOn, dt);
    if (this.rpmFactor > 0) {
      for (const fan of this.fans) {
        if (!fan.node.parent) continue;
        const direction = fanDirectionSign(fan.kind, mount);
        fan.direction = direction;
        const delta = stepFanAngle(fan.rpm, this.rpmFactor, dt, direction);
        fan.node.rotateOnAxis(AXIS_VECTOR[fan.axis], delta);
      }
    }
    return this.needsFrame(powerOn);
  }

  needsFrame(powerOn: boolean): boolean {
    if (this.rpmFactor > 0.001) return true;
    return powerOn && this.fans.length > 0;
  }
}

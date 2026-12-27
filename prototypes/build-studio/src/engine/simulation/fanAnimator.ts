import * as THREE from 'three';
import { enclosingCenter } from './rotorCircle';
import type { MountOptions } from '../domain/types';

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

/**
 * Real speeds alias at 60fps. At this scale even a 1500 RPM cooler turns less than half a blade pitch per frame
 * while its blades are still visible, so they never appear to stop or run backwards before the blur takes over.
 */
export const FAN_VISUAL_RPM_SCALE = 0.12;

export const FAN_SPIN_UP_SEC = 1.2;
export const FAN_COAST_DOWN_SEC = 1.8;

/** Seconds from standstill to nominal speed and back. Bigger or slower-driven rotors take longer. */
export const FAN_INERTIA: Record<FanHostKind, { up: number; down: number }> = {
  fan_top: { up: FAN_SPIN_UP_SEC, down: FAN_COAST_DOWN_SEC },
  fan_rear: { up: FAN_SPIN_UP_SEC, down: FAN_COAST_DOWN_SEC },
  cooler: { up: 1.05, down: 1.65 },
  radiator: { up: 1.3, down: 2 },
  gpu: { up: 1.45, down: 2.2 },
  psu: { up: 1.7, down: 2.6 },
};

/**
 * A coasting rotor slower than this has stopped. Speeds snap to exactly 0 here, so "still turning", "needs a frame"
 * and "needs motion blur" are all the same test: `speed > 0`.
 */
export const FAN_STOP_SPEED = 0.001;

/** tanh spin-up is rescaled so it reaches exactly 1 after the nominal duration. */
const SPIN_UP_LIMIT = 0.995;
const SPIN_UP_SPAN = Math.atanh(SPIN_UP_LIMIT);
/** Share of air drag against bearing friction in the coast-down: higher drops faster at first. */
const COAST_ANGLE = 1.1;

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
  /** Current share of the nominal RPM, 0..1. Survives rescans. */
  speed: number;
}

export interface FanScanHost {
  object: THREE.Object3D;
  kind: FanHostKind;
  socketId: string;
}

export function fanHostKindFromSocket(socketId: string): FanHostKind | null {
  if (socketId.startsWith('socket_rad') || socketId.includes('radiator')) return 'radiator';
  if (socketId.includes('fan_rear')) return 'fan_rear';
  // Top / front / bottom / side fan sockets all spin as standalone fans.
  if (socketId.includes('fan_')) return 'fan_top';
  if (socketId.includes('cooler')) return 'cooler';
  if (socketId.includes('gpu')) return 'gpu';
  if (socketId.includes('psu')) return 'psu';
  return null;
}

export function fanDirectionSign(
  _kind: FanHostKind,
  _mount: Pick<MountOptions, 'fanTopDirection' | 'fanRearDirection'>,
): 1 | -1 {
  // Intake is already rotated at the socket. Blade pitch stays fixed locally.
  return 1;
}

/**
 * Rotor speed after `dt`, following the closed-form motor and drag curves so the result does not depend on the
 * frame rate. Spin-up: constant torque against quadratic drag (tanh). Coast-down: drag plus friction (tan),
 * quick at first and then a slow roll to a full stop.
 */
export function stepRpmFactor(current: number, powerOn: boolean, dt: number, kind: FanHostKind = 'fan_top'): number {
  const { up, down } = FAN_INERTIA[kind];
  const elapsed = Math.max(0, dt);
  if (powerOn) {
    if (current >= 1) return 1;
    const next = Math.tanh(Math.atanh(Math.max(0, current) * SPIN_UP_LIMIT) + (SPIN_UP_SPAN * elapsed) / up) / SPIN_UP_LIMIT;
    return next > 0.99999 ? 1 : next;
  }
  if (current <= 0) return 0;
  const phase = Math.atan(Math.min(1, current) * Math.tan(COAST_ANGLE)) - (COAST_ANGLE * elapsed) / down;
  const next = phase > 0 ? Math.tan(phase) / Math.tan(COAST_ANGLE) : 0;
  return next < FAN_STOP_SPEED ? 0 : next;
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
  return thinAxis(box);
}

function thinAxis(box: THREE.Box3): FanSpinAxis {
  const size = box.getSize(new THREE.Vector3());
  if (size.x <= size.y && size.x <= size.z) return 'x';
  if (size.y <= size.x && size.y <= size.z) return 'y';
  return 'z';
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

const axes: FanSpinAxis[] = ['x', 'y', 'z'];

function rotorCenter(nodes: THREE.Object3D[], inverse: THREE.Matrix4, bounds: THREE.Box3) {
  const axis = thinAxis(bounds);
  const [u, v] = axes.filter(a => a !== axis);
  const points: THREE.Vector2[] = [];
  const hubs: THREE.Vector2[] = [];
  const diameter = bounds.max[u] - bounds.min[u];
  const p = new THREE.Vector3();
  for (const node of nodes) node.traverse(child => {
    if (!(child instanceof THREE.Mesh)) return;
    const matrix = new THREE.Matrix4().multiplyMatrices(inverse, child.matrixWorld);
    const positions = child.geometry.attributes.position;
    const start = points.length;
    const box = new THREE.Box2();
    for (let i = 0; i < positions.count; i++) {
      p.fromBufferAttribute(positions, i).applyMatrix4(matrix);
      const point = new THREE.Vector2(p[u], p[v]);
      points.push(point);
      box.expandByPoint(point);
    }
    const size = box.getSize(new THREE.Vector2());
    if (size.x > 0 && size.x < diameter * .65 && Math.abs(size.x - size.y) <= .0006) {
      hubs.push(enclosingCenter(points.slice(start)));
    }
  });
  const outer = enclosingCenter(points);
  const hub = hubs.find(h => h.distanceTo(outer) < .000025) ?? outer;
  const center = new THREE.Vector3();
  center[axis] = (bounds.min[axis] + bounds.max[axis]) / 2;
  center[u] = hub.x;
  center[v] = hub.y;
  return { center, axis };
}

export function collectRotorNodes(root: THREE.Object3D): THREE.Object3D[] {
  root.updateWorldMatrix(true, true);
  const inverse = root.matrixWorld.clone().invert();
  const loki = !!root.getObjectByName('Axial_blade');
  const clusters = new Map<string, THREE.Object3D[]>();
  const result: THREE.Object3D[] = [];
  function visit(node: THREE.Object3D) {
    if (node.userData.isRotorPivot) {
      result.push(node);
      return;
    }
    const name = node.name;
    let key: string | undefined;
    if (/^(fan_rotor_?\d*$|F02_곡면_임펠러$|Impeller$|(?:\d+__)?Rotor$|(?:Astral-)?Impeller-\d+$|Plastic_Matte_Impeller$)/i.test(name)) {
      key = node.uuid;
    } else if (loki && /^(Motor|ROG_emblem(?:001|002)?)$/.test(name)) {
      key = 'single';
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
    const { center, axis } = rotorCenter(nodes, inverse, bounds);
    const first = nodes[0];
    const origin = first.getWorldPosition(new THREE.Vector3()).applyMatrix4(inverse);
    origin[axis] = center[axis];
    if (nodes.length === 1 && origin.distanceTo(center) <= .00025) {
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

export class FanAnimator {
  private fans: SpinningFanHandle[] = [];
  /** Fastest fan's share of its nominal RPM. */
  rpmFactor = 0;

  get handles(): readonly SpinningFanHandle[] {
    return this.fans;
  }

  primeSpin(factor: number): void {
    this.rpmFactor = Math.max(0, Math.min(1, factor));
    for (const fan of this.fans) fan.speed = this.rpmFactor;
  }

  rescan(hosts: readonly FanScanHost[]): void {
    const speeds = new Map(this.fans.map((fan) => [fan.node, fan.speed]));
    this.fans = [];
    for (const host of hosts) {
      const rotors = collectRotorNodes(host.object);
      for (const node of rotors) {
        this.fans.push({
          node,
          axis: detectSpinAxis(node),
          rpm: FAN_BASE_RPM[host.kind],
          direction: 1,
          kind: host.kind,
          speed: speeds.get(node) ?? this.rpmFactor,
        });
      }
    }
  }

  /**
   * Advances spin-up / coast-down and blade angle.
   * Returns whether the render loop should stay awake. The step in which a fan stops still counts: that frame
   * shows the authored blades again.
   */
  update(
    dt: number,
    powerOn: boolean,
    mount: Pick<MountOptions, 'fanTopDirection' | 'fanRearDirection'>,
  ): boolean {
    let fastest = this.fans.length > 0 ? 0 : stepRpmFactor(this.rpmFactor, powerOn, dt);
    let turned = false;
    for (const fan of this.fans) {
      const before = fan.speed;
      fan.speed = stepRpmFactor(before, powerOn, dt, fan.kind);
      fastest = Math.max(fastest, fan.speed);
      turned ||= before > 0 || fan.speed > 0;
      if (!fan.node.parent || (before === 0 && fan.speed === 0)) continue;
      fan.direction = fanDirectionSign(fan.kind, mount);
      // Mean speed over the step keeps the angle smooth through acceleration.
      const delta = stepFanAngle(fan.rpm, (before + fan.speed) / 2, dt, fan.direction);
      fan.node.rotateOnAxis(AXIS_VECTOR[fan.axis], delta);
      fan.node.quaternion.normalize();
    }
    this.rpmFactor = fastest;
    return turned || this.needsFrame(powerOn);
  }

  needsFrame(powerOn: boolean): boolean {
    if (this.rpmFactor > 0) return true;
    return powerOn && this.fans.length > 0;
  }
}

import * as THREE from 'three';
import type { PowerCableLengths } from '../domain/types';
import type { ChassisSolid } from './chassisSolid';
export interface CableObstacle {
  key: string;
  box: THREE.Box3;
}

export interface PowerCableSceneContext {
  caseRoot: THREE.Object3D;
  /** Closed case interior in caseRoot coordinates, in meters. */
  caseBox: THREE.Box3;
  mountedHardware: ReadonlyMap<string, THREE.Object3D>;
  obstacles?: readonly CableObstacle[];
  previous?: readonly CableRoute[];
  /** Exact chassis surfaces; power leads and their connectors stay clear of them. */
  chassis?: ChassisSolid | null;
  /** Optional custom set. Unspecified connectors retain their catalog lengths. */
  cableLengthsMm?: PowerCableLengths;
  /** Opt-in experiment. Use stock lengths where known and model nylon ties. */
  cableStudy?: boolean;
}

export interface CablePort {
  widthAxis?: THREE.Vector3;
  bankWidth?: number;
  position: THREE.Vector3;
  normal: THREE.Vector3;
  host: string;
}

export function caseLocalGeometryBounds(root: THREE.Object3D, worldToCase: THREE.Matrix4): THREE.Box3 {
  const box = new THREE.Box3();
  const vertex = new THREE.Vector3();
  const matrix = new THREE.Matrix4();
  root.traverse(node => {
    if (!(node instanceof THREE.Mesh)) return;
    const positions = node.geometry.getAttribute('position');
    if (!positions) return;
    matrix.multiplyMatrices(worldToCase, node.matrixWorld);
    for (let i = 0; i < positions.count; i++) {
      box.expandByPoint(node.getVertexPosition(i, vertex).applyMatrix4(matrix));
    }
  });
  return box;
}

/** How near (m) a part has to be to a hose outlet for its bounding box to matter there. */
const outletReach = .01;

/**
 * Boxes around the single faces of a mesh. Sloped faces are cut into 0.5 mm slices and only faces in the same slice
 * are merged, so that neither a rounded edge nor the open side of an L-shaped part is filled in.
 */
function faceBoxes(mesh: THREE.Mesh, matrix: THREE.Matrix4, start: number, count: number): Iterable<THREE.Box3> {
  const { index } = mesh.geometry;
  const layer = .0005;
  const layers = new Map<string, THREE.Box3>();
  const corners = [new THREE.Vector3(), new THREE.Vector3(), new THREE.Vector3()];
  const face = new THREE.Box3();
  const size = new THREE.Vector3();
  const point = new THREE.Vector3();
  for (let i = start; i < start + count; i += 3) {
    corners.forEach((corner, j) => mesh.getVertexPosition(index?.getX(i + j) ?? i + j, corner).applyMatrix4(matrix));
    face.setFromPoints(corners).getSize(size);
    const thin = axes.reduce((a, b) => (size[b] < size[a] ? b : a));
    const first = Math.floor(face.min[thin] / layer);
    const last = Math.max(first, Math.ceil(face.max[thin] / layer - 1e-6) - 1);
    for (let slice = first; slice <= last; slice++) {
      const from = slice === first ? face.min[thin] : slice * layer;
      const to = slice === last ? face.max[thin] : (slice + 1) * layer;
      const box = new THREE.Box3();
      corners.forEach((a, j) => {
        const b = corners[(j + 1) % 3];
        const [low, high] = a[thin] <= b[thin] ? [a, b] : [b, a];
        if (low[thin] > to || high[thin] < from) return;
        const rise = high[thin] - low[thin];
        if (!rise) {
          box.expandByPoint(low).expandByPoint(high);
          return;
        }
        for (const level of [from, to]) {
          box.expandByPoint(point.lerpVectors(low, high, THREE.MathUtils.clamp((level - low[thin]) / rise, 0, 1)));
        }
      });
      const id = `${thin}${slice},${box.getCenter(point).multiplyScalar(100).floor().toArray()}`;
      const same = layers.get(id);
      if (same) same.union(box);
      else layers.set(id, box);
    }
  }
  return layers.values();
}

/**
 * Bounding boxes of the mounted parts. They overstate hollow, L-shaped and rounded parts; parts within `outletReach`
 * of an `outlets` point (case space) are bounded face by face instead, which is exact but slower to route around.
 */
export function collectCableObstacles(
  context: PowerCableSceneContext,
  outlets: readonly THREE.Vector3[] = [],
): CableObstacle[] {
  context.caseRoot.updateWorldMatrix(true, true);
  const inverse = context.caseRoot.matrixWorld.clone().invert();
  const result: CableObstacle[] = [];
  const atOutlet = (box: THREE.Box3) => outlets.some(outlet => box.distanceToPoint(outlet) < outletReach);
  for (const [key, root] of context.mountedHardware) {
    root.traverse(node => {
      if (!(node instanceof THREE.Mesh)) return;
      const geometry = node.geometry;
      const push = (box: THREE.Box3, matrix: THREE.Matrix4, start: number, count: number) => {
        if (box.isEmpty()) return;
        if (!atOutlet(box)) result.push({ key, box });
        else for (const part of faceBoxes(node, matrix, start, count)) result.push({ key, box: part });
      };
      // The VRM sink and pump wrap around outlets. An aggregate bounding
      // box fills the connector cutout, so bound the individual faces there.
      if (!outlets.length && /VRM_heatsink|^Pump$/i.test(node.name)) {
        const matrix = new THREE.Matrix4().multiplyMatrices(inverse, node.matrixWorld);
        const vertex = new THREE.Vector3();
        const cells = new Map<string, THREE.Box3>();
        for (let i = 0; i < (geometry.index?.count ?? geometry.attributes.position.count); i += 3) {
          const face = new THREE.Box3();
          for (let j = i; j < i + 3; j++) {
            face.expandByPoint(node.getVertexPosition(geometry.index?.getX(j) ?? j, vertex).applyMatrix4(matrix));
          }
          const id = face.getCenter(vertex).multiplyScalar(100).floor().toArray().join();
          if (!cells.has(id)) cells.set(id, face);
          else cells.get(id)!.union(face);
        }
        for (const box of cells.values()) result.push({ key, box });
        return;
      }
      const toCase = new THREE.Matrix4().multiplyMatrices(inverse, node.matrixWorld);
      const sourceBoxes = node.userData.sourceLocalBoxes as
        | Array<[number, number, number, number, number, number]>
        | undefined;
      if (sourceBoxes && sourceBoxes.length > 0) {
        const ranges = node.userData.sourceRanges as Array<[number, number]> | undefined;
        sourceBoxes.forEach((b, i) => {
          const box = new THREE.Box3(
            new THREE.Vector3(b[0], b[1], b[2]),
            new THREE.Vector3(b[3], b[4], b[5])
          ).applyMatrix4(toCase);
          const range = ranges?.[i];
          if (range) push(box, toCase, range[0], range[1]);
          else if (!box.isEmpty()) result.push({ key, box });
        });
        return;
      }
      if (!geometry.boundingBox) geometry.computeBoundingBox();
      const box = geometry.boundingBox.clone().applyMatrix4(toCase);
      push(box, toCase, 0, geometry.index?.count ?? geometry.attributes.position.count);
    });
  }
  return result;
}

type Axis = 'x' | 'y' | 'z';
const axes: Axis[] = ['x', 'y', 'z'];

export interface CableRoute {
  curve: THREE.CurvePath<THREE.Vector3>;
  samples: THREE.Vector3[];
  radius: number;
  /** Local swept radius along a tapered fitting, in metres. */
  radiusAt?: (point: THREE.Vector3) => number;
  ports: readonly [CablePort, CablePort];
}

interface IndexedObstacle { key: string; box: THREE.Box3; surface: THREE.Box3 }
type ObstacleIndex = Map<number, IndexedObstacle[]>;

/** Costs of one clearance sample and of each box next to it, in candidate boxes tested. */
const SAMPLE_WORK = 10;
const CONTACT_WORK = 5;
/** Grid points around a target that rule out a sealed pocket. The pockets at real outlets have up to 120. */
const MAX_POCKET = 1000;

/**
 * Work left for routing around one set of obstacles. It counts the samples and boxes tested, never the time, so the
 * same scene gives the same routes on every machine. Once it is spent nothing is clear any more and searches end.
 */
export class RouteEffort {
  private readonly indexes = new Map<string, ObstacleIndex>();

  constructor(private remaining: number) {}

  get spent(): boolean {
    return this.remaining <= 0;
  }

  use(work: number): void {
    this.remaining -= work;
  }

  extend(work: number): void {
    this.remaining += work;
  }

  /** The obstacles never change during one effort, so checkers of the same size share their index. */
  index(id: string, build: () => ObstacleIndex): ObstacleIndex {
    let index = this.indexes.get(id);
    if (!index) this.indexes.set(id, index = build());
    return index;
  }
}

interface SearchNode { id: number; cost: number; priority: number }

class RouteQueue {
  private items: SearchNode[] = [];

  push(node: SearchNode) {
    let i = this.items.length;
    this.items.push(node);
    while (i > 0) {
      const parent = (i - 1) >> 1;
      if (this.items[parent].priority <= node.priority) break;
      this.items[i] = this.items[parent];
      i = parent;
    }
    this.items[i] = node;
  }

  pop(): SearchNode | undefined {
    const first = this.items[0];
    const last = this.items.pop();
    if (!last || !this.items.length) return first;
    let i = 0;
    while (i * 2 + 1 < this.items.length) {
      let child = i * 2 + 1;
      if (this.items[child + 1]?.priority < this.items[child].priority) child++;
      if (this.items[child].priority >= last.priority) break;
      this.items[i] = this.items[child];
      i = child;
    }
    this.items[i] = last;
    return first;
  }
}

/** Distance to the nearest edge of the box (the second-smallest wall distance). */
function edgeDistance(p: THREE.Vector3, bounds: THREE.Box3): number {
  const gaps = axes.map(a => Math.min(p[a] - bounds.min[a], bounds.max[a] - p[a])).sort((a, b) => a - b);
  return gaps[1];
}

function gridPath(
  start: THREE.Vector3,
  end: THREE.Vector3,
  bounds: THREE.Box3,
  clear: (a: THREE.Vector3, b: THREE.Vector3) => boolean,
  step: number,
  effort?: RouteEffort,
  hugWalls = 0,
): THREE.Vector3[] | undefined {
  // Bound the search cost for oversized community scenes.
  const size = bounds.getSize(new THREE.Vector3());
  step = Math.max(step, Math.cbrt(size.x * size.y * size.z / 340_000), size.length() / 500);
  const coordinates = axes.map(axis => {
    const min = bounds.min[axis];
    const max = bounds.max[axis];
    const count = Math.max(1, Math.ceil((max - min) / step));
    const ticks = Array.from({ length: count + 1 }, (_, i) => min + (max - min) * i / count);
    return [...new Set([...ticks, start[axis], end[axis]])].sort((a, b) => a - b);
  });
  const [xs, ys, zs] = coordinates;
  const strides = [1, xs.length, xs.length * ys.length];
  const index = (p: THREE.Vector3) => axes.reduce((id, a, axis) =>
    id + coordinates[axis].indexOf(p[a]) * strides[axis], 0);
  const source = index(start);
  const target = index(end);
  const count = strides[2] * zs.length;
  if (count > 500_000) return undefined;
  const costs = new Float64Array(count).fill(Infinity);
  const parents = new Int32Array(count).fill(-1);
  const occupancy = new Uint8Array(count); // 0 unknown, 1 blocked, 2 open
  const queue = new RouteQueue();
  const point = (id: number) => new THREE.Vector3(xs[id % xs.length],
    ys[Math.floor(id / strides[1]) % ys.length], zs[Math.floor(id / strides[2])]);

  const isOpen = (id: number) => {
    if (!occupancy[id]) {
      const p = point(id);
      occupancy[id] = clear(p, p) ? 2 : 1;
    }
    return occupancy[id] === 2;
  };
  const neighbours = (id: number) => coordinates.flatMap((ticks, axis) => {
    const coordinate = Math.floor(id / strides[axis]) % ticks.length;
    return [-1, 1].filter(dir => coordinate + dir >= 0 && coordinate + dir < ticks.length).map(dir => id + dir * strides[axis]);
  });
  // Cells filled back from the target. Only one of the two searches below ever runs, so they share the array.
  let marks: Uint8Array | undefined;
  const targetMarks = () => {
    if (!marks) {
      marks = new Uint8Array(count);
      marks[target] = 1;
    }
    return marks;
  };
  // Fills the space around the target in step with the search. A target in a sealed pocket is thus noticed at once,
  // not after the search has been through the whole case. It ends where the search has been, or in a large space.
  const frontier = [target];
  let filled = 0;
  const isSealed = () => {
    if (filled >= MAX_POCKET) return false;
    const id = frontier.pop();
    if (id === undefined) return true;
    filled++;
    const reached = targetMarks();
    const p = point(id);
    for (const next of neighbours(id)) {
      if (reached[next] || !isOpen(next) || !clear(p, point(next))) continue;
      if (costs[next] < Infinity) {
        filled = MAX_POCKET;
        return false;
      }
      reached[next] = 1;
      frontier.push(next);
    }
    return false;
  };
  // A long search without a work budget usually means one end is shut in (a PSU chamber, say). Flooding back from the
  // goal finds that out after filling the small side, instead of exhausting the whole case first.
  const flood = [target];
  let met = false;
  /** False once the goal's surroundings are exhausted without reaching the start. */
  const stillReachable = () => {
    const flooded = targetMarks();
    for (let n = 0; n < 4 && !met; n++) {
      const id = flood.pop();
      if (id === undefined) return false;
      for (let axis = 0; axis < 3; axis++) {
        const coordinate = Math.floor(id / strides[axis]) % coordinates[axis].length;
        for (const dir of [-1, 1]) {
          if (coordinate + dir < 0 || coordinate + dir >= coordinates[axis].length) continue;
          const next = id + dir * strides[axis];
          if (flooded[next]) continue;
          if (next === source || costs[next] < Infinity) met = true;
          flooded[next] = 1;
          if (isOpen(next)) flood.push(next);
        }
      }
    }
    return true;
  };

  costs[source] = 0;
  queue.push({ id: source, cost: 0, priority: 0 });
  let expanded = 0;
  for (let current = queue.pop(); current && !effort?.spent; current = queue.pop()) {
    const { id, cost } = current;
    if (cost !== costs[id]) continue;
    if (effort) {
      if (id !== target && isSealed()) return undefined;
    } else if (++expanded > 1500 && !met && !stillReachable()) {
      return undefined;
    }
    if (id === target) {
      const path = [];
      for (let i = target; i !== -1; i = parents[i]) path.push(point(i));
      return path.reverse();
    }
    const p = point(id);
    for (let axis = 0; axis < 3; axis++) {
      const ticks = coordinates[axis];
      const stride = strides[axis];
      const coordinate = Math.floor(id / stride) % ticks.length;
      for (const dir of [-1, 1]) {
        const next = id + dir * stride;
        if (coordinate + dir < 0 || coordinate + dir >= ticks.length || !isOpen(next)) continue;
        const q = point(next);
        const turn = parents[id] >= 0 && id - parents[id] !== dir * stride ? 0.004 : 0;
        const wall = Math.min(q.x - bounds.min.x, bounds.max.x - q.x, q.y - bounds.min.y,
          bounds.max.y - q.y, q.z - bounds.min.z, bounds.max.z - q.z);
        // Leads tucked into the chassis edges pay for every step away from the nearest two walls.
        const open = hugWalls ? Math.min(1, edgeDistance(q, bounds) / .03) * hugWalls : 0;
        const nextCost = cost + p.distanceTo(q) * (1 + open) + turn + Math.max(0, .004 - wall) * .1;
        if (nextCost >= costs[next] || !clear(p, q)) continue;
        costs[next] = nextCost;
        parents[next] = id;
        const remaining = Math.abs(end.x - q.x) + Math.abs(end.y - q.y) + Math.abs(end.z - q.z);
        queue.push({ id: next, cost: nextCost, priority: nextCost + 1.18 * remaining });
      }
    }
  }
  return undefined;
}

const SOCKET_RADIUS = 0.012;
const ANGLED_SOCKET_RADIUS = 0.0145;
export const SAMPLE_STEP = 0.0004;

function portSocketRadius(port: CablePort): number {
  const maxAxis = Math.max(Math.abs(port.normal.x), Math.abs(port.normal.y), Math.abs(port.normal.z));
  return maxAxis < 0.98 ? ANGLED_SOCKET_RADIUS : SOCKET_RADIUS;
}

export interface CableClearanceChecker {
  bounds: THREE.Box3;
  clear: (a: THREE.Vector3, b: THREE.Vector3) => boolean;
}

export interface ChassisClearance {
  solid: ChassisSolid;
  /** Centre lines checked besides the route itself, for ribbons wider than the swept radius. */
  offsets?: readonly THREE.Vector3[];
  /** Smallest passage worth trying, when it is larger than the swept radius. */
  passage?: number;
}

/** Free distance a bundle needs right at its connectors, before the strands have gathered. */
const FAN_OUT_CLEARANCE = .0018;

export function createCableClearanceChecker(
  ports: readonly [CablePort, CablePort],
  caseBox: THREE.Box3,
  obstacles: readonly CableObstacle[],
  radius: number,
  previous: readonly CableRoute[] = [],
  margin = 0.0025,
  verifyPlugMesh = false,
  radiusAt?: CableRoute['radiusAt'],
  effort?: RouteEffort,
  chassis?: ChassisClearance,
): CableClearanceChecker | undefined {
  if (!(radius > 0) || !Number.isFinite(radius)
    || !Number.isFinite(caseBox.getSize(new THREE.Vector3()).lengthSq())
    || ports.some(port => !Number.isFinite(port.position.lengthSq()) || !(port.normal.lengthSq() > 0))) return undefined;
  const bounds = caseBox.clone().expandByScalar(-radius - 0.0002);
  if (bounds.isEmpty() || ports.some(port => !bounds.containsPoint(port.position))) return undefined;

  // Re-sampling a curve on the inset face can move a point by a few ulps.
  // Keep the routing grid and the 0.2 mm inset independent of that round-off.
  const probeBounds = bounds.clone().expandByScalar(1e-12);
  const cellSize = Math.max(0.012, bounds.getSize(new THREE.Vector3()).length() / 90);
  const cell = (value: number) => Math.floor(value / cellSize);
  const cellKey = (x: number, y: number, z: number) => (x * 73856093) ^ (y * 19349663) ^ (z * 83492791);
  const buildIndex = () => {
    const index: ObstacleIndex = new Map();
    for (const { key: host, box } of obstacles) {
      const obstacle = {
        key: host,
        box: box.clone().expandByScalar(radius + margin),
        surface: box.clone().expandByScalar(SAMPLE_STEP / 2),
      };
      const { min, max } = obstacle.box.clone().intersect(bounds);
      for (let x = cell(min.x); x <= cell(max.x); x++)
        for (let y = cell(min.y); y <= cell(max.y); y++)
          for (let z = cell(min.z); z <= cell(max.z); z++) {
            const key = cellKey(x, y, z);
            const bucket = index.get(key);
            if (bucket) bucket.push(obstacle);
            else index.set(key, [obstacle]);
          }
    }
    return index;
  };
  const buckets = effort ? effort.index(`${radius},${margin}`, buildIndex) : buildIndex();
  const reservations = new Map<number, Array<{ point: THREE.Vector3; padding: number }>>();
  for (const route of previous) {
    // Both polylines are sampled every 0.4 mm. The 0.8 mm buffer
    // covers the distance to the nearest sample on each.
    const separation = route.radius + radius + 0.0008;
    const box = new THREE.Box3();
    for (const point of route.samples) {
      box.set(point, point).expandByScalar(separation);
      const segment = { point, padding: (route.radiusAt?.(point) ?? route.radius) + .0008 };
      for (let x = cell(box.min.x); x <= cell(box.max.x); x++) {
        for (let y = cell(box.min.y); y <= cell(box.max.y); y++) {
          for (let z = cell(box.min.z); z <= cell(box.max.z); z++) {
            const key = cellKey(x, y, z);
            const bucket = reservations.get(key);
            if (bucket) bucket.push(segment);
            else reservations.set(key, [segment]);
          }
        }
      }
    }
  }
  const sockets = ports.map(port => ({ ...port, radius: portSocketRadius(port) }));
  const probe = new THREE.Vector3();
  const nearest = new THREE.Vector3();
  const segment = new THREE.Box3();
  // Strands leave a connector fanned out between brackets and gather with distance; the finished meshes decide there.
  const chassisNeed = (p: THREE.Vector3) => Math.min(Math.max(radiusAt?.(p) ?? radius, chassis?.passage ?? 0) + Math.min(margin, .0006),
    FAN_OUT_CLEARANCE + .6 * Math.min(p.distanceTo(ports[0].position), p.distanceTo(ports[1].position)));
  const [from, to, back] = [new THREE.Vector3(), new THREE.Vector3(), new THREE.Vector3()];
  const clearOfChassis = (a: THREE.Vector3, b: THREE.Vector3) => !chassis || (chassis.solid.segmentClear(a, b, chassisNeed)
    && (chassis.offsets ?? []).every(offset => chassis.solid.segmentClear(from.copy(a).add(offset), to.copy(b).add(offset),
      p => chassisNeed(back.copy(p).sub(offset)))));
  const clear = (a: THREE.Vector3, b: THREE.Vector3) => {
    if (effort?.spent) return false;
    if (!clearOfChassis(a, b)) return false;
    const steps = Math.ceil(a.distanceTo(b) / SAMPLE_STEP);
    segment.makeEmpty().expandByPoint(a).expandByPoint(b).expandByScalar(1e-9);
    let filtered: number | undefined;
    let near: IndexedObstacle[] = [];
    let bucket: ReturnType<typeof reservations.get>;
    for (let i = 0; i <= steps; i++) {
      probe.lerpVectors(a, b, steps ? i / steps : 0);
      if (!probeBounds.containsPoint(probe)) return false;
      const hash = cellKey(cell(probe.x), cell(probe.y), cell(probe.z));
      if (hash !== filtered) {
        const candidates = buckets.get(hash) ?? [];
        near = candidates.filter(({ box }) => box.intersectsBox(segment));
        bucket = reservations.get(hash);
        filtered = hash;
        effort?.use(candidates.length);
      }
      effort?.use(SAMPLE_WORK + CONTACT_WORK * near.length + (bucket?.length ?? 0));
      for (const { key, box, surface } of near) {
        if (!box.containsPoint(probe)) continue;
        const localRadius = radiusAt?.(probe) ?? radius;
        if (surface.distanceToPoint(probe) > localRadius + margin) continue;
        const fitsSocket = sockets.some(socket => {
          if (socket.host !== key) return false;
          const sr = socket.radius;
          if (probe.distanceToSquared(socket.position) > (sr - SAMPLE_STEP / 2) ** 2) return false;
          // A wide plug can occupy most of the socket opening. Its actual
          // cross-section is checked again after parallel transport.
          if (verifyPlugMesh && radius > sr - .002) return true;
          const contact = surface.clampPoint(probe, nearest);
          const extent = Math.sqrt(Math.max(0, localRadius ** 2 - contact.distanceToSquared(probe)));
          return Math.min(probe.distanceTo(socket.position) + localRadius, contact.distanceTo(socket.position) + extent) < sr;
        });
        if (!fitsSocket) return false;
      }
      if (!bucket) continue;
      const localRadius = radiusAt?.(probe) ?? radius;
      if (bucket.some(({ point, padding }) => point.distanceToSquared(probe) <= (padding + localRadius) ** 2)) return false;
    }
    return true;
  };
  return { bounds, clear };
}

export function measureClearRay(
  origin: THREE.Vector3,
  dir: THREE.Vector3,
  checker: CableClearanceChecker,
  maxDistance = 0.09,
  step = 0.002,
): number {
  if (!(step > 0) || !(maxDistance > 0) || !Number.isFinite(step) || !Number.isFinite(maxDistance)) return 0;
  let prev = origin;
  let dist = 0;
  for (let d = step; d <= maxDistance + 1e-6; d += step) {
    const clamped = Math.min(d, maxDistance);
    const next = origin.clone().addScaledVector(dir, clamped);
    if (!checker.clear(prev, next)) break;
    dist = clamped;
    prev = next;
  }
  return dist;
}

/**
 * Verifies that the discrete curvature radius along a sampled curve never drops below `minRadius`
 * (preventing pinched/self-intersecting TubeGeometry walls). Evaluates turning angles over a ~4 mm
 * chord window so 0.4 mm discretization noise is avoided.
 */
export function minBendRadiusOk(samples: readonly THREE.Vector3[], minRadius: number): boolean {
  return checkBendRadius(samples.length, i => samples[i], minRadius);
}

/** Read lazily so rejected splices only need to evaluate their bend stations. */
export function checkBendRadius(count: number, pointAt: (i: number) => THREE.Vector3, minRadius: number): boolean {
  const stride = Math.max(1, Math.round(0.004 / SAMPLE_STEP));
  if (!(minRadius > 0) || count <= stride * 2) return true;
  const v1 = new THREE.Vector3();
  const v2 = new THREE.Vector3();
  for (let i = stride; i < count - stride; i += Math.max(1, stride >> 1)) {
    const center = pointAt(i);
    v1.subVectors(center, pointAt(i - stride));
    v2.subVectors(pointAt(i + stride), center);
    const l1 = v1.length();
    const l2 = v2.length();
    if (l1 < 1e-6 || l2 < 1e-6) continue;
    const cos = THREE.MathUtils.clamp(v1.dot(v2) / (l1 * l2), -1, 1);
    const sinHalf = Math.sqrt(Math.max(0, (1 - cos) * 0.5));
    if (sinHalf < 1e-5) continue;
    const ds = (l1 + l2) * 0.5;
    const radius = ds / (2 * sinHalf);
    if (radius < minRadius) return false;
  }
  return true;
}

function polylineLength(pts: readonly THREE.Vector3[]): number {
  let sum = 0;
  for (let i = 1; i < pts.length; i++) sum += pts[i - 1].distanceTo(pts[i]);
  return sum;
}

export interface SmoothSplineOptions {
  targetLength?: number;
  gravityDir?: THREE.Vector3;
  minBendRadius?: number;
}

/**
 * Gently drapes interior anchors along gravity and open-cavity space when a routed path is
 * shorter than `targetLength`, preserving strict collision clearance at every accepted step.
 */
function drapeAnchorsTowardLength(
  anchors: readonly THREE.Vector3[],
  checker: CableClearanceChecker,
  options?: SmoothSplineOptions,
): THREE.Vector3[] {
  const targetLen = options?.targetLength;
  if (!targetLen || !Number.isFinite(targetLen) || anchors.length < 4) return [...anchors];
  if (polylineLength(anchors) >= targetLen * 0.94) return [...anchors];

  // Keep [port0, start] and [end, port1] pinned; subdivide long interior spans so slack can form
  const pts: THREE.Vector3[] = [anchors[0].clone(), anchors[1].clone()];
  for (let i = 2; i < anchors.length - 1; i++) {
    const prev = pts[pts.length - 1];
    const curr = anchors[i];
    if (prev.distanceTo(curr) > 0.075) {
      pts.push(prev.clone().lerp(curr, 0.5));
    }
    pts.push(curr.clone());
  }
  pts.push(anchors[anchors.length - 1].clone());
  if (pts.length < 5) return [...anchors];

  const s0 = pts[1];
  const s1 = pts[pts.length - 2];
  const down = (options?.gravityDir ?? new THREE.Vector3(0, -1, 0)).clone().normalize();
  const center = checker.bounds.getCenter(new THREE.Vector3());
  const chordDir = s1.clone().sub(s0);
  if (chordDir.lengthSq() > 1e-8) chordDir.normalize();
  const toCenter = center.sub(s0.clone().lerp(s1, 0.5));
  toCenter.addScaledVector(chordDir, -toCenter.dot(chordDir));
  const pushDirs: THREE.Vector3[] = [down];
  if (toCenter.lengthSq() > 1e-6) {
    const open = toCenter.normalize();
    pushDirs.push(down.clone().multiplyScalar(0.75).addScaledVector(open, 0.66).normalize(), open);
  }

  let currentLen = polylineLength(pts);
  for (let iter = 0; iter < 14 && currentLen < targetLen * 0.94; iter++) {
    let moved = false;
    for (let i = 2; i < pts.length - 2; i++) {
      const u = (i - 1) / (pts.length - 3);
      const weight = Math.sin(u * Math.PI);
      if (weight < 0.2) continue;
      const stepSize = Math.min(0.014, Math.max(0.004, (targetLen - currentLen) * 0.22)) * weight;
      for (const dir of pushDirs) {
        const cand = pts[i].clone().addScaledVector(dir, stepSize);
        const oldSpan = pts[i - 1].distanceTo(pts[i]) + pts[i].distanceTo(pts[i + 1]);
        const newSpan = pts[i - 1].distanceTo(cand) + cand.distanceTo(pts[i + 1]);
        if (newSpan <= oldSpan + 0.0004) continue;
        if (currentLen + (newSpan - oldSpan) > targetLen * 1.03) continue;
        if (checker.bounds.containsPoint(cand) && checker.clear(pts[i - 1], cand) && checker.clear(cand, pts[i + 1])) {
          pts[i].copy(cand);
          currentLen += newSpan - oldSpan;
          moved = true;
          break;
        }
      }
    }
    if (!moved) break;
  }
  return pts;
}

function buildSmoothSplineFromAnchors(
  anchors: readonly THREE.Vector3[],
  ports: readonly [CablePort, CablePort],
  checker: CableClearanceChecker,
): THREE.CurvePath<THREE.Vector3> | undefined {
  if (anchors.length < 3) return undefined;
  const p0 = ports[0].position;
  const p1 = ports[1].position;
  const free0 = measureClearRay(p0, ports[0].normal, checker, 0.08);
  const free1 = measureClearRay(p1, ports[1].normal, checker, 0.08);
  const stub0 = Math.min(0.006, free0 * 0.5, p0.distanceTo(anchors[1]) * 0.6);
  const stub1 = Math.min(0.006, free1 * 0.5, p1.distanceTo(anchors[anchors.length - 2]) * 0.6);
  if (stub0 < 0.001 || stub1 < 0.001) return undefined;

  const s0 = p0.clone().addScaledVector(ports[0].normal, stub0);
  const s1 = p1.clone().addScaledVector(ports[1].normal, stub1);
  if (!checker.clear(p0, s0) || !checker.clear(s1, p1)) return undefined;

  // Build deduplicated interior control polyline [s0, ...interior, s1]
  const rawPts: THREE.Vector3[] = [s0];
  for (let i = 1; i < anchors.length - 1; i++) {
    const a = anchors[i];
    if (a.distanceTo(rawPts[rawPts.length - 1]) > 0.003 && a.distanceTo(s1) > 0.003) {
      rawPts.push(a.clone());
    }
  }
  rawPts.push(s1);
  if (rawPts.length < 2) return undefined;

  // Subdivide overly long straight spans (> 90 mm) so relaxation can curve them organically
  const pts: THREE.Vector3[] = [rawPts[0]];
  for (let i = 1; i < rawPts.length; i++) {
    const prev = rawPts[i - 1];
    const curr = rawPts[i];
    if (prev.distanceTo(curr) > 0.09) {
      pts.push(prev.clone().lerp(curr, 0.5));
    }
    pts.push(curr);
  }

  // Collision-safe corner relaxation (3 passes) to soften grid corners into flowing arcs
  for (let pass = 0; pass < 3; pass++) {
    for (let i = 1; i < pts.length - 1; i++) {
      const target = pts[i - 1].clone().multiplyScalar(0.25)
        .addScaledVector(pts[i], 0.5)
        .addScaledVector(pts[i + 1], 0.25);
      for (const blend of [1.0, 0.6, 0.3]) {
        const cand = pts[i].clone().lerp(target, blend);
        if (checker.bounds.containsPoint(cand) && checker.clear(pts[i - 1], cand) && checker.clear(cand, pts[i + 1])) {
          pts[i].copy(cand);
          break;
        }
      }
    }
  }

  // Compute C1 Catmull-Rom tangents at interior knots, preserving exact port exit tangents
  const tangents: THREE.Vector3[] = pts.map((_, i) => {
    if (i === 0) return ports[0].normal.clone().normalize();
    if (i === pts.length - 1) return ports[1].normal.clone().negate().normalize();
    const dPrev = pts[i].clone().sub(pts[i - 1]);
    const dNext = pts[i + 1].clone().sub(pts[i]);
    if (dPrev.lengthSq() > 1e-10) dPrev.normalize();
    if (dNext.lengthSq() > 1e-10) dNext.normalize();
    const avg = dPrev.add(dNext);
    return avg.lengthSq() > 1e-8 ? avg.normalize() : dNext;
  });

  const curve = new THREE.CurvePath<THREE.Vector3>();
  curve.add(new THREE.LineCurve3(p0.clone(), s0.clone()));
  const maxStartHandle = Math.max(0.006, (free0 - stub0) * 0.9);
  const maxEndHandle = Math.max(0.006, (free1 - stub1) * 0.9);

  for (let i = 0; i < pts.length - 1; i++) {
    const a = pts[i];
    const b = pts[i + 1];
    const spanLen = a.distanceTo(b);
    if (spanLen < 1e-6) continue;
    let added: THREE.Curve<THREE.Vector3> | undefined;
    for (const tension of [0.34, 0.24, 0.14, 0.08]) {
      let h1 = spanLen * tension;
      let h2 = spanLen * tension;
      if (i === 0) h1 = Math.min(h1, maxStartHandle);
      if (i === pts.length - 2) h2 = Math.min(h2, maxEndHandle);
      const c0 = a.clone().addScaledVector(tangents[i], h1);
      const c1 = b.clone().addScaledVector(tangents[i + 1], -h2);
      const seg = new THREE.CubicBezierCurve3(a.clone(), c0, c1, b.clone());
      const segSamples = seg.getPoints(Math.max(12, Math.ceil(seg.getLength() / SAMPLE_STEP)));
      if (segSamples.every((pt, idx) => checker.clear(segSamples[Math.max(0, idx - 1)], pt))) {
        added = seg;
        break;
      }
    }
    // Never splice a G0 straight line into a C1 spline; let caller fall back to tangent-continuous fillets
    if (!added) return undefined;
    curve.add(added);
  }
  curve.add(new THREE.LineCurve3(s1.clone(), p1.clone()));
  return curve;
}

/** A shortcut may only skip points that already lie next to it, so a tucked run is not pulled into the open. */
function staysTucked(grid: readonly THREE.Vector3[], from: number, to: number): boolean {
  const chord = new THREE.Line3(grid[from], grid[to]);
  const nearest = new THREE.Vector3();
  for (let i = from + 1; i < to; i++) {
    if (chord.closestPointToPoint(grid[i], true, nearest).distanceTo(grid[i]) > .007) return false;
  }
  return true;
}

export function routeCableAvoidingObstacles(
  ports: readonly [CablePort, CablePort],
  caseBox: THREE.Box3,
  obstacles: readonly CableObstacle[],
  radius: number,
  previous: readonly CableRoute[] = [],
  bendRadius = 0.012,
  verifyPlugMesh = false,
  radiusAt?: CableRoute['radiusAt'],
  maxBendRadius?: number,
  smoothSpline: boolean | SmoothSplineOptions = false,
  effort?: RouteEffort,
  /** > 0 keeps the run along the chassis edges instead of cutting across the interior. */
  hugWalls = 0,
  chassis?: ChassisClearance,
  /** Retry with the tighter service margin if the first path exceeds this length. */
  maxLength = Infinity,
): CableRoute | undefined {
  if (!Number.isFinite(bendRadius) || bendRadius <= 0) return undefined;
  const adaptiveFillet = Boolean(maxBendRadius && maxBendRadius > bendRadius);
  const radii: number[] = [];
  if (adaptiveFillet && maxBendRadius) {
    for (const frac of [1, 0.72, 0.45, 0]) {
      const r = bendRadius + (maxBendRadius - bendRadius) * frac;
      if (!radii.some(existing => Math.abs(existing - r) < 1e-5)) radii.push(r);
    }
  } else {
    radii.push(bendRadius);
  }
  const splineOpts: SmoothSplineOptions | undefined = smoothSpline === true
    ? {}
    : (smoothSpline || undefined);
  const minSplineBendR = splineOpts?.minBendRadius ?? Math.max(radius * 2.5, 0.014);

  let fallback: CableRoute | undefined;
  // Tight installations can trade service clearance for fit. The swept bundle
  // envelope and sampling allowance are mandatory in both passes.
  for (const margin of radiusAt ? [.00035] : [0.0025, 0.00025]) {
    if (effort?.spent) break;
    const checker = createCableClearanceChecker(ports, caseBox, obstacles, radius, previous, margin, verifyPlugMesh, radiusAt, effort, chassis);
    if (!checker) break;
    const { bounds, clear } = checker;
    const lead = (port: CablePort) => {
      if (!clear(port.position, port.position)) return undefined;
      const limit = Math.min(.06, ports[0].position.distanceTo(ports[1].position) * .4);
      for (let distance = Math.min(limit, bendRadius + 0.007); distance >= 0.00025; distance -= 0.00025) {
        const point = port.position.clone().addScaledVector(port.normal, distance);
        if (clear(port.position, point)) return point;
      }
      return undefined;
    };
    const [start, end] = ports.map(lead);
    if (!start || !end) continue;
    const grid = !hugWalls && clear(start, end) ? [start, end] : gridPath(start, end, bounds, clear, 0.006, effort, hugWalls)
      ?? gridPath(start, end, bounds, clear, 0.004, effort, hugWalls);
    if (!grid) continue;

    let anchors = [ports[0].position];
    for (let i = 0; i < grid.length - 1;) {
      anchors.push(grid[i]);
      let next = grid.length - 1;
      while (next > i + 1 && !(clear(grid[i], grid[next]) && (!hugWalls || staysTucked(grid, i, next)))) next--;
      i = next;
    }
    anchors.push(end, ports[1].position);

    if (splineOpts) {
      anchors = drapeAnchorsTowardLength(anchors, checker, splineOpts);
      const spline = buildSmoothSplineFromAnchors(anchors, ports, checker);
      if (spline) {
        const splineSamples = spline.getSpacedPoints(Math.ceil(spline.getLength() / SAMPLE_STEP));
        if (minBendRadiusOk(splineSamples, minSplineBendR)
          && splineSamples.every((point, index) => clear(splineSamples[Math.max(0, index - 1)], point))) {
          const route = { curve: spline, samples: splineSamples, radius, ports, radiusAt };
          if (spline.getLength() <= maxLength) return route;
          if (!fallback || spline.getLength() < fallback.curve.getLength()) fallback = route;
        }
      }
    }

    // Preserve the validated polyline wherever the requested fillet cannot fit.
    const curve = new THREE.CurvePath<THREE.Vector3>();
    let last = anchors[0];
    for (let i = 1; i < anchors.length - 1; i++) {
      const corner = anchors[i];
      const next = anchors[i + 1];
      let entry = corner;
      let exit = corner;
      const incoming = corner.clone().sub(last).normalize();
      const outgoing = next.clone().sub(corner).normalize();
      const angle = incoming.angleTo(outgoing);
      // Cubic approximation of a tangent circular fillet. Leave a straight
      // section for the ferrule and reserve room for the next bend.
      let bend: THREE.CubicBezierCurve3 | undefined;
      if (angle > 1e-5) {
        const distIn = last.distanceTo(corner) - (i === 1 ? 0.004 : 0);
        const isLastInterior = i === anchors.length - 2;
        // For adaptive wide fillets, reserve half of interior outgoing segments so the next corner isn't starved
        const distOut = adaptiveFillet && !isLastInterior
          ? next.distanceTo(corner) * 0.5
          : next.distanceTo(corner) - (isLastInterior ? 0.004 : 0);
        const tanHalf = Math.tan(angle / 2);
        let cornerRadii: number[];
        if (adaptiveFillet) {
          const maxCornerR = tanHalf > 1e-6 ? (Math.min(distIn, distOut) - 0.0005) / tanHalf : 0;
          const minAdaptiveR = Math.max(radius * 2.5, 0.014);
          cornerRadii = radii.filter(r => r <= maxCornerR);
          if (maxCornerR >= minAdaptiveR && (!cornerRadii.length || cornerRadii[0] < maxCornerR - 0.002)) {
            const clampedR = Math.min(maxCornerR, radii[0]);
            if (!cornerRadii.some(existing => Math.abs(existing - clampedR) < 1e-5)) {
              cornerRadii.unshift(clampedR);
            }
          }
        } else {
          cornerRadii = radii;
        }
        for (const r of cornerRadii) {
          const trim = r * tanHalf;
          if (trim >= distIn || trim >= distOut) continue;
          const handle = 4 / 3 * r * Math.tan(angle / 4);
          const before = corner.clone().addScaledVector(incoming, -trim);
          const after = corner.clone().addScaledVector(outgoing, trim);
          const candidate = new THREE.CubicBezierCurve3(before, before.clone().addScaledVector(incoming, handle),
            after.clone().addScaledVector(outgoing, -handle), after);
          const samples = candidate.getPoints(Math.max(16, Math.ceil(candidate.getLength() / SAMPLE_STEP)));
          if (samples.every((point, index) => clear(samples[Math.max(0, index - 1)], point))) {
            entry = before;
            exit = after;
            bend = candidate;
            break;
          }
        }
      }
      if (last.distanceToSquared(entry) > 1e-18) curve.add(new THREE.LineCurve3(last, entry));
      if (bend) curve.add(bend);
      last = exit;
    }
    curve.add(new THREE.LineCurve3(last, anchors[anchors.length - 1]));
    const samples = curve.getSpacedPoints(Math.ceil(curve.getLength() / SAMPLE_STEP));
    if (samples.every((point, index) => clear(samples[Math.max(0, index - 1)], point))) {
      const route = { curve, samples, radius, ports, radiusAt };
      if (curve.getLength() <= maxLength) return route;
      if (!fallback || curve.getLength() < fallback.curve.getLength()) fallback = route;
    }
  }
  return fallback;
}

/** Final check for offset strands, combs and molded ends in case-local space. */
export function renderedRouteFits(
  group: THREE.Object3D, route: CableRoute, bounds: THREE.Box3,
  obstacles: readonly CableObstacle[], previous: readonly CableRoute[],
): boolean {
  group.updateMatrixWorld(true);
  const point = new THREE.Vector3();
  let fits = true;
  // A folded lead can fill most of the case in aggregate. Keep short spans
  // together so a nearby vertex only needs to test the local samples.
  const prior: { box: THREE.Box3; samples: THREE.Vector3[]; radiiSq: number[] }[] = [];
  for (const other of previous) {
    for (let start = 0; start < other.samples.length; start += 32) {
      const samples = other.samples.slice(start, start + 32);
      let maxRadius = 0;
      const radiiSq = samples.map(p => {
        const r = (other.radiusAt?.(p) ?? other.radius) + SAMPLE_STEP / 2;
        maxRadius = Math.max(maxRadius, r);
        return r * r;
      });
      prior.push({ samples, radiiSq, box: new THREE.Box3().setFromPoints(samples).expandByScalar(maxRadius) });
    }
  }
  const block = Array.from({ length: 64 }, () => new THREE.Vector3());
  const blockBox = new THREE.Box3();
  group.traverse(node => {
    if (!fits || !(node instanceof THREE.Mesh)) return;
    if (!node.geometry.boundingBox) node.geometry.computeBoundingBox();
    const box = node.geometry.boundingBox.clone().applyMatrix4(node.matrixWorld);
    const nearby = obstacles.filter(o => o.box.intersectsBox(box));
    const blocked = (p: THREE.Vector3, o: CableObstacle) => o.box.containsPoint(p)
      && !route.ports.some(port => port.host === o.key && p.distanceTo(port.position) < portSocketRadius(port));
    // A seated plug sits in its host's connector cutout, which the host's aggregate boxes fill in. Its envelope
    // corners are held to them; the molded detail in between only has to clear everything else.
    const matedHost = node.userData.matedHost as string | undefined;
    const strict = matedHost ? nearby.filter(o => o.key !== matedHost) : nearby;
    if (matedHost) {
      const { min, max } = node.geometry.boundingBox;
      for (let i = 0; i < 8; i++) {
        point.set(i & 1 ? max.x : min.x, i & 2 ? max.y : min.y, i & 4 ? max.z : min.z).applyMatrix4(node.matrixWorld);
        if (nearby.some(o => blocked(point, o))) {
          fits = false;
          return;
        }
      }
    }
    const leads = prior.filter(o => o.box.intersectsBox(box));
    if (!strict.length && !leads.length && bounds.containsBox(box)) return;
    const positions = node.geometry.getAttribute('position');
    for (let offset = 0; offset < positions.count; offset += block.length) {
      const count = Math.min(block.length, positions.count - offset);
      blockBox.makeEmpty();
      for (let i = 0; i < count; i++) {
        blockBox.expandByPoint(block[i].fromBufferAttribute(positions, offset + i).applyMatrix4(node.matrixWorld));
      }
      if (!bounds.containsBox(blockBox)) { fits = false; return; }
      for (const obstacle of strict) {
        if (!obstacle.box.intersectsBox(blockBox)) continue;
        for (let i = 0; i < count; i++) {
          if (blocked(block[i], obstacle)) { fits = false; return; }
        }
      }
      for (const lead of leads) {
        if (!lead.box.intersectsBox(blockBox)) continue;
        for (let i = 0; i < count; i++) {
          const p = block[i];
          if (!lead.box.containsPoint(p)) continue;
          for (let j = 0; j < lead.samples.length; j++) {
            if (p.distanceToSquared(lead.samples[j]) <= lead.radiiSq[j]) { fits = false; return; }
          }
        }
      }
    }
  });
  return fits;
}

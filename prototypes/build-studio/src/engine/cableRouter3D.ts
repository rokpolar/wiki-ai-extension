import * as THREE from 'three';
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

export function collectCableObstacles(context: PowerCableSceneContext): CableObstacle[] {
  context.caseRoot.updateWorldMatrix(true, true);
  const inverse = context.caseRoot.matrixWorld.clone().invert();
  const result: CableObstacle[] = [];
  for (const [key, root] of context.mountedHardware) {
    root.traverse(node => {
      if (!(node instanceof THREE.Mesh)) return;
      const geometry = node.geometry;
      // The VRM sink and pump wrap around outlets. An aggregate bounding
      // box fills the connector cutout, so bound the individual faces there.
      if (/VRM_heatsink|^Pump$/i.test(node.name)) {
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
        for (const b of sourceBoxes) {
          const box = new THREE.Box3(
            new THREE.Vector3(b[0], b[1], b[2]),
            new THREE.Vector3(b[3], b[4], b[5])
          ).applyMatrix4(toCase);
          if (!box.isEmpty()) result.push({ key, box });
        }
        return;
      }
      if (!geometry.boundingBox) geometry.computeBoundingBox();
      const box = geometry.boundingBox.clone().applyMatrix4(toCase);
      if (!box.isEmpty()) result.push({ key, box });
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

function gridPath(
  start: THREE.Vector3,
  end: THREE.Vector3,
  bounds: THREE.Box3,
  clear: (a: THREE.Vector3, b: THREE.Vector3) => boolean,
  step: number,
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

  costs[source] = 0;
  queue.push({ id: source, cost: 0, priority: 0 });
  for (let current = queue.pop(); current; current = queue.pop()) {
    const { id, cost } = current;
    if (cost !== costs[id]) continue;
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
        if (coordinate + dir < 0 || coordinate + dir >= ticks.length || occupancy[next] === 1) continue;
        const q = point(next);
        if (!occupancy[next] && !clear(q, q)) {
          occupancy[next] = 1;
          continue;
        }
        occupancy[next] = 2;
        const turn = parents[id] >= 0 && id - parents[id] !== dir * stride ? 0.004 : 0;
        const wall = Math.min(q.x - bounds.min.x, bounds.max.x - q.x, q.y - bounds.min.y,
          bounds.max.y - q.y, q.z - bounds.min.z, bounds.max.z - q.z);
        const nextCost = cost + p.distanceTo(q) + turn + Math.max(0, .004 - wall) * .1;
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
const SAMPLE_STEP = 0.0004;

function portSocketRadius(port: CablePort): number {
  const maxAxis = Math.max(Math.abs(port.normal.x), Math.abs(port.normal.y), Math.abs(port.normal.z));
  return maxAxis < 0.98 ? ANGLED_SOCKET_RADIUS : SOCKET_RADIUS;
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
): CableRoute | undefined {
  if (!(radius > 0) || !Number.isFinite(radius) || !Number.isFinite(bendRadius) || bendRadius <= 0
    || !Number.isFinite(caseBox.getSize(new THREE.Vector3()).lengthSq())
    || ports.some(port => !Number.isFinite(port.position.lengthSq()) || !(port.normal.lengthSq() > 0))) return undefined;
  const bounds = caseBox.clone().expandByScalar(-radius - 0.0002);
  if (bounds.isEmpty() || ports.some(port => !bounds.containsPoint(port.position))) return undefined;

  // Tight installations can trade service clearance for fit. The swept bundle
  // envelope and sampling allowance are mandatory in both passes.
  for (const margin of radiusAt ? [.00035] : [0.0025, 0.00025]) {
    const inflated = obstacles.map(({ key, box }) => ({
      box: box.clone().expandByScalar(radius + margin),
      surface: box.clone().expandByScalar(SAMPLE_STEP / 2),
      sockets: ports.filter(port => port.host === key),
    }));
    const cellSize = Math.max(0.012, bounds.getSize(new THREE.Vector3()).length() / 90);
    const cell = (value: number) => Math.floor(value / cellSize);
    const cellKey = (x: number, y: number, z: number) => (x * 73856093) ^ (y * 19349663) ^ (z * 83492791);
    const buckets = new Map<number, typeof inflated>();
    for (const obstacle of inflated) {
      const { min, max } = obstacle.box.clone().intersect(bounds);
      for (let x = cell(min.x); x <= cell(max.x); x++)
        for (let y = cell(min.y); y <= cell(max.y); y++)
          for (let z = cell(min.z); z <= cell(max.z); z++) {
            const key = cellKey(x,y,z);
            const bucket = buckets.get(key);
            if (bucket) bucket.push(obstacle);
            else buckets.set(key, [obstacle]);
          }
    }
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
    const probe = new THREE.Vector3();
    const nearest = new THREE.Vector3();
    const clear = (a: THREE.Vector3, b: THREE.Vector3) => {
      const steps = Math.ceil(a.distanceTo(b) / SAMPLE_STEP);
      for (let i = 0; i <= steps; i++) {
        probe.lerpVectors(a, b, steps ? i / steps : 0);
        if (!bounds.containsPoint(probe)) return false;
        const localRadius = radiusAt?.(probe) ?? radius;
        const hash = cellKey(cell(probe.x), cell(probe.y), cell(probe.z));
        for (const { box, surface, sockets } of buckets.get(hash) ?? []) {
          if (!box.containsPoint(probe)) continue;
          if (surface.distanceToPoint(probe) > localRadius + margin) continue;
          const fitsSocket = sockets.some(socket => {
            const sr = portSocketRadius(socket);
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
        const bucket = reservations.get(hash);
        if (bucket?.some(({ point, padding }) => point.distanceToSquared(probe) <= (padding + localRadius) ** 2)) return false;
      }
      return true;
    };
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
    const grid = clear(start, end) ? [start, end] : gridPath(start, end, bounds, clear, 0.006)
      ?? gridPath(start, end, bounds, clear, 0.004);
    if (!grid) continue;

    const anchors = [ports[0].position];
    for (let i = 0; i < grid.length - 1;) {
      anchors.push(grid[i]);
      let next = grid.length - 1;
      while (next > i + 1 && !clear(grid[i], grid[next])) next--;
      i = next;
    }
    anchors.push(end, ports[1].position);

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
      const trim = bendRadius * Math.tan(angle / 2);
      let bend: THREE.CubicBezierCurve3 | undefined;
      if (angle > 1e-5 && trim < last.distanceTo(corner) - (i === 1 ? 0.004 : 0)
        && trim < next.distanceTo(corner) - (i === anchors.length - 2 ? 0.004 : 0)) {
        const handle = 4 / 3 * bendRadius * Math.tan(angle / 4);
        const before = corner.clone().addScaledVector(incoming, -trim);
        const after = corner.clone().addScaledVector(outgoing, trim);
        const candidate = new THREE.CubicBezierCurve3(before, before.clone().addScaledVector(incoming, handle),
          after.clone().addScaledVector(outgoing, -handle), after);
        const samples = candidate.getPoints(Math.max(16, Math.ceil(candidate.getLength() / SAMPLE_STEP)));
        if (samples.every((point, index) => clear(samples[Math.max(0, index - 1)], point))) {
          entry = before;
          exit = after;
          bend = candidate;
        }
      }
      if (last.distanceToSquared(entry) > 1e-18) curve.add(new THREE.LineCurve3(last, entry));
      if (bend) curve.add(bend);
      last = exit;
    }
    curve.add(new THREE.LineCurve3(last, anchors[anchors.length - 1]));
    const samples = curve.getSpacedPoints(Math.ceil(curve.getLength() / SAMPLE_STEP));
    if (samples.every((point, index) => clear(samples[Math.max(0, index - 1)], point))) {
      return { curve, samples, radius, ports, radiusAt };
    }
  }
  return undefined;
}

/** Final check for offset strands, combs and molded ends in case-local space. */
export function renderedRouteFits(
  group: THREE.Object3D, route: CableRoute, bounds: THREE.Box3,
  obstacles: readonly CableObstacle[], previous: readonly CableRoute[],
): boolean {
  group.updateMatrixWorld(true);
  const point = new THREE.Vector3();
  let fits = true;
  const prior = previous.map(other => ({
    samples: other.samples,
    radiusAt: other.radiusAt,
    radius: other.radius + SAMPLE_STEP / 2,
    box: new THREE.Box3().setFromPoints(other.samples).expandByScalar(other.radius + SAMPLE_STEP / 2),
  }));
  group.traverse(node => {
    if (!fits || !(node instanceof THREE.Mesh)) return;
    if (!node.geometry.boundingBox) node.geometry.computeBoundingBox();
    const box = node.geometry.boundingBox.clone().applyMatrix4(node.matrixWorld);
    const nearby = obstacles.filter(o => o.box.intersectsBox(box));
    const leads = prior.filter(o => o.box.intersectsBox(box)).map(o => ({
      ...o, samples: o.samples.filter(p => box.distanceToPoint(p) <= o.radius),
    }));
    const positions = node.geometry.getAttribute('position');
    for (let i = 0; i < positions.count; i++) {
      point.fromBufferAttribute(positions, i).applyMatrix4(node.matrixWorld);
      if (!bounds.containsPoint(point) || nearby.some(o => o.box.containsPoint(point)
        && !route.ports.some(port => port.host === o.key && point.distanceTo(port.position) < portSocketRadius(port)))
        || leads.some(o => o.box.containsPoint(point) && o.samples.some(p => point.distanceToSquared(p) <= (o.radiusAt ? o.radiusAt(p) + SAMPLE_STEP / 2 : o.radius) ** 2))) {
        fits = false;
        return;
      }
    }
  });
  return fits;
}

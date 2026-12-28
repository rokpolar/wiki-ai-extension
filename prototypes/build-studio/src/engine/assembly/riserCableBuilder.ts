import * as THREE from 'three';
import { boxPart, mergeParts } from './cableConnectors';
import { SAMPLE_STEP, renderedRouteFits, type CableObstacle, type CableRoute, type PowerCableSceneContext } from './cableRouter3D';
import type { CableMaterials } from './cableStyles';

/**
 * PCIe x16 riser: a folded flat ribbon between the board's `socket_gpu_pcie` and the card edge.
 *
 * A folded ribbon keeps its width axis fixed, so its path is planar. Everything between the two ends of the ribbon
 * is flattened onto that plane as exact triangle cross-sections (parts, hoses and the chassis itself), and the
 * route is planned there. Passages of about 2 mm, such as the one over the FormD T1 board edge, are real riser channels but
 * vanish in part bounding boxes. The finished mesh still has to pass `renderedRouteFits`.
 */

const RIBBON_WIDTH = .084;
const RIBBON_THICKNESS = .0009;
const HOUSING_LENGTH = .094;
const HOUSING_HALF = .0041;
const BOARD_HOUSING = .0085;
const GPU_HOUSING = .0076;
/** Straight ribbon kept in front of each housing. */
const STUB = .0016;
/** Planning grid. */
const CELL = .0003;
/** Free distance from the ribbon centre line, including the half diagonal of an occupied cell. */
const CLEARANCE = RIBBON_THICKNESS / 2 + .00005 + CELL * Math.SQRT1_2;
/** Foil risers fold tightly, but never to a crease. */
export const MIN_RISER_BEND_M = .0011;
/** Riser cables are cut to length: a route this much longer than the direct span is a detour, not a fit. */
const MAX_DETOUR = 1.7;
/** Slot and card edge closer than this are directly mated. */
const DIRECT_MATE_M = .015;

/** Datum v2 pose of the first x16 slot in board space, for boards without the marker. */
const DEFAULT_SLOT = new THREE.Matrix4().makeBasis(
  new THREE.Vector3(0, -1, 0), new THREE.Vector3(0, 0, -1), new THREE.Vector3(1, 0, 0),
).setPosition(.0885, .00864, .159);

export interface RiserSceneInput {
  context: PowerCableSceneContext;
  /** Bracket the card is seated on (vertical mounts); carries its own flex tail. */
  gpuPlate?: THREE.Object3D;
  /** Top-level chassis parts. They are obstacles here, unlike for round cables. */
  caseParts?: readonly THREE.Object3D[];
}

export interface RiserEnd {
  /** Middle of the slot or card edge, case-local metres. */
  position: THREE.Vector3;
  /** Direction from the mating plane into the riser connector. */
  normal: THREE.Vector3;
}

export interface RiserLayout {
  kind: 'sandwich' | 'vertical';
  board: RiserEnd;
  gpu: RiserEnd;
  /** Along the slot; the ribbon's width direction. */
  widthAxis: THREE.Vector3;
}

export interface RiserCable {
  group: THREE.Group;
  route: CableRoute;
  layout: RiserLayout;
  /** Space taken by the riser, for the cables routed after it. */
  obstacles: CableObstacle[];
  /** Riser pieces modelled into the case that this cable stands in for. */
  swaps: ChassisSwaps;
}

/**
 * Chassis meshes to change while the routed riser is shown: `null` hides the mesh, a geometry stands in for it (the
 * mesh without its riser pieces). Nothing is modified here; whoever shows the riser applies and reverts them.
 */
export type ChassisSwaps = Map<THREE.Mesh, THREE.BufferGeometry | null>;

const principal = (v: THREE.Vector3) => Math.max(Math.abs(v.x), Math.abs(v.y), Math.abs(v.z)) > .9995;

/** A loose ribbon authored as its own chassis part (not a rail, bracket or rigid riser card). */
export function isPlaceholderRiser(part: THREE.Object3D): boolean {
  const name = `${part.name} ${String(part.userData.label ?? '')}`;
  return /riser|라이저/i.test(name) && /cable|ribbon|케이블/i.test(name);
}

/** Chassis parts whose meshes may be swapped for the routed riser. */
export function mayCarryRiser(part: THREE.Object3D): boolean {
  return /riser|라이저/i.test(`${part.name} ${String(part.userData.label ?? '')}`);
}

const pieceCache = new WeakMap<THREE.BufferGeometry, Int32Array>();

/** Connected piece of every triangle: exporters join a riser's contacts with, say, the standoffs of the same colour. */
function piecesOf(geometry: THREE.BufferGeometry): Int32Array {
  const cached = pieceCache.get(geometry);
  if (cached) return cached;
  const { index, attributes: { position } } = geometry;
  const ids = new Map<string, number>();
  const parent: number[] = [];
  const find = (i: number) => {
    while (parent[i] !== i) i = parent[i] = parent[parent[i]];
    return i;
  };
  const vertex = new THREE.Vector3();
  const size = (geometry.boundingBox ?? new THREE.Box3().setFromBufferAttribute(position as THREE.BufferAttribute))
    .getSize(vertex).length();
  const grain = Math.max(size, 1e-9) / 20_000;
  const welded = Array.from({ length: position.count }, (_, i) => {
    const key = `${Math.round(position.getX(i) / grain)},${Math.round(position.getY(i) / grain)},${Math.round(position.getZ(i) / grain)}`;
    let id = ids.get(key);
    if (id === undefined) {
      ids.set(key, id = parent.length);
      parent.push(id);
    }
    return id;
  });
  const count = Math.floor((index?.count ?? position.count) / 3);
  const corner = (i: number) => welded[index?.getX(i) ?? i];
  for (let t = 0; t < count; t++) {
    const root = find(corner(t * 3));
    parent[find(corner(t * 3 + 1))] = root;
    parent[find(corner(t * 3 + 2))] = root;
  }
  const pieces = Int32Array.from({ length: count }, (_, t) => find(corner(t * 3)));
  pieceCache.set(geometry, pieces);
  return pieces;
}

/** Trimmed variants of each authored geometry, by removed pieces. They live exactly as long as the authored one. */
const trimCache = new WeakMap<THREE.BufferGeometry, Map<string, THREE.BufferGeometry>>();

function trimmedVariants(authored: THREE.BufferGeometry): Map<string, THREE.BufferGeometry> {
  const cached = trimCache.get(authored);
  if (cached) return cached;
  const variants = new Map<string, THREE.BufferGeometry>();
  trimCache.set(authored, variants);
  const free = () => {
    authored.removeEventListener('dispose', free);
    trimCache.delete(authored);
    for (const geometry of variants.values()) geometry.dispose();
  };
  authored.addEventListener('dispose', free);
  return variants;
}

/** `undefined` when no piece matches, `null` when all do, otherwise the geometry without the matching pieces. */
function withoutPieces(mesh: THREE.Mesh, toPlane: THREE.Matrix4, matches: (box: THREE.Box3) => boolean): THREE.BufferGeometry | null | undefined {
  const geometry = mesh.geometry as THREE.BufferGeometry;
  const { index, attributes: { position } } = geometry;
  const pieces = piecesOf(geometry);
  const boxes = new Map<number, THREE.Box3>();
  const vertex = new THREE.Vector3();
  pieces.forEach((piece, t) => {
    let box = boxes.get(piece);
    if (!box) boxes.set(piece, box = new THREE.Box3());
    for (let k = 0; k < 3; k++) {
      box.expandByPoint(vertex.fromBufferAttribute(position as THREE.BufferAttribute, index?.getX(t * 3 + k) ?? t * 3 + k).applyMatrix4(toPlane));
    }
  });
  const removed = new Set([...boxes].filter(([, box]) => matches(box)).map(([piece]) => piece));
  if (!removed.size) return undefined;
  if (removed.size === boxes.size) return null;
  const key = [...removed].join();
  const variants = trimmedVariants(geometry);
  const cached = variants.get(key);
  if (cached) return cached;
  const kept: number[] = [];
  pieces.forEach((piece, t) => {
    if (!removed.has(piece)) for (let k = 0; k < 3; k++) kept.push(index?.getX(t * 3 + k) ?? t * 3 + k);
  });
  const trimmed = new THREE.BufferGeometry();
  for (const [name, attribute] of Object.entries(geometry.attributes)) trimmed.setAttribute(name, attribute.clone());
  trimmed.setIndex(kept);
  variants.set(key, trimmed);
  return trimmed;
}

/** The case bridges the slot with a rigid riser card, so there is no cable to draw. */
function hasRigidRiser(parts: readonly THREE.Object3D[]): boolean {
  return parts.some(part => {
    let found = false;
    part.traverse(node => { found ||= /riser_(?:input|card)/i.test(node.name); });
    return found;
  });
}

/** Returns the two ends of the riser, or null when the card sits directly in the board's slot. */
export function detectRiserLayout({ context, gpuPlate, caseParts = [] }: RiserSceneInput): RiserLayout | null {
  const board = context.mountedHardware.get('mobo');
  const gpu = context.mountedHardware.get('gpu');
  if (!board || !gpu) return null;
  context.caseRoot.updateWorldMatrix(true, true);
  const inverse = context.caseRoot.matrixWorld.clone().invert();
  const marker = board.getObjectByName('socket_gpu_pcie');
  const slot = inverse.clone().multiply(marker ? marker.matrixWorld : board.matrixWorld.clone().multiply(DEFAULT_SLOT));
  const card = inverse.clone().multiply(gpu.matrixWorld);
  const at = (m: THREE.Matrix4) => new THREE.Vector3().setFromMatrixPosition(m);
  // Both frames use +X for the insertion direction and +Z along the contacts.
  const axis = (m: THREE.Matrix4, x: number, y: number, z: number) => new THREE.Vector3(x, y, z).transformDirection(m);
  const widthAxis = axis(slot, 0, 0, 1);
  const boardEnd: RiserEnd = { position: at(slot), normal: axis(slot, -1, 0, 0) };
  let gpuEnd: RiserEnd = { position: at(card), normal: axis(card, 1, 0, 0) };
  if (boardEnd.position.distanceTo(gpuEnd.position) < DIRECT_MATE_M && boardEnd.normal.dot(gpuEnd.normal) < -.98) return null;
  if (hasRigidRiser(caseParts)) return null;
  if (Math.abs(widthAxis.dot(axis(card, 0, 0, 1))) < .9995 || !principal(widthAxis) || !principal(boardEnd.normal)) return null;

  if (gpuPlate) {
    // The bracket already carries a flex tail ending in an upright card edge: plug onto that instead of the GPU.
    const plateInverse = gpuPlate.matrixWorld.clone().invert();
    const tail = new THREE.Box3();
    const flex = new THREE.Box3();
    gpuPlate.traverse(node => {
      if (!(node instanceof THREE.Mesh) || !/riser_conductors/i.test(node.name)) return;
      const box = new THREE.Box3().setFromBufferAttribute(node.geometry.getAttribute('position') as THREE.BufferAttribute)
        .applyMatrix4(plateInverse.clone().multiply(node.matrixWorld));
      flex.union(box);
      if (/pcb/i.test(node.name)) tail.union(box);
    });
    if (tail.isEmpty()) return null;
    const plate = inverse.clone().multiply(gpuPlate.matrixWorld);
    const center = tail.getCenter(new THREE.Vector3());
    center.y = tail.max.y;
    center.z = flex.getCenter(new THREE.Vector3()).z;
    gpuEnd = { position: center.applyMatrix4(plate), normal: axis(plate, 0, 1, 0) };
    if (Math.abs(axis(plate, 0, 0, 1).dot(widthAxis)) < .9995) return null;
  }
  if (!principal(gpuEnd.normal)) return null;
  return { kind: gpuPlate ? 'vertical' : 'sandwich', board: boardEnd, gpu: gpuEnd, widthAxis };
}

interface Point2 { x: number; y: number }

/** Occupancy of the folding plane, one byte per cell. */
class Section {
  readonly cols: number;
  readonly rows: number;
  readonly cells: Uint8Array;

  constructor(readonly min: Point2, readonly max: Point2) {
    this.cols = Math.max(1, Math.ceil((max.x - min.x) / CELL));
    this.rows = Math.max(1, Math.ceil((max.y - min.y) / CELL));
    this.cells = new Uint8Array(this.cols * this.rows);
  }

  col(x: number) { return Math.floor((x - this.min.x) / CELL); }
  row(y: number) { return Math.floor((y - this.min.y) / CELL); }
  index(p: Point2) {
    const c = this.col(p.x);
    const r = this.row(p.y);
    return c < 0 || r < 0 || c >= this.cols || r >= this.rows ? -1 : r * this.cols + c;
  }
  center(id: number): Point2 {
    return {
      x: this.min.x + (id % this.cols + .5) * CELL,
      y: this.min.y + (Math.floor(id / this.cols) + .5) * CELL,
    };
  }

  /** Marks every cell a convex polygon touches. */
  fill(polygon: readonly Point2[]) {
    let lo = Infinity, hi = -Infinity;
    for (const p of polygon) { lo = Math.min(lo, p.y); hi = Math.max(hi, p.y); }
    const first = Math.max(0, this.row(lo));
    const last = Math.min(this.rows - 1, this.row(hi));
    for (let r = first; r <= last; r++) {
      const y0 = this.min.y + r * CELL;
      const y1 = y0 + CELL;
      let left = Infinity, right = -Infinity;
      for (let i = 0; i < polygon.length; i++) {
        const a = polygon[i];
        const b = polygon[(i + 1) % polygon.length];
        if (Math.max(a.y, b.y) < y0 || Math.min(a.y, b.y) > y1) continue;
        for (const y of [Math.min(Math.max(a.y, y0), y1), Math.min(Math.max(b.y, y0), y1)]) {
          const x = Math.abs(b.y - a.y) < 1e-9 ? undefined : a.x + (b.x - a.x) * (y - a.y) / (b.y - a.y);
          for (const v of x === undefined ? [a.x, b.x] : [x]) { left = Math.min(left, v); right = Math.max(right, v); }
        }
      }
      if (right < left) continue;
      const c0 = Math.max(0, this.col(left));
      const c1 = Math.min(this.cols - 1, this.col(right));
      if (c1 >= c0) this.cells.fill(1, r * this.cols + c0, r * this.cols + c1 + 1);
    }
  }

  occupied(rect: Rect): boolean {
    const c0 = Math.max(0, this.col(rect.x0)), c1 = Math.min(this.cols - 1, this.col(rect.x1));
    for (let r = Math.max(0, this.row(rect.y0)); r <= Math.min(this.rows - 1, this.row(rect.y1)); r++) {
      for (let c = c0; c <= c1; c++) if (this.cells[r * this.cols + c]) return true;
    }
    return rect.x0 < this.min.x || rect.y0 < this.min.y || rect.x1 > this.max.x || rect.y1 > this.max.y;
  }

  /** Exact Euclidean distance (metres) from each cell to the nearest occupied cell or the border. */
  distances(): Float32Array {
    const { cols, rows, cells } = this;
    const far = cols + rows;
    const columnGap = new Float32Array(cols * rows);
    for (let c = 0; c < cols; c++) {
      let gap = 0;
      for (let r = 0; r < rows; r++) columnGap[r * cols + c] = gap = cells[r * cols + c] ? 0 : Math.min(far, gap + 1);
      gap = 0;
      for (let r = rows - 1; r >= 0; r--) {
        gap = cells[r * cols + c] ? 0 : gap + 1;
        columnGap[r * cols + c] = Math.min(columnGap[r * cols + c], gap);
      }
    }
    const result = new Float32Array(cols * rows);
    const site = new Int32Array(cols);
    const bound = new Float64Array(cols + 1);
    for (let r = 0; r < rows; r++) {
      const at = (c: number) => columnGap[r * cols + c] ** 2;
      let k = 0;
      site[0] = 0;
      bound[0] = -Infinity;
      bound[1] = Infinity;
      for (let c = 1; c < cols; c++) {
        let s = 0;
        for (;;) {
          const v = site[k];
          s = (at(c) + c * c - at(v) - v * v) / (2 * (c - v));
          if (s > bound[k] || k === 0) break;
          k--;
        }
        if (s <= bound[k]) s = bound[k];
        site[++k] = c;
        bound[k] = s;
        bound[k + 1] = Infinity;
      }
      k = 0;
      for (let c = 0; c < cols; c++) {
        while (bound[k + 1] < c) k++;
        const border = Math.min(c + 1, cols - c);
        result[r * cols + c] = Math.min(border, Math.sqrt((c - site[k]) ** 2 + at(site[k]))) * CELL;
      }
    }
    return result;
  }
}

interface Rect { x0: number; x1: number; y0: number; y1: number }

const inRect = (r: Rect, p: Point2, pad = 0) =>
  p.x > r.x0 - pad && p.x < r.x1 + pad && p.y > r.y0 - pad && p.y < r.y1 + pad;

/** Binary min-heap over cell ids. */
class CellQueue {
  private ids: number[] = [];
  private keys: number[] = [];

  push(id: number, key: number) {
    let i = this.ids.length;
    while (i > 0) {
      const parent = (i - 1) >> 1;
      if (this.keys[parent] <= key) break;
      this.ids[i] = this.ids[parent];
      this.keys[i] = this.keys[parent];
      i = parent;
    }
    this.ids[i] = id;
    this.keys[i] = key;
  }

  pop(): number | undefined {
    const top = this.ids[0];
    const id = this.ids.pop();
    const key = this.keys.pop();
    if (id === undefined || key === undefined || !this.ids.length) return top;
    let i = 0;
    for (let child = 1; child < this.ids.length; child = i * 2 + 1) {
      if (this.keys[child + 1] < this.keys[child]) child++;
      if (this.keys[child] >= key) break;
      this.ids[i] = this.ids[child];
      this.keys[i] = this.keys[child];
      i = child;
    }
    this.ids[i] = id;
    this.keys[i] = key;
    return top;
  }
}

/** A connector body in the plane, with the places a ribbon may leave it. */
interface Housing {
  rect: Rect;
  /** Offset of the body's near face from the mating plane. */
  offset: number;
  exits: { at: Point2; dir: Point2 }[];
}

function housingAt(end: Point2, dir: Point2, offset: number, length: number): Housing {
  const side = { x: -dir.y, y: dir.x };
  const p = (along: number, across: number): Point2 =>
    ({ x: end.x + dir.x * along + side.x * across, y: end.y + dir.y * along + side.y * across });
  const [a, b] = [p(offset, -HOUSING_HALF), p(offset + length, HOUSING_HALF)];
  const flat = offset + length - .0016;
  return {
    offset,
    rect: { x0: Math.min(a.x, b.x), x1: Math.max(a.x, b.x), y0: Math.min(a.y, b.y), y1: Math.max(a.y, b.y) },
    exits: [
      { at: p(offset + length, 0), dir },
      { at: p(flat, HOUSING_HALF), dir: side },
      { at: p(flat, -HOUSING_HALF), dir: { x: -side.x, y: -side.y } },
    ],
  };
}

function planPath(section: Section, distance: Float32Array, board: Housing, gpu: Housing): Point2[] | undefined {
  const { cols, rows } = section;
  const step = (e: Housing['exits'][number]): Point2 => ({ x: e.at.x + e.dir.x * STUB, y: e.at.y + e.dir.y * STUB });
  const usable = (h: Housing) => h.exits.filter(e => {
    for (let d = .0003; d <= STUB; d += CELL) {
      const id = section.index({ x: e.at.x + e.dir.x * d, y: e.at.y + e.dir.y * d });
      if (id < 0 || distance[id] < CLEARANCE) return false;
    }
    return true;
  });
  const starts = usable(board);
  const goals = usable(gpu);
  if (!starts.length || !goals.length) return undefined;

  const walls = new Uint8Array(cols * rows);
  for (const { rect } of [board, gpu]) {
    for (let r = Math.max(0, section.row(rect.y0) - 1); r <= Math.min(rows - 1, section.row(rect.y1) + 1); r++) {
      for (let c = Math.max(0, section.col(rect.x0) - 1); c <= Math.min(cols - 1, section.col(rect.x1) + 1); c++) walls[r * cols + c] = 1;
    }
  }
  const cost = new Float32Array(cols * rows).fill(Infinity);
  const parent = new Int32Array(cols * rows).fill(-1);
  const queue = new CellQueue();
  const goalPoints = goals.map(step);
  const goalIds = goalPoints.map(p => section.index(p));
  const remaining = (p: Point2) => Math.min(...goalPoints.map(g => Math.hypot(g.x - p.x, g.y - p.y)));
  for (const p of starts.map(step)) {
    const id = section.index(p);
    cost[id] = 0;
    queue.push(id, remaining(p));
  }
  const done = new Uint8Array(cols * rows);
  let reached = -1;
  for (let id = queue.pop(); id !== undefined; id = queue.pop()) {
    if (done[id]) continue;
    done[id] = 1;
    if (goalIds.includes(id)) { reached = id; break; }
    const c = id % cols;
    const r = (id - c) / cols;
    for (let dr = -1; dr <= 1; dr++) for (let dc = -1; dc <= 1; dc++) {
      if ((!dr && !dc) || c + dc < 0 || r + dr < 0 || c + dc >= cols || r + dr >= rows) continue;
      const next = id + dr * cols + dc;
      if (done[next] || walls[next] || distance[next] < CLEARANCE) continue;
      // Prefer the middle of a channel over scraping along its wall.
      const crowd = 1 + 1.5 * Math.max(0, 1 - distance[next] / .004);
      const total = cost[id] + CELL * (dr && dc ? Math.SQRT2 : 1) * crowd;
      if (total >= cost[next]) continue;
      cost[next] = total;
      parent[next] = id;
      queue.push(next, total + remaining(section.center(next)));
    }
  }
  if (reached < 0) return undefined;
  const cells: Point2[] = [];
  let first = reached;
  for (let id = reached; id >= 0; id = parent[id]) { cells.push(section.center(id)); first = id; }
  cells.reverse();
  const from = starts[starts.map(step).findIndex(p => section.index(p) === first)];
  const to = goals[goalIds.indexOf(reached)];
  return relax([from.at, step(from), ...cells.slice(1, -1), step(to), to.at], section, distance, [board.rect, gpu.rect]);
}

function resample(points: readonly Point2[], step: number): Point2[] {
  const at = [0];
  for (let i = 1; i < points.length; i++) at.push(at[i - 1] + Math.hypot(points[i].x - points[i - 1].x, points[i].y - points[i - 1].y));
  const total = at[at.length - 1];
  const count = Math.max(1, Math.round(total / step));
  const result: Point2[] = [];
  for (let i = 0, k = 1; i <= count; i++) {
    const s = total * i / count;
    while (k < points.length - 1 && at[k] < s) k++;
    const span = at[k] - at[k - 1];
    const t = span > 0 ? (s - at[k - 1]) / span : 0;
    result.push({ x: points[k - 1].x + (points[k].x - points[k - 1].x) * t, y: points[k - 1].y + (points[k].y - points[k - 1].y) * t });
  }
  return result;
}

/** Turns the grid path into smooth folds: evens out curvature while never giving up clearance. */
function relax(path: readonly Point2[], section: Section, distance: Float32Array, housings: readonly Rect[]): Point2[] {
  const points = resample(path, .0007);
  const pinned = Math.ceil(STUB / .0007);
  const free = (p: Point2) => {
    const id = section.index(p);
    return id >= 0 && distance[id] >= CLEARANCE && !housings.some(r => inRect(r, p, RIBBON_THICKNESS / 2));
  };
  for (let pass = 0; pass < 900; pass++) {
    for (let i = pinned; i < points.length - pinned; i++) {
      const [a, b, p, c, d] = [points[i - 2], points[i - 1], points[i], points[i + 1], points[i + 2]];
      const mid = { x: (b.x + c.x) / 2, y: (b.y + c.y) / 2 };
      // Mostly bending stiffness, with a little tension to take up slack.
      const stiff = a && d
        ? { x: (4 * (b.x + c.x) - a.x - d.x) / 6, y: (4 * (b.y + c.y) - a.y - d.y) / 6 }
        : mid;
      const target = { x: stiff.x * .85 + mid.x * .15, y: stiff.y * .85 + mid.y * .15 };
      for (const blend of [.6, .2]) {
        const q = { x: p.x + (target.x - p.x) * blend, y: p.y + (target.y - p.y) * blend };
        if (!free(q)) continue;
        points[i] = q;
        break;
      }
    }
  }
  return points;
}

/** Smallest bend radius along an evenly sampled path. */
export function minRiserBend(points: readonly { x: number; y: number }[]): number {
  let radius = Infinity;
  for (let i = 2; i < points.length - 2; i++) {
    const [a, b, c] = [points[i - 2], points[i], points[i + 2]];
    const area = Math.abs((b.x - a.x) * (c.y - a.y) - (b.y - a.y) * (c.x - a.x));
    if (area < 1e-14) continue;
    radius = Math.min(radius, Math.hypot(b.x - a.x, b.y - a.y) * Math.hypot(c.x - b.x, c.y - b.y)
      * Math.hypot(c.x - a.x, c.y - a.y) / (2 * area));
  }
  return radius;
}

/** Drops points a straight strip section can span. */
function simplify(points: readonly Point2[], tolerance: number): number[] {
  const keep = new Set([0, points.length - 1]);
  const split = (from: number, to: number) => {
    const [a, b] = [points[from], points[to]];
    const length = Math.hypot(b.x - a.x, b.y - a.y) || 1e-9;
    let worst = tolerance, at = -1;
    for (let i = from + 1; i < to; i++) {
      const d = Math.abs((b.x - a.x) * (points[i].y - a.y) - (b.y - a.y) * (points[i].x - a.x)) / length;
      if (d > worst) { worst = d; at = i; }
    }
    if (at < 0) return;
    keep.add(at);
    split(from, at);
    split(at, to);
  };
  split(0, points.length - 1);
  return [...keep].sort((a, b) => a - b);
}

/** Dark shielded strips with narrow light ground strips between them. */
export const RIBBON_STRIPS: readonly { width: number; light: boolean }[] = [
  { width: 18, light: false }, { width: 2.6, light: true }, { width: 18, light: false }, { width: 2.6, light: true },
  { width: 18, light: false }, { width: 2.6, light: true }, { width: 18, light: false },
];

interface RibbonFrame { center: THREE.Vector3; normal: THREE.Vector3 }

/** One insulated strip with a shallow rib over each conductor pair. */
function stripGeometry(frames: readonly RibbonFrame[], widthAxis: THREE.Vector3, from: number, to: number, ribs: number) {
  const profile: [number, number][] = [];
  const half = RIBBON_THICKNESS / 2;
  for (const side of [1, -1]) {
    for (let i = 0; i <= ribs * 2; i++) {
      const u = side > 0 ? i / (ribs * 2) : 1 - i / (ribs * 2);
      profile.push([from + (to - from) * u, side * (i % 2 ? half : half * .62)]);
    }
  }
  const positions: number[] = [];
  const uvs: number[] = [];
  const index: number[] = [];
  const p = new THREE.Vector3();
  frames.forEach(({ center, normal }, f) => profile.forEach(([w, h], j) => {
    p.copy(center).addScaledVector(widthAxis, w).addScaledVector(normal, h);
    positions.push(p.x, p.y, p.z);
    uvs.push(j / profile.length, f / frames.length);
    if (f + 1 === frames.length) return;
    const [a, b] = [f * profile.length + j, f * profile.length + (j + 1) % profile.length];
    index.push(a, b, a + profile.length, b, b + profile.length, a + profile.length);
  }));
  const geometry = new THREE.BufferGeometry();
  geometry.setAttribute('position', new THREE.Float32BufferAttribute(positions, 3));
  geometry.setAttribute('uv', new THREE.Float32BufferAttribute(uvs, 2));
  geometry.setIndex(index);
  geometry.computeVertexNormals();
  return geometry;
}

/** Overmolded male edge that seats in the board slot. Local X runs along the slot, Z out of it. */
function boardPlug(offset: number): { body: THREE.BufferGeometry; edge: THREE.BufferGeometry } {
  const [l, w, d] = [HOUSING_LENGTH, HOUSING_HALF * 2, BOARD_HOUSING];
  return {
    body: mergeParts([
      boxPart(l, w * .82, d, 0, 0, offset + d / 2),
      boxPart(l * .96, w, d * .5, 0, 0, offset + d * .6),
      // Pull tab at each end
      ...[-1, 1].map(s => boxPart(.004, w * .5, d * .3, s * (l / 2 - .002), 0, offset + d * .85)),
    ]),
    edge: mergeParts([
      boxPart(.0112, .0016, offset, -.0355, 0, offset / 2),
      boxPart(.0702, .0016, offset, .0072, 0, offset / 2),
    ]),
  };
}

/** Female x16 slot around the card edge, with the end retention latch. Local Z points away from the card. */
function gpuSocket(offset: number): { body: THREE.BufferGeometry; contacts: THREE.BufferGeometry } {
  const [l, w, d] = [HOUSING_LENGTH, HOUSING_HALF * 2, GPU_HOUSING];
  const wall = (w - .0026) / 2;
  const floor = .0022;
  return {
    body: mergeParts([
      ...[-1, 1].map(s => boxPart(l, wall, d - floor, 0, s * (w - wall) / 2, offset + (d - floor) / 2)),
      boxPart(l, w, floor, 0, 0, offset + d - floor / 2),
      ...[-1, 1].map(s => boxPart(.003, .0026, d - floor, s * (l / 2 - .0015), 0, offset + (d - floor) / 2)),
      // Latch: pivot block and a thumb lever that hooks the card's tail
      boxPart(.0016, w * .9, d * .9, l / 2 + .0008, 0, offset + d * .5),
      boxPart(.0012, w * .55, d * .35, l / 2 + .0022, 0, offset + d * .3),
    ]),
    contacts: mergeParts([-1, 1].map(s => boxPart(l * .9, .0003, d * .5, 0, s * .0011, offset + d * .32))),
  };
}

type SectionShapes = Point2[][];
/** Cross-sections are costly for dense parts; pooled GLB geometry is shared between rebuilds. */
const sectionCache = new WeakMap<THREE.BufferGeometry, { key: string; shapes: SectionShapes }>();

function sectionOf(mesh: THREE.Mesh, toPlane: THREE.Matrix4, lo: number, hi: number): SectionShapes {
  const { geometry } = mesh;
  const matrix = toPlane.clone().multiply(mesh.matrixWorld);
  const key = [...matrix.elements.map(v => v.toFixed(6)), lo.toFixed(5), hi.toFixed(5)].join();
  const cached = sectionCache.get(geometry);
  if (cached?.key === key) return cached.shapes;
  const shapes: SectionShapes = [];
  const positions = geometry.getAttribute('position');
  const count = geometry.index?.count ?? positions.count;
  const corners = [0, 1, 2].map(() => new THREE.Vector3());
  for (let i = 0; i + 2 < count; i += 3) {
    corners.forEach((v, j) => mesh.getVertexPosition(geometry.index?.getX(i + j) ?? i + j, v).applyMatrix4(matrix));
    const [a, b, c] = corners;
    if (Math.max(a.z, b.z, c.z) < lo || Math.min(a.z, b.z, c.z) > hi) continue;
    if (Math.min(a.z, b.z, c.z) >= lo && Math.max(a.z, b.z, c.z) <= hi) {
      shapes.push(corners.map(({ x, y }) => ({ x, y })));
      continue;
    }
    let polygon = corners.map(v => v.clone());
    for (const [limit, sign] of [[lo, 1], [hi, -1]]) {
      const clipped: THREE.Vector3[] = [];
      polygon.forEach((p, j) => {
        const q = polygon[(j + 1) % polygon.length];
        const [dp, dq] = [(p.z - limit) * sign, (q.z - limit) * sign];
        if (dp >= 0) clipped.push(p);
        if (dp * dq < 0) clipped.push(p.clone().lerp(q, dp / (dp - dq)));
      });
      polygon = clipped;
    }
    if (polygon.length) shapes.push(polygon.map(({ x, y }) => ({ x, y })));
  }
  sectionCache.set(geometry, { key, shapes });
  return shapes;
}

/** Builds the riser for the current layout, or null when none is needed or none fits without touching anything. */
export function buildRiserCable(input: RiserSceneInput, materials: CableMaterials): RiserCable | null {
  const layout = detectRiserLayout(input);
  if (!layout) return null;
  const { context, gpuPlate, caseParts = [] } = input;
  const { board, gpu, widthAxis } = layout;
  const swaps: ChassisSwaps = new Map();

  // Plane coordinates: x along the slot's opening direction, y across it, z along the ribbon width.
  const across = widthAxis.clone().cross(board.normal);
  const plane = new THREE.Matrix4().makeBasis(board.normal, across, widthAxis);
  const toPlane = plane.clone().transpose();
  const [slot, edge] = [board, gpu].map(end => end.position.clone().applyMatrix4(toPlane));
  const gpuDir = gpu.normal.clone().applyMatrix4(toPlane);
  if (Math.abs(gpuDir.z) > .01) return null;
  const reach = HOUSING_LENGTH / 2 + .003 + Math.abs(slot.z - edge.z) / 2;
  const middle = (slot.z + edge.z) / 2;
  const [lo, hi] = [middle - reach, middle + reach];

  const envelope = context.caseBox.clone().expandByScalar(.006);
  const flat = envelope.clone().applyMatrix4(toPlane);
  if (lo < flat.min.z || hi > flat.max.z) return null;
  const section = new Section(flat.min, flat.max);
  const caseToPlane = toPlane.clone().multiply(context.caseRoot.matrixWorld.clone().invert());
  const box = new THREE.Box3();
  const size = new THREE.Vector3();
  const add = (root: THREE.Object3D, ignore?: THREE.Object3D) => {
    const visit = (node: THREE.Object3D) => {
      if (node === ignore) return;
      if (node instanceof THREE.Mesh) {
        if (!node.geometry.boundingBox) node.geometry.computeBoundingBox();
        box.copy(node.geometry.boundingBox).applyMatrix4(caseToPlane.clone().multiply(node.matrixWorld));
        if (box.max.z >= lo && box.min.z <= hi) {
          for (const shape of sectionOf(node, caseToPlane, lo, hi)) section.fill(shape);
        }
      }
      node.children.forEach(visit);
    };
    visit(root);
  };
  // A slot body or stub board the case provides at the card edge is what our connector stands in for.
  const isSeat = (b: THREE.Box3) => {
    b.getSize(size);
    return size.z > .08 && size.z < .13 && size.x < .026 && size.y < .026
      && Math.hypot((b.min.x + b.max.x) / 2 - edge.x, (b.min.y + b.max.y) / 2 - edge.y) < .01;
  };
  for (const part of caseParts) {
    const whole = isPlaceholderRiser(part);
    if (!whole && !mayCarryRiser(part)) {
      add(part);
      continue;
    }
    part.traverse(node => {
      if (!(node instanceof THREE.Mesh)) return;
      const rest = whole ? null : withoutPieces(node, caseToPlane.clone().multiply(node.matrixWorld), isSeat);
      if (rest !== undefined) swaps.set(node, rest);
      if (rest === null) return;
      const stand = new THREE.Mesh(rest ?? node.geometry);
      stand.matrixWorld.copy(node.matrixWorld);
      add(stand);
    });
  }
  const card = context.mountedHardware.get('gpu');
  for (const root of new Set(context.mountedHardware.values())) add(root);
  if (gpuPlate) add(gpuPlate, card);
  for (const route of context.previous ?? []) {
    const p = new THREE.Vector3();
    route.samples.forEach((sample, i) => {
      if (i % 4) return;
      p.copy(sample).applyMatrix4(toPlane);
      const r = (route.radiusAt?.(sample) ?? route.radius) + .0008;
      if (p.z + r < lo || p.z - r > hi) return;
      section.fill([0, 1, 2, 3, 4, 5, 6, 7].map(k => ({ x: p.x + r * Math.cos(k * Math.PI / 4), y: p.y + r * Math.sin(k * Math.PI / 4) })));
    });
  }

  // Seat each connector body as deep as its surroundings allow.
  const seat = (end: Point2, dir: Point2, length: number, from: number, to: number, clear?: Rect): Housing | undefined => {
    const saved = section.cells.slice();
    if (clear) {
      for (let r = Math.max(0, section.row(clear.y0)); r <= Math.min(section.rows - 1, section.row(clear.y1)); r++) {
        section.cells.fill(0, r * section.cols + Math.max(0, section.col(clear.x0)),
          r * section.cols + Math.min(section.cols - 1, section.col(clear.x1)) + 1);
      }
    }
    let found: Housing | undefined;
    for (let offset = from; offset <= to && !found; offset += CELL) {
      const housing = housingAt(end, dir, offset, length);
      if (!section.occupied(housing.rect)) found = housing;
    }
    section.cells.set(saved);
    return found;
  };
  const boardHousing = seat(slot, { x: 1, y: 0 }, BOARD_HOUSING, .0024, .016);
  const d = { x: gpuDir.x, y: gpuDir.y };
  // The card's own contact edge sits inside the slot body.
  const inner = (from: number, to: number, half: number): Rect => {
    const [x0, x1] = [edge.x + d.x * from - Math.abs(d.y) * half, edge.x + d.x * to + Math.abs(d.y) * half].sort((p, q) => p - q);
    const [y0, y1] = [edge.y + d.y * from - Math.abs(d.x) * half, edge.y + d.y * to + Math.abs(d.x) * half].sort((p, q) => p - q);
    return { x0, x1, y0, y1 };
  };
  const contactEdge = inner(-.012, .0052, layout.kind === 'vertical' ? .0021 : .0019);
  const gpuHousing = seat(edge, d, GPU_HOUSING, layout.kind === 'vertical' ? -.0052 : -.0024, .004, contactEdge);
  if (!boardHousing || !gpuHousing) return null;

  const distance = section.distances();
  const path = planPath(section, distance, boardHousing, gpuHousing);
  if (!path || minRiserBend(path) < MIN_RISER_BEND_M) return null;
  const length = path.reduce((sum, p, i) => i ? sum + Math.hypot(p.x - path[i - 1].x, p.y - path[i - 1].y) : 0, 0);
  if (length > MAX_DETOUR * Math.hypot(slot.x - edge.x, slot.y - edge.y)) return null;

  // Back to case space. A slot/card offset along the ribbon is taken up as a gentle shear over the whole run.
  const lift = (p: Point2, t: number) =>
    new THREE.Vector3(p.x, p.y, THREE.MathUtils.lerp(slot.z, edge.z, THREE.MathUtils.smoothstep(t, .05, .95))).applyMatrix4(plane);
  const line = path.map((p, i) => lift(p, i / (path.length - 1)));
  const frames: RibbonFrame[] = simplify(path, .00002).map(i => {
    const [a, b] = [path[Math.max(0, i - 1)], path[Math.min(path.length - 1, i + 1)]];
    const normal = new THREE.Vector3(-(b.y - a.y), b.x - a.x, 0).normalize().applyMatrix4(plane);
    return { center: line[i], normal };
  });

  const group = new THREE.Group();
  group.name = 'cable_pcie_riser';
  const mesh = (geometry: THREE.BufferGeometry, material: THREE.Material, name: string) => {
    const result = new THREE.Mesh(geometry, material);
    result.name = name;
    result.castShadow = result.receiveShadow = true;
    group.add(result);
    return result;
  };
  const total = RIBBON_STRIPS.reduce((sum, strip) => sum + strip.width, 0);
  const gap = .00025;
  for (const light of [false, true]) {
    let at = -RIBBON_WIDTH / 2;
    const strips: THREE.BufferGeometry[] = [];
    for (const strip of RIBBON_STRIPS) {
      const w = RIBBON_WIDTH * strip.width / total;
      if (strip.light === light) strips.push(stripGeometry(frames, widthAxis, at + gap, at + w - gap, light ? 1 : 7));
      at += w;
    }
    mesh(mergeParts(strips), light ? materials.ribbonLight : materials.ribbonDark, light ? 'riser_ribbon_light' : 'riser_ribbon_dark');
  }
  const orient = (end: RiserEnd) => new THREE.Matrix4()
    .makeBasis(widthAxis, end.normal.clone().cross(widthAxis), end.normal).setPosition(end.position);
  const plug = boardPlug(boardHousing.offset);
  const socket = gpuSocket(gpuHousing.offset);
  const housings = [
    mesh(plug.body.applyMatrix4(orient(board)), materials.plastic, 'riser_board_plug'),
    mesh(socket.body.applyMatrix4(orient(gpu)), materials.plastic, 'riser_gpu_slot'),
  ];

  const curve = new THREE.CurvePath<THREE.Vector3>();
  for (let i = 1; i < line.length; i++) if (line[i].distanceToSquared(line[i - 1]) > 1e-18) curve.add(new THREE.LineCurve3(line[i - 1], line[i]));
  const route: CableRoute = {
    curve,
    samples: curve.getSpacedPoints(Math.ceil(curve.getLength() / SAMPLE_STEP)),
    radius: RIBBON_THICKNESS / 2,
    ports: [{ ...board, host: 'mobo', widthAxis }, { ...gpu, host: 'gpu', widthAxis }],
  };
  // Clear the card edge the slot body wraps around, then hold the whole mesh to everything else nearby.
  const near = nearbyCells(section, path, [boardHousing.rect, gpuHousing.rect], contactEdge).map(r => ({
    key: 'riser_section',
    box: new THREE.Box3(new THREE.Vector3(r.x0, r.y0, lo), new THREE.Vector3(r.x1, r.y1, hi)).applyMatrix4(plane),
  }));
  if (!renderedRouteFits(group, route, envelope, near, [])) {
    group.traverse(node => { if (node instanceof THREE.Mesh) node.geometry.dispose(); });
    [plug.edge, socket.contacts].forEach(geometry => geometry.dispose());
    return null;
  }
  // Mated contacts are inside the slot by design.
  mesh(plug.edge.applyMatrix4(orient(board)), materials.metal, 'riser_board_edge');
  mesh(socket.contacts.applyMatrix4(orient(gpu)), materials.metal, 'riser_gpu_contacts');

  group.userData.route = route;
  group.userData.layout = layout.kind;
  const obstacles: CableObstacle[] = housings.map(part => ({ key: group.name, box: new THREE.Box3().setFromObject(part) }));
  const half = widthAxis.clone().multiplyScalar(RIBBON_WIDTH / 2);
  for (let i = 1; i < frames.length; i++) {
    const strip = new THREE.Box3();
    for (const { center, normal } of [frames[i - 1], frames[i]]) {
      for (const w of [-1, 1]) for (const h of [-1, 1]) {
        strip.expandByPoint(center.clone().addScaledVector(half, w).addScaledVector(normal, h * RIBBON_THICKNESS / 2));
      }
    }
    obstacles.push({ key: group.name, box: strip });
  }
  return { group, route, layout, obstacles, swaps };
}

/** Occupied cells within a few millimetres of the riser, merged into rectangles. `open` holds the mated contact edge. */
function nearbyCells(section: Section, path: readonly Point2[], bodies: readonly Rect[], open: Rect): Rect[] {
  const { cols, rows, cells } = section;
  const mask = new Uint8Array(cols * rows);
  const mark = (rect: Rect) => {
    const c0 = Math.max(0, section.col(rect.x0)), c1 = Math.min(cols - 1, section.col(rect.x1));
    for (let r = Math.max(0, section.row(rect.y0)); r <= Math.min(rows - 1, section.row(rect.y1)); r++) mask.fill(1, r * cols + c0, r * cols + c1 + 1);
  };
  const pad = .0015;
  path.forEach(p => mark({ x0: p.x - pad, x1: p.x + pad, y0: p.y - pad, y1: p.y + pad }));
  bodies.forEach(b => mark({ x0: b.x0 - pad, x1: b.x1 + pad, y0: b.y0 - pad, y1: b.y1 + pad }));
  for (let r = Math.max(0, section.row(open.y0)); r <= Math.min(rows - 1, section.row(open.y1)); r++) {
    mask.fill(0, r * cols + Math.max(0, section.col(open.x0)), r * cols + Math.min(cols - 1, section.col(open.x1)) + 1);
  }
  const result: Rect[] = [];
  let live: Rect[] = [];
  for (let r = 0; r < rows; r++) {
    const row: Rect[] = [];
    for (let c = 0; c < cols; c++) {
      const from = c;
      while (c < cols && cells[r * cols + c] && mask[r * cols + c]) c++;
      if (c === from) continue;
      const rect = {
        x0: section.min.x + from * CELL, x1: section.min.x + c * CELL,
        y0: section.min.y + r * CELL, y1: section.min.y + (r + 1) * CELL,
      };
      const above = live.find(q => q.x0 === rect.x0 && q.x1 === rect.x1);
      if (above) { above.y1 = rect.y1; row.push(above); } else { result.push(rect); row.push(rect); }
    }
    live = row;
  }
  return result;
}

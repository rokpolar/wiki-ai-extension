import * as THREE from 'three';
import { mergeGeometries } from 'three/examples/jsm/utils/BufferGeometryUtils.js';

/**
 * Procedural PC power connectors. Every geometry stays inside its nominal `width x height x depth` envelope and is
 * centred on the origin like a BoxGeometry: +X runs across the pin columns, +Y across the rows and -Z is the
 * mating face. Cables leave through +Z. Routing code can therefore reserve the envelope alone.
 */

export type ConnectorSeries = 'mini-fit' | 'micro-fit';

export interface MolexHousingOptions {
  width: number;
  height: number;
  depth: number;
  /** Pins per row. */
  columns: number;
  rows?: number;
  pitch: number;
  series?: ConnectorSeries;
  /** Column index in front of which the housing parts into two clipped halves (4+4 EPS, 6+2 PCIe). */
  splitAt?: number;
}

export interface MolexHousingParameters extends Required<Omit<MolexHousingOptions, 'splitAt'>> {
  splitAt?: number;
  /** Number of recessed terminal chambers on the mating face. */
  chambers: number;
}

export interface CableCombParameters {
  width: number;
  height: number;
  depth: number;
  columns: number;
  rows: number;
  strandRadius: number;
  /** Number of individual strand slots. */
  slots: number;
}

/** Merges parts into one indexed geometry with matching attributes (preserving uv1 for baked AO) and releases the parts. */
export function mergeParts(parts: THREE.BufferGeometry[]): THREE.BufferGeometry {
  const anyUv1 = parts.some(part => Boolean(part.getAttribute('uv1')));
  const plain = parts.map(part => {
    const count = part.getAttribute('position').count;
    // ExtrudeGeometry comes without an index; give it a trivial one so everything merges as shared vertices.
    if (!part.index) part.setIndex(Array.from({ length: count }, (_, i) => i));
    for (const name of Object.keys(part.attributes)) {
      if (!['position', 'normal', 'uv', 'uv1'].includes(name)) part.deleteAttribute(name);
    }
    if (anyUv1 && !part.getAttribute('uv1')) {
      const uv1 = new Float32Array(count * 2);
      for (let i = 0; i < count; i++) uv1[i * 2] = 1; // unoccluded default (1.0)
      part.setAttribute('uv1', new THREE.BufferAttribute(uv1, 2));
    }
    part.clearGroups();
    return part;
  });
  const merged = mergeGeometries(plain, false);
  plain.forEach(part => part.dispose());
  if (!merged) throw new Error('Connector parts have mismatched attributes');
  return merged;
}

export function boxPart(w: number, h: number, d: number, x: number, y: number, z: number): THREE.BufferGeometry {
  return new THREE.BoxGeometry(w, h, d).translate(x, y, z);
}

function rectPath<T extends THREE.Path>(path: T, x: number, y: number, w: number, h: number, r: number): T {
  const [x0, x1, y0, y1] = [x - w / 2, x + w / 2, y - h / 2, y + h / 2];
  path.moveTo(x0 + r, y0);
  path.lineTo(x1 - r, y0);
  path.lineTo(x1, y0 + r);
  path.lineTo(x1, y1 - r);
  path.lineTo(x1 - r, y1);
  path.lineTo(x0 + r, y1);
  path.lineTo(x0, y1 - r);
  path.lineTo(x0, y0 + r);
  path.closePath();
  return path;
}

function extrude(shape: THREE.Shape, depth: number, z: number): THREE.BufferGeometry {
  return new THREE.ExtrudeGeometry(shape, { depth, bevelEnabled: false, curveSegments: 5 }).translate(0, 0, z);
}

/** Plug housing: chambered mating face, side latch with release tab, and a crimp collar at every wire entry. */
export class MolexHousingGeometry extends THREE.BufferGeometry {
  override readonly type = 'MolexHousingGeometry' as unknown as 'BufferGeometry';
  readonly parameters: MolexHousingParameters;

  constructor(options: MolexHousingOptions) {
    super();
    const { width, height, depth, columns, rows = 2, pitch, series = 'mini-fit', splitAt } = options;
    this.parameters = { width, height, depth, columns, rows, pitch, series, splitAt, chambers: columns * rows };
    const micro = series === 'micro-fit';
    const parts: THREE.BufferGeometry[] = [];

    // The latch takes the lower strip of the envelope; the shell takes the rest.
    const latchH = Math.min(.0015, height * .16);
    const shellH = height - latchH;
    const shellY = latchH / 2;
    const collarLen = depth * .14;
    // The chambers sit just behind the seating plane so socket keys never poke through them.
    const seat = Math.min(.0002, depth * .05);
    const shellLen = depth - collarLen - seat;
    const front = -depth / 2 + seat;
    const chamberLen = shellLen * .4;
    const cell = Math.min(pitch, width / columns, shellH / rows);
    const halves = splitAt && splitAt > 0 && splitAt < columns ? [splitAt, columns - splitAt] : [columns];
    const parting = halves.length > 1 ? Math.min(.0003, pitch * .08) : 0;

    let column = 0;
    for (const count of halves) {
      const w = width * count / columns - parting;
      const cx = -width / 2 + width * (column + count / 2) / columns;
      const shape = rectPath(new THREE.Shape(), cx, shellY, w, shellH, micro ? .0003 : .0006);
      const solid = shape.clone();
      for (let c = 0; c < count; c++) {
        for (let r = 0; r < rows; r++) {
          // Alternating chamfered and square chambers are what keys a Mini-Fit plug.
          const key = !micro && (column + c + r) % 2 === 0 ? cell * .18 : cell * .02;
          shape.holes.push(rectPath(new THREE.Path(),
            (column + c - (columns - 1) / 2) * pitch, shellY + (r - (rows - 1) / 2) * cell, cell * .7, cell * .7, key));
        }
      }
      parts.push(extrude(shape, chamberLen, front), extrude(solid, shellLen - chamberLen, front + chamberLen));
      column += count;
    }

    // Crimp collars: short tapered boots around each conductor.
    const collarR = Math.min(cell, shellH / rows) * .47;
    for (let c = 0; c < columns; c++) {
      for (let r = 0; r < rows; r++) {
        parts.push(new THREE.CylinderGeometry(collarR * .82, collarR, collarLen, 8, 1).rotateX(Math.PI / 2)
          .translate((c - (columns - 1) / 2) * pitch, shellY + (r - (rows - 1) / 2) * cell, depth / 2 - collarLen / 2));
      }
    }

    // Retention latch: hinge block, sprung arm, hook at the mating end and a wider ribbed release tab.
    const latchW = micro ? width * .2 : Math.min(width * .32, .0085);
    const bottom = -height / 2;
    parts.push(
      boxPart(latchW * .7, latchH * .5, shellLen * .72, 0, bottom + latchH * .4, front + shellLen * .46),
      boxPart(latchW * .55, latchH, shellLen * .12, 0, bottom + latchH / 2, front + shellLen * .54),
      boxPart(latchW * .8, latchH * .95, shellLen * .1, 0, bottom + latchH * .525, front + shellLen * .07),
      boxPart(latchW, latchH * .6, shellLen * .2, 0, bottom + latchH * .3, front + shellLen * .88),
    );

    const merged = mergeParts(parts);
    this.copy(merged as this);
    merged.dispose();
    this.computeBoundingBox();
  }
}

/**
 * Individual-strand comb: a scalloped plate with one clearance hole per strand. The outer rows are slit so each
 * strand can be clipped in from the side, as on a real open cable comb.
 */
export class CableCombGeometry extends THREE.BufferGeometry {
  override readonly type = 'CableCombGeometry' as unknown as 'BufferGeometry';
  readonly parameters: CableCombParameters;

  constructor(columns: number, rows: number, pitch: number, strandRadius: number, depth: number, rim = .0008) {
    super();
    const width = columns * pitch + rim * 2;
    const height = rows * pitch + rim * 2;
    this.parameters = { width, height, depth, columns, rows, strandRadius, slots: columns * rows };
    const outer = pitch / 2 + rim;
    const hole = Math.min(pitch / 2 - .000012, strandRadius + .00006);
    const slit = Math.asin(Math.min(.9, strandRadius * .42 / hole));
    const x = (c: number) => (c - (columns - 1) / 2) * pitch;
    const y = (r: number) => (r - (rows - 1) / 2) * pitch;
    const shape = new THREE.Shape();
    const points: THREE.Vector2[] = [];
    const arc = (cx: number, cy: number, radius: number, from: number, to: number, steps: number) => {
      for (let i = 0; i <= steps; i++) {
        const a = from + (to - from) * i / steps;
        points.push(new THREE.Vector2(cx + radius * Math.cos(a), cy + radius * Math.sin(a)));
      }
    };
    // Where neighbouring scallops of the rim meet, measured from the row normal.
    const valley = Math.asin(Math.min(1, pitch / 2 / outer));
    const edge = (row: number, up: number, order: number[], slotted: boolean) => {
      const mid = up * Math.PI / 2;
      order.forEach((c, i) => {
        // Walk counter-clockwise: the bottom edge left to right, the top edge right to left.
        const start = i === 0 ? Math.PI / 2 : valley;
        const end = i === order.length - 1 ? Math.PI / 2 : valley;
        const slitOuter = Math.asin(Math.min(1, hole * Math.sin(slit) / outer));
        if (!slotted) {
          arc(x(c), y(row), outer, mid - start, mid + end, 6);
          return;
        }
        arc(x(c), y(row), outer, mid - start, mid - slitOuter, 3);
        arc(x(c), y(row), hole, mid - slit, mid + slit - Math.PI * 2, 10);
        arc(x(c), y(row), outer, mid + slitOuter, mid + end, 3);
      });
    };
    const left = Array.from({ length: columns }, (_, c) => c);
    edge(0, -1, left, rows > 1);
    edge(rows - 1, 1, left.slice().reverse(), true);
    shape.setFromPoints(points);
    // Slitting both sides of a single row would cut the comb apart, so inner rows and single rows keep full holes.
    for (let r = 1; r < rows - 1; r++) {
      for (let c = 0; c < columns; c++) shape.holes.push(new THREE.Path().absarc(x(c), y(r), hole, 0, Math.PI * 2, true));
    }
    const plate = extrude(shape, depth, -depth / 2);
    plate.deleteAttribute('uv1');
    this.copy(plate as unknown as this);
    plate.dispose();
    this.computeBoundingBox();
  }
}

/**
 * Slim matte Velcro / wrap strap that hugs a rounded/oval SFF silicone cable cluster cleanly.
 */
export class CableTieGeometry extends THREE.BufferGeometry {
  override readonly type = 'CableTieGeometry' as unknown as 'BufferGeometry';

  constructor(radiusX: number, radiusY: number, width = 0.0052, thickness = 0.0009) {
    super();
    const outer = new THREE.Shape();
    outer.absellipse(0, 0, radiusX + thickness, radiusY + thickness, 0, Math.PI * 2, false, 0);
    const hole = new THREE.Path();
    hole.absellipse(0, 0, Math.max(0.0005, radiusX - 0.0001), Math.max(0.0005, radiusY - 0.0001), 0, Math.PI * 2, true, 0);
    outer.holes.push(hole);
    const band = extrude(outer, width, -width / 2);
    band.deleteAttribute('uv1');
    this.copy(band as unknown as this);
    band.dispose();
    this.computeBoundingBox();
  }
}

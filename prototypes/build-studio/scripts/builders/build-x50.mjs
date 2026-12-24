// Run with Node >=22. Coordinates are mm until the GLB boundary.
// https://hyte.com/x50 and https://www.seorincni.co.kr/post/23847
// Unified R=40mm capsule shell, 3D curved top-left laminated acoustic glass,
// recessed top I/O with circular mechanical power button, and recessed rear louvers.
import * as T from 'three';
import { GLTFExporter } from 'three/addons/exporters/GLTFExporter.js';
import { RoundedBoxGeometry } from 'three/addons/geometries/RoundedBoxGeometry.js';
import { mergeGeometries, mergeVertices } from 'three/addons/utils/BufferGeometryUtils.js';
import { normalizeGlbBuffer } from '../lib/datum-lib.mjs';
import { writeFile } from 'node:fs/promises';
import { png, texture } from '../lib/case-tiles.mjs';
import assert from 'node:assert/strict';
import { loadGlb, bounds } from '../ops/inspect-glb.mjs';

globalThis.FileReader = class {
  async readAsArrayBuffer(blob) {
    this.result = await blob.arrayBuffer();
    this.onloadend();
  }
};

const I = [0, 0, 0, 1],
  B = [0.5, -0.5, 0.5, 0.5],
  s = Math.SQRT1_2,
  X = [s, 0, 0, s],
  PI = Math.PI;

import seed from '../../backend/data/sffwiki_seed.json' with { type: 'json' };
const c = seed.cases.find((c) => c.id === 'hyte-x50');
const [W, D, H] = c.dimensionsMm; // [255, 510, 485]
const hw = W / 2, // 127.5
  hd = D / 2; // 255

// Unified rounded capsule shell dimensions (shared by front, top, bottom, sides, glass, rear)
const Y_BOT = 28,
  Y_TOP = H, // 485
  BODY_H = Y_TOP - Y_BOT, // 457
  BODY_YC = (Y_BOT + Y_TOP) / 2, // 256.5
  R_CORNER = 40,
  Z_REAR = -hd, // -255
  Z_REAR_SEAM = -244.4,
  Z_SHELL_BACK = -244,
  Z_SHELL_FRONT = 200,
  Z_FRONT_COLLAR_0 = 200.4,
  Z_FRONT_DOME = 215,
  Z_FRONT = hd; // +255

const scene = new T.Scene(),
  sockets = [],
  tiles = new Map();

function mat(name, color, metalness = 0.18, roughness = 0.46) {
  const m = new T.MeshStandardMaterial({ color, metalness, roughness });
  m.name = name;
  return m;
}

const primary = mat('SFF_Case_Primary', c.finishes[0].albedoHex),
  secondary = mat('SFF_Case_Secondary', c.finishes[0].secondaryHex);
const black = mat('SFF_Case_Fixed_Rubber', '#161619', 0.04, 0.72);
const metal = mat('SFF_Case_Fixed_Metal', '#aeb4bc', 0.86, 0.26);
const led = mat('SFF_LED_Fixed_Power', '#f8fbff', 0.0, 0.22);
led.emissive = new T.Color('#eaf4ff');
led.emissiveIntensity = 1.6;

const perf = mat('SFF_Perf_Mesh', '#ededed', 0.14, 0.54);
perf.side = T.DoubleSide;
perf.alphaTest = 0.5;
// 8x8 dense round perforation tile matching Build Studio's 2.0mm pitch (16mm tile)
tiles.set(
  perf.name,
  png(128, (x, y) => {
    const fx = (x * 8) % 1;
    const fy = (y * 8) % 1;
    const hole = Math.hypot(fx - 0.5, fy - 0.5) < 0.28;
    return [255, 255, 255, hole ? 0 : 255];
  }),
);

const glass = mat('SFF_Glass_X50', '#dcebf5', 0.04, 0.06);
Object.assign(glass, { transparent: true, opacity: 0.22, depthWrite: false, side: T.DoubleSide });

function group(name, part, panelRole, travel) {
  const g = new T.Group();
  g.name = name;
  g.userData = { label: name, part, panelRole, travelSpace: 'gltf', travel };
  g.scale.setScalar(0.001);
  scene.add(g);
  return g;
}

const front = group('P01_Front', 1, 'front', [0, 0, 145]),
  lid = group('P02_Top', 2, 'top', [0, 135, 0]),
  floor = group('P03_Base', 3, 'bottom', [0, -90, 0]),
  left = group('P04_Window_Glass', 4, 'left', [-160, 0, 0]),
  right = group('P05_SidePanel_Right', 5, 'right', [160, 0, 0]),
  rear = group('P07_Rear', 6, 'rear', [0, 0, -120]),
  tray = group('C05_ATX_Tray', 7, 'fixed', [0, 0, 0]),
  psu = group('S01_PSU', 8, 'internal', [0, 65, 45]);

function mesh(g, m, geo, x = 0, y = 0, z = 0, q = I, name = '') {
  let gOut = geo;
  if (m !== perf && gOut.attributes.uv) {
    gOut = gOut.clone();
    gOut.deleteAttribute('uv');
  }
  const obj = new T.Mesh(gOut, m);
  obj.position.set(x, y, z);
  obj.quaternion.fromArray(q);
  if (name) obj.name = name;
  g.add(obj);
  return obj;
}

const roundedCache = new Map();
function box(g, m, x, y, z, w, h, d, r = 0, segs = 4) {
  assert(Math.min(w, h, d) > 0);
  let geo;
  if (r > 0) {
    const cr = Math.min(r, Math.min(w, h, d) * 0.49);
    const key = [w, h, d, cr, segs].join(',');
    if (!roundedCache.has(key)) {
      const rg = new RoundedBoxGeometry(w, h, d, segs, cr);
      rg.deleteAttribute('uv');
      roundedCache.set(key, mergeVertices(rg, 1e-3));
    }
    geo = roundedCache.get(key);
  } else {
    geo = new T.BoxGeometry(w, h, d);
  }
  return mesh(g, m, geo, x, y, z);
}

function screen(g, x, y, z, w, h, q = I, tile = 16) {
  const geo = new T.PlaneGeometry(w, h);
  const uv = geo.attributes.uv;
  for (let i = 0; i < 4; i++) uv.setXY(i, (uv.getX(i) * w) / tile, (uv.getY(i) * h) / tile);
  return mesh(g, perf, geo, x, y, z, q);
}

// High-resolution 2D rounded-rect path helpers
function roundedRectShape(w, h, r, cx = 0, cy = 0, segs = 24) {
  const shape = new T.Shape();
  const a = w / 2,
    b = h / 2,
    cr = Math.min(r, a - 0.01, b - 0.01);
  if (cr <= 0.01) {
    shape.moveTo(cx - a, cy - b);
    shape.lineTo(cx + a, cy - b);
    shape.lineTo(cx + a, cy + b);
    shape.lineTo(cx - a, cy + b);
    shape.closePath();
    return shape;
  }
  shape.absarc(cx + a - cr, cy - b + cr, cr, -PI / 2, 0, false);
  shape.absarc(cx + a - cr, cy + b - cr, cr, 0, PI / 2, false);
  shape.absarc(cx - a + cr, cy + b - cr, cr, PI / 2, PI, false);
  shape.absarc(cx - a + cr, cy - b + cr, cr, PI, 1.5 * PI, false);
  shape.closePath();
  return shape;
}

function addRoundedHole(shape, cx, cy, w, h, r, segs = 24) {
  const p = new T.Path();
  const a = w / 2,
    b = h / 2,
    cr = Math.min(r, a - 0.01, b - 0.01);
  if (cr <= 0.01) {
    p.moveTo(cx - a, cy - b);
    p.lineTo(cx - a, cy + b);
    p.lineTo(cx + a, cy + b);
    p.lineTo(cx + a, cy - b);
    p.closePath();
  } else {
    // Clockwise for holes
    p.absarc(cx + a - cr, cy - b + cr, cr, 0, -PI / 2, true);
    p.absarc(cx - a + cr, cy - b + cr, cr, 1.5 * PI, PI, true);
    p.absarc(cx - a + cr, cy + b - cr, cr, PI, PI / 2, true);
    p.absarc(cx + a - cr, cy + b - cr, cr, PI / 2, 0, true);
    p.closePath();
  }
  shape.holes.push(p);
}

function addCircleHole(shape, cx, cy, r) {
  const p = new T.Path();
  p.absarc(cx, cy, r, 0, -2 * PI, true);
  shape.holes.push(p);
}

function extrudePlate(shape, depth, bevel = 0, curveSegments = 16) {
  const b = Math.min(bevel, depth * 0.45);
  const geo = new T.ExtrudeGeometry(shape, {
    depth: depth - 2 * b,
    curveSegments,
    bevelEnabled: b > 0,
    bevelSegments: 1,
    bevelSize: b,
    bevelThickness: b,
  });
  geo.translate(0, 0, b - depth / 2);
  geo.deleteAttribute('uv');
  return mergeVertices(geo, 1e-3);
}

// --- Unified XY cross-section sweep helper ---------------------------------------------------
// Generates a smooth watertight curved strip swept along Z in [z0, z1].
// pts: [{x, y, nx, ny}] ordered CCW around the chassis exterior.
function buildSweptStrip(pts, z0, z1, thickness, closed = false) {
  const pos = [];
  const norm = [];
  const pushQuad = (a, b, c, d, na, nb, nc, nd) => {
    pos.push(...a, ...b, ...c, ...a, ...c, ...d);
    norm.push(...na, ...nb, ...nc, ...na, ...nc, ...nd);
  };
  const nPts = pts.length;
  const segCount = closed ? nPts : nPts - 1;
  for (let i = 0; i < segCount; i++) {
    const p0 = pts[i];
    const p1 = pts[(i + 1) % nPts];
    const o0f = [p0.x, p0.y, z1],
      o0b = [p0.x, p0.y, z0],
      o1f = [p1.x, p1.y, z1],
      o1b = [p1.x, p1.y, z0];
    const i0f = [p0.x - p0.nx * thickness, p0.y - p0.ny * thickness, z1],
      i0b = [p0.x - p0.nx * thickness, p0.y - p0.ny * thickness, z0],
      i1f = [p1.x - p1.nx * thickness, p1.y - p1.ny * thickness, z1],
      i1b = [p1.x - p1.nx * thickness, p1.y - p1.ny * thickness, z0];
    const no0 = [p0.nx, p0.ny, 0],
      no1 = [p1.nx, p1.ny, 0],
      ni0 = [-p0.nx, -p0.ny, 0],
      ni1 = [-p1.nx, -p1.ny, 0];
    // Outer wall (+normal, CCW when pts go CCW around XY)
    pushQuad(o0b, o1b, o1f, o0f, no0, no1, no1, no0);
    // Inner wall (-normal)
    pushQuad(i0b, i0f, i1f, i1b, ni0, ni0, ni1, ni1);
    // Front cap (+Z)
    pushQuad(o0f, o1f, i1f, i0f, [0, 0, 1], [0, 0, 1], [0, 0, 1], [0, 0, 1]);
    // Rear cap (-Z)
    pushQuad(o0b, i0b, i1b, o1b, [0, 0, -1], [0, 0, -1], [0, 0, -1], [0, 0, -1]);
  }
  if (!closed && nPts >= 2) {
    // Start end cap
    const p0 = pts[0],
      p1 = pts[1];
    const tx0 = p0.x - p1.x,
      ty0 = p0.y - p1.y,
      tl0 = Math.hypot(tx0, ty0) || 1;
    const ns = [tx0 / tl0, ty0 / tl0, 0];
    pushQuad(
      [p0.x, p0.y, z0],
      [p0.x, p0.y, z1],
      [p0.x - p0.nx * thickness, p0.y - p0.ny * thickness, z1],
      [p0.x - p0.nx * thickness, p0.y - p0.ny * thickness, z0],
      ns,
      ns,
      ns,
      ns,
    );
    // End cap
    const q0 = pts[nPts - 2],
      q1 = pts[nPts - 1];
    const tx1 = q1.x - q0.x,
      ty1 = q1.y - q0.y,
      tl1 = Math.hypot(tx1, ty1) || 1;
    const ne = [tx1 / tl1, ty1 / tl1, 0];
    pushQuad(
      [q1.x, q1.y, z0],
      [q1.x - q1.nx * thickness, q1.y - q1.ny * thickness, z0],
      [q1.x - q1.nx * thickness, q1.y - q1.ny * thickness, z1],
      [q1.x, q1.y, z1],
      ne,
      ne,
      ne,
      ne,
    );
  }
  const geo = new T.BufferGeometry();
  geo.setAttribute('position', new T.Float32BufferAttribute(pos, 3));
  geo.setAttribute('normal', new T.Float32BufferAttribute(norm, 3));
  return mergeVertices(geo, 1e-3);
}

function arcPoints(cx, cy, r, a0, a1, segs = 16, includeStart = true) {
  const out = [];
  for (let i = includeStart ? 0 : 1; i <= segs; i++) {
    const a = a0 + ((a1 - a0) * i) / segs;
    const nx = Math.cos(a),
      ny = Math.sin(a);
    out.push({ x: cx + r * nx, y: cy + r * ny, nx, ny });
  }
  return out;
}

// --- 3D Curved L-Profile Mapping (for Curved Laminated Acoustic Glass & Surround) ------------
// Parameter u = arc length along the top-left L-profile:
//   u in [0, L_LEFT]               : left flat vertical wall x = -hw, y = Y_BOT + R_CORNER + u
//   u in [L_LEFT, L_LEFT + L_ARC]  : top-left R=40 corner arc (PI -> PI/2)
//   u in [L_LEFT + L_ARC, U_MAX]   : top flat horizontal wall y = Y_TOP, x = -hw + R_CORNER + (u - L_LEFT - L_ARC)
const L_LEFT = Y_TOP - R_CORNER - (Y_BOT + R_CORNER); // 445 - 68 = 377
const L_ARC = (PI / 2) * R_CORNER; // ~62.83185
const X_TOP_SEAM = 22; // where curved top-left glass zone meets solid top-right I/O deck
const L_TOP = X_TOP_SEAM - (-hw + R_CORNER); // 22 - (-87.5) = 109.5
const U_MAX = L_LEFT + L_ARC + L_TOP; // ~549.33

function evalLeftTopCurve(u) {
  if (u <= L_LEFT) {
    return { x: -hw, y: Y_BOT + R_CORNER + u, nx: -1, ny: 0 };
  }
  if (u <= L_LEFT + L_ARC) {
    const t = (u - L_LEFT) / L_ARC;
    const a = PI - t * (PI / 2); // PI (left) -> PI/2 (top)
    const nx = Math.cos(a),
      ny = Math.sin(a);
    return {
      x: -hw + R_CORNER + R_CORNER * nx,
      y: Y_TOP - R_CORNER + R_CORNER * ny,
      nx,
      ny,
    };
  }
  const sTop = u - L_LEFT - L_ARC;
  return { x: -hw + R_CORNER + sTop, y: Y_TOP, nx: 0, ny: 1 };
}

// Split a list of 2D triangles [[p0,p1,p2], ...] along vertical line u = cutU
function sliceTrianglesAtU(tris, cutU) {
  const out = [];
  const eps = 1e-6;
  const lerp = (a, b) => {
    const t = (cutU - a[0]) / (b[0] - a[0]);
    return [cutU, a[1] + t * (b[1] - a[1])];
  };
  for (const tri of tris) {
    const side = tri.map((p) => (p[0] < cutU - eps ? -1 : p[0] > cutU + eps ? 1 : 0));
    const hasNeg = side.some((s) => s < 0);
    const hasPos = side.some((s) => s > 0);
    if (!hasNeg || !hasPos) {
      out.push(tri);
      continue;
    }
    // Split into <= cutU and >= cutU polygons using Sutherland-Hodgman for each half
    for (const keepSign of [-1, 1]) {
      const poly = [];
      for (let i = 0; i < 3; i++) {
        const a = tri[i],
          b = tri[(i + 1) % 3];
        const aIn = keepSign * (a[0] - cutU) >= -eps;
        const bIn = keepSign * (b[0] - cutU) >= -eps;
        if (aIn) poly.push(a);
        if ((a[0] - cutU) * (b[0] - cutU) < -eps * eps) {
          poly.push(lerp(a, b));
        }
      }
      if (poly.length === 3) {
        out.push(poly);
      } else if (poly.length === 4) {
        out.push([poly[0], poly[1], poly[2]], [poly[0], poly[2], poly[3]]);
      }
    }
  }
  return out;
}

// Build a thick 3D curved sheet from a 2D shape in (u, z) space mapped onto evalLeftTopCurve(u).
// outerOffset >= 0 recesses the outer face inward along -N(u).
function buildCurvedSheet(shape2D, thickness, outerOffset = 0, curveSegments = 16) {
  const flat = new T.ShapeGeometry(shape2D, curveSegments);
  const pAttr = flat.attributes.position;
  const idxAttr = flat.index;
  let tris = [];
  for (let i = 0; i < idxAttr.count; i += 3) {
    const i0 = idxAttr.getX(i),
      i1 = idxAttr.getX(i + 1),
      i2 = idxAttr.getX(i + 2);
    tris.push([
      [pAttr.getX(i0), pAttr.getY(i0)],
      [pAttr.getX(i1), pAttr.getY(i1)],
      [pAttr.getX(i2), pAttr.getY(i2)],
    ]);
  }
  // Slice cleanly across the 12 arc stations so curved triangles follow R=40 smoothly
  const arcSteps = 12;
  for (let k = 0; k <= arcSteps; k++) {
    tris = sliceTrianglesAtU(tris, L_LEFT + (L_ARC * k) / arcSteps);
  }
  // Ensure consistent CCW orientation in (u, z)
  const mapPoint = (u, z, offset) => {
    const p = evalLeftTopCurve(u);
    return {
      pos: [p.x - p.nx * offset, p.y - p.ny * offset, z],
      n: [p.nx, p.ny, 0],
    };
  };

  const pos = [];
  const norm = [];
  const pushTri = (a, b, c, na, nb, nc) => {
    pos.push(...a, ...b, ...c);
    norm.push(...na, ...nb, ...nc);
  };

  for (const [p0, p1, p2] of tris) {
    // Check 2D winding in (u, z)
    const area2 = (p1[0] - p0[0]) * (p2[1] - p0[1]) - (p1[1] - p0[1]) * (p2[0] - p0[0]);
    const [a2, b2, c2] = area2 >= 0 ? [p0, p1, p2] : [p0, p2, p1];
    // Note: tangent along +u is (0,1,0) on left wall, tangent along +z is (0,0,1),
    // cross(dP/du, dP/dz) = (1,0,0) = -N (inward!). So outward (+N) winding is (a, c, b)!
    const oa = mapPoint(a2[0], a2[1], outerOffset);
    const ob = mapPoint(b2[0], b2[1], outerOffset);
    const oc = mapPoint(c2[0], c2[1], outerOffset);
    pushTri(oa.pos, oc.pos, ob.pos, oa.n, oc.n, ob.n);

    const ia = mapPoint(a2[0], a2[1], outerOffset + thickness);
    const ib = mapPoint(b2[0], b2[1], outerOffset + thickness);
    const ic = mapPoint(c2[0], c2[1], outerOffset + thickness);
    pushTri(
      ia.pos,
      ib.pos,
      ic.pos,
      [-ia.n[0], -ia.n[1], 0],
      [-ib.n[0], -ib.n[1], 0],
      [-ic.n[0], -ic.n[1], 0],
    );
  }

  // Build watertight edge walls around outer boundary and holes
  const addLoopWalls = (pts2D, isHole) => {
    // Subdivide any segment crossing the bend so edge walls follow the exact R=40 arc
    const refined = [];
    for (let i = 0; i < pts2D.length; i++) {
      const a = pts2D[i],
        b = pts2D[(i + 1) % pts2D.length];
      const du = Math.abs(b.x - a.x);
      const crossesArc = Math.max(a.x, b.x) > L_LEFT && Math.min(a.x, b.x) < L_LEFT + L_ARC;
      const steps = crossesArc ? Math.max(1, Math.ceil(du / 2.5)) : 1;
      for (let k = 0; k < steps; k++) {
        const t = k / steps;
        refined.push([a.x + (b.x - a.x) * t, a.y + (b.y - a.y) * t]);
      }
    }
    // Check signed area to determine winding
    let area = 0;
    for (let i = 0; i < refined.length; i++) {
      const a = refined[i],
        b = refined[(i + 1) % refined.length];
      area += a[0] * b[1] - b[0] * a[1];
    }
    // Want outer loop CCW (area > 0), hole loop CW (area < 0)
    if ((!isHole && area < 0) || (isHole && area > 0)) refined.reverse();

    for (let i = 0; i < refined.length; i++) {
      const a = refined[i],
        b = refined[(i + 1) % refined.length];
      const oa = mapPoint(a[0], a[1], outerOffset).pos;
      const ob = mapPoint(b[0], b[1], outerOffset).pos;
      const ia = mapPoint(a[0], a[1], outerOffset + thickness).pos;
      const ib = mapPoint(b[0], b[1], outerOffset + thickness).pos;
      // Compute flat wall normal via cross product
      const e1 = [ob[0] - oa[0], ob[1] - oa[1], ob[2] - oa[2]];
      const e2 = [ia[0] - oa[0], ia[1] - oa[1], ia[2] - oa[2]];
      let nx = e1[1] * e2[2] - e1[2] * e2[1],
        ny = e1[2] * e2[0] - e1[0] * e2[2],
        nz = e1[0] * e2[1] - e1[1] * e2[0];
      const nl = Math.hypot(nx, ny, nz) || 1;
      nx /= nl;
      ny /= nl;
      nz /= nl;
      const n = [nx, ny, nz];
      pushTri(oa, ob, ib, n, n, n);
      pushTri(oa, ib, ia, n, n, n);
    }
  };

  const extracted = shape2D.extractPoints(curveSegments);
  addLoopWalls(extracted.shape, false);
  for (const hLoop of extracted.holes) addLoopWalls(hLoop, true);

  const geo = new T.BufferGeometry();
  geo.setAttribute('position', new T.Float32BufferAttribute(pos, 3));
  geo.setAttribute('normal', new T.Float32BufferAttribute(norm, 3));
  return mergeVertices(geo, 1e-3);
}

// --- Sockets (preserved 1:1 with x50.test.ts and datum contract) -----------------------------
function socket(key, pos, rotation, mountInterface, extras = {}) {
  sockets.push({
    name: 'socket_' + key,
    translation: pos.map((v) => v / 1000),
    rotation,
    extras: { mountInterface, ...extras },
  });
}

const bx = 67,
  by = 381,
  bz = -244,
  gy = by - 159;
socket('mobo_itx', [bx, by, bz], B, 'mobo.atx_family.v1', {
  followPartPrefix: 'C05',
  compatibleInterfaces: ['mobo.itx.v1', 'mobo.matx.v1', 'mobo.atx.v1'],
});
socket('gpu_pcie', [bx - 8.64, gy, bz + 88.5], I, 'pcie.x16.v1', { exclusiveGroup: 'gpu_main' });
for (const form of ['atx', 'sfx'])
  socket('psu_' + form, [-16, 435, 3 - hd], I, 'psu.' + form + '.v1', {
    exclusiveGroup: 'psu_main',
    followPartPrefix: 'S01',
  });
socket('fan_rear_1', [-46, 302, -251], X, 'fan.120.v1', {
  zone: 'rear',
  sizes_mm: [120],
  max_thickness_mm: 25,
  default_dir: 'exhaust',
  compatibleInterfaces: ['fan.120.v1'],
});
for (const [i, fy] of [131.5, 256.5, 381.5].entries()) {
  socket('fan_front_' + (i + 1), [0, fy, 198], [-s, 0, 0, s], 'fan.120.v1', {
    zone: 'front',
    sizes_mm: [120, 140],
    max_thickness_mm: 25,
    default_dir: 'intake',
    compatibleInterfaces: ['fan.120.v1', 'fan.140.v1'],
  });
}
for (const [i, sy] of [132, 254, 376].entries()) {
  socket('fan_side_' + (i + 1), [72, sy, 104], [0, 0, s, s], 'fan.120.v1', {
    zone: 'side',
    sizes_mm: [120],
    max_thickness_mm: 25,
    default_dir: 'intake',
    exclusiveGroup: 'side_bay',
    compatibleInterfaces: ['fan.120.v1'],
  });
}
for (const [i, bzFan] of [-142, -22, 98].entries()) {
  socket('fan_bottom_' + (i + 1), [0, 42.5, bzFan], I, 'fan.120.v1', {
    zone: 'bottom',
    sizes_mm: [120],
    max_thickness_mm: 25,
    default_dir: 'intake',
    compatibleInterfaces: ['fan.120.v1'],
  });
}
socket('rad_top', [72, 254, 104], [-0.5, 0.5, 0.5, 0.5], 'rad.240.v1', {
  zone: 'side',
  exclusiveGroup: 'side_bay',
  rad_support_mm: 360,
  compatibleInterfaces: ['rad.120.v1', 'rad.240.v1', 'rad.360.v1'],
});

// ============================================================================================
// 1. CURVED LEFT-TOP OUTER SHELL FRAME & 4mm CURVED LAMINATED ACOUSTIC GLASS
// ============================================================================================
// Window opening in (u, z) space wraps smoothly from left side (u=10 -> y=78) over top-left
// R=40 curve onto top roof (u=U_MAX-10 -> x=+12), spanning z in [-214, +188] with R=26 corners.
const U_WIN_0 = 12,
  U_WIN_1 = U_MAX - 10, // ~539.33 (x = +12 on top roof!)
  Z_WIN_0 = -214,
  Z_WIN_1 = 182,
  WIN_U_C = (U_WIN_0 + U_WIN_1) / 2,
  WIN_Z_C = (Z_WIN_0 + Z_WIN_1) / 2,
  WIN_U_W = U_WIN_1 - U_WIN_0,
  WIN_Z_W = Z_WIN_1 - Z_WIN_0,
  WIN_R = 26;

// Continuous curved outer shell frame around the glass cutout (belongs to C05_ATX_Tray)
const shellFrame2D = roundedRectShape(
  U_MAX,
  Z_SHELL_FRONT - Z_SHELL_BACK,
  0,
  U_MAX / 2,
  (Z_SHELL_BACK + Z_SHELL_FRONT) / 2,
);
addRoundedHole(shellFrame2D, WIN_U_C, WIN_Z_C, WIN_U_W, WIN_Z_W, WIN_R, 12);
mesh(tray, primary, buildCurvedSheet(shellFrame2D, 6.5, 0, 12));

// Recessed dark rubber seal lip tucked cleanly behind the window cutout perimeter (0.5mm inset)
const gasket2D = roundedRectShape(WIN_U_W + 4, WIN_Z_W + 4, WIN_R + 2, WIN_U_C, WIN_Z_C, 12);
addRoundedHole(gasket2D, WIN_U_C, WIN_Z_C, WIN_U_W - 10, WIN_Z_W - 10, WIN_R - 5, 12);
mesh(tray, black, buildCurvedSheet(gasket2D, 2.2, 4.4, 12));

// 4mm-thick single-piece 3D curved laminated acoustic glass (P04_Window_Glass)
// Sits flush with the outer R=40 shell contour with a crisp 1.4mm perimeter reveal gap.
const glass2D = roundedRectShape(WIN_U_W - 2.8, WIN_Z_W - 2.8, WIN_R - 1.4, WIN_U_C, WIN_Z_C, 12);
mesh(left, glass, buildCurvedSheet(glass2D, 4.0, 0.2, 12), 0, 0, 0, I, 'X50_Glass');

// Subtle ceramic/painted inner frit border (9mm wide) bonded to the inner face of the glass
const frit2D = roundedRectShape(WIN_U_W - 3.2, WIN_Z_W - 3.2, WIN_R - 1.6, WIN_U_C, WIN_Z_C, 12);
addRoundedHole(frit2D, WIN_U_C, WIN_Z_C, WIN_U_W - 22, WIN_Z_W - 22, WIN_R - 10, 12);
mesh(left, primary, buildCurvedSheet(frit2D, 0.8, 4.25, 12));

// ============================================================================================
// 2. TOP-RIGHT SOLID SHOULDER & RECESSED TOP I/O WITH CIRCULAR MECHANICAL POWER BUTTON
// ============================================================================================
// Top-right R=40 curved shoulder swept seamlessly from Z_SHELL_BACK to Z_SHELL_FRONT
const trArc = arcPoints(hw - R_CORNER, Y_TOP - R_CORNER, R_CORNER, 0, PI / 2, 16);
mesh(lid, primary, buildSweptStrip(trArc, Z_SHELL_BACK, Z_SHELL_FRONT, 7.0));

// Flat top deck (x in [X_TOP_SEAM=22, hw-R_CORNER=87.5], y in [478, 485], z in [-244, +212])
// Constructed with real through-holes for all 5 I/O ports & circular power button!
const DECK_X0 = X_TOP_SEAM,
  DECK_X1 = hw - R_CORNER, // 87.5
  DECK_W = DECK_X1 - DECK_X0, // 65.5
  DECK_XC = (DECK_X0 + DECK_X1) / 2, // 54.75
  DECK_Z0 = Z_SHELL_BACK, // -244
  DECK_Z1 = Z_SHELL_FRONT, // +212
  DECK_D = DECK_Z1 - DECK_Z0, // 456
  DECK_ZC = (DECK_Z0 + DECK_Z1) / 2, // -16
  DECK_T = 7.0;

// In the 2D shape before rotating -90 deg around X:
// shapeX = localX (= worldX - DECK_XC), shapeY = localY -> after rotateX(-PI/2): worldZ = DECK_ZC - shapeY
// Let's map cleanly: worldX = DECK_XC + sx, worldZ = DECK_ZC - sy => sy = DECK_ZC - worldZ
const IO_X = 55; // centered nicely on the [22..87.5] top-right shoulder
const ioSX = IO_X - DECK_XC;
const ioSY = (wz) => DECK_ZC - wz;

const Z_PWR = 172,
  Z_USBA1 = 144,
  Z_USBA2 = 123,
  Z_USBC = 104,
  Z_AUDIO = 87;

const deckShape = roundedRectShape(DECK_W, DECK_D, 0, 0, 0);
// Punch real recessed openings into the top deck:
addCircleHole(deckShape, ioSX, ioSY(Z_PWR), 8.8); // Circular power button opening
addRoundedHole(deckShape, ioSX, ioSY(Z_USBA1), 5.8, 13.8, 0.7, 12); // USB-A #1
addRoundedHole(deckShape, ioSX, ioSY(Z_USBA2), 5.8, 13.8, 0.7, 12); // USB-A #2
addRoundedHole(deckShape, ioSX, ioSY(Z_USBC), 3.3, 9.0, 1.55, 16); // USB-C pill
addCircleHole(deckShape, ioSX, ioSY(Z_AUDIO), 2.8); // 3.5mm audio jack

const deckGeo = extrudePlate(deckShape, DECK_T, 0, 16);
deckGeo.rotateX(-PI / 2);
mesh(lid, primary, deckGeo, DECK_XC, Y_TOP - DECK_T / 2, DECK_ZC);

// Subtle longitudinal reveal accent ribs framing the top I/O shoulder (cleanly recessed 0.3mm)
for (const rx of [X_TOP_SEAM + 0.6, hw - R_CORNER - 0.6]) {
  box(lid, secondary, rx, Y_TOP - 3.6, DECK_ZC, 1.2, 6.8, DECK_D - 4, 0.3, 2);
}

// --- Multi-layer Recessed Top I/O Hardware (ZERO Z-fighting, real depth & metal bezels) ------
// 2a. Circular Mechanical Power Button (Z_PWR = 172)
// Dark recessed housing well below the circular deck opening
mesh(
  lid,
  black,
  new T.CylinderGeometry(8.75, 8.75, 6.4, 36),
  IO_X,
  Y_TOP - 3.7,
  Z_PWR,
);
// Subtle illuminated LED halo ring recessed neatly around the circular keycap
const haloGeo = new T.TorusGeometry(7.9, 0.42, 12, 48);
haloGeo.rotateX(PI / 2);
mesh(lid, led, haloGeo, IO_X, Y_TOP - 0.85, Z_PWR, I, 'case_power_led_ring');
// Chamfered circular tactile power keycap (body color, cleanly recessed 0.25mm below deck = 484.75)
mesh(
  lid,
  primary,
  new T.CylinderGeometry(6.85, 7.25, 4.2, 36),
  IO_X,
  Y_TOP - 2.35,
  Z_PWR,
  I,
  'case_power_button',
);
// Crisp recessed brushed-metal center accent ring on the circular button top (no coplanar overlap, stays <= 485.0)
const capRingGeo = new T.TorusGeometry(3.4, 0.16, 8, 28);
capRingGeo.rotateX(PI / 2);
mesh(lid, metal, capRingGeo, IO_X, Y_TOP - 0.24, Z_PWR);

// 2b. Two Recessed USB Type-A Ports (Z_USBA1 = 144, Z_USBA2 = 123)
function buildRecessedUsbA(wz) {
  // Metallic outer sleeve frame (hollow extruded rectangle seated 0.2mm below deck top = 484.8)
  const sleeve = roundedRectShape(5.75, 13.75, 0.65, 0, 0, 6);
  addRoundedHole(sleeve, 0, 0, 4.65, 12.65, 0.4, 6);
  const sleeveGeo = extrudePlate(sleeve, 6.2, 0.12, 6);
  sleeveGeo.rotateX(-PI / 2);
  mesh(lid, metal, sleeveGeo, IO_X, Y_TOP - 3.3, wz);
  // Deep dark recessed floor/pocket inside the port
  box(lid, black, IO_X, Y_TOP - 6.3, wz, 5.2, 0.8, 13.2);
  // Offset internal USB-A contact tongue visible down inside the cavity (top at Y_TOP - 1.5)
  box(lid, metal, IO_X + 1.15, Y_TOP - 3.7, wz, 1.35, 4.4, 11.2, 0.2, 1);
}
buildRecessedUsbA(Z_USBA1);
buildRecessedUsbA(Z_USBA2);

// 2c. Recessed USB Type-C Port (Z_USBC = 104)
{
  const sleeve = roundedRectShape(3.25, 8.95, 1.5, 0, 0, 10);
  addRoundedHole(sleeve, 0, 0, 2.35, 8.05, 1.1, 10);
  const sleeveGeo = extrudePlate(sleeve, 5.6, 0.1, 10);
  sleeveGeo.rotateX(-PI / 2);
  mesh(lid, metal, sleeveGeo, IO_X, Y_TOP - 3.0, Z_USBC);
  // Deep dark interior cavity
  box(lid, black, IO_X, Y_TOP - 5.7, Z_USBC, 2.6, 0.8, 8.2);
  // Thin centered USB-C wafer tongue recessed inside the port (top at Y_TOP - 1.6)
  box(lid, metal, IO_X, Y_TOP - 3.6, Z_USBC, 0.65, 4.0, 6.2, 0.15, 1);
}

// 2d. Recessed 3.5mm Audio Combo Jack (Z_AUDIO = 87)
{
  const ringShape = new T.Shape();
  ringShape.absarc(0, 0, 2.75, 0, 2 * PI, false);
  addCircleHole(ringShape, 0, 0, 1.85);
  const ringGeo = extrudePlate(ringShape, 5.6, 0.12, 16);
  ringGeo.rotateX(-PI / 2);
  mesh(lid, metal, ringGeo, IO_X, Y_TOP - 3.0, Z_AUDIO);
  // Deep dark circular bore
  mesh(lid, black, new T.CylinderGeometry(1.82, 1.82, 5.8, 20), IO_X, Y_TOP - 3.8, Z_AUDIO);
}

// ============================================================================================
// 3. FRONT WRAP-AROUND PERFORATED DOME & SEAMLESS FRONT COLLAR (P01_Front)
// ============================================================================================
// Full closed R=40 rounded outer collar ring connecting the shell to the front dome smoothly
const fullOuterProfile = [
  ...arcPoints(hw - R_CORNER, Y_BOT + R_CORNER, R_CORNER, -PI / 2, 0, 16, true),
  ...arcPoints(hw - R_CORNER, Y_TOP - R_CORNER, R_CORNER, 0, PI / 2, 16, true),
  ...arcPoints(-hw + R_CORNER, Y_TOP - R_CORNER, R_CORNER, PI / 2, PI, 16, true),
  ...arcPoints(-hw + R_CORNER, Y_BOT + R_CORNER, R_CORNER, PI, 1.5 * PI, 16, true),
];
// Smooth solid border collar right behind the perforated front dome (0.4mm crisp seam from main shell, exact flush join to dome at Z_FRONT_DOME)
mesh(front, primary, buildSweptStrip(fullOuterProfile, Z_FRONT_COLLAR_0, Z_FRONT_DOME, 11.0, true));

// High-resolution front perforated wrap-around skin (skinDepth = 80 = 2*R_CORNER -> pure dome starting cleanly at Z_FRONT_DOME = 215)
const skinDepth = (Z_FRONT - Z_FRONT_DOME) * 2; // 80mm -> front face at 215 + 40 = 255.0 EXACTLY
const skin = new RoundedBoxGeometry(W, BODY_H, skinDepth, 10, R_CORNER);
const { position: sp, uv: suv, normal: sn } = skin.attributes;
const skinIndices = [];
for (let i = 0; i < sp.count; i++) {
  const px = sp.getX(i),
    py = sp.getY(i),
    pz = sp.getZ(i);
  if (i % 3 === 0 && Math.min(pz, sp.getZ(i + 1), sp.getZ(i + 2)) >= -0.01) {
    skinIndices.push(i, i + 1, i + 2);
  }
  suv.setXY(
    i,
    (px + Math.sign(px) * Math.max(0, skinDepth / 2 - pz) * Math.abs(sn.getX(i))) / 16,
    (py + Math.sign(py) * Math.max(0, skinDepth / 2 - pz) * Math.abs(sn.getY(i))) / 16,
  );
}
skin.setIndex(skinIndices);
mesh(front, perf, mergeVertices(skin.toNonIndexed(), 1e-3), 0, BODY_YC, Z_FRONT_DOME);

// Recessed inner front fan mounting rails (strictly inside the R=40 shell, never poking through)
const frontMountShape = roundedRectShape(W - 22, BODY_H - 22, R_CORNER - 11, 0, 0, 12);
addRoundedHole(frontMountShape, 0, 0, 148, 376, 14, 10);
mesh(front, secondary, extrudePlate(frontMountShape, 4.0, 0, 12), 0, BODY_YC, 202);
for (const fx of [-66, 66]) {
  box(front, secondary, fx, BODY_YC, 200, 6, 384, 3.5, 1, 2);
}

// ============================================================================================
// 4. RIGHT SIDE PANEL (P05_SidePanel_Right) — Flush Recessed Mesh Intake
// ============================================================================================
const rightFlatH = Y_TOP - R_CORNER - (Y_BOT + R_CORNER); // 377
const rightFlatD = Z_SHELL_FRONT - Z_SHELL_BACK; // 456
const rightShape = roundedRectShape(rightFlatD, rightFlatH, 0, 0, 0, 24);
// Side 3x120mm intake cutout on the forward half of the right panel
addRoundedHole(rightShape, -12, 0, 386, 326, 20, 24);
const rightGeo = extrudePlate(rightShape, 6.0, 0, 24);
rightGeo.rotateY(PI / 2);
mesh(right, primary, rightGeo, hw - 3.0, BODY_YC, (Z_SHELL_BACK + Z_SHELL_FRONT) / 2);
// Perforated mesh seated cleanly INSIDE the right panel thickness (x = hw - 3.5 = 124.0)
screen(right, hw - 3.5, BODY_YC, (Z_SHELL_BACK + Z_SHELL_FRONT) / 2 + 12, 392, 332, [0, s, 0, s]);

// ============================================================================================
// 5. BOTTOM SHELL (P03_Base) & FINISH-SWITCHED FEET (Loop + Round)
// ============================================================================================
// Continuous curved bottom shell: BL arc -> bottom flat -> BR arc
const bottomArcPts = [
  ...arcPoints(-hw + R_CORNER, Y_BOT + R_CORNER, R_CORNER, PI, 1.5 * PI, 16, true),
  ...arcPoints(hw - R_CORNER, Y_BOT + R_CORNER, R_CORNER, -PI / 2, 0, 16, true),
];
mesh(floor, primary, buildSweptStrip(bottomArcPts, Z_SHELL_BACK, Z_SHELL_FRONT, 7.0));

// Recessed bottom intake floor deck with perforated mesh seated cleanly inside the floor
const baseDeckShape = roundedRectShape(W - 2 * R_CORNER + 2, Z_SHELL_FRONT - Z_SHELL_BACK - 16, 8, 0, 0, 16);
addRoundedHole(baseDeckShape, 0, 0, 144, 366, 12, 16);
const baseDeckGeo = extrudePlate(baseDeckShape, 5.0, 0, 12);
baseDeckGeo.rotateX(-PI / 2);
mesh(floor, secondary, baseDeckGeo, 0, Y_BOT + 12, (Z_SHELL_BACK + Z_SHELL_FRONT) / 2);
screen(floor, 0, Y_BOT + 10.5, (Z_SHELL_BACK + Z_SHELL_FRONT) / 2, 152, 374, X);

// Feet (Snow White / Pitch Black / Wild Cherry use loop feet; Milk / Orange finishes use round ball feet)
const loop = mat('SFF_X50_Foot_Loop', '#f2f2f1', 0.18, 0.46);
const ball = mat('SFF_X50_Foot_Round', '#f2f2f1', 0.18, 0.46);
Object.assign(ball, { transparent: true, opacity: 0, depthWrite: false });
for (const sign of [-1, 1]) {
  const path = new T.CatmullRomCurve3(
    [
      [-90, 34, 152],
      [-94, 20, 178],
      [-88, 9, 202],
      [-65, 7, 206],
      [65, 7, 206],
      [88, 9, 202],
      [94, 20, 178],
      [90, 34, 152],
    ].map(([x, y, z]) => new T.Vector3(x, Math.max(y, 7), sign * z)),
    false,
    'centripetal',
  );
  mesh(floor, loop, new T.TubeGeometry(path, 40, 6, 12));
  box(floor, loop, 0, 2, sign * 206, 146, 4, 10, 1.5, 2);
  for (const x of [-84, 84]) {
    mesh(floor, ball, new T.SphereGeometry(21, 20, 14), x, 21, sign * 172);
  }
}

// ============================================================================================
// 6. UNIFIED REAR BULKHEAD, STAMPED LOUVERS & PCIe BAY (P07_Rear)
// ============================================================================================
// Seamless rear shell collar matching the exact R=40 cross-section (0.4mm crisp seam from main shell, ZERO overlap!)
mesh(rear, primary, buildSweptStrip(fullOuterProfile, Z_REAR, Z_REAR_SEAM, 8.0, true));

// Single unified rear bulkhead plate recessed slightly inside the rear collar (z in [-253.5, -246.5])
const rearShape = roundedRectShape(W - 4, BODY_H - 4, R_CORNER - 2, 0, 0, 28);
// Cutout coordinates are relative to center (0, BODY_YC = 256.5):
// 1) Top PSU AC inlet opening (PSU socket at [-16, 435])
addRoundedHole(rearShape, -16, 435 - BODY_YC, 150, 86, 5, 16);
// 2) Rear 120mm fan exhaust opening (fan socket at [-46, 302])
addRoundedHole(rearShape, -46, 302 - BODY_YC, 118, 118, 12, 20);
// 3) Motherboard rear I/O shield opening
addRoundedHole(rearShape, 38, 302 - BODY_YC, 46, 158, 3, 12);
// 4) 7-slot PCIe expansion bay (y in [78..224] -> yc = 151)
addRoundedHole(rearShape, -12, 151 - BODY_YC, 134, 144, 4, 12);
// 5) Right vertical exhaust louver column
addRoundedHole(rearShape, 86, 224 - BODY_YC, 28, 284, 8, 16);

mesh(rear, primary, extrudePlate(rearShape, 7.0, 0, 16), 0, BODY_YC, Z_REAR + 5.0);

// Signature HYTE X50 stamped horizontal angled louver blades — recessed cleanly INSIDE rear face!
// (a) Rear 120mm fan louver array (z = -251.5, strictly inside Z_REAR = -255)
for (let i = 0; i < 11; i++) {
  const ly = 249 + i * 10.6;
  const blade = new T.BoxGeometry(116, 4.2, 1.4);
  blade.rotateX(0.42);
  mesh(rear, primary, blade, -46, ly, Z_REAR + 4.2);
}
// Recessed rear fan mesh backing seated strictly inside (z = -247.8, NEVER poking out!)
screen(rear, -46, 302, Z_REAR + 7.2, 122, 122);

// (b) Right vertical louver strip
for (let i = 0; i < 24; i++) {
  const ly = 90 + i * 11.6;
  const blade = new T.BoxGeometry(26, 4.0, 1.3);
  blade.rotateX(0.42);
  mesh(rear, primary, blade, 86, ly, Z_REAR + 4.2);
}
screen(rear, 86, 224, Z_REAR + 7.2, 30, 286);

// (c) 7 PCIe expansion covers with recessed vents & metallic thumbscrews
for (let i = 0; i < 7; i++) {
  const py = 91 + i * 20;
  box(rear, primary, -12, py, Z_REAR + 5.2, 132, 17.5, 2.8, 0.8, 2);
  for (let j = 0; j < 3; j++) {
    box(rear, black, -15, py + 4 * j - 4, Z_REAR + 3.7, 88, 1.5, 0.6);
  }
  mesh(rear, metal, new T.CylinderGeometry(3.4, 3.4, 3.6, 18), -71, py, Z_REAR + 3.2, X);
}

// ============================================================================================
// 7. INTERNAL MOTHERBOARD TRAY & CURVED TOP PSU SHROUD (C05_ATX_Tray, S01_PSU)
// ============================================================================================
// ATX motherboard tray with CPU cooler backplate cutout & clean cable routing grommets
const trayShape = roundedRectShape(264, 326, 10, 0, 0, 10);
addRoundedHole(trayShape, 0, 12, 144, 118, 12, 10);
const trayGeo = extrudePlate(trayShape, 4.0, 0, 10);
trayGeo.rotateY(PI / 2);
mesh(tray, secondary, trayGeo, 76, 224, -120);

// Forward side-fan radiator bracket wall (matches Photo 2 Left interior right-side mesh!)
const sideFanWall = roundedRectShape(176, 376, 10, 0, 0, 10);
for (let i = 0; i < 3; i++) {
  addRoundedHole(sideFanWall, 0, -122 + i * 122, 114, 114, 16, 10);
}
const sideFanGeo = extrudePlate(sideFanWall, 4.0, 0, 10);
sideFanGeo.rotateY(PI / 2);
mesh(tray, secondary, sideFanGeo, 74, 254, 104);

// Curved top PSU shroud (S01_PSU) — matches the iconic rounded pink shroud belly in Photo 2 Left!
const shroudArc = [
  { x: -102, y: 478, nx: -1, ny: 0 },
  ...arcPoints(-76, 414, 26, PI, 1.5 * PI, 20, true),
  { x: 74, y: 388, nx: 0, ny: -1 },
];
mesh(psu, primary, buildSweptStrip(shroudArc, Z_SHELL_BACK, -12, 5.0));
// Front cap of top PSU shroud (rounded bottom-left profile matching the shroud!)
const shroudCap = new T.Shape();
shroudCap.moveTo(-102, 478);
shroudCap.lineTo(74, 478);
shroudCap.lineTo(74, 388);
shroudCap.lineTo(-76, 388);
shroudCap.absarc(-76, 414, 26, 1.5 * PI, PI, true);
shroudCap.closePath();
mesh(psu, primary, extrudePlate(shroudCap, 5.0, 0, 14), 0, 0, -14.5);
// Bottom PSU intake vent screen
screen(psu, -14, 391, -128, 134, 198, X);

// ============================================================================================
// EXPORT, NORMALIZE & VERIFY DATUM CONTRACT
// ============================================================================================
const raw = await new GLTFExporter().parseAsync(scene, { binary: true, trs: true });
const bytes = texture(Buffer.from(raw), tiles);
const data = normalizeGlbBuffer(bytes, {
  mountInterface: c.mountInterface,
  sockets,
  mateExtras: { category: 'case' },
});
const loaded = (await loadGlb(data, true)).scene;
const bb = bounds(loaded);
let tris = 0;
loaded.traverse((o) => {
  if (o.isMesh) tris += (o.geometry.index ?? o.geometry.attributes.position).count / 3;
});
console.log(c.name, bb, tris, data.length);
assert.deepEqual(bb.min, [-W / 2, 0, -D / 2]);
assert.deepEqual(bb.size, [W, H, D]);
assert.equal(bb.min[1], 0);
assert(tris <= 500000 && data.length <= 5 * 1024 * 1024);
for (const pose of [...sockets, { name: 'mate_primary', translation: [0, 0, 0], rotation: I }]) {
  const node = loaded.getObjectByName(pose.name);
  assert.equal(node.userData.assetSpecVersion, '2.0');
  assert.equal(node.userData.mountInterface, pose.extras?.mountInterface ?? c.mountInterface);
  assert(node.position.distanceTo(new T.Vector3(...pose.translation)) < 1e-6);
  assert(
    node.quaternion
      .clone()
      .normalize()
      .angleTo(new T.Quaternion(...pose.rotation)) < 1e-5,
  );
}
await writeFile(new URL('../../public' + c.glbUrl, import.meta.url), data);

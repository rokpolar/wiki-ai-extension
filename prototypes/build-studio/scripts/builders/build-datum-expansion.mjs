// node scripts/builders/build-datum-expansion.mjs [stem ...]
// Geometry is authored in glTF axes, in millimeters. Meshes are exported in meters.
import { itxPosts } from '../lib/rear-panel.mjs';
import assert from 'node:assert/strict';
import { stat, writeFile } from 'node:fs/promises';
import * as T from 'three';
import { RoundedBoxGeometry } from 'three/addons/geometries/RoundedBoxGeometry.js';
import { mergeGeometries, mergeVertices } from 'three/addons/utils/BufferGeometryUtils.js';
import { GLTFExporter } from 'three/addons/exporters/GLTFExporter.js';
import { normalizeGlbBuffer, parseGlb } from '../lib/datum-lib.mjs';
import { GlbEditor, ready } from '../lib/datum-geometry.mjs';

globalThis.FileReader ??= class {
  async readAsArrayBuffer(blob) {
    this.result = await blob.arrayBuffer();
    this.onloadend();
  }
};

const { PI, sin, cos } = Math;
const v = (p) => new T.Vector3(...p);
const rx = (angle) => new T.Quaternion().setFromAxisAngle(v([1, 0, 0]), angle);
const ry = (angle) => new T.Quaternion().setFromAxisAngle(v([0, 1, 0]), angle);
const rz = (angle) => new T.Quaternion().setFromAxisAngle(v([0, 0, 1]), angle);
const frame = (x, y, z) => new T.Quaternion().setFromRotationMatrix(new T.Matrix4().makeBasis(v(x), v(y), v(z)));
const materials = {};
function material(key, name, color, metalness, roughness) {
  materials[key] = new T.MeshStandardMaterial({ name: 'SFF_' + name, color, metalness, roughness });
}
material('silver', 'Case_Primary', 0xb7bcc2, .72, .36);
material('mesh', 'Perf_Mesh', 0xa5aab1, .68, .39);
material('steel', 'Steel_Powder_Satin', 0x92999e, .78, .37);
material('coal', 'Alu_Anodized_Black', 0x33363b, .66, .39);
material('fin', 'Heatsink_Fin_Black_Nickel', 0x373939, .73, .33);
material('rawfin', 'Heatsink_Fin_Aluminum', 0x777d82, .78, .41);
material('copper', 'Copper_Pipe', 0xb77c53, .82, .32);
material('gold', 'Alu_Anodized_Gold', 0xb7a270, .74, .36);
material('plastic', 'Plastic_Matte_Frame', 0x303136, .08, .53);
material('graphite', 'Plastic_Matte_LCP_Graphite', 0x55565c, .1, .49);
material('blade', 'Plastic_Matte_Rotor', 0x404147, .09, .44);
material('rubber', 'Case_Fixed_Rubber', 0x252427, .02, .84);
material('beige', 'Plastic_Matte_Beige_Frame', 0xd8bc97, .04, .54);
material('brown', 'Plastic_Matte_Brown_Rotor', 0x754632, .05, .48);
material('pad', 'Case_Fixed_Brown_Rubber', 0x503025, .02, .82);
material('pcb', 'PCB_Matte_Dark_Laminate', 0x272e2d, .16, .73);
material('chip', 'Plastic_Matte_IC_Package', 0x242629, .09, .7);
material('white', 'Case_Fixed_Legend', 0xd8dadb, .05, .63);
material('blue', 'Plastic_Matte_USB_Insert', 0x547caa, .08, .55);
material('led', 'LED_Fixed_Power_Indicator', 0xa8cee1, .16, .36);

let scene;
let batches;
function group(name, parent = scene, center = [0, 0, 0], rotation, extras) {
  const item = new T.Group();
  item.name = name;
  item.position.copy(v(center).multiplyScalar(.001));
  if (rotation) item.quaternion.copy(rotation);
  if (extras) item.userData = extras;
  parent.add(item);
  return item;
}

function add(parent, finish, geometry, center = [0, 0, 0], rotation) {
  geometry.clearGroups();
  geometry.deleteAttribute('uv');
  if (rotation) geometry.applyQuaternion(rotation);
  geometry.translate(...center);
  if (!geometry.index) geometry = mergeVertices(geometry, 1e-5);
  if (!batches.has(parent)) batches.set(parent, new Map());
  const finishes = batches.get(parent);
  if (!finishes.has(finish)) finishes.set(finish, []);
  finishes.get(finish).push(geometry);
}

function box(parent, finish, center, size, bevel = 0, rotation) {
  const geometry = bevel ? new RoundedBoxGeometry(...size, 1, bevel) : new T.BoxGeometry(...size);
  add(parent, finish, geometry, center, rotation);
}

function disk(parent, finish, center, radius, height, rotation, segments = 24, topRadius = radius) {
  add(parent, finish, new T.CylinderGeometry(topRadius, radius, height, segments), center, rotation);
}

function rect(shape, width, height, x = 0, y = 0) {
  shape.moveTo(x - width / 2, y - height / 2);
  shape.lineTo(x + width / 2, y - height / 2);
  shape.lineTo(x + width / 2, y + height / 2);
  shape.lineTo(x - width / 2, y + height / 2);
  shape.closePath();
  return shape;
}

function hole(shape, x, y, radius) {
  const path = new T.Path();
  path.absarc(x, y, radius, 0, PI * 2, true);
  shape.holes.push(path);
}

function plate(parent, finish, shape, center, depth, rotation, segments = 8) {
  const geometry = new T.ExtrudeGeometry(shape, { depth, bevelEnabled: false, curveSegments: segments });
  geometry.translate(0, 0, -depth / 2);
  add(parent, finish, geometry, center, rotation);
}

// Plane normal is +Z before the optional rotation.
function ring(parent, finish, center, inside, outside, thickness, rotation, segments = 18) {
  const shape = new T.Shape().absarc(0, 0, outside, 0, PI * 2, false);
  hole(shape, 0, 0, inside);
  plate(parent, finish, shape, center, thickness, rotation, segments);
}

function tube(parent, finish, path, radius, segments = 20, sides = 8) {
  const curve = new T.CatmullRomCurve3(path.map(v), false, 'centripetal');
  const geo = new T.TubeGeometry(curve, segments, radius, sides, false);
  add(parent, finish, geo);
  for (const end of [0, 1]) {
    const orient = new T.Quaternion().setFromUnitVectors(v([0, 1, 0]), curve.getTangentAt(end));
    disk(parent, finish, path[end ? path.length - 1 : 0], radius, .15, orient, sides);
  }
}

function screw(parent, center, rotation, radius = 2) {
  const axis = v([0, 1, 0]).applyQuaternion(rotation);
  disk(parent, 'steel', center, radius, .65, rotation, 12);
  const slot = v(center).addScaledVector(axis, .34).toArray();
  box(parent, 'chip', slot, [radius * 1.25, .06, .28], 0, rotation);
}

// Closed, swept and pitched blade surfaces. Each rotor is a mesh with a centered +Y spin axis.
function rotor(parent, name, center, diameter, height, count, finish, rotation, sweep = .65) {
  const root = group(name, parent, center, rotation);
  const radius = diameter / 2;
  disk(root, finish, [0, 0, 0], radius * .35, height, undefined, 40, radius * .32);
  for (let blade = 0; blade < count; blade++) {
    const positions = [];
    const edges = [];
    const stations = 10;
    for (let step = 0; step <= stations; step++) {
      const t = step / stations;
      const r = radius * (.31 + .685 * t);
      const angle = blade * PI * 2 / count + sweep * t ** 1.5;
      const chord = (.65 + .34 * sin(PI * t) - .37 * t ** 4) * PI * 2 / count;
      for (const [u, side] of [[0, -1], [1, -1], [0, 1], [1, 1]]) {
        const a = angle + chord * (u - .5);
        const y = height * ((.32 - .1 * t) * (.5 - u) + side * .07 + .07 * sin(PI * t));
        positions.push(r * cos(a), y, r * sin(a));
      }
      if (step) {
        const a = (step - 1) * 4;
        const b = step * 4;
        edges.push(a, b, a+1, a+1, b, b+1, a+2, a+3, b+2, a+3, b+3, b+2,
          a, a+2, b, a+2, b+2, b, a+1, b+1, a+3, a+3, b+1, b+3);
      }
    }
    const tip = stations * 4;
    edges.push(0, 1, 2, 1, 3, 2, tip, tip+2, tip+1, tip+1, tip+2, tip+3);
    let volume = 0;
    for (let i = 0; i < edges.length; i += 3) {
      const a = new T.Vector3().fromArray(positions, edges[i] * 3);
      const b = new T.Vector3().fromArray(positions, edges[i+1] * 3);
      const c = new T.Vector3().fromArray(positions, edges[i+2] * 3);
      volume += a.dot(b.cross(c));
    }
    if (volume < 0) {
      for (let i = 0; i < edges.length; i += 3) [edges[i+1], edges[i+2]] = [edges[i+2], edges[i+1]];
    }
    // Keep the pitch surfaces smooth while retaining hard edges at the blade walls and tips.
    const vertices = [];
    const bySurface = Array.from({ length: 6 }, () => new Map());
    const index = edges.map((original, i) => {
      const surface = i < stations * 24 ? Math.floor((i % 24) / 6) : 4 + Math.floor((i - stations * 24) / 6);
      const remap = bySurface[surface];
      if (!remap.has(original)) {
        remap.set(original, vertices.length / 3);
        vertices.push(...positions.slice(original * 3, original * 3 + 3));
      }
      return remap.get(original);
    });
    const geo = new T.BufferGeometry();
    geo.setAttribute('position', new T.Float32BufferAttribute(vertices, 3));
    geo.setIndex(index);
    geo.computeVertexNormals();
    add(root, finish, geo);
  }
  return root;
}

function fan(parent, { size, depth, center = [0, 0, 0], blades = 7, beige = false, thick = false, sweep, rotation }) {
  const root = group('Fan housing', parent, center, rotation);
  const housing = beige ? 'beige' : 'plastic';
  const pad = beige ? 'pad' : 'rubber';
  const r = size / 2;
  const bore = r - 4;
  const pitch = size === 120 ? 52.5 : size === 140 ? 62.25 : 41.25;
  const skin = thick ? 3 : 2;
  const face = rect(new T.Shape(), size, size);
  hole(face, 0, 0, bore);
  for (const x of [-pitch, pitch]) for (const z of [-pitch, pitch]) hole(face, x, z, 2.25);
  for (const y of [skin / 2 + .24, depth - skin / 2 - .24]) {
    plate(root, housing, face, [0, y, 0], skin, rx(-PI / 2), 24);
    for (const x of [-pitch, pitch]) for (const z of [-pitch, pitch]) {
      ring(root, pad, [x, y < depth / 2 ? .45 : depth - .45, z], 2.25, size === 92 ? 3.8 : 5.2, .9, rx(-PI / 2));
    }
  }
  ring(root, housing, [0, depth / 2, 0], bore, bore + 1.65, depth - 2 * skin, rx(-PI / 2), 30);
  for (const x of [-pitch, pitch]) for (const z of [-pitch, pitch]) {
    ring(root, housing, [x, depth / 2, z], 2.25, 4.25, depth - skin, rx(-PI / 2));
  }
  for (let i = 0; i < 4; i++) {
    const a = PI * (i / 2 + .23);
    const d = bore * .57;
    box(root, housing, [d * cos(a), depth - 1.15, d * sin(a)], [bore * .95, 2.3, size * .041], .6, ry(-a));
  }
  disk(root, housing, [0, depth - 1.2, 0], bore * .36, 2.4);
  disk(root, beige ? 'brown' : 'steel', [0, depth - .15, 0], bore * .29, .3);
  if (thick) {
    box(root, 'chip', [r - 2, depth - 7, 0], [3, 8, 20], .6);
    box(root, 'steel', [r - .4, depth - 7, -5], [.8, 4, 3], .3);
  }
  rotor(root, 'fan_rotor_1', [0, depth * .45, 0], (bore - 1) * 2, depth * .67, blades,
    beige ? 'brown' : thick ? 'graphite' : 'blade', undefined, sweep);
}

function cooler({ tall }) {
  const w = tall ? 95 : 92;
  const d = tall ? 94.5 : 92;
  const h = tall ? 53 : 37;
  const fanHeight = tall ? 15 : 14;
  const top = h - fanHeight;
  const base = group('AM5 coldplate and mounting ears');
  box(base, 'steel', [0, 1.25, 0], [41, 2.5, 40], .4);
  box(base, 'fin', [0, 4.5, 0], [49, 4, 46], .8);
  const ear = rect(new T.Shape(), 17, 17);
  hole(ear, 0, 0, 2.5);
  for (const x of [-27, 27]) for (const z of [-37.5, 37.5]) {
    plate(base, 'fin', ear, [x, 2.6, z], 2, rx(-PI / 2));
    box(base, 'fin', [x * .72, 2.6, z * .69], [14, 2, 21], .4, ry(x * z > 0 ? .54 : -.54));
  }
  const stack = group('Black nickel fin pack');
  const count = tall ? 49 : 45;
  for (let i = 0; i < count; i++) {
    const x = -w / 2 + .22 + i * (w - .44) / (count - 1);
    const edge = Math.abs(x) > w * .42;
    const bottom = edge ? top * .43 : 6;
    box(stack, 'fin', [x, (top + bottom) / 2, 0], [.44, top - bottom, d - 12], .14);
  }
  for (const z of [-d / 2 + 2, d / 2 - 2]) {
    box(stack, 'coal', [0, top - 2.1, z], [w - 2, 4.2, 4], .65);
    for (const x of [-39, 39]) screw(stack, [x, top - .5, z], new T.Quaternion(), 1.65);
  }
  const pipes = group(tall ? 'Four heatpipes' : 'Two heatpipes');
  for (const x of tall ? [-16.5, -5.5, 5.5, 16.5] : [-10, 10]) {
    const end = x * 1.65;
    const pipeMaterial = tall ? 'fin' : 'copper';
    tube(pipes, pipeMaterial, [[end, top-5, -d/2+7], [end, 9, -d/2+5],
      [x, 5.5, -23], [x, 5.5, 0], [x, 5.5, 23], [end, 9, d/2-5], [end, top-5, d/2-7]], 2.2, 32, 10);
  }
  fan(scene, { size: 92, depth: fanHeight, center: [0, h, 0], rotation: rx(PI), blades: tall ? 9 : 7 });
}

function marker(name, position, rotation, extras) {
  return { name, translation: position.map((value) => value * .001), rotation: rotation?.toArray(), extras };
}
function socket(name, id, position, rotation, extras = {}) {
  return marker('socket_' + name, position, rotation, { mountInterface: id, ...extras });
}
function port(name, position, rotation, id) {
  return marker('port_' + name, position, rotation, { mountInterface: id, assetSpecVersion: '2.0' });
}

// Physical perforations on both surfaces, with visible hole walls.
function perforated(parent, center, width, height, rotation) {
  const cells = 4;
  const sides = 8;
  const columns = Math.round(width / (8.1 * cells));
  const rows = Math.round(height / (8.1 * cells));
  const tileWidth = width / columns;
  const tileHeight = height / rows;
  const dx = tileWidth / cells;
  const dy = tileHeight / cells;
  const z = .55;
  const vertices = [];
  const indices = [];
  for (let j = 0; j < cells; j++) for (let i = 0; i < cells; i++) {
    const x = (i + .5) * dx - tileWidth / 2;
    const y = (j + .5) * dy - tileHeight / 2;
    const start = vertices.length / 3;
    for (let k = 0; k < sides; k++) {
      const a = k * 2 * PI / sides;
      const cx = cos(a);
      const cy = sin(a);
      const scale = .5 / Math.max(Math.abs(cx), Math.abs(cy));
      const radius = Math.min(dx, dy) * .345;
      vertices.push(x + cx * dx * scale, y + cy * dy * scale, z,
        x + cx * radius, y + cy * radius, z,
        x + cx * dx * scale, y + cy * dy * scale, -z,
        x + cx * radius, y + cy * radius, -z);
      const p = start + k * 4;
      const n = start + ((k + 1) % sides) * 4;
      indices.push(p, n, p+1, p+1, n, n+1, p+2, p+3, n+2, p+3, n+3, n+2,
        p+1, n+1, p+3, p+3, n+1, n+3);
    }
  }
  const geometry = new T.BufferGeometry();
  geometry.setAttribute('position', new T.Float32BufferAttribute(vertices, 3));
  geometry.setIndex(indices);
  geometry.computeVertexNormals();
  geometry.scale(.001, .001, .001);
  const panel = group('Perforated field', parent, center, rotation);
  for (let j = 0; j < rows; j++) for (let i = 0; i < columns; i++) {
    const mesh = new T.Mesh(geometry, materials.mesh);
    mesh.name = parent.name + '_vent_' + i + '_' + j;
    mesh.position.set(((i + .5) * tileWidth - width / 2) * .001, ((j + .5) * tileHeight - height / 2) * .001, 0);
    panel.add(mesh);
  }
}

function casePart(part, label, travel) {
  return group('S' + String(part).padStart(2, '0') + '_' + label.replaceAll(' ', '_'), scene,
    undefined, undefined, { part, label, travel: [travel[0], -travel[2], travel[1]] });
}

function danCase() {
  const front = casePart(1, 'Anodized front panel', [0, 0, 66]);
  box(front, 'silver', [0, 123, 161.7], [140, 239, 2.6], .75);
  box(front, 'coal', [0, 124, 159.98], [135, 226, .8], .25);
  group('rgb_strip_interior', front, [0, 55, 159.58], ry(PI));
  const io = group('Front side I/O', front, [70.2, 156, 144], ry(PI / 2));
  box(io, 'coal', [0, 0, 0], [14, 52, .8], .65);
  for (const [y, w, h, finish] of [[-10, 5.7, 13, 'blue'], [-22, 4, 8, 'steel']]) {
    box(io, 'chip', [0, y, .43], [w + .6, h + .7, .5], .45);
    box(io, finish, [0, y, .7], [w * .44, h * .78, .24], .1);
  }
  const button = group('case_power_button', io, [0, 14, .405]);
  disk(button, 'coal', [0, 0, .27], 5.5, .55, rx(PI / 2));
  ring(button, 'led', [0, 0, .56], 4.55, 4.9, .14);

  const top = casePart(2, 'Top perforated lid', [0, 65, 0]);
  perforated(top, [0, 243.1, -1], 126, 303, rx(-PI / 2));
  for (const x of [-66.5, 66.5]) box(top, 'silver', [x, 242.7, -1], [7, 2.6, 322], .55);
  for (const z of [-157.75, 155.75]) box(top, 'silver', [0, 242.7, z], [126, 2.6, 10.5], .55);
  const bottom = casePart(3, 'Bottom pan and rubber feet', [0, -49, 0]);
  box(bottom, 'silver', [0, 5.7, -1], [140, 2.6, 322], .65);
  for (const x of [-54, 54]) for (const z of [-141, 141]) {
    box(bottom, 'rubber', [x, 2.2, z], [21, 4.4, 25], 1.6);
  }
  for (const x of [-69.25, 69.25]) {
    const sign = Math.sign(x);
    const side = casePart(sign < 0 ? 4 : 5, sign < 0 ? 'GPU side mesh' : 'Motherboard side mesh', [sign * 75, 0, 0]);
    perforated(side, [x, 123, -2], 302, 218, ry(sign * PI / 2));
    for (const y of [10.5, 235.5]) box(side, 'silver', [x, y, -2], [1.5, 7, 322], .4);
    for (const z of [-158, 154]) box(side, 'silver', [x, 123, z], [1.5, 218, 10], .4);
    for (const y of [14.8, 231.2]) for (const z of [-152, 148]) {
      screw(side, [x - sign * 1, y, z], rz(-sign * PI / 2), 1.55);
    }
  }

  const rear = casePart(6, 'Rear I/O and three-slot frame', [0, 0, -55]);
  const rearShape = rect(new T.Shape(), 136, 234);
  for (const [x, y, w, h] of [[32.04, -27, 46, 160], [-35, -22, 56, 150], [31, 82, 28, 20]]) {
    rearShape.holes.push(rect(new T.Path(), w, h, x, y));
  }
  plate(rear, 'silver', rearShape, [0, 123, -162], 2);
  for (const x of [-59, -39, -20, 5, 59]) screw(rear, [x, 186, -162.63], rx(-PI / 2), 1.6);
  box(rear, 'chip', [31, 205, -161], [27.5, 19, 2], .5);
  for (const x of [26, 31, 36]) box(rear, 'steel', [x, 205, -162.2], [1.3, 5, .45], .1);

  const spine = casePart(7, 'Internal spine and PCIe riser', [0, 0, 0]);
  for (const z of [-149, 147]) box(spine, 'coal', [0, 95, z], [5, 175, 12], .75);
  for (const y of [11, 181]) box(spine, 'coal', [0, y, 0], [5, 8, 304], .75);
  box(spine, 'coal', [0, 97, -66], [2, 169, 165], .5);
  const board = [10.4, 16, -156];
  for (const [y, z] of itxPosts(board, 1)) {
    const support = y > 177 || z < -143 ? 2.5 : 1;
    disk(spine, 'gold', [(board[0] + support) / 2, y, z], 2.7, board[0] - support, rz(-PI / 2), 12);
  }
  box(spine, 'pcb', [-8.1, 27, -73], [2.2, 22, 112], .6);
  box(spine, 'plastic', [-10.6, 32, -73], [5, 8, 101], .55);
  box(spine, 'gold', [-13.18, 32, -73], [.2, .8, 93]);
  box(spine, 'coal', [32, 184, 82], [56, 2, 138], .55);
  box(spine, 'coal', [2, 167, 82], [3, 32, 138], .5);

  const rad = casePart(8, '240 mm radiator bracket', [0, 34, 0]);
  for (const x of [-64, 64]) box(rad, 'coal', [x, 240, 0], [6, 2, 296], .5);
  for (const z of [-145, 145]) box(rad, 'coal', [0, 240, z], [122, 2, 6], .5);
  const tabs = rect(new T.Shape(), 12, 15);
  hole(tabs, 0, 0, 2);
  for (const x of [-52.5, 52.5]) for (const z of [-112.5, -7.5, 7.5, 112.5]) {
    plate(rad, 'coal', tabs, [x, 240, z], 1.6, rx(-PI / 2));
    box(rad, 'coal', [Math.sign(x) * 60, 240, z], [7, 1.6, 9]);
  }
  const radInfo = { followPartPrefix: 'S08', zone: 'top', sizes_mm: [120], max_thickness_mm: 30,
    default_dir: 'exhaust', rad_support_mm: 240, rad_max_stack_mm: 55 };
  return { sockets: [
    socket('mobo_itx', 'mobo.itx.v1', board, frame([0,0,1], [1,0,0], [0,1,0]),
      { exclusiveGroup: 'mobo_main', followPartPrefix: 'S07' }),
    socket('psu_sfx', 'psu.sfx.v1', [34, 183, 87], frame([0,0,1], [-1,0,0], [0,-1,0]),
      { exclusiveGroup: 'psu_main', followPartPrefix: 'S07' }),
    socket('gpu_pcie', 'gpu.pcie.v1', [-13.3, 32, -74], rz(-PI / 2),
      { exclusiveGroup: 'gpu_main', followPartPrefix: 'S07' }),
    socket('rad_top', 'rad.240.v1', [0, 239, 0], rz(PI), { followPartPrefix: 'S08' }),
    ...[-60, 60].map((z, i) => socket('fan_top_' + (i + 1), 'fan.120.v1', [0, 212.2, z], new T.Quaternion(), radInfo)),
  ] };
}

function connector(parent, finish, x, y, z, columns, pitch, height, rotation) {
  const root = group('Keyed power header', parent, [x, y, z], rotation);
  const width = pitch * 2 + 1.5;
  const depth = pitch * columns + 1.5;
  const face = rect(new T.Shape(), width, depth);
  for (const x of [-pitch / 2, pitch / 2]) for (let j = 0; j < columns; j++) {
    const z = (j - (columns - 1) / 2) * pitch;
    face.holes.push(rect(new T.Path(), pitch * .69, pitch * .69, x, z));
    box(root, 'gold', [x, -height * .4, -z], [.57, height * .65, .57], .07);
  }
  plate(root, finish, face, [0, -height / 2, 0], height, rx(-PI / 2));
  box(root, 'chip', [0, -height + .55, 0], [width, 1.1, depth], .15);
  box(root, finish, [width / 2 + .55, -height * .4, 0], [1.1, height * .55, pitch * 1.8], .25);
  return root;
}

function proArt() {
  const pcb = group('PCB and x16 edge connector');
  box(pcb, 'pcb', [-54, -.25, 61], [105, 1.6, 278], .4);
  for (const [z, len] of [[-46, 9], [7, 89]]) {
    box(pcb, 'pcb', [-1.25, -.25, z], [7.9, 1.55, len]);
    for (let i = 0; i < Math.floor(len / 1.3); i++) for (const y of [-1.04, .54]) {
      box(pcb, 'gold', [-.03, y, z - len / 2 + .72 + i * 1.3], [5.3, .045, .86]);
    }
  }
  const sink = group('Vapor chamber, heat pipes and fin field');
  for (let z = -76; z <= 202; z += 2.45) {
    box(sink, 'rawfin', [-55, -18, z], [101, 33, .48], .13);
  }
  for (const x of [-91, -71, -47, -23]) {
    tube(sink, 'steel', [[x, -5, -73], [x, -6, -51], [x, -11, -18], [x, -12, 144], [x, -8, 198]], 2.65, 20);
  }
  const shroud = group('Triple axial shroud');
  const face = rect(new T.Shape(), 109, 286);
  const centers = [-33, 62, 157];
  for (const z of centers) hole(face, 0, -(z - 62), 42.4);
  plate(shroud, 'coal', face, [-57, -44.4, 62], 2.2, rx(-PI / 2), 24);
  for (const x of [-110, -4]) {
    box(shroud, 'coal', [x, -23, 62], [3, 43, 286], 1.1);
    box(shroud, 'gold', [x, -43.75, 62], [2.8, 1.05, 278], .35);
  }
  for (const z of [-80, 204.5]) box(shroud, 'coal', [-57, -23, z], [106, 43, 3], 1);
  for (const [i, z] of centers.entries()) {
    ring(shroud, 'plastic', [-57, -43.9, z], 40.9, 43, 2.6, rx(-PI / 2), 30);
    rotor(shroud, 'fan_rotor_' + (i + 1), [-57, -40.1, z], 80, 8.6, 11, 'blade', rx(PI), .53);
    disk(shroud, 'coal', [-57, -34.6, z], 14.5, 3, undefined, 32);
  }

  const bracket = group('Dual-slot rear I/O bracket');
  const bracketFace = rect(new T.Shape(), 120, 39);
  for (let i = 0; i < 4; i++) bracketFace.holes.push(rect(new T.Path(), 14.4, 6.4, -42 + i * 20, 8));
  for (let i = 0; i < 8; i++) bracketFace.holes.push(rect(new T.Path(), 7.8, 2.2, -43 + i * 12, -7));
  plate(bracket, 'steel', bracketFace, [-57.3, -21, -86.6], 1.8);
  for (let i = 0; i < 4; i++) {
    const x = -99.3 + i * 20;
    box(bracket, 'chip', [x, -13, -83.7], [14.2, 6.1, 4.2], .45);
    box(bracket, 'gold', [x, -13.25, -86.15], [11.8, .74, .55], .12);
  }
  box(bracket, 'steel', [-115, -12, -81.7], [4.6, 23, 9], .4);

  const back = group('Vented backplate');
  const plateShape = rect(new T.Shape(), 108, 291.5);
  for (let i = 0; i < 12; i++) plateShape.holes.push(rect(new T.Path(), 60, 1.85, 0, -131 + i * 4.2));
  plate(back, 'coal', plateShape, [-56, 3.6, 66.75], 1.8, rx(-PI / 2));
  for (const x of [-101, -11]) for (const z of [-68, 30, 116, 201]) screw(back, [x, 4.13, z], new T.Quaternion(), 1.5);
  const powerFace = [-111.7, -8.5, 61];
  connector(scene, 'chip', ...powerFace, 6, 3.05, 7, rz(PI / 2));
  // Keyed four-contact sense row beside the twelve power contacts.
  for (let i = 0; i < 4; i++) box(scene, 'gold', [-111.45, -12.7, 58.6 + i * 1.6], [.45, .52, .55], .08);
  return { ports: [port('12v2x6', powerFace, ry(-PI / 2), 'power.12v2x6.v1')] };
}

function atxBracket() {
  const plateGroup = group('Anodized punched adapter plate');
  const face = rect(new T.Shape(), 150, 86);
  face.holes.push(rect(new T.Path(), 112, 52, 8, -6));
  const atx = [[-69,-36], [69,-36], [-69,36], [62,36]];
  const sfx = [[-50,-32.4], [66,-32.4], [-50,20.4], [66,20.4]];
  for (const [x, y] of [...atx, ...sfx]) hole(face, x, y, 1.9);
  plate(plateGroup, 'steel', face, [0, 0, 2], 4, undefined, 12);
  for (const y of [-42, 42]) box(plateGroup, 'coal', [0, y, .13], [147, .65, .26], .1);
  for (const x of [-73.8, 73.8]) box(plateGroup, 'coal', [x, 0, .13], [.65, 83, .26], .1);
  for (const y of [-33.1, 21.1]) box(plateGroup, 'coal', [8, y, .13], [111.5, .55, .26], .1);
  for (const x of [-49.1, 65.1]) box(plateGroup, 'coal', [x, -6, .13], [.55, 52, .26], .1);
  for (const y of [27, 30, 33]) {
    box(plateGroup, 'coal', [-25, y, .13], [36, .5, .26], .1);
    box(plateGroup, 'coal', [39, y, .13], [27, .5, .26], .1);
  }
  for (const [x, y] of atx) ring(plateGroup, 'steel', [x, y, .17], 1.9, 2.95, .32);
  for (const [x, y] of sfx) ring(plateGroup, 'steel', [x, y, 3.8], 1.9, 2.65, .32);
  return { sockets: [socket('psu_sfx', 'psu.sfx.v1', [8, -6, 4])] };
}

function riser() {
  const brace = group('Bent slotted expansion bracket');
  const base = rect(new T.Shape(), 66, 151);
  for (const x of [-23, 23]) for (const z of [-62, 62]) base.holes.push(rect(new T.Path(), 6, 10, x, z));
  plate(brace, 'coal', base, [0, 1.5, 4], 3, rx(-PI / 2));
  const upright = rect(new T.Shape(), 58, 120);
  for (const x of [-18, 0, 18]) upright.holes.push(rect(new T.Path(), 12, 92, x, -2));
  plate(brace, 'coal', upright, [0, 60, -70], 3);
  box(brace, 'steel', [0, 118.5, -63], [58, 3, 14], .8);
  for (const x of [-19, 0, 19]) screw(brace, [x, 120.3, -62], new T.Quaternion(), 2.2);
  const z = 14.5;
  box(brace, 'pcb', [-9, 5.8, z], [21, 1.8, 109], .35);
  const slot = group('PCIe x16 receptacle', brace, [-9, 12, z], ry(PI / 2));
  slotBody(slot, 100);
  const cable = group('Shielded riser conductors');
  for (let i = 0; i < 22; i++) {
    const offset = (i - 10.5) * 1.1;
    tube(cable, i === 0 || i === 21 ? 'graphite' : 'rubber',
      [[0, 7, -24 + offset], [20, 7, -24 + offset], [35, 7.5, -14 + offset],
        [44, 12, 9 + offset], [48, 23, 32 + offset]], .61, 14, 6);
  }
  box(cable, 'pcb', [48, 27, 32], [1.8, 12, 27], .4);
  for (let i = 0; i < 18; i++) for (const x of [47.08, 48.92]) {
    box(cable, 'gold', [x, 31.8, 20.7 + 1.33 * i], [.035, 3.4, .7]);
  }
  return { sockets: [socket('gpu_pcie', 'gpu.pcie.v1', [-9, 12, z], rz(-PI / 2))] };
}

function slotBody(parent, length, reinforced = false) {
  const shell = rect(new T.Shape(), length, 9);
  shell.holes.push(rect(new T.Path(), length - 7, 2, -1.5, 0));
  plate(parent, reinforced ? 'steel' : 'plastic', shell, [0, 0, 0], 9, rx(-PI / 2));
  box(parent, 'chip', [0, -4.15, 0], [length, .65, 9]);
  box(parent, 'plastic', [-length * .37, .4, 0], [1.5, 6.3, 2.15], .13);
  for (let i = 0; i < Math.floor((length - 12) / 1.9); i++) for (const z of [-.84, .84]) {
    box(parent, 'gold', [-length / 2 + 4 + 1.9 * i, .55, z], [.5, 4, .2]);
  }
  box(parent, 'plastic', [length / 2 - 1, 3.12, 0], [9, 4.5, 8], .6);
}

function motherboard(atx) {
  const depth = atx ? 305 : 244;
  const mountHoles = [[7,7], [237,7], [7,155], [237,155], [7,depth-7], [237,depth-7], [155,depth-7]];
  const pcb = group('Multilayer PCB and standoffs');
  const pcbShape = rect(new T.Shape(), 244, depth);
  for (const [x, z] of mountHoles) hole(pcbShape, x - 122, depth / 2 - z, 1.7);
  plate(pcb, 'pcb', pcbShape, [122, .85, depth / 2], 1.7, rx(-PI / 2));
  for (const [x, z] of mountHoles) ring(pcb, 'gold', [x, 1.74, z], 1.72, 3.2, .08, rx(-PI / 2));

  const cpu = group('AM5 LGA socket and retention frame');
  const land = rect(new T.Shape(), 58, 67);
  land.holes.push(rect(new T.Path(), 40, 40));
  box(cpu, 'chip', [88, 3.2, 72], [59, 3, 68], .6);
  plate(cpu, 'steel', land, [88, 8.02, 72], 3.24, rx(-PI / 2));
  box(cpu, 'gold', [88, 5.05, 72], [38, .7, 38], .65);
  for (let i = -8; i <= 8; i++) for (let j = -8; j <= 8; j++) {
    if (Math.abs(i) < 3 && Math.abs(j) < 3) continue;
    box(cpu, 'steel', [88 + i * 2.08, 5.49, 72 + j * 2.08], [.72, .18, .72], .06);
  }
  tube(cpu, 'steel', [[118, 5, 99], [121, 8, 103], [123, 8, 99], [123, 8, 54], [119, 8, 45]], 1.1, 18);
  for (const z of [24, 120]) for (const x of [61, 115]) {
    ring(cpu, 'steel', [x, 1.79, z], 2.2, 4.4, .16, rx(-PI / 2));
  }

  const vrm = group('VRM heat spreaders and phases');
  box(vrm, 'coal', [30, 13.7, 78], [33, 24, 126], 2);
  box(vrm, 'coal', [88, 12.6, 12], [82, 21.8, 20], 1.6);
  for (let i = 0; i < 13; i++) {
    box(vrm, 'rawfin', [31, 26, 23 + i * 8.8], [29, 2.3, 3.5], .65);
    box(vrm, 'chip', [51, 4.1, 27 + i * 7.25], [6.4, 4.8, 5.4], .5);
    disk(vrm, 'steel', [56, 4.65, 27 + i * 7.25], 2.15, 5.9, undefined, 12);
  }
  for (let i = 0; i < 9; i++) box(vrm, 'rawfin', [52 + i * 8.6, 23.6, 12], [3.7, 2.1, 16], .5);
  const io = group('Rear I/O shroud and port stack');
  box(io, 'coal', [10, 22.9, 79.5], [25, 42.5, 155], 1.8);
  box(io, 'steel', [-7.3, 21.4, 79.5], [3.4, 43.5, 157], .65);
  for (const [z, w, levels, finish] of [[13, 13, 2, 'blue'], [33, 15, 2, 'chip'], [54, 13, 3, 'blue'],
    [77, 13, 2, 'blue'], [99, 16, 2, 'chip'], [123, 15, 2, 'blue'], [144, 11, 3, 'chip']]) {
    for (let i = 0; i < levels; i++) {
      const y = 10 + i * 11;
      box(io, 'chip', [-8.95, y, z], [.13, 7.1, w], .05);
      box(io, finish, [-9, y - 1, z], [.07, 1.65, w * .75]);
    }
  }
  for (const z of [112, 133]) disk(io, 'gold', [-8.8, 36, z], 2.45, .46, rz(PI / 2), 14);

  const sockets = [
    socket('cpu', 'cooler.am5.v1', [88, 9.64, 72], ry(PI / 2)),
    socket('cooler_cpu', 'cooler.am5.v1', [88, 9.64, 72], ry(PI / 2)),
  ];
  const dimms = group('Four keyed DDR5 receptacles');
  for (const [i, x] of [140, 148, 156, 164].entries()) {
    const shell = rect(new T.Shape(), 6.6, 140);
    shell.holes.push(rect(new T.Path(), 2.2, 132));
    plate(dimms, 'plastic', shell, [x, 6.89, 74.5], 10.38, rx(-PI / 2));
    box(dimms, 'chip', [x, 2.52, 74.5], [6.58, 1.6, 139.9]);
    box(dimms, 'plastic', [x, 6, 76.5], [2.2, 8.1, 1.8], .14);
    for (const z of [5.25, 143.75]) box(dimms, i % 2 ? 'graphite' : 'plastic', [x, 9.4, z], [6.5, 14.4, 6], .7);
    for (let j = 0; j < 48; j++) for (const dx of [-.99, .99]) {
      box(dimms, 'gold', [x + dx, 6, 10 + 2.72 * j], [.22, 3.3, .48]);
    }
    sockets.push(socket('dimm_' + (i + 1), 'ram.ddr5.v1', [x, 6.14, 74.5], ry(-PI / 2)));
  }

  const expansions = group('PCIe slots and M.2 shields');
  for (const [i, z] of (atx ? [159, 220, 280] : [159, 220]).entries()) {
    const slot = group('PCIe slot ' + (i + 1), expansions, [88.5, 6.2, z]);
    slotBody(slot, i === 1 ? 61 : 103, i === 0);
  }
  sockets.push(socket('gpu_pcie', 'gpu.pcie.v1', [88.5, 8.64, 159], new T.Quaternion(.5,-.5,.5,-.5)));
  for (const z of [136, 192]) {
    box(expansions, 'coal', [86, 6.2, z], [112, 9, 24], 1.55);
    for (const dz of [-7, -3.5, 0, 3.5, 7]) box(expansions, 'rawfin', [85, 10.6, z + dz], [92, .8, .85], .27);
    for (const x of [37, 136]) screw(expansions, [x, 10.65, z], new T.Quaternion(), 1.8);
  }
  box(expansions, 'coal', [196, 8.5, 192], [46, 13.6, 49], 2.2);
  for (let i = 0; i < 9; i++) {
    box(expansions, 'rawfin', [179 + i * 4.25, 15.55, 192], [1.4, 1.1, 40], .36);
  }

  const components = group('SMD components, headers and power');
  connector(components, 'plastic', 232, 14.34, 62, 12, 4.2, 12.64);
  connector(components, 'plastic', 7.4, 14.34, 15, 4, 4.2, 12.64);
  for (let i = 0; i < 4; i++) {
    const z = 114 + 13.2 * i;
    box(components, 'plastic', [232, 6, z], [18, 8.6, 10], .65);
    box(components, 'steel', [240.8, 6, z], [.46, 3, 7], .2);
  }
  for (let i = 0; i < 12; i++) {
    const z = 23 + i * 15.2;
    box(components, 'chip', [189 + (i % 3) * 5, 2.6, z], [5, 1.8, 5], .28);
    for (let k = 0; k < 4; k++) {
      box(components, 'steel', [201 + k * 3.05, 2.13, z + 2], [1.56, .86, .83], .13);
      box(components, 'gold', [202 + k * 3.05, 1.76, z - 3], [1.5, .11, .48]);
    }
  }
  for (let i = 0; i < 6; i++) {
    const z = 172 + i * 10;
    disk(components, 'silver', [23, 4.3, z], 2.8, 5.2, undefined, 14);
    disk(components, 'gold', [23, 6.94, z], 2.2, .08, undefined, 14);
  }
  disk(components, 'plastic', [181, 3.3, depth - 36], 11.5, 3.2);
  disk(components, 'steel', [181, 5.35, depth - 36], 10.1, 1.2);
  for (const x of [46, 98, 148, 212]) {
    box(components, 'chip', [x, 3.4, depth - 7], [19, 3.4, 5.2], .32);
    for (const z of [depth - 8.2, depth - 5.8]) for (let i = -3; i <= 3; i++) {
      box(components, 'gold', [x + i * 2.5, 5.8, z], [.65, 2.6, .65], .1);
    }
  }
  return { sockets, ports: [
    port('atx24', [232, 14.34, 62], rx(-PI / 2), 'power.atx24.v1'),
    port('eps8', [7.4, 14.34, 15], rx(-PI / 2), 'power.eps8.v1'),
  ] };
}

function tfx() {
  const housing = group('Folded TFX enclosure');
  for (const x of [-41.75, 41.75]) box(housing, 'coal', [x, 0, 87.5], [1.5, 65, 175], .45);
  box(housing, 'coal', [0, 31.75, 87.5], [83.5, 1.5, 175], .45);
  const intake = rect(new T.Shape(), 82, 173);
  hole(intake, 0, 31.5, 39.5);
  plate(housing, 'coal', intake, [0, -31.75, 87.5], 1.5, rx(-PI / 2), 28);
  box(housing, 'coal', [0, 0, 174.2], [83.5, 63, 1.6], .5);
  for (const x of [-37, 37]) for (const z of [10, 163]) screw(housing, [x, 32.12, z], new T.Quaternion(), 1.75);
  const grille = group('Recessed wire grille');
  for (let r = 6; r < 40; r += 5.2) ring(grille, 'steel', [0, -32, 56], r - .42, r + .42, .7, rx(-PI / 2), 26);
  for (const angle of [PI / 4, -PI / 4]) box(grille, 'steel', [0, -32, 56], [78, .91, 1.12], .32, ry(angle));
  rotor(housing, 'fan_rotor_1', [0, -23, 56], 77, 12, 7, 'blade', undefined, .54);

  const rear = group('IEC inlet and exhaust');
  const vent = rect(new T.Shape(), 82.2, 63);
  vent.holes.push(rect(new T.Path(), 27, 20, -21, 14));
  vent.holes.push(rect(new T.Path(), 13, 18, 9, 14));
  for (let j = 0; j < 5; j++) for (let i = 0; i < 13; i++) {
    hole(vent, -36 + i * 6, -25 + j * 5.35, 1.93);
  }
  plate(rear, 'coal', vent, [0, 0, .8], 1.6, undefined, 4);
  const inlet = rect(new T.Shape(), 28, 21);
  const outline = new T.Path();
  outline.moveTo(-10.8, -7);
  outline.lineTo(10.8, -7);
  outline.lineTo(10.8, 3.5);
  outline.lineTo(7.4, 7);
  outline.lineTo(-7.4, 7);
  outline.lineTo(-10.8, 3.5);
  outline.closePath();
  inlet.holes.push(outline);
  plate(rear, 'plastic', inlet, [-21, 14, 3.1], 6);
  box(rear, 'chip', [-21, 14, 6], [25, 17, 1.5], .5);
  for (const [x, y] of [[-26,11], [-16,11], [-21,16.9]]) box(rear, 'steel', [x,y,3.9], [1.3, 3.5, 4.1], .25);
  box(rear, 'chip', [9, 14, 2.1], [13, 18, 4.2], .75);
  box(rear, 'plastic', [9, 14, 1.5], [9.7, 13.5, 1.4], .45, rx(.12));
  box(rear, 'white', [9, 17.2, .63], [.48, 2.8, .15], .07);
  ring(rear, 'white', [9, 10.4, .29], .85, 1.13, .17);
  for (const [x, y] of [[-37,28], [37,28], [-37,-28], [37,-28]]) screw(rear, [x,y,.45], rx(-PI / 2), 1.9);

  for (const [x, y, count] of [[14, 10, 12], [-18, 10, 4], [14,-10,4], [-18,-10,3]]) {
    connector(housing, 'plastic', x, y, 175, count, count === 12 ? 3.15 : 4.2, 5, rz(PI / 2).multiply(rx(PI / 2)));
  }
  return { ports: [
    port('atx24', [14,10,175], rz(PI), 'power.atx24.v1'),
    port('gpu_pwr', [-18,10,175], rz(PI), 'power.pcie8.v1'),
  ] };
}

const assets = {
  'Dan-A4-H2O': ['case', 'case.chassis.v1', danCase],
  'NH-L9a-AM5-chromax-black': ['cooler', 'cooler.am5.v1', () => cooler({ tall: false })],
  'AXP90-X53-Black': ['cooler', 'cooler.am5.v1', () => cooler({ tall: true })],
  'Phanteks-T30-120': ['fan', 'fan.120.v1', () => fan(scene, { size: 120, depth: 30, thick: true, sweep: .5 })],
  'NF-A12x15-chromax-black': ['fan', 'fan.120.v1', () => fan(scene, { size: 120, depth: 15, sweep: .81 })],
  'NF-A14x25-G2': ['fan', 'fan.140.v1', () => fan(scene, { size: 140, depth: 25, blades: 9, beige: true, sweep: .95 })],
  'ProArt-RTX-4080-SUPER': ['gpu', 'gpu.pcie.v1', proArt],
  'ATX-to-SFX-Bracket': ['adapter', 'psu.atx.v1', atxBracket],
  'Vertical-GPU-Riser': ['adapter', 'gpu.vertical.v1', riser],
  'MATX-B850M': ['mobo', 'mobo.matx.v1', () => motherboard(false)],
  'ATX-X870E': ['mobo', 'mobo.atx.v1', () => motherboard(true)],
  'TFX-500W': ['psu', 'psu.tfx.v1', tfx],
};

function finishMeshes() {
  for (const [parent, finishes] of batches) {
    for (const [finish, geometries] of finishes) {
      const geometry = mergeGeometries(geometries);
      geometry.scale(.001, .001, .001);
      const mesh = new T.Mesh(geometry, materials[finish]);
      mesh.name = parent.name.startsWith('fan_rotor_') || parent.name === 'case_power_button'
        ? parent.name : parent.name + ' · ' + finish;
      if (mesh.name === parent.name && finishes.size === 1) {
        mesh.position.copy(parent.position);
        mesh.quaternion.copy(parent.quaternion);
        parent.parent.add(mesh);
        parent.removeFromParent();
      } else {
        parent.add(mesh);
      }
    }
  }
}

function compress(input) {
  const editor = new GlbEditor(input);
  const extension = 'EXT_meshopt_compression';
  editor.json.extensionsUsed.push(extension);
  editor.json.extensionsRequired = [extension];
  editor.json.buffers.push({ byteLength: 0, extensions: { [extension]: { fallback: true } } });
  const indices = new Set(editor.json.meshes.flatMap((mesh) => mesh.primitives.map((primitive) => primitive.indices)));
  editor.json.accessors.forEach((_, i) => {
    const data = editor.readAccessor(i);
    editor.writeAccessor(i, data, { mode: indices.has(i) ? 'TRIANGLES' : 'ATTRIBUTES' });
  });
  return editor.prune().build();
}

await ready();
const requested = process.argv.slice(2);
for (const stem of requested) assert(Object.hasOwn(assets, stem), 'Unknown model ' + stem);
for (const stem of requested.length ? new Set(requested) : Object.keys(assets)) {
  const [category, mountInterface, build] = assets[stem];
  const output = new URL('../../public/models/' + stem + '.glb', import.meta.url);
  assert.equal(await stat(output).then(() => true, (error) => {
    if (error.code !== 'ENOENT') throw error;
    return false;
  }), false, 'Remove the existing generated asset before rebuilding ' + stem);
  scene = new T.Scene();
  scene.name = stem;
  batches = new Map();
  const { sockets = [], ports = [] } = build() ?? {};
  for (const { name, translation, rotation, extras } of ports) {
    group(name, scene, translation.map((value) => value * 1000), rotation && new T.Quaternion(...rotation),
      { role: 'port', ...extras });
  }
  finishMeshes();
  const geometry = await new GLTFExporter().parseAsync(scene, { binary: true });
  const stamped = normalizeGlbBuffer(geometry, { mountInterface, sockets, mateExtras: { category } });
  const glb = compress(stamped);
  const before = parseGlb(stamped).json;
  const after = parseGlb(glb).json;
  for (const node of before.nodes) {
    const match = after.nodes.find((candidate) => candidate.name === node.name);
    assert(match, 'Meshopt dropped ' + node.name);
    if (node.extras) assert.deepEqual(match.extras, node.extras);
  }
  assert(glb.byteLength < 1_000_000, stem + ' exceeds 1 MB (' + glb.byteLength + ' bytes)');
  await writeFile(output, glb, { flag: 'wx' });
  console.log(stem + ': ' + glb.byteLength + ' bytes');
}

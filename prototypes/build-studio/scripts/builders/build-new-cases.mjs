// Run with Node >=22. Coordinates are mm until the GLB boundary.
// Danawa specification plates and assembly illustrations. Internal offsets
// and panel margins are photo estimates, not dimensioned manufacturing CAD.
import { moodDetail, moodMount } from '../lib/mood-detail.mjs';
import { ridgeDetail, ridgeMount } from '../lib/ridge-detail.mjs';
import { terraDetail, packCase } from '../lib/terra-detail.mjs';
import * as T from 'three';
import { GLTFExporter } from 'three/addons/exporters/GLTFExporter.js';
import { RoundedBoxGeometry } from 'three/addons/geometries/RoundedBoxGeometry.js';
import { normalizeGlbBuffer, parseGlb, serializeGlb } from '../lib/datum-lib.mjs';
import { itxPosts } from '../lib/rear-panel.mjs';
import { writeFile } from 'node:fs/promises';
import { crc32, deflateSync } from 'node:zlib';
import assert from 'node:assert/strict';
import { loadGlb, bounds } from '../ops/inspect-glb.mjs';

const cases = [];
function spec(
  id,
  brand,
  model,
  pcode,
  image,
  dimensionsMm,
  style,
  layout,
  maxGpuLengthMm,
  maxGpuSlots,
  maxGpuThicknessMm,
  maxCoolerHeightMm,
  fanSupport,
  radSupportMm,
  conditions,
) {
  const name = brand + ' ' + model,
    volumeL = id === 'terra' ? 10.4 : +(dimensionsMm.reduce((a, b) => a * b) / 1e6).toFixed(3);
  const direct = layout === 'direct',
    color = id === 'terra' ? '#c9caca' : '#303136';
  const supportedPsuFormFactors = ['SFX', 'SFX-L', ...(direct ? ['ATX'] : [])];
  cases.push({
    id: brand.toLowerCase().replaceAll(' ', '-') + '-' + id,
    name,
    brand,
    subtitle: style + ' / ' + volumeL + 'L',
    wikiTitle: name,
    wikiAliases: [model, name + (id === 'terra' ? ' (실버)' : ' (블랙)')],
    glbUrl: '/models/' + model.replaceAll(' ', '-') + '.glb',
    layout,
    dimensionsMm,
    volumeL,
    volumeBasis:
      id === 'terra' ? 'Danawa product sheet' : 'W × D × H / 1000000 (external envelope, rounded to 0.001 L)',
    maxGpuLengthMm,
    maxGpuSlots,
    maxGpuThicknessMm,
    maxCoolerHeightMm,
    fanSupport,
    radSupportMm,
    maxRadiatorStackMm: id === 'z20' ? 60 : null,
    conditions,
    supportedMotherboards: id === 'z20' ? ['Mini-ITX', 'Micro-ATX'] : ['Mini-ITX'],
    supportedPsuFormFactors,
    supportedPsuInterfaces: ['psu.sfx.v1', ...(direct ? ['psu.atx.v1'] : [])],
    mountInterface: 'case.chassis.v1',
    supportedCategories: [
      'mobo',
      'ram',
      'gpu',
      'psu',
      'cooler',
      ...(fanSupport.top ? ['fan_top'] : []),
      ...(fanSupport.rear ? ['fan_rear'] : []),
    ],
    defaultFinish: id === 'terra' ? 'silver' : 'obsidian',
    finishes: [
      {
        id: id === 'terra' ? 'silver' : 'obsidian',
        label: id === 'terra' ? 'Silver' : 'Black',
        swatchHex: color,
        albedoHex: color,
        secondaryHex: id === 'terra' ? '#bcbec0' : '#252629',
        railHex: '#37393c',
        metalness: 0.78,
        roughness: 0.33,
        isTwoTone: false,
      },
    ],
    fixedParts: [],
    defaultLed: null,
    defaultSelection: {
      mobo: 'rog-b850i',
      ram: 'trident-z5-rgb',
      gpu: ['ridge', 'ch170'].includes(id) ? null : 'rtx-5090-fe',
      psu: 'sf1000',
      cooler: direct ? 'pa120-mini' : 'axp90-x47-cu',
      fan_top: null,
      fan_rear: null,
    },
    danawa: {
      pcode,
      url: 'https://prod.danawa.com/info/?pcode=' + pcode,
      detailImage: 'https://img.danuri.io/catalog-content/images/' + image + '.jpg',
      sections: ['SPECIFICATION', 'assembly illustrations', 'exterior photos'],
      checked: '2026-12-16',
    },
  });
}
spec(
  'terra',
  'Fractal Design',
  'Terra',
  20344577,
  'a2a/1412384_1f8b665060744530bdeac8cb9b0609c1',
  [153, 343, 218],
  'Walnut sandwich',
  'sandwich',
  322,
  3,
  72,
  77,
  { bottom: [120] },
  [120],
  'GPU <131 mm high: 72/43 mm thick at 48/77 mm CPU clearance. 131–145 mm: 62/33 mm. Side 120 radiator requires 200 mm GPU and no SSD. PSU ≤130 mm.',
);
spec(
  'ridge',
  'Fractal Design',
  'Ridge',
  18294488,
  'c5b/4365046_d218b9781fea4638b405627e72cdc370',
  [110, 374, 395.4],
  'Upright console',
  'sandwich',
  335,
  3,
  82,
  70,
  {
    top: [80, 80, 80],
    side: [
      [120, 140],
      [120, 140],
    ],
  },
  [120, 280],
  'Vertical with stand. GPU 325 mm with SSD, thickness 57 mm with side fans, height 125/137 mm with/without top fan. Side 120 radiator with ≤175 mm GPU, 280 without GPU. PSU ≤130 mm.',
);
spec(
  'z20',
  'JONSPLUS',
  'Z20',
  47841830,
  'dd3/2215317_cd239e0667a04fd19d9649702320c31a',
  [198, 382, 335],
  'Handle / tempered glass / mATX',
  'direct',
  363,
  4,
  89,
  164,
  {
    top: [
      [120, 140],
      [120, 140],
    ],
    bottom: [
      [120, 140],
      [120, 140],
    ],
    rear: [[92, 120]],
  },
  [120, 240],
  'Height includes handle. CPU Intel 164 / AMD 163 mm. 89 mm includes optional bottom fans. ATX ≤180 mm, GPU length depends on PSU position and top stack. Top 240 stack ≤60 mm.',
);
spec(
  'mood',
  'Fractal Design',
  'Mood',
  60009269,
  '7f7/2904121_3b203a52fe9541d68396591a1071544d',
  [212, 212, 453],
  'Fabric vertical sandwich',
  'sandwich',
  325,
  2.75,
  56,
  114,
  {
    top: [180],
    front: [
      [120, 140],
      [120, 140],
    ],
  },
  [280],
  'Front radiator up to 280 mm. Two bracket openings. GPU height 145 mm, 158 with cables. PSU ≤130 mm.',
);
spec(
  'ch170',
  'DEEPCOOL',
  'CH170 DIGITAL',
  67623128,
  '536/2349614_9f5278accb3f4502a886a1c7ce9f39ca',
  [200, 250, 380],
  'Vertical direct / digital base',
  'direct',
  305,
  3,
  65,
  172,
  { top: [120], rear: [120, 120], bottom: [120], side: [120, 120] },
  [240],
  'Side 240 radiator. GPU height 138 mm. ATX ≤140 mm reduces GPU length to 230 mm.',
);

// Embed repeatable RGBA tiles so the perforations survive offline viewing.
function png(n, pixel) {
  const u = (v) => {
    const b = Buffer.alloc(4);
    b.writeUInt32BE(v);
    return b;
  };
  const chunk = (tag, data) => {
    const b = Buffer.concat([Buffer.from(tag), data]);
    return Buffer.concat([u(data.length), b, u(crc32(b))]);
  };
  const raw = Buffer.alloc(n * (4 * n + 1));
  for (let y = 0; y < n; y++)
    for (let x = 0; x < n; x++) raw.set(pixel(x / n, y / n), y * (4 * n + 1) + 1 + x * 4);
  return Buffer.concat([
    Buffer.from('89504e470d0a1a0a', 'hex'),
    chunk('IHDR', Buffer.concat([u(n), u(n), Buffer.from([8, 6, 0, 0, 0])])),
    chunk('IDAT', deflateSync(raw)),
    chunk('IEND', Buffer.alloc(0)),
  ]);
}
function texture(bytes, tiles) {
  const { json: j, bin } = parseGlb(bytes),
    chunks = [bin];
  j.images = [];
  j.textures = [];
  for (const m of j.materials) {
    const tile = tiles.get(m.name);
    if (!tile) continue;
    const bufferView =
      j.bufferViews.push({ buffer: 0, byteOffset: Buffer.concat(chunks).length, byteLength: tile.length }) -
      1;
    chunks.push(tile, Buffer.alloc((4 - (tile.length % 4)) % 4));
    const source = j.images.push({ bufferView, mimeType: 'image/png' }) - 1;
    m.pbrMetallicRoughness.baseColorTexture = { index: j.textures.push({ source }) - 1 };
  }
  const data = Buffer.concat(chunks);
  j.buffers[0].byteLength = data.length;
  return serializeGlb({ json: j, bin: data });
}
globalThis.FileReader = class {
  async readAsArrayBuffer(blob) {
    this.result = await blob.arrayBuffer();
    this.onloadend();
  }
};
const I = [0, 0, 0, 1],
  B = [0.5, -0.5, 0.5, 0.5],
  U = [0.5, 0.5, 0.5, -0.5],
  s = Math.SQRT1_2;
const X = [s, 0, 0, s],
  Z = [0, 0, s, s],
  negZ = [0, 0, -s, s],
  down = [1, 0, 0, 0];
const quat = (q) => new T.Quaternion(...q),
  mul = (a, b) => quat(a).multiply(quat(b)).toArray();
for (const c of cases) {
  const [W, D, H] = c.dimensionsMm,
    [terra, ridge, z20, mood, ch] = cases.map((x) => x === c);
  if (terra) {
    for (const [id, label, color, trim] of [
      ['jade', 'Jade', '#899888', '#778774'],
      ['graphite', 'Graphite', '#414143', '#353538'],
    ]) {
      c.finishes.push({ ...c.finishes[0], id, label, swatchHex: color, albedoHex: color, secondaryHex: trim });
    }
  }
  if (ridge) {
    const dark = c.finishes[0];
    Object.assign(dark, { albedoHex:'#25262a', secondaryHex:'#45444a', metalness:.32, roughness:.48 });
    c.finishes.push({ ...dark, id:'white', label:'White', swatchHex:'#f1f0ef', albedoHex:'#efefed', secondaryHex:'#b1adb0' });
    c.reference = { url:'https://www.fractal-design.com/products/cases/ridge-series/', sections:['Official gallery', 'Ridge manual pp. 3–28'] };
  }
  if (mood) {
    const dark = c.finishes[0];
    Object.assign(dark, { swatchHex:'#232325', albedoHex:'#242426', secondaryHex:'#39393b', metalness:.14, roughness:.57 });
    c.finishes.push({ ...dark, id:'light-gray', label:'Light Gray', swatchHex:'#c9c8c5', albedoHex:'#d1d0cc', secondaryHex:'#e5e3dd' });
    c.reference = {url:'https://www.fractal-design.com/products/cases/mood-series/', sections:['Official gallery', 'Mood user guide pp. 6–30']};
  }
  const scene = new T.Scene(),
    sockets = [],
    tiles = new Map();
  const w = ridge ? 47.3 : W / 2,
    d = ridge ? 177.5 : D / 2,
    base = terra ? 18 : ridge ? 20.4 : z20 ? 12 : mood ? 32 : 46,
    top = z20 ? 294 : H;
  function mat(name, color, metalness = 0.78, roughness = 0.33) {
    const m = new T.MeshStandardMaterial({ color, metalness, roughness });
    m.name = name;
    return m;
  }
  const primary = mat('SFF_Case_Primary', c.finishes[0].albedoHex),
    secondary = mat('SFF_Case_Secondary', c.finishes[0].secondaryHex);
  function fixed(key, label, hex, metal = 0.45, rough = 0.46) {
    const name = 'SFF_Case_Fixed_' + key;
    c.fixedParts.push({ role: key.toLowerCase(), label, hex, materialMatch: [name] });
    return mat(name, hex, metal, rough);
  }
  const frame = fixed('Chassis', 'Internal chassis', '#393b40'),
    black = fixed('Rubber', 'Feet and seals', '#131417', 0, 0.72);
  const led = mat('SFF_LED_Fixed_Power', 0xffffff, 0);
  led.emissive.set(0x9cffff);
  const perf = mat('SFF_Perf_Mesh', terra ? '#bfc1c1' : '#38393d', 0.65, 0.4);
  perf.side = T.DoubleSide;
  perf.alphaTest = 0.5;
  // 8x8 dense round perforation tile matching Build Studio's 2.0mm pitch (16mm tile)
  // so both offline Blender previews and live WebGL show crisp, fine SFF mesh.
  tiles.set(
    perf.name,
    png(128, (x, y) => {
      const fx = (x * 8) % 1;
      const fy = (y * 8) % 1;
      const hole =
        z20 || ch
          ? Math.max(Math.abs(fx - 0.5), Math.abs(fy - 0.5)) < 0.34
          : Math.hypot(fx - 0.5, fy - 0.5) < 0.37;
      return [255, 255, 255, hole ? 0 : 255];
    }),
  );
  const cloth = ridge ? mat('SFF_Ridge_Textile', c.finishes[0].secondaryHex, 0, .94) : mood && mat('SFF_Mood_Textile',c.finishes[0].secondaryHex,0,.94);
  if (ridge) {
    tiles.set(cloth.name, png(256, (x,y) => {
      const warp = Math.sin(x * Math.PI * 60), fill = Math.sin(y * Math.PI * 54);
      const fleck = Math.sin(900*x+67*y) * Math.sin(1250*y-71*x);
      const v = Math.round(196 + 25*warp*fill + 14*warp + 12*fleck + 7*Math.cos(175*y));
      return [v,v,v,255];
    }));
  }
  function group(name, part, travel) {
    const g = new T.Group();
    g.name = name;
    g.userData = { label: name, part, travel };
    g.scale.setScalar(0.001);
    scene.add(g);
    return g;
  }
  const front = group('P01_Front', 1, [0, 0, 145]),
    lid = group('P02_Top', 2, [0, 135, 0]),
    floor = group('P03_Base', 3, [0, -90, 0]),
    left = group(z20 ? 'P04_Window_Glass' : 'P04_SidePanel_Left', 4, [-160, 0, 0]),
    right = group('P05_SidePanel_Right', 5, [160, 0, 0]),
    rear = group('P07_Rear', 6, [0, 0, -120]),
    tray = group('C05_ITX_Tray', 7, [0, 0, 0]),
    psu = group('S01_PSU', 8, [0, 65, 45]);
  const rounded = new Map(),
    cube = new T.BoxGeometry(),
    plane = new T.PlaneGeometry();
  function mesh(g, m, geo, x, y, z, q = I) {
    const obj = new T.Mesh(geo, m);
    obj.position.set(x, y, z);
    obj.quaternion.fromArray(q);
    g.add(obj);
    return obj;
  }
  function box(g, m, x, y, z, a, b, l, r = 0) {
    assert(Math.min(a, b, l) > 0);
    const key = [a, b, l, r, m === cloth ? 'c' : ''].join();
    if (r && !rounded.has(key)) {
      const geo = new RoundedBoxGeometry(a, b, l, 1, r);
      if (m === cloth) {
        const { position, normal, uv } = geo.attributes;
        const tile = 22;
        for (let i = 0; i < position.count; i++) {
          const u = Math.abs(normal.getX(i)) > 0.5 ? position.getZ(i) : position.getX(i);
          const v = Math.abs(normal.getY(i)) > 0.5 ? position.getZ(i) : position.getY(i);
          uv.setXY(i, u / tile, v / tile);
        }
      }
      rounded.set(key, geo);
    }
    const obj = mesh(g, m, r ? rounded.get(key) : cube, x, y, z);
    if (!r) obj.scale.set(a, b, l);
    return obj;
  }
  // Project the studio's 8x8 perforation tile at dense 2.0 mm hole pitch (16 mm per tile).
  function screen(g, x, y, z, a, b, q = I, tile = 16) {
    const geo = plane.clone();
    const uv = geo.attributes.uv;
    for (let i = 0; i < 4; i++) uv.setXY(i, (uv.getX(i) * a) / tile, (uv.getY(i) * b) / tile);
    mesh(g, perf, geo, x, y, z, q).scale.set(a, b, 1);
  }
  function socket(key, pos, rotation, mountInterface, extras = {}) {
    sockets.push({
      name: 'socket_' + key,
      translation: pos.map((v) => v / 1000),
      rotation,
      extras: { mountInterface, ...extras },
    });
  }
  // Local +Z is card length. Rotate the entire tray, shield and PCI aperture together.
  const turn = ch ? [-s, 0, 0, s] : mood ? [-0.5, -0.5, -0.5, 0.5] : I;
  const offset = ch || mood ? [0, base, 0] : [0, 0, 0];
  function world(p) {
    return new T.Vector3(...p)
      .applyQuaternion(quat(turn))
      .add(new T.Vector3(...offset))
      .toArray();
  }
  function local(g, m, x, y, z, a, b, l) {
    return box(g, m, ...world([x, y, z]), a, b, l).quaternion.fromArray(turn);
  }
  const inverse = ridge || mood,
    dir = inverse ? 1 : -1;
  const board = terra
    ? [12, 201, -161.5]
    : ridge
      ? ridgeMount.board
      : mood
        ? [moodMount.board[2],moodMount.board[0],moodMount.board[1]-base]
        : ch
          ? [89, 118, 10]
          : [88, 258, -181];
  const [bx, by, bz] = board;
  socket('mobo_itx', world(board), mul(turn, inverse ? U : B), 'mobo.atx_family.v1', {
    followPartPrefix: 'C05',
    compatibleInterfaces: z20 ? ['mobo.itx.v1', 'mobo.matx.v1'] : ['mobo.itx.v1'],
  });
  const tx = bx - dir * 7;
  for (const y of new Set(itxPosts(board, dir).map((p) => p[0])))
    local(tray, frame, tx, y, bz + 85, 2, 9, 170);
  for (const [y, z] of itxPosts(board, dir))
    mesh(tray, frame, new T.CylinderGeometry(3, 3, 6, 12), ...world([bx - dir * 3, y, z]), mul(turn, Z));
  for (const z of [bz + 5, bz + 166]) local(tray, frame, tx, by + dir * 85, z, 2, 150, 7);
  // Direct seats reproduce B850-I.socket_gpu_pcie. Riser seats face their own vents.
  const gpu = terra
    ? [29, 189, bz + 88.5]
    : ridge
      ? ridgeMount.gpu
      : mood
        ? [moodMount.gpu[2],moodMount.gpu[0],moodMount.gpu[1]-base]
        : [bx - 8.64, by - 159, bz + 88.5];
  const gq = terra ? Z : ridge || mood ? negZ : I;
  socket('gpu_pcie', world(gpu), mul(turn, gq), 'pcie.x16.v1', { exclusiveGroup: 'gpu_main' });
  const [gx, gy] = gpu;
  if (c.layout !== 'direct') local(tray, frame, gx, gy + (terra ? 7 : -7), gpu[2], 10, 7, 96);
  const cuts = [
    [
      bx + (inverse ? -2 : -47),
      bx + (inverse ? 47 : 2),
      by + (inverse ? -1 : -162),
      by + (inverse ? 162 : 1),
    ],
    terra
      ? [24, 74, 36, 200]
      : ridge
        ? [-44, 44, 211, 370]
        : mood
          ? [-101, -34, -86, 84]
          : [gx - 148, gx + 6, gy - (ch ? 66 : 81), gy + 6],
  ];
  const [xmin, xmax, ymin, ymax] = ch
    ? [-98, 98, -123, 123]
    : mood
      ? [-103, 103, -103, 103]
      : [-w + 2, w - 2, base, top - 2];
  const io = ch || mood ? floor : rear;
  const edges = (lo, hi, k) =>
    [lo, ...cuts.flatMap((a) => a.slice(k, k + 2)).filter((v) => v > lo && v < hi), hi].sort((a, b) => a - b);
  const xx = edges(xmin, xmax, 0),
    yy = edges(ymin, ymax, 2);
  for (let i = 1; i < xx.length; i++)
    for (let j = 1; j < yy.length; j++) {
      const x = (xx[i] + xx[i - 1]) / 2,
        y = (yy[j] + yy[j - 1]) / 2,
        a = xx[i] - xx[i - 1],
        b = yy[j] - yy[j - 1];
      if (!a || !b || cuts.some(([l, r, u, v]) => x > l && x < r && y > u && y < v)) continue;
      if (a > 30 && b > 30) screen(io, ...world([x, y, bz - 9]), a, b, turn);
      else local(io, secondary, x, y, bz - 9, a, b, 2);
    }
  const sideQ = [0, s, 0, s];
  const mid = (base + top) / 2,
    h = top - base;
  // Rim and inset vent. Keep each removable assembly on a single travel group.
  for (const sign of [-1, 1]) {
    const g = sign < 0 ? left : right,
      x = sign * (w - 1);
    if (terra || ridge || mood) continue;
    if (z20 && sign < 0) {
      const glass = mat('SFF_Glass_Smoke', '#606878', 0.12, 0.14);
      glass.transparent = true;
      glass.opacity = 0.32;
      glass.side = T.DoubleSide;
      box(g, glass, x, mid, 0, 2, h - 1, D - 3);
      for (const k of [-1, 1]) {
        box(g, black, x - sign * 1.2, mid, k * (d - 6), 0.4, h, 9);
        box(g, black, x - sign * 1.2, mid + k * (h / 2 - 5), 0, 0.4, 9, D - 6);
        for (const y of [base + 10, top - 10])
          mesh(g, frame, new T.CylinderGeometry(4, 4, 2, 20), x, y, k * (d - 10), Z);
      }
    } else {
      const margin = 12,
        a = 2 * (d - margin),
        b = h - 27;
      const y = mid;
      for (const k of [-1, 1]) box(g, primary, x, mid, k * (d - margin / 2 - 1), 2, h - 2, margin - 2);
      for (const [lo, hi] of [
        [base + 1, y - b / 2],
        [y + b / 2, top - 1],
      ])
        box(g, primary, x, (lo + hi) / 2, 0, 2, hi - lo, a);
      if (ch && sign < 0) {
        screen(g, x, y, -11, a - 22, b, sideQ);
        box(g, secondary, x, y, a / 2 - 11, 1, b, 22);
      } else screen(g, x, y, 0, a, b, sideQ);
    }
    for (const k of [-1, 1]) box(tray, frame, sign * (w - 4), mid, k * (d - 5), 4, h - 5, 4);
    for (const y of [base + 1, top - 2])
      box(y > mid ? lid : floor, secondary, sign * (w - 5), y, 0, 6, 2, 2 * d - 4);
  }
  if (terra) {
    const wood = fixed('Walnut', 'Solid walnut', '#926346', 0.01, 0.54);
    tiles.set(wood.name, png(512, (x, y) => {
      // Cathedral grain around a growth centre beyond the board edge.
      const t = Math.hypot((x + 0.3) * 0.29, y - 0.54 + 0.09 * x + 0.012 * Math.sin(x * 8));
      const phase = 94 * t + 1.5 * Math.sin(31 * t) + 0.24 * Math.sin(79 * t + x * 6);
      const pores = Math.sin(y * 1283 + 98 * t + Math.sin(65 * x + 150 * y));
      const v = Math.round(190 + 14 * Math.sin(17 * t) + 7 * Math.sin(phase)
        - 21 * Math.pow((1 + Math.cos(phase)) / 2, 9) + 6 * pores + 4 * Math.cos(7311 * x + y * 4137));
      return [v, v, v, 255];
    }));
    terraDetail({ front, rear, lid, floor, left, right, tray, psu }, {
      Alloy: primary, Trim: secondary, Walnut: wood, Black: frame, Seal: black,
    });
  } else if (!ridge && !mood) {
    const rim = 12;
    for (const k of [-1, 1]) {
      box(lid, primary, 0, top - 2, k * (d - rim / 2 - 1), 2 * w - 4, 4, rim - 2, 1);
      box(lid, primary, k * (w - 1 - rim / 2), top - 2, 0, rim - 2, 4, 2 * (d - rim), 1);
    }
    screen(lid, 0, top - 1, 0, 2 * (w - rim), 2 * (d - rim), X);
    if (ch) {
      screen(rear, 0, mid, -d + 1, W - 24, h - 20);
      for (const k of [-1, 1]) {
        box(rear, secondary, k * (w - 7), mid, -d + 1, 10, h, 2);
        box(rear, secondary, 0, mid + k * (h / 2 - 5), -d + 1, W - 24, 10, 2);
      }
      box(floor, black, 0, base / 2, d - 7, W - 4, base, 14, 3);
      for (const k of [-1, 1]) box(floor, secondary, k * (w - 7), base / 2, 0, 12, base, D - 6, 3);
    }
    if (z20 || ch) {
      for (const k of [-1, 1]) {
        box(front, primary, k * (w - 6), mid, d - 1.5, 12, h, 3);
        box(front, primary, 0, mid + k * (h / 2 - 7), d - 1.5, W - 24, 14, 3);
      }
      if (ch) screen(front, 0, mid, d - 1, W - 24, h - 28);
      else {
        // Dense square vents taper asymmetrically into the solid front I/O area.
        const a = W - 24,
          b = h - 28;
        c.fixedParts.push({
          role: 'front_mesh',
          label: 'Front steel mesh',
          hex: '#38393d',
          materialMatch: ['SFF_Case_Fixed_FrontPattern'],
        });
        const pattern = perf.clone();
        pattern.name = 'SFF_Case_Fixed_FrontPattern';
        tiles.set(
          pattern.name,
          png(512, (x, y) => {
            const cols = 34,
              rows = 50;
            const col = Math.floor(cols * x),
              row = Math.floor(rows * (1 - y));
            const edge = 30 + Math.floor((cols - 1 - col) * 0.19) + ((col * 7) % 5 === 1 ? 3 : 0);
            const hole = Math.max(Math.abs(((x * cols) % 1) - 0.5), Math.abs(((y * rows) % 1) - 0.5)) < 0.36;
            return [255, 255, 255, hole && row < edge ? 0 : 255];
          }),
        );
        mesh(front, pattern, plane, 0, mid, d - 1).scale.set(a, b, 1);
      }
    }
    if (z20) {
      const grip = group('P08_Handle', 9, [0, 205, 0]);
      box(grip, black, 0, H - 6, 0, 32, 12, 201, 5);
      for (const k of [-1, 1]) {
        box(grip, frame, 0, 310, k * 96, 30, 34, 9, 3);
        box(grip, black, 0, 297, k * 100, 38, 6, 39, 2);
        for (const l of [-1, 1])
          mesh(floor, black, new T.CylinderGeometry(13, 14, 12, 24), k * 79, 6, l * 169);
      }
    }
  }
  if (!terra && !ridge && !mood && !ch) screen(floor, 0, base, 0, 2 * w - 12, 2 * d - 18, X);
  const ui = ch ? left : front;
  const frontZ = d;
  if (!terra && !ridge && !mood) {
    const px = ch ? -w + 1 : z20 ? 80 : 0,
      py = ch ? 347 : z20 ? 82 : base + 7,
      pz = ch ? 102 : frontZ - 1;
    const button = mesh(ui, secondary, new T.CylinderGeometry(5, 5, 2, 32), px, py, pz, ch ? Z : X);
    button.name = 'case_power_button';
    mesh(
      ui,
      led,
      new T.TorusGeometry(4, 0.28, 6, 36),
      ch ? -w + 0.3 : px,
      py,
      ch ? pz : frontZ - 0.3,
      ch ? sideQ : I,
    ).name = 'power_led_ring';
    for (const [i, k] of ([-1, 1, 2]).entries()) {
      const x = z20 ? px : k * 15;
      box(
        ui,
        black,
        ch ? -w + 0.5 : x,
        ch || z20 ? py - 15 * (i + 1) : py,
        ch ? pz : frontZ - 0.5,
        ch ? 1 : z20 ? 5 : 11,
        z20 ? 13 : 5,
        ch ? 12 : 1,
      );
    }
  }
  if (ch) {
    box(floor, black, -98, 23, 0, 4, 44, 244, 1);
    const display = mat('SFF_LED_Fixed_Display', 0xb0dada);
    display.emissive.set(0x618787);
    for (const [i, digit] of [...'4525832'].entries()) {
      const z = -81 + 18 * i + Math.floor(i / 2) * 10;
      for (const seg of [
        'abcefg',
        'bc',
        'abdeg',
        'abcdg',
        'bcfg',
        'acdfg',
        'acdefg',
        'abc',
        'abcdefg',
        'abcdfg',
      ][+digit]) {
        const [y, dz] = { a: [6, 0], b: [3, 4], c: [-3, 4], d: [-6, 0], e: [-3, -4], f: [3, -4], g: [0, 0] }[
          seg
        ];
        box(floor, display, -99.9, 22 + y, z + dz, 0.2, dz ? 5 : 1, dz ? 1 : 7);
      }
    }
  }
  // The SFX datum is the underside of the horizontal plate, excluding its folded returns.
  let terraSeat;
  if (terra) {
    const plate = psu.getObjectByName('SFX_cradle').geometry;
    plate.computeBoundingBox();
    const center = plate.boundingBox.getCenter(new T.Vector3());
    center.y = plate.boundingBox.min.y;
    terraSeat = center.toArray().map(v => +v.toFixed(2));
  }
  for (const atx of c.supportedPsuFormFactors.includes('ATX') ? [false, true] : [false]) {
    const f = atx ? 'atx' : 'sfx',
      a = atx ? 150 : 125,
      b = atx ? 86 : 63.5;
    const p = terra
      ? terraSeat
      : ridge
        ? ridgeMount.psu
        : mood
          ? moodMount.psu
          : ch
            ? [0, 373, atx ? -25 : -77]
            : [w - b / 2 - 9, 266, 185 - a / 2];
    const q = ridge ? [-.5,.5,.5,.5] : mood ? mul(turn,U) : ch ? X : B;
    socket('psu_' + f, p, q, 'psu.' + f + '.v1', { exclusiveGroup: 'psu_main', followPartPrefix: 'S01' });
    if (!atx && !terra && !ridge && !mood)
      for (const sign of [-1, 1]) {
        const k = ch;
        box(
          psu,
          frame,
          p[0] + (k ? 0 : sign * (b / 2 - 3)),
          p[1] + 1,
          p[2] + (k ? sign * (b / 2 - 3) : 0),
          k ? a : 6,
          2,
          k ? 6 : a,
        );
      }
  }
  for (const [zone, options] of Object.entries(c.fanSupport)) {
    options.forEach((opt, i) => {
      const sizes_mm = [opt].flat(),
        diameter = Math.max(...sizes_mm),
        v = (i - (options.length - 1) / 2) * diameter;
      const [pos, q] = {
        top: [[0, ridge ? ridgeMount.roof : mood ? moodMount.roof : top - 5, ch ? 53 : v], down],
        bottom: [[0, base + 3, terra ? 85 : ch ? -55 : v], I],
        rear: [[ch ? 0 : -30, ch ? 189 + v : 145, -d + 3], X],
        front: [
          [0, mood ? moodMount.center + v : 218 + v, mood ? moodMount.front : d - 5],
          [-s, 0, 0, s],
        ],
        side: [[ridge ? ridgeMount.fanX : -w + 3, ridge ? ridgeMount.fanY : 210 + v, ridge ? v : 0], negZ],
      }[zone];
      socket('fan_' + zone + '_' + (i + 1), pos, q, 'fan.' + sizes_mm[0] + '.v1', {
        zone,
        sizes_mm,
        max_thickness_mm: mood && zone === 'top' ? 38 : 25,
        default_dir: ['top', 'rear'].includes(zone) ? 'exhaust' : 'intake',
        compatibleInterfaces: sizes_mm.map((n) => 'fan.' + n + '.v1'),
      });
    });
  }
  const [zone, pos, rot, size] = terra
    ? ['side', [73, 101, 100], Z, 120]
    : ridge
      ? ['side', [ridgeMount.fanX, ridgeMount.fanY, 0], negZ, 280]
      : mood
        ? ['front', [0, moodMount.center, moodMount.front], [-s, 0, 0, s], 280]
        : ch
          ? ['side', [-97, 209, 0], mul(negZ, [0, s, 0, s]), 240]
          : ['top', [0, 289, -40], down, 240];
  socket('rad_top', pos, rot, 'rad.' + size + '.v1', {
    zone,
    exclusiveGroup: zone + '_bay',
    rad_support_mm: size,
    compatibleInterfaces: c.radSupportMm.map((n) => 'rad.' + n + '.v1'),
  });
  if (mood) moodDetail({front,rear,left,right,lid,floor,tray,psu},{primary,cloth,frame,black,mat,png,tiles});
  if (ridge) ridgeDetail({front, rear, left, right, lid, floor, tray, psu}, {primary, cloth, frame, black, mat, group});
  const raw = await new GLTFExporter().parseAsync(scene, { binary: true, trs: ridge || mood });
  const textured = texture(Buffer.from(raw), tiles);
  const data = normalizeGlbBuffer(terra || ridge || mood ? await packCase(textured) : textured, {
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
    assert(node.quaternion.clone().normalize().angleTo(quat(pose.rotation)) < 1e-5);
  }
  await writeFile(new URL('../../public' + c.glbUrl, import.meta.url), data);
}
await writeFile(new URL('../manifests/new-cases-manifest.json', import.meta.url), JSON.stringify(cases, null, 2) + '\n');

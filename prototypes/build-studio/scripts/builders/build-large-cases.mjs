// Run with Node >=22. Coordinates are mm until the GLB boundary.
// Danawa specification plates and assembly illustrations. Internal offsets
// and panel margins are photo estimates, not dimensioned manufacturing CAD.
import * as T from 'three';
import { GLTFExporter } from 'three/addons/exporters/GLTFExporter.js';
import { RoundedBoxGeometry } from 'three/addons/geometries/RoundedBoxGeometry.js';
import { normalizeGlbBuffer, parseGlb, serializeGlb } from '../lib/datum-lib.mjs';
import { writeFile } from 'node:fs/promises';
import { crc32, deflateSync } from 'node:zlib';
import assert from 'node:assert/strict';
import { loadGlb, bounds } from '../ops/inspect-glb.mjs';

import { packCase } from '../lib/terra-detail.mjs';
import { northDetail } from '../lib/north-detail.mjs';
const models = [
  [
    'Meshify 2',
    12673874,
    [240, 542, 474],
    450,
    250,
    'https://assets.fractal-design.com/files/uxzbxy2o/production/1b5e72d86317371ecfa754c2f99957b7ae3ce173.pdf',
    [
      'https://img.danuri.io/catalog-image/874/673/012/c49b36ee458c4880a4598f2149bc486b.jpg?shrink=500:500',
      'https://img.danuri.io/catalog-image/874/673/012/251a1f63fd134cb0be2604b1d5078f20.jpg?shrink=500:500',
      'https://img.danuri.io/catalog-image/874/673/012/f74cea0120d34081aa52315be171864c.jpg?shrink=500:500',
      'https://img.danuri.io/catalog-image/874/673/012/b8f4ea987e8747d7ba0336bbbc3f96b4.jpg?shrink=500:500',
    ],
  ],
  [
    'Define 7',
    10910196,
    [240, 547, 475],
    470,
    250,
    'https://www.fractal-design.com/products/cases/define-series/define-7/define-7-black-dark-tg/',
    [
      'https://img.danuri.io/catalog-image/196/910/010/f828c311f9914bf488ca583da03963f6.jpg?shrink=500:500',
      'https://img.danuri.io/catalog-image/196/910/010/e04dc40b40674be4bf08fcbb71f0c540.jpg?shrink=500:500',
      'https://img.danuri.io/catalog-image/196/910/010/2c8b4e2312b54c148cfa6b6d34091423.jpg?shrink=500:500',
      'https://img.danuri.io/catalog-image/196/910/010/bec6af7bdd084ebe9d4d2e18b387edc8.jpg?shrink=500:500',
    ],
  ],
  [
    'North',
    18448748,
    [215, 447, 469],
    355,
    255,
    'https://assets.fractal-design.com/files/uxzbxy2o/production/23a01a08f4b1cecd7b3efda20f85d8dcee09d891.pdf',
    [
      'https://img.danuri.io/catalog-image/748/448/018/764193658450431aad1b77d46a2a1ffa.jpg',
      'https://img.danuri.io/catalog-image/748/448/018/1bc2e455afd046d6aa8484ea8c2cb947.jpg',
      'https://img.danuri.io/catalog-image/748/448/018/bb84a8d74a26465f986b08dbf690afbc.jpg',
      'https://img.danuri.io/catalog-image/748/448/018/4b8cffc6645344dab1efa6c8b03a1e33.jpg',
    ],
  ],
  [
    'North XL',
    40016330,
    [240, 503, 509],
    413,
    290,
    'https://assets.fractal-design.com/files/uxzbxy2o/production/b37905543999e978d5829a0baf766a6e086de742.pdf',
    [
      'https://img.danuri.io/catalog-image/330/016/040/65a7e3346b75469f91ea6714e9adaebf.jpg?shrink=500:500',
      'https://img.danuri.io/catalog-image/330/016/040/ae7b6f06fdd8483ca46d310f9c41a285.jpg?shrink=500:500',
      'https://img.danuri.io/catalog-image/330/016/040/d26cdcb8c94142b6bef80dfd6282d35e.jpg?shrink=500:500',
      'https://img.danuri.io/catalog-image/330/016/040/d784cc0dc2fc498abfccc24b6cca6094.jpg?shrink=500:500',
    ],
  ],
];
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
  s = Math.SQRT1_2,
  X = [s, 0, 0, s],
  down = [1, 0, 0, 0];
const cases = [];
for (const [
  model,
  pcode,
  dimensionsMm,
  maxGpuLengthMm,
  maxAtxPsuLengthMm,
  official,
  detailImages,
] of models) {
  const [W, D, H] = dimensionsMm,
    w = W / 2,
    d = D / 2;
  const north = model.startsWith('North'),
    white = model === 'North XL',
    define = model === 'Define 7';
  const id = 'fractal-design-' + model.toLowerCase().replaceAll(' ', '-'),
    name = 'Fractal Design ' + model;
  const volumeL = +((W * H * D) / 1e6).toFixed(3),
    maxCoolerHeightMm = W === 215 ? 170 : 185;
  const color = white ? '#e7e6e1' : '#303136',
    accent = white ? '#babbb9' : '#212225';
  const defaultSelection = {
    mobo: 'atx-x870e',
    ram: 'trident-z5-rgb',
    gpu: 'rtx-5090-fe',
    psu: 'seasonic-focus-gx-1000',
    cooler: 'nh-u12a-chromax-black',
    fan_top: 'nf-a12x25-brown',
    fan_rear: null,
  };
  const specs = {
    dimensionsMm,
    maxGpuLengthMm,
    maxAtxPsuLengthMm,
    maxCoolerHeightMm,
    maxGpuSlots: 7,
    maxGpuThicknessMm: 140,
    maxRadiatorStackMm: 52,
  };
  const c = {
    id,
    name,
    brand: 'Fractal Design',
    wikiTitle: name,
    wikiAliases: [
      name +
        (white
          ? ' Clear 강화유리 (초크 화이트)'
          : north
            ? ' TG Dark Tint (차콜 블랙)'
            : ' Dark 강화유리 (블랙)'),
    ],
    subtitle:
      'ATX · ' +
      (white ? 'Oak' : north ? 'Walnut' : define ? 'Brushed aluminium' : 'Faceted mesh') +
      ' · ' +
      volumeL +
      'L',
    glbUrl: '/models/' + model.replaceAll(' ', '-') + '.glb',
    layout: 'direct',
    volumeL,
    ...specs,
    specs,
    fanSupport: { top: [120, 120], rear: [120] },
    radSupportMm: [240],
    conditions: 'Open layout. SFX/SFX-L via adapter. Studio models the top 240 mm bay.',
    supportedMotherboards: ['Mini-ITX', 'Micro-ATX', 'ATX'],
    supportedPsuFormFactors: ['ATX', 'SFX', 'SFX-L'],
    supportedPsuInterfaces: ['psu.atx.v1', 'psu.sfx.v1'],
    mountInterface: 'case.chassis.v1',
    supportedCategories: Object.keys(defaultSelection),
    defaultSelection,
    defaultFinish: white ? 'snow' : 'obsidian',
    fixedParts: [],
    isGeneric: false,
  };
  c.finishes = [
    {
      id: c.defaultFinish,
      label: white ? 'Chalk White' : north ? 'Charcoal Black' : 'Black',
      swatchHex: color,
      albedoHex: color,
      secondaryHex: accent,
      railHex: accent,
      metalness: 0.66,
      roughness: 0.38,
      isTwoTone: false,
    },
  ];
  if(model==='North'){
    c.subtitle='ATX · Walnut / Oak · '+volumeL+'L';
    const base=c.finishes[0];
    c.finishes=['obsidian','snow','obsidian-mesh','snow-mesh'].map(id=>{
      const light=id.startsWith('snow'),hex=light?'#edece8':'#343537';
      return {...base,id,label:(light?'Chalk White':'Charcoal Black')+(id.endsWith('mesh')?' Mesh':light?' TG Clear':' TG Light'),swatchHex:hex,albedoHex:hex,secondaryHex:light?'#ebc28b':'#995d39',railHex:light?'#bec1c5':'#c89b61',metalness:.48,roughness:.44}
    });
  }
  cases.push({
    ...c,
    source: { pcode, url: 'https://prod.danawa.com/info/?pcode=' + pcode, detailImages, official },
  });
  const scene = new T.Scene(),
    sockets = [],
    tiles = new Map();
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
  const frame = fixed('Chassis', 'Internal chassis', white ? '#d5d6d8' : '#393b40'),
    black = fixed('Rubber', 'Feet and seals', '#131417', 0, 0.72);
  const led = mat('SFF_LED_Fixed_Power', 0xffffff, 0);
  led.emissive.set(0x9cffff);
  const perf = mat('SFF_Perf_Mesh', white ? '#d4d4d4' : '#38393d', 0.65, 0.4);
  perf.side = T.DoubleSide;
  perf.alphaTest = 0.5;
  // 8x8 dense round perforation tile matching Build Studio's 2.0mm pitch (16mm tile)
  // so both offline Blender previews and live WebGL show crisp, fine SFF mesh.
  tiles.set(
    perf.name,
    png(128, (x, y) => {
      const fx = (x * 8) % 1;
      const fy = (y * 8) % 1;
      const hole = Math.hypot(fx - 0.5, fy - 0.5) < 0.37;
      return [255, 255, 255, hole ? 0 : 255];
    }),
  );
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
    left = group('P04_Window_Glass', 4, [-160, 0, 0]),
    right = group('P05_SidePanel_Right', 5, [160, 0, 0]),
    rear = group('P07_Rear', 6, [0, 0, -120]),
    tray = group('C05_ATX_Tray', 7, [0, 0, 0]),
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
    const key = [a, b, l, r, m === grain ? 'c' : ''].join();
    if (r && !rounded.has(key)) {
      const geo = new RoundedBoxGeometry(a, b, l, 1, r);
      if (m === grain) {
        const { position, normal, uv } = geo.attributes;
        const tile = 22;
        for (let i = 0; i < position.count; i++) {
          const u = Math.abs(normal.getX(i)) > 0.5 ? position.getZ(i) : position.getX(i);
          const v = Math.abs(normal.getY(i)) > 0.5 ? position.getZ(i) : position.getY(i);
          uv.setXY(i, u / tile, v / 180);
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
  // The X870E origin is the rear top PCB corner. Use its transformed PCIe mate.
  const bx = w - 32,
    by = H - 51,
    bz = 11 - d,
    gy = by - 159;
  socket('mobo_itx', [bx, by, bz], B, 'mobo.atx_family.v1', {
    followPartPrefix: 'C05',
    compatibleInterfaces: ['mobo.itx.v1', 'mobo.matx.v1', 'mobo.atx.v1'],
  });
  socket('gpu_pcie', [bx - 8.64, gy, bz + 88.5], I, 'pcie.x16.v1', { exclusiveGroup: 'gpu_main' });
  for (const form of ['atx', 'sfx'])
    socket('psu_' + form, [0, 63, 3 - d], I, 'psu.' + form + '.v1', {
      exclusiveGroup: 'psu_main',
      followPartPrefix: 'S01',
    });
  const topY = H - 6;
  socket('rad_top', [-20, topY, 10], down, 'rad.240.v1', {
    zone: 'top',
    exclusiveGroup: 'top_bay',
    rad_support_mm: 240,
    compatibleInterfaces: ['rad.240.v1'],
  });
  const fanX = bx - 110,
    fanY = by - 74;
  for (const [zone, places, q] of [
    [
      'top',
      [
        [-20, topY, -50],
        [-20, topY, 70],
      ],
      down,
    ],
    ['rear', [[fanX, fanY, 4 - d]], X],
  ])
    places.forEach((pos, i) =>
      socket('fan_' + zone + '_' + (i + 1), pos, q, 'fan.120.v1', {
        zone,
        sizes_mm: [120],
        max_thickness_mm: 25,
        default_dir: 'exhaust',
        compatibleInterfaces: ['fan.120.v1'],
      }),
    );
  let grain;
  if(model==='North'){
    c.fixedParts.splice(0,1);
    northDetail({front,lid,floor,left,right,rear,tray,psu},{mat,primary,secondary,black,perf,png,tiles,led});
  } else {
  grain = north
    ? fixed('Timber', white ? 'Oak' : 'Walnut', white ? '#e1c08e' : '#a06341', 0.02, 0.56)
    : define
      ? fixed('Door', 'Brushed aluminium', '#48494c', 0.82, 0.32)
      : null;
  if (grain)
    tiles.set(
      grain.name,
      png(128, (x, y) => {
        const v = Math.round(
          north
            ? 202 +
                22 * Math.sin(96 * x + 2 * Math.sin(6.283 * y + 12 * x)) +
                14 * Math.sin(331 * x + Math.cos(6.283 * y))
            : 220 + 21 * Math.sin(x * 741) + 10 * Math.cos(x * 325),
        );
        return [v, v, v, 255];
      }),
    );
  const gold = fixed('Trim', 'Metal trim', north && !white ? '#bd935a' : '#a2a5aa', 0.85, 0.25);
  const glass = mat('SFF_Glass_Smoke', white ? '#b4c1cb' : '#505968', 0.1, 0.15);
  glass.transparent = true;
  glass.opacity = white ? 0.17 : 0.36;
  glass.side = T.DoubleSide;
  const h = H - 20,
    mid = 8 + H / 2;
  const cyl = (g, m, x, y, z, r, l) => mesh(g, m, new T.CylinderGeometry(r, r, l, 32), x, y, z);
  for (const a of [-1, 1])
    for (const b of [-1, 1]) {
      const x = a * (w - 28),
        z = b * (d - 48);
      cyl(floor, black, x, 7, z, 14, 14);
      cyl(floor, gold, x, 15, z, 14.5, 1);
    }
  screen(floor, 0, 17, 0, W - 7, D - 6, X);
  // Open cable channel behind the tray and rubber pass-throughs ahead of the PCB.
  box(tray, frame, bx + 8, by - 151, bz + 125, 2, 308, 260);
  for (let i = 0; i < 3; i++) {
    box(tray, black, bx + 8, by - 55 - i * 100, bz + 281, 3, 79, 42, 1);
    box(tray, secondary, bx + 5, by - 55 - i * 100, bz + 281, 1, 67, 4);
  }
  box(tray, frame, bx + 8, by - 151, (bz + 305 + d - 44) / 2, 2, 308, D - 360);
  for (const y of [10, 165, 292])
    for (const z of [16, 155, 237]) box(tray, gold, bx + 3.5, by - y, bz + z, 6, 5, 5);
  // Separate PSU chamber with a perforated roof and side ventilation.
  const span = D - 60;
  box(psu, frame, 10 - w, 64, -25, 2, 89, span);
  screen(psu, 0, 110, -25, W - 16, span, X);
  screen(psu, 8 - w, 65, -25, span - 24, 44, [0, s, 0, s]);
  box(psu, frame, 0, 64, d - 53, W - 18, 89, 2);
  assert(by - 305 > 110 && gy - 7 * 20.32 > 110);
  // Partition the rear sheet at the openings. No faces span the I/O shield or slots.
  const cuts = [
    [bx - 47, bx + 2, by - 160, by + 1],
    [-76, 76, 19, 107],
    [fanX - 60, fanX + 60, fanY - 60, fanY + 60],
  ];
  for (let i = 0; i < 7; i++) cuts.push([bx - 151, bx - 5, gy + 6 - i * 20.32 - 18.8, gy + 6 - i * 20.32]);
  const xmin = 4 - w,
    xmax = w - 4,
    ymin = 19,
    ymax = H - 4;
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
      mesh(rear, secondary, plane, x, y, -d).scale.set(a, b, 1);
    }
  secondary.side = T.DoubleSide;
  screen(rear, fanX, fanY, 1 - d, 120, 120);
  const strip = north ? 87 : 36;
  box(left, glass, 1.5 - w, mid, -strip / 2 + 2, 3, h - 4, D - strip - 6);
  box(right, primary, w - 1, mid, -17, 2, h - 3, D - 38);
  if (north) box(left, primary, 1.5 - w, mid, d - 60, 3, h - 3, 49);
  for (const a of [-1, 1]) {
    box(left, black, 5 - w, mid + a * (h / 2 - 9), -strip / 2 + 2, 2, 12, D - strip - 8);
    box(left, black, 5 - w, mid, 2 - strip / 2 + a * ((D - strip) / 2 - 10), 2, h - 32, 12);
    box(lid, primary, a * (w - 10), H - 1.5, -21, 20, 3, D - 46);
    box(front, primary, a * (w - 5), mid, d - 5, 10, h, 10);
  }
  box(lid, primary, 0, H - 3.3, d - 22, W, 2, 42);
  screen(lid, 0, H - 2, -21, W - 41, D - 46, X);
  const power = north ? 54 : 0;
  cyl(lid, gold, power, H - 1.4, d - 22, 8, 0.2);
  cyl(lid, black, power, H - 0.3, d - 22, 6, 0.6);
  for (const x of [-68, -53]) cyl(lid, black, x, H - 0.35, d - 22, 3.2, 0.7);
  for (const x of north ? [-32, -10, 14] : define ? [-34, 25, 45, 65, 85] : [-34, 25, 45])
    box(lid, black, x, H - 0.4, d - 22, x === -34 || x === 14 ? 10 : 15, 0.8, 6);
  for (const a of [-1, 1]) {
    box(front, primary, 0, mid + a * (h / 2 - 6), d - 7, W - 21, 12, 14);
    if (!define) box(front, primary, a * (w - 4), mid, d - 22, 5, h - 2, 22);
  }
  if (north) {
    screen(front, 0, mid, d - 24, W - 22, h - 26);
    for (let i = -5; i <= 5; i++) box(front, grain, (i * (W - 36)) / 10, mid, d - 11, 9, h - 28, 16, 1.6);
    for (let i = -2; i <= 2; i++) box(front, black, 0, mid + (i * h) / 6, d - 21, W - 23, 4, 2);
  } else if (define) {
    box(front, grain, 0, mid, d - 6, W - 22, h - 26, 8, 1);
    box(front, led, 0, H - 36, d - 0.5, 2, 16, 1);
    for (const a of [-1, 1]) {
      screen(front, a * (w - 8), mid, d - 23, 24, h - 10, [0, s, 0, s]);
      for (let y = 25; y < H - 6; y += 7) box(front, primary, a * (w - 3), y, d - 23, 5, 2, 23);
    }
  } else {
    // Irregular folded sheet. Split normals per triangle but share projected UV coordinates.
    const positions = [],
      uv = [];
    function triangle(...points) {
      for (const [x, y, z] of points) {
        positions.push(x, y, z);
        uv.push(x / 16, y / 16);
      }
    }
    const edge = w - 12;
    let row;
    for (let i = 0; i <= 7; i++) {
      const y = mid + (i / 7 - 0.5) * (h - 28);
      const next = [
        [-edge, y, d - 17],
        [Math.sin(i * 4) * 54, y + (i && i < 7 ? 19 * Math.cos(i * 3) : 0), d - (i % 2 ? 2 : 31)],
        [edge, y, d - 17],
      ];
      if (row)
        for (let j = 0; j < 2; j++) {
          const a = row[j],
            b = row[j + 1],
            e = next[j],
            f = next[j + 1];
          if ((i + j) % 2) {
            triangle(a, b, e);
            triangle(e, b, f);
          } else {
            triangle(a, b, f);
            triangle(a, f, e);
          }
        }
      row = next;
    }
    const geo = new T.BufferGeometry();
    geo.setAttribute('position', new T.Float32BufferAttribute(positions, 3));
    geo.setAttribute('uv', new T.Float32BufferAttribute(uv, 2));
    geo.computeVertexNormals();
    mesh(front, perf, geo, 0, 0, 0);
    box(front, gold, 43 - w, 72, d - 2, 45, 16, 2, 1);
  }
  }
  const raw = await new GLTFExporter().parseAsync(scene, { binary: true, trs:model==="North" });
  const bytes=texture(Buffer.from(raw), tiles);
  const data = normalizeGlbBuffer(model==="North"?await packCase(bytes):bytes, {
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
  assert(tris <= 180000 && data.length <= 1500000);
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
}
await writeFile(
  new URL('../manifests/new-large-cases-manifest.json', import.meta.url),
  JSON.stringify(cases, null, 2) + '\n',
);

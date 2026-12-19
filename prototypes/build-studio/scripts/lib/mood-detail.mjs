// Fractal Mood gallery and user guide pp. 6, 13–21, 27–30. Dimensions in mm.
// +Z faces the power button. The motherboard and GPU I/O both exit below the deck.
import * as T from 'three';
import { FontLoader } from 'three/addons/loaders/FontLoader.js';
import { readFileSync } from 'node:fs';
import { rect, hole, plate, caseParts } from './case-parts.mjs';

const pi = Math.PI,
  signs = [-1, 1];
export const moodMount = {
  board: [-85, 52, -25],
  gpu: [-77, 140.5, -41],
  psu: [-74, 319, 9],
  roof: 444,
  front: 96,
  center: 221,
};

function textileMap(png) {
  // A continuous horizontal yarn with heather flecks and alternating raised loops.
  const hash = (a, b) => {
    const v = Math.sin(a * 393.3 + b * 92.7) * 43758.5;
    return v - Math.floor(v);
  };
  return png(384, (u, v) => {
    const row = Math.floor(v * 192);
    const phase = 2 * pi * (v * 192 + 0.09 * Math.sin(2 * pi * u * 3));
    const strand = Math.sin(2 * pi * u * 168 + pi * (row % 2));
    const fuzz = hash(Math.floor(u * 384), Math.floor(v * 384));
    const marl = hash(Math.floor(u * 6 + hash(row, 9)), row);
    const value = Math.round(
      193 +
        16 * Math.cos(phase) +
        14 * strand +
        38 * (fuzz - 0.5) +
        35 * (marl - 0.5) +
        18 * (hash(row, 0) - 0.5),
    );
    return [value, value, value, 255];
  });
}
// Construct a folded U sleeve. Distance along the curve gives the fabric its UV seam at the back.
function wrap(radius, extent, thickness, height) {
  const pos = [],
    uv = [],
    idx = [],
    path = [],
    norm = [];
  const edge = extent - radius;
  path.push([-84, -extent]);
  for (let j = 0; j < 4; j++) {
    const x = j < 2 ? -edge : edge,
      z = j === 0 || j === 3 ? -edge : edge;
    for (let i = 0; i <= 14; i++) {
      const a = -pi / 2 - ((j + i / 14) * pi) / 2;
      path.push([x + radius * Math.cos(a), z + radius * Math.sin(a)]);
    }
  }
  if (height === 17) path.splice(31, 0, [-61.5, extent], [61.5, extent]);
  path.push([84, -extent]);
  let length = 0;
  for (let i = 0; i < path.length; i++) {
    const [x, z] = path[i];
    const cx = T.MathUtils.clamp(x, -edge, edge),
      cz = T.MathUtils.clamp(z, -edge, edge);
    if (i) length += Math.hypot(x - path[i - 1][0], z - path[i - 1][1]);
    for (const k of [0, 1])
      for (const h of [-height / 2, height / 2]) {
        pos.push(x - ((x - cx) * k * thickness) / radius, h, z - ((z - cz) * k * thickness) / radius);
        uv.push(length / 147, h / 146);
        norm.push(((x - cx) / radius) * (1 - 2 * k), 0, ((z - cz) / radius) * (1 - 2 * k));
      }
    if (i && !(height === 17 && path[i - 1][0] < 0 && x > 0)) {
      const n = i * 4;
      for (const [a, b] of [
        [1, 0],
        [2, 3],
      ])
        idx.push(n - 4 + a, n - 4 + b, n + a, n + a, n - 4 + b, n + b);
    }
  }
  const g = new T.BufferGeometry();
  g.setAttribute('position', new T.Float32BufferAttribute(pos, 3));
  g.setAttribute('uv', new T.Float32BufferAttribute(uv, 2));
  g.setAttribute('normal', new T.Float32BufferAttribute(norm, 3));
  g.setIndex(idx);
  return g;
}

export function moodDetail(groups, { primary, cloth, frame, black, mat, png, tiles }) {
  const { front, rear, left: shell, right: fan, lid, floor, tray, psu } = groups;
  for (const g of Object.values(groups)) g.clear();
  for (const [g, name, part, travel] of [
    [shell, 'P04_Fabric_shell', 4, [0, 0, 330]],
    [rear, 'P05_GPU_vent', 5, [0, 130, 0]],
    [fan, 'F01_Dynamic_180', 9, [0, 0, 105]],
    [front, 'C03_Front_bracket', 1, [0, -130, 0]],
    [lid, 'C04_Top_frame', 2, [0, 0, 55]],
    [psu, 'S01_PSU', 8, [-90, 0, 0]],
    [floor, 'P03_Base', 3, [0, 0, -95]],
  ]) {
    g.name = name;
    g.userData = { part, label: name, travel };
  }
  const steel = mat('SFF_Case_Fixed_Steel', '#686a6c', 0.74, 0.38);
  const rotor = mat('SFF_Case_Fixed_Dynamic', '#202124', 0.15, 0.48);
  const mesh = mat('SFF_Mood_Grille', primary.color, 0.32, 0.52);
  const filter = mat('SFF_Case_Fixed_Dust', '#151619', 0.08, 0.8);
  const { add, box, wire, drum, finish } = caseParts(cloth, mesh, filter);
  for (const m of [mesh, filter]) {
    m.side = T.DoubleSide;
    m.alphaTest = 0.5;
    tiles.set(
      m.name,
      png(256, (x, y) => {
        const row = Math.floor(12 * y);
        const r = Math.hypot(((12 * x + 0.5 * (row % 2)) % 1) - 0.5, ((12 * y) % 1) - 0.5);
        return [255, 255, 255, r < (m === mesh ? 0.39 : 0.44) ? 0 : 255];
      }),
    );
  }
  tiles.set(cloth.name, textileMap(png));
  const font = new FontLoader().parse(
    JSON.parse(
      readFileSync(
        new URL('../../node_modules/three/examples/fonts/helvetiker_regular.typeface.json', import.meta.url),
        'utf8',
      ),
    ),
  );
  function label(g, m, text, size, x, y, z, back = false) {
    const geo = new T.ExtrudeGeometry(font.generateShapes(text, size), {
      depth: 0.15,
      bevelEnabled: false,
      curveSegments: 3,
    });
    geo.center();
    if (back) geo.rotateY(pi);
    add(g, m, geo, x, y, z);
  }
  function screw(g, x, y, z, axis = 'z', k = 1) {
    drum(g, steel, x, y, z, 2.65, 1.4, axis);
    const p = [x, y, z];
    p['xyz'.indexOf(axis)] += 0.72 * k;
    drum(g, black, ...p, 1.15, 0.13, axis);
  }
  // Shell bands, recessed top grille and washable rear panel.
  cloth.side = T.DoubleSide;
  primary.side = T.DoubleSide;
  add(shell, cloth, wrap(16, 106, 2, 397), 0, 237, 0);
  add(shell, primary, wrap(15.8, 105.65, 3, 13.5), 0, 442.25, 0);
  const top = rect(210.2, 210.2, 15.6);
  hole(top, 0, 0, 177, 177, 8);
  add(shell, primary, plate(top, 4, 0.6).rotateX(pi / 2), 0, 451, 0);
  const inset = rect(204, 204, 13);
  hole(inset, 0, 0, 201, 201, 12);
  add(shell, primary, plate(inset, 1.4).rotateX(pi / 2), 0, 451.8, 0);
  const screen = new T.ShapeGeometry(rect(179, 179, 8), 8);
  const { position, uv } = screen.attributes;
  for (let i = 0; i < position.count; i++) uv.setXY(i, position.getX(i) / 22, position.getY(i) / 22);
  add(shell, mesh, screen.rotateX(-pi / 2), 0, 449.2, 0);
  box(shell, primary, 0, 442.25, -104, 168, 13.5, 3);
  const cover = rect(167, 397, 1);
  for (let j = 0; j < 33; j++)
    for (let i = 0; i < 15; i++) {
      const x = (i - 7) * 10.3,
        y = 10 + (j - 16) * 10.35;
      const ring = new T.Path();
      for (let q = 0; q < 16; q++) {
        const a = (q * pi) / 8;
        ring[q ? 'lineTo' : 'moveTo'](x + 4.57 * Math.cos(a), y + 4.57 * Math.sin(a));
      }
      ring.closePath();
      cover.holes.push(ring);
    }
  add(rear, primary, plate(cover, 1.4), 0, 237, -105.2);
  const dust = new T.PlaneGeometry(158, 345);
  for (let i = 0; i < 4; i++)
    dust.attributes.uv.setXY(i, dust.attributes.uv.getX(i) * 21, dust.attributes.uv.getY(i) * 46);
  add(rear, filter, dust, 0, 247, -103.4);
  for (const k of signs) box(rear, frame, k * 81, 236, -101, 3, 390, 6);
  label(rear, steel, 'Fractal', 7, -4, 54, -105.92, true);
  for (const k of signs)
    add(rear, steel, new T.BoxGeometry(k === 1 ? 7 : 5, 3, 0.18).rotateZ(-0.54), 19, 54 + 2.3 * k, -105.91);
  // Floating plinth, rear cable exit and front I/O.
  const foot = rect(210, 210, 15);
  // Replace the rear edge with a U-shaped cable exit.
  foot.curves.shift();
  foot.moveTo(-90, -105);
  foot.lineTo(-55, -105);
  foot.lineTo(-55, -79);
  foot.lineTo(-66, -79);
  foot.lineTo(-66, 69);
  foot.lineTo(66, 69);
  foot.lineTo(66, -79);
  foot.lineTo(55, -79);
  foot.lineTo(55, -105);
  foot.lineTo(90, -105);
  const base = plate(foot, 11, 1).rotateX(pi / 2);
  const p = base.attributes.position;
  for (let i = 0; i < p.count; i++) {
    const f = 1 - (0.042 * (p.getY(i) + 5.5)) / 11;
    p.setXYZ(i, p.getX(i) * f, p.getY(i), p.getZ(i) * f);
  }
  base.computeVertexNormals();
  add(floor, primary, base, 0, 6.5, 0);
  for (const k of signs) {
    add(floor, black, new T.BoxGeometry(24, 1, 169), k * 83, 0.5, 0, 'Mood_feet');
    box(floor, frame, k * 83, 18, 0, 17, 14, 130, 2);
    box(floor, primary, k * 76, 30, -104, 48, 17, 3, 1);
  }
  add(floor, primary, wrap(15.5, 105.6, 3, 17), 0, 30, 0);
  const io = rect(123, 16, 2);
  for (const [x, w, h, r] of [
    [-41, 6.3, 6.3, 3.15],
    [-23, 9.3, 3.8, 1.9],
    [-5, 16.6, 8.7, 4.35],
    [17, 14, 6.4, 0.8],
    [40, 14, 6.4, 0.8],
  ])
    hole(io, x, 0, w, h, r);
  add(floor, primary, plate(io, 1.5), 0, 30, 105.24);
  box(floor, black, 0, 30, 101, 122, 15, 6);
  for (const x of [-23, 17, 40]) {
    box(floor, black, x, 30, 104.45, x < 0 ? 9 : 13.8, x < 0 ? 3.6 : 6, 1.7, 0.6);
    box(floor, steel, x, 29.7, 105.34, x < 0 ? 6.4 : 11, 0.7, 0.15);
  }
  drum(floor, black, -41, 30, 105, 3, 1.5);
  add(floor, primary, plate(rect(15.1, 7.4, 3.6), 1.7, 0.15), -5, 30, 105.15, 'case_power_button');
  for (const k of signs)
    add(floor, steel, new T.BoxGeometry(4, 1.45, 0.2).rotateZ(0.56), -81, 30 + 1.3 * k, 105.75);
  // Steel deck with the ITX I/O and dual expansion apertures facing down.
  const deck = rect(187, 185, 5);
  hole(deck, -5, -3.5, 162, 48, 1);
  hole(deck, -9, -61, 134, 51, 1);
  for (let j = 0; j < 7; j++) hole(deck, 0, 32 + 8 * j, 136, 4, 2);
  add(tray, frame, plate(deck, 2).rotateX(pi / 2), 0, 44, 0, 'Mood_IO_deck');
  for (const k of signs) {
    box(tray, frame, -9, 47, -61 + 25.5 * k, 135, 5, 1);
    box(tray, frame, -9, 48.5, -61 + 24 * k, 135, 2, 2);
    screw(tray, 63, 46, -61 + 11 * k, 'y');
  }
  for (const k of signs) {
    for (const z of [-86, 86]) {
      box(tray, frame, k * 91, 225, z, 5, 366, 12);
      box(tray, frame, k * 87, 225, z, 11, 366, 3);
      for (const h of [50, 215, 397]) screw(tray, k * 94, h, z, 'x', k);
    }
    box(tray, frame, k * 91, 44, 0, 6, 5, 177);
    box(lid, frame, k * 91, 403, 0, 7, 6, 182);
    box(lid, frame, 0, 403, k * 91, 176, 6, 6);
    box(tray, frame, k * 91, 32, 0, 3, 21, 158);
  }
  // The folded center spine ties both trays into the roof and bottom deck.
  for (const k of signs) {
    const spine = rect(14, 358, 1);
    for (const y of [-146, -93, 83, 151]) hole(spine, 0, y, 5, 21, 2.5);
    add(tray, frame, plate(spine, 2), k * 87, 224, -31);
    box(tray, frame, k * 93, 224, -28, 2, 358, 10);
    for (const h of [54, 220, 245, 392]) screw(tray, k * 86, h, -29);
    for (const y of [50, 399]) {
      const brace = rect(172, 13, 1);
      for (const z of [-56, -12, 39]) hole(brace, z, 0, 24, 4, 1.9);
      add(tray, frame, plate(brace, 2).rotateY(pi / 2), k * 92, y, 0);
    }
    box(floor, primary, k * 75, 17, -84, 38, 12, 30, 3);
    box(floor, primary, k * 79, 17, 84, 29, 12, 29, 3);
    box(tray, frame, k * 84, 34, -58, 15, 20, 64, 1);
    for (const z of [-78, 78]) screw(tray, k * 86, 46, z, 'y');
  }
  box(tray, frame, 0, 230, -31, 179, 15, 2);
  box(tray, frame, 0, 47, -91, 175, 16, 4);
  label(tray, steel, 'Fractal', 7, 0, 46, -93.1, true);
  for (const x of [-84, 84]) screw(tray, x, 46, -94, 'z', -1);
  const [bx, by, bz] = moodMount.board;
  const itx = rect(178, 178, 4);
  hole(itx, 0, 0, 124, 128, 6);
  add(tray, frame, plate(itx, 1.6), 0, 137, bz - 7);
  for (const [depth, across] of [
    [165, 6.35],
    [165, 163.8],
    [33, 6.35],
    [10.2, 163.8],
  ]) {
    drum(tray, steel, bx + across, by + depth, bz - 3.1, 2.8, 6.2, 'z', 'Mood_post_' + depth + '_' + across);
  }
  // Retain only the two rigid PCIe mounting interfaces.
  const [gx, gy, gz] = moodMount.gpu;
  add(tray, black, new T.BoxGeometry(9, 99, 10), gx - 4.5, gy, gz, 'Mood_GPU_seat');
  box(tray, frame, gx - 10, gy, gz, 2, 123, 18);
  add(tray, black, new T.BoxGeometry(4, 98, 8), 74, 140.5, -12.36, 'Mood_riser_input');
  // The PSU sits across the upper bay, its AC face mounted to the side bracket.
  const [px, py, pz] = moodMount.psu;
  const seat = rect(71, 131, 3);
  hole(seat, 0, 0, 54, 112, 3);
  add(psu, frame, plate(seat, 2).rotateY(pi / 2), px - 1, py, pz, 'Mood_SFX_seat');
  for (const k of signs) {
    box(psu, frame, -9, py + 64 * k, pz, 134, 2, 70);
    for (const j of signs) screw(psu, px - 2, py + 59 * k, pz + 27 * j, 'x', -1);
    box(psu, frame, -83, py + k * 62, 9, 15, 4, 69);
  }
  const intake = rect(176, 161, 4);
  for (let j = -6; j <= 6; j++)
    for (let i = -7; i <= 7; i++)
      if (Math.hypot(i, j) < 6.6)
        intake.holes.push(new T.Path().absarc(-21 + 7.7 * i, 7.7 * j, 3.05, 0, pi * 2));
  hole(intake, 55, -36, 36, 49, 3);
  add(tray, frame, plate(intake, 1.6), 0, 319, -30);
  for (const h of [282, 370]) box(psu, frame, -81, h, -16, 11, 9, 25);
  // Side SSD carrier and the fixing tabs behind the front fan tray.
  const ssd = rect(108, 78, 2);
  hole(ssd, 0, 0, 85, 58, 4);
  for (const k of signs) for (const j of signs) hole(ssd, 45 * k, 33 * j, 5, 5, 2.5);
  add(tray, frame, plate(ssd, 1.6).rotateY(pi / 2), 88, 344, 27);
  for (const k of signs) {
    box(tray, frame, 89, 344, 27 + k * 54, 8, 78, 3);
    box(tray, frame, 0, 400, 85 * k, 173, 7, 3);
    box(tray, frame, 0, 403, 85 * k, 165, 1.5, 15);
    box(front, frame, k * 74, 222, 97, 7, 308, 2);
    for (const h of [85, 159, 281, 357]) screw(front, k * 76, h, 99);
  }
  for (const k of signs) for (const h of [234, 387]) screw(psu, k * 67, h, -31.5, 'z', -1);

  // Removable front rails: two 140/120 fan patterns and 280 mm radiator.
  for (const k of signs) {
    const rail = rect(27, 310, 3);
    for (const y of [-70, 70]) for (const j of signs) hole(rail, k * 4.875, y + j * 62.25, 5, 12, 2.5);
    for (const y of [-60, 60]) for (const j of signs) hole(rail, -k * 4.875, y + j * 52.5, 5, 10, 2.5);
    add(front, frame, plate(rail, 2), k * 57.375, 221, 97);
    box(front, frame, 0, 221 + k * 150, 97, 99, 10, 2);
    box(front, frame, k * 80, 221, 97, 6, 319, 3);
    for (const j of signs) {
      box(front, frame, k * 83, 221 + j * 149, 92, 23, 10, 7);
      screw(front, k * 79, 221 + j * 149, 99);
    }
  }
  // 180 x 38 mm exhaust, seven swept blades and four motor struts.
  const surround = rect(180, 180, 6);
  surround.holes.push(new T.Path().absarc(0, 0, 87, 0, pi * 2));
  for (const x of signs)
    for (const z of signs) {
      hole(surround, 82.5 * x, 82.5 * z, 5, 5, 2.5);
      drum(fan, steel, x * 82.5, 445, z * 82.5, 3.9, 2, 'y');
      box(lid, frame, x * 83, 404, z * 83, 16, 4, 16);
      wire(
        fan,
        rotor,
        [
          [x * 17, 440, z * 17],
          [x * 60, 440, z * 60],
          [x * 81, 440, z * 81],
        ],
        2.1,
      );
    }
  add(
    fan,
    rotor,
    new T.ExtrudeGeometry(surround, { depth: 38, bevelEnabled: false, curveSegments: 32 }).rotateX(pi / 2),
    0,
    444,
    0,
    'Mood_180_frame',
  );
  drum(fan, rotor, 0, 425, 0, 24, 35, 'y');
  drum(fan, black, 0, 443, 0, 19, 1, 'y');
  for (let j = 0; j < 7; j++) {
    const pos = [],
      idx = [];
    for (let i = 0; i <= 14; i++)
      for (let b = 0; b < 7; b++) {
        const u = i / 14,
          v = b / 6 - 0.5,
          r = 21 + 64 * u - 9 * v * v,
          a = (j * 2 * pi) / 7 + 0.46 * u * u + v * (1.02 - 0.35 * u);
        pos.push(r * Math.cos(a), 423 + v * (27 - 10 * u) + 3 * Math.cos(v * pi), r * Math.sin(a));
        const n = 7 * i + b;
        if (i && b) idx.push(n - 8, n - 1, n, n - 8, n, n - 7);
      }
    const blade = new T.BufferGeometry();
    blade.setAttribute('position', new T.Float32BufferAttribute(pos, 3));
    blade.setIndex(idx);
    blade.computeVertexNormals();
    add(fan, rotor, blade, 0, 0, 0, 'Mood_blades');
  }
  rotor.side = T.DoubleSide;
  finish();
}

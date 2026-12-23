// Define 7 Black FD-C-DEF7A-01, open layout, solid lid.
// https://www.fractal-design.com/products/cases/define-series/define-7/black/
// Internal dimensions and panel details estimated from gallery views 1–10.
import * as T from 'three';
import { caseParts, rect, hole, plate } from './case-parts.mjs';

export function defineDetail(
  { front, lid, floor, left, right, rear, tray, psu },
  { mat, primary: p, secondary: s, black: b, frame: f, door, trim, perf, png, tiles },
) {
  const { box, add, drum, finish } = caseParts(door, perf);
  const q = Math.PI / 2;
  const grille = mat('Define_Diamond', 0x353537, 0.52, 0.42);
  grille.side = T.DoubleSide;
  grille.alphaTest = 0.5;
  tiles.set(
    grille.name,
    png(128, (u, v) => {
      const dx = Math.abs(u - 0.5),
        dy = Math.abs(v - 0.5);
      return [255, 255, 255, Math.abs(dx + dy - 0.5) > 0.074 ? 0 : 255];
    }),
  );
  // Separate batch for the rear expanded metal pattern.
  const lattice = caseParts(grille);
  function mesh(g, x, y, z, w, h, axis = 'z', diamond = false) {
    const geom = new T.PlaneGeometry(w, h);
    const uv = geom.attributes.uv;
    for (let i = 0; i < 4; i++)
      uv.setXY(i, (uv.getX(i) * w) / (diamond ? 12 : 18), (uv.getY(i) * h) / (diamond ? 20 : 18));
    if (axis === 'y') geom.rotateX(-q);
    if (axis === 'x') geom.rotateY(q);
    (diamond ? lattice.add : add)(g, diamond ? grille : perf, geom, x, y, z);
  }
  function sheet(g, m, x, y, z, w, h, t, cuts = [], axis = 'z', r = 1) {
    const shape = rect(w, h, r);
    for (const cut of cuts) hole(shape, ...cut);
    const geo = plate(shape, t);
    if (axis === 'y') geo.rotateX(-q);
    if (axis === 'x') geo.rotateY(-q);
    add(g, m, geo, x, y, z);
  }
  function screw(g, x, y, z) {
    drum(g, s, x, y, z, 3.2, 1.6);
    for (const a of [true, false]) box(g, b, x, y, z - 0.84, a ? 3.8 : 0.7, a ? 0.7 : 3.8, 0.1);
  }
  // Door with vertical hairline finish, recessed centre indicator and acoustic back.
  tiles.set(
    door.name,
    png(512, (u, v) => {
      const n = Math.round(
        207 +
          11 * Math.sin(201 * u + 1.1 * Math.sin(6.283 * v + 57 * u)) +
          14 * Math.sin(573 * u) +
          16 * Math.sin(1221 * u + 1.6 * Math.sin(v * 6.283 + 44 * u)) +
          11 * Math.sin(2797 * u),
      );
      return [n, n, n, 255];
    }),
  );
  const face = new T.Shape();
  face.moveTo(-119.7, -224.5);
  for (const [x, y] of [
    [119.7, -224.5],
    [119.7, 224.5],
    [1.6, 224.5],
    [1.6, 205],
    [0, 203.4],
    [-1.6, 205],
    [-1.6, 224.5],
    [-119.7, 224.5],
  ])
    face.lineTo(x, y);
  face.closePath();
  const skin = plate(face, 1.5, 0.18),
    uv = skin.attributes.uv;
  for (let i = 0; i < uv.count; i++) uv.setXY(i, uv.getX(i) / 208, uv.getY(i) / 450);
  add(front, door, skin, 0, 246, 272.75);
  box(front, s, 0, 246, 267.4, 239.6, 449, 9.2, 1.1);
  box(front, b, 0, 246, 260.7, 210, 428, 4.2, 1);
  box(front, b, 0, 460, 272.2, 3.4, 22, 0.4);
  for (const a of [-1, 1]) {
    box(front, s, a * 116, 246, 232, 7, 450, 4, 0.7);
    mesh(front, a * 110, 246, 247, 29, 439, 'x');
    for (let i = 0; i < 32; i++) {
      const geo = new T.BoxGeometry(8, 2.5, 29).rotateX(-0.055);
      add(front, s, geo, a * 115.5, 29 + i * 14, 248.4);
    }
    for (const y of [57, 435]) drum(front, s, a * 109, y, 260, 3.4, 35, 'y');
    const panel = a < 0 ? left : right;
    box(panel, p, a * 118.8, 245.5, -20, 2.4, 446, 497, 0.85);
    box(panel, b, a * 116.35, 245.5, -20, 2.45, 425, 475, 0.65);
    for (const y of [28, 463]) {
      box(panel, s, a * 114, y, -20, 7.2, 9, 494);
      box(tray, f, a * 105, y, -20, 10, 10, 493);
    }
    for (const z of [-261, 221]) box(tray, f, a * 106, 246, z, 9, 426, 11);
  }
  // Top panel, separate port strip and thin mounting frame.
  box(lid, p, 0, 472.5, -20.5, 239.8, 5, 498, 0.9);
  box(lid, b, 0, 469.6, -20.5, 230, 0.8, 491);
  box(lid, p, 0, 472.2, 251.5, 239.8, 4.4, 43.6, 0.8);
  for (const x of [-72, -59]) {
    drum(lid, trim, x, 474.55, 250, 2.95, 0.3, 'y');
    drum(lid, b, x, 474.76, 250, 2, 0.12, 'y');
  }
  for (const [x, r] of [
    [0, 11.5],
    [-47, 3.3],
  ]) {
    drum(lid, b, x, 474.5, 250, r, 0.2, 'y');
    drum(lid, f, x, 474.7, 250, r - 0.8, 0.3, 'y');
    drum(lid, s, x, 474.91, 250, r - 1.55, 0.18, 'y');
  }
  for (const x of [35, 47.5, 60, 72.5]) {
    box(lid, trim, x, 474.55, 250, 6, 0.3, 14, 0.14);
    box(lid, b, x, 474.75, 250, 5.1, 0.15, 13, 0.06);
    box(lid, f, x - 1.25, 474.87, 250, 1.35, 0.12, 11);
  }
  sheet(lid, trim, -35, 474.56, 250, 9.7, 3.7, 0.3, [], 'y', 1.8);
  sheet(lid, b, -35, 474.8, 250, 8.7, 2.8, 0.2, [], 'y', 1.37);
  box(lid, trim, -35, 474.95, 250, 6, 0.08, 0.55);
  sheet(tray, f, 0, 468, -21, 215, 490, 1.5, [[-20, 0, 144, 434, 6]], 'y');
  for (const x of [-72.5, 32.5]) box(tray, f, x, 468, -21, 4, 1.45, 435);
  sheet(tray, f, 0, 246, 227, 215, 438, 1.6, [[0, 0, 150, 422, 7]]);
  mesh(tray, 0, 246, 228, 151, 423);
  for (const x of [-63, 63]) box(tray, s, x, 246, 226, 5, 425, 1);
  // Removable bottom filter and four tapered plinths.
  sheet(floor, s, 0, 20, -4, 239, 530, 4, [[0, 0, 170, 477, 6]], 'y');
  mesh(floor, 0, 18, -4, 172, 479, 'y');
  for (const a of [-1, 1])
    for (const z of [-221, 210]) {
      const foot = new T.Shape();
      foot.moveTo(a * 65, 18);
      foot.lineTo(a * 113, 18);
      foot.lineTo(a * 111, 2);
      foot.lineTo(a * 79, 2);
      foot.closePath();
      add(floor, s, plate(foot, 37, 0.6), 0, 0, z);
      box(floor, b, a * 95, 1, z, 31, 2, 34, 0.8);
    }
  box(floor, b, 0, 19, 264, 176, 3, 6, 0.7);
  // Rear cutouts follow the existing board and PSU datums. Slot covers are removable.
  const cuts = [
    [65.5, 99, 49, 162, 1],
    [-30, 104, 137, 140, 9],
    [0, -183, 154, 89, 2],
    [10, -54, 140, 141, 3],
    [-86, -73, 44, 109, 2],
  ];
  sheet(rear, s, 0, 246, -268, 232, 450, 2, cuts);
  mesh(rear, -30, 350, -269.25, 138, 141, 'z', true);
  for (const x of [-74.5, 30.5])
    for (const y of [297.5, 402.5]) {
      box(rear, f, x, y, -270, 6, 25, 1.5, 0.65);
      box(rear, b, x, y, -270.82, 3, 20, 0.2);
    }
  for (let i = 0; i < 7; i++) {
    const y = 253 - i * 20.32;
    sheet(rear, f, 10, y, -269.7, 141, 19, 1.3, [[0, 0, 119, 12, 2]]);
    mesh(rear, 10, y, -268.9, 120, 13);
    screw(rear, 74, y, -271.1);
  }
  for (const x of [-96, -76]) {
    sheet(rear, f, x, 173, -269.7, 19, 112, 1.3, [[0, 0, 12, 98, 2]]);
    mesh(rear, x, 173, -268.9, 13, 99);
    screw(rear, x, 233, -270.5);
  }
  sheet(rear, f, 0, 63, -270, 172, 98, 2, [[0, 0, 152, 87, 1]]);
  for (const x of [-82, 82]) for (const y of [24, 102]) screw(rear, x, y, -271.8);
  for (const a of [-1, 1]) {
    box(rear, s, 114 * a, 245, -270, 5, 449, 3);
    box(rear, f, 103 * a, 448, -271.25, 22, 18, 4.5, 1.8);
    for (const y of [36, 247, 426]) screw(rear, 110 * a, y, -272.5);
  }
  // Backplate access, rolled cable grommets, stamped drive mounts and standoffs.
  sheet(
    tray,
    f,
    96,
    289,
    -104,
    326,
    346,
    2,
    [
      [-32, 45, 144, 128, 8],
      [139, 39, 29, 101, 6],
      [139, -82, 29, 101, 6],
      [-65, 154, 63, 14, 4],
      [43, 154, 60, 14, 4],
    ],
    'x',
  );
  for (const y of [328, 207]) {
    sheet(tray, b, 95, y, 35, 32, 105, 4, [[0, 0, 22, 92, 5]], 'x', 7);
    for (const a of [-1, 1]) {
      box(tray, b, 95, y, 35 + a * 5.85, 1, 92, 10.4);
      for (let i = -3; i <= 3; i++) box(tray, s, 94.4, y + i * 11, 35 + a * 5.85, 0.2, 0.85, 10.3);
    }
  }
  for (const y of [414, 259, 132])
    for (const z of [-245, -106, -24]) {
      drum(tray, f, 91.5, y, z, 3.5, 7, 'x');
      drum(tray, b, 87.9, y, z, 1.6, 0.2, 'x');
    }
  box(tray, s, 87, 289, 65, 19, 346, 12, 1.5);
  box(tray, f, 78, 289, 147, 2, 346, 153, 0.8);
  for (const z of [84, 210]) box(tray, s, 76, 289, z, 2, 332, 5, 0.7);
  for (const z of [-210, -124]) {
    sheet(tray, s, 100, 191, z, 75, 110, 2, [[0, 0, 48, 58, 4]], 'x', 3);
    for (const y of [150, 232])
      for (const offset of [-30, 30]) drum(tray, b, 102, y, z + offset, 2.5, 2, 'x');
  }
  // Ventilated PSU tunnel with sloping lip.
  box(psu, s, -106, 56, -22, 2, 68, 484);
  add(psu, f, new T.BoxGeometry(2, 27, 484).rotateZ(-0.78), -96, 99, -22);
  sheet(
    psu,
    f,
    4,
    109,
    -22,
    182,
    484,
    2,
    [
      [0, 84, 152, 273, 6],
      [0, -141, 152, 130, 5],
    ],
    'y',
  );
  mesh(psu, 4, 108, -106, 154, 275, 'y');
  mesh(psu, 4, 108, 119, 154, 132, 'y');
  for (const z of [-254, 210]) drum(psu, b, -108, 39, z, 3.6, 2, 'x');
  finish();
  lattice.finish();
}

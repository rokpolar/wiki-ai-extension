// Ridge PCIe 4.0, vertical stand. Fractal gallery and manual pp. 3, 6, 19–28.
// Panel pitches and bends estimated from orthographic views. All coordinates in mm.
import * as T from 'three';
import { rect, hole, plate, caseParts } from './case-parts.mjs';
import { RoundedBoxGeometry } from 'three/addons/geometries/RoundedBoxGeometry.js';
import { itxPosts } from './rear-panel.mjs';

export const ridgeMount = {
  board: [-39, 32, -167],
  gpu: [38, 224, -82.5],
  psu: [8, 49, 90],
  fanX: -44.3,
  fanY: 294,
  roof: 392.2,
};
const pi = Math.PI,
  signs = [-1, 1];
// Through-cut squares with independent wall normals. Only shared strips of sheet remain.
function grille(cols, rows, pitch, opening, t) {
  const pos = [],
    idx = [];
  function quad(a, b, c, d) {
    const n = pos.length / 3;
    pos.push(...a, ...b, ...c, ...d);
    idx.push(n, n + 1, n + 2, n, n + 2, n + 3);
  }
  const W = cols * pitch,
    H = rows * pitch;
  function strip(x, y, w, h) {
    for (const k of signs) {
      const z = (k * t) / 2;
      quad([x, y, z], [x + w * k, y, z], [x + w * k, y + h, z], [x, y + h, z]);
      if (k < 0) for (let i = pos.length - 12; i < pos.length; i += 3) pos[i] += w;
    }
  }
  for (let j = 0; j <= rows; j++) {
    const y = (j - rows / 2) * pitch;
    const gap = pitch - opening;
    strip(-W / 2, y - (j ? gap / 2 : 0), W, j === 0 || j === rows ? gap / 2 : gap);
    if (j === rows) break;
    const lo = y + gap / 2,
      hi = lo + opening;
    for (let i = 0; i <= cols; i++) {
      const x = (i - cols / 2) * pitch;
      strip(x - (i ? gap / 2 : 0), lo, i === 0 || i === cols ? gap / 2 : gap, opening);
      if (i === cols) break;
      const l = x + gap / 2,
        r = l + opening;
      const points = [
        [l, lo],
        [r, lo],
        [r, hi],
        [l, hi],
      ];
      for (let n = 0; n < 4; n++) {
        const a = points[n],
          b = points[(n + 1) % 4];
        quad([...a, t / 2], [...b, t / 2], [...b, -t / 2], [...a, -t / 2]);
      }
    }
  }
  const g = new T.BufferGeometry();
  g.setAttribute('position', new T.Float32BufferAttribute(pos, 3));
  g.setIndex(idx);
  g.computeVertexNormals();
  return g;
}
export function ridgeDetail(groups, { primary, cloth, frame, black, mat, group }) {
  const { front, rear, left, right, lid, floor, tray, psu } = groups;
  for (const g of Object.values(groups)) g.clear();
  const fan = group('F01_RidgeFans', 9, [-170, 0, 0]);
  for (const [part, travel] of [
    [front, [0, -145, 0]],
    [rear, [0, 120, 0]],
    [lid, [0, 0, 135]],
    [floor, [0, 0, -90]],
    [psu, [90, 0, 0]],
  ])
    part.userData.travel = travel;
  const steel = mat('SFF_Case_Fixed_Steel', 0x696a6e, 0.78, 0.34);
  const polymer = mat('SFF_Case_Fixed_Impeller', 0x24252a, 0.15, 0.45);
  const { add, box, drum, wire, finish } = caseParts(cloth);
  // Narrow vertical stand, rubber sole and two bridge feet.
  const base = rect(109, 373, 7);
  add(floor, primary, plate(base, 11, 0.5).rotateX(pi / 2), 0, 6.5, 0);
  for (const k of signs) {
    box(floor, black, 0, 0.5, k * 159, 94, 1, 34, 0.45);
    box(floor, primary, 0, 16.2, k * 111, 71, 8.4, 4, 1);
    for (const j of signs) drum(floor, steel, j * 29, 12.4, k * 111, 3, 1, 'y');
  }
  // Front aluminium surround and recessed textile insert.
  const bezel = rect(94, 374, 9);
  hole(bezel, 0, 10, 76.6, 335, 6);
  for (const [x, w, h, r] of [
    [-33, 9.5, 4, 1.98],
    [-17, 14.5, 6.6, 1],
    [0, 14, 14, 7],
    [17, 14.5, 6.6, 1],
    [33, 5.8, 5.8, 2.9],
  ])
    hole(bezel, x, -171, w, h, r);
  add(front, primary, plate(bezel, 9, 0.32), 0, 207.9, 172.65);
  const textile = plate(rect(75.6, 334, 5.8), 5, 0.24);
  const { position, uv } = textile.attributes;
  for (let i = 0; i < position.count; i++) uv.setXY(i, position.getX(i) / 18, position.getY(i) / 18);
  add(front, cloth, textile, 0, 217.9, 173.85);
  box(front, black, 0, 217.9, 168, 79, 338, 1);
  box(front, frame, 0, 37, 166, 83, 18, 5, 1);
  drum(front, black, 0, 36.9, 172.7, 6.58, 8.1);
  drum(front, primary, 0, 36.9, 175.9, 5.92, 3.2, 'z', 'case_power_button');
  for (const x of [-17, 17, -33]) {
    box(front, black, x, 36.9, 172.2, x === -33 ? 9 : 14, x === -33 ? 3.5 : 6.1, 8, 1);
    box(front, steel, x, 36.4, 176.3, x === -33 ? 6.5 : 11, 0.8, 0.55);
  }
  drum(front, steel, 33, 36.9, 173, 2.7, 8);
  drum(front, black, 33, 36.9, 174, 2.1, 6.3);
  // Left has one perforated field. Right has both GPU and ITX intake fields.
  for (const sign of signs) {
    const g = sign < 0 ? left : right;
    const side = rect(344, 350, 1.2);
    const fields =
      sign < 0
        ? [[296, 23]]
        : [
            [296, 23],
            [127, 29],
          ];
    for (const [y, rows] of fields) {
      hole(side, 0, y - 207.9, 305, rows * 5, 0);
      add(g, primary, grille(61, rows, 5, 2.95, 1.2).rotateY(pi / 2), 46.9 * sign, y, -4);
    }
    add(g, primary, plate(side, 1.2).rotateY(pi / 2), 46.9 * sign, 207.9, -4);
    for (const k of signs) {
      box(g, primary, sign * 43, 207.9 + k * 174, -4, 7, 1.3, 342);
      box(tray, frame, sign * 40, 207.9, k * 165, 5, 348, 5);
    }
  }
  for (const k of signs) {
    const g = k > 0 ? lid : floor,
      y = k > 0 ? 394.4 : 21.4;
    const p = rect(78, 344, 1);
    hole(p, 0, 0, 55, 290, 0);
    add(g, primary, plate(p, 2).rotateX(pi / 2), 0, y, -4);
    add(g, primary, grille(11, 58, 5, 3.05, 2).rotateX(pi / 2), 0, y, -4);
    for (const sign of signs) {
      const arc = new T.Shape();
      arc.absarc(0, 0, 8.5, 0, pi / 2, false);
      arc.absarc(0, 0, 6.5, pi / 2, 0, true);
      arc.closePath();
      add(
        g,
        primary,
        plate(arc, 344).rotateZ(((sign > 0 ? (k > 0 ? 0 : 3) : k > 0 ? 1 : 2) * pi) / 2),
        sign * 39,
        y - k * 7.5,
        -4,
      );
      box(g, primary, sign * 46.5, y - k * 10, -4, 2, 5, 344);
      box(g, frame, sign * 41.5, y - k * 4, -4, 3, 6, 336);
    }
  }
  // Roof rails and the 71.5 mm fixing pattern on the three 80 mm stations.
  for (const side of signs) {
    const rail = rect(6.5, 264, 1);
    for (const z of [-80, 0, 80]) for (const j of signs) hole(rail, 0, z + j * 35.75, 3.6, 6, 1.7);
    add(lid, frame, plate(rail, 1.2).rotateX(pi / 2), side * 35.75, 392.8, 0);
    for (const end of signs) box(lid, frame, side * 36, 390, end * 136, 10, 6, 8);
    // Recessed SSD sleds behind the front textile.
    const sled = rect(76, 105, 3);
    hole(sled, 0, 0, 62, 81, 3);
    for (const k of signs) for (const j of signs) hole(sled, k * 30, j * 46, 5, 3, 1.4);
    add(tray, frame, plate(sled, 1.6), 0, 151 + side * 55, 162);
  }
  // Rear aperture, inlet, expansion bays and stamped slots.
  const back = rect(87, 368, 6);
  const cut = (x, y, w, h, r) => hole(back, x, y - 207.9, w, h, r);
  cut(-17.4, 112, 46, 160, 1);
  cut(24, 46, 21, 26, 3);
  cut(8, 303, 60, 108, 2);
  cut(8, 364, 62, 12, 1);
  for (let i = 0; i < 28; i++) cut(24, 70 + 4.9 * i, 15, 2.7, 1.2);
  for (let i = 0; i < 29; i++) cut(-30, 238 + 4.8 * i, 12, 2.7, 1.2);
  for (let i = 0; i < 3; i++) for (const k of signs) cut(k * 17, 374 + i * 4.6, 31, 2.6, 1);
  add(rear, frame, plate(back, 1.5), 0, 207.9, -171);
  for (const k of signs) {
    box(rear, frame, k * 42, 207, -168, 3, 352, 6);
    drum(rear, steel, k * 40, 207, -174.5, 4, 6);
    drum(rear, black, k * 40, 207, -177.45, 1.65, 0.5);
  }
  for (let i = 0; i < 3; i++) {
    const slot = rect(18.8, 110, 1.6);
    for (let j = 0; j < 21; j++) hole(slot, 0, -48 + 4.7 * j, 12, 2.65, 1.2);
    add(rear, frame, plate(slot, 1.1), -12 + 20 * i, 303, -171.9, 'Ridge_slot_' + i);
    drum(rear, steel, -12 + 20 * i, 362, -169, 3.6, 6, 'y');
  }
  box(rear, black, 24, 46, -170.5, 20, 25, 6, 2);
  for (const y of [40, 46, 52]) box(rear, steel, y === 46 ? 27 : 22, y, -175, 4, 1.4, 3);
  for (const y of [30, 62]) drum(rear, steel, 24, y, -173, 2, 3);
  // Folded transverse crossmembers connect the side rails and removable riser.
  for (const k of signs) {
    for (const y of [30, 210, 382]) {
      const rail = rect(334, 12, 1.5);
      for (const z of [-122, -53, 53, 122]) hole(rail, z, 0, 39, 4, 1.9);
      add(tray, frame, plate(rail, 1.2).rotateY(pi / 2), k * 44.7, y, 0);
      for (const z of [-159, 159]) drum(tray, steel, k * 45.6, y, z, 2.5, 0.7, 'x');
    }
    box(tray, frame, k * 44.4, 208, 164, 2.3, 354, 6);
    box(tray, frame, k * 44.4, 208, -167, 2.3, 354, 5);
    for (const z of [-163, 163]) {
      box(tray, frame, k * 40, 207, z, 5, 8, 8);
      box(tray, frame, k * 40, 32, z, 6, 10, 8);
    }
  }
  // Removable upper crossbar with slotted cable passages.
  const bridge = rect(86, 134, 2);
  for (const z of [-52, -26, 0, 26, 52]) hole(bridge, 0, z, 58, 13, 3);
  add(tray, frame, plate(bridge, 2).rotateX(pi / 2), 0, 208, 88);
  const carrier = rect(150, 164, 4);
  hole(carrier, -48, 0, 28, 124, 4);
  for (const z of [-57, -19, 19, 57]) hole(carrier, 26, z, 64, 10, 4);
  for (const z of [-68, 68]) for (const y of [-68, 68]) hole(carrier, z, y, 5, 5, 2.45);
  add(tray, frame, plate(carrier, 1.4).rotateY(pi / 2), -36, 119, 88);
  for (const k of signs) {
    box(tray, frame, -40.5, 119, 88 + k * 72, 10, 164, 4);
    for (const y of [41, 194]) drum(tray, steel, -35, y, 88 + k * 69, 3, 1.8, 'x');
    box(tray, frame, -36, 203, 88 + k * 63, 3, 12, 9);
    box(tray, frame, -36, 33, 88 + k * 63, 3, 12, 9);
    box(tray, frame, -44.7, 297, 154 * k, 1.2, 162, 12);
    for (const y of [224, 364]) box(tray, frame, -44.6, y, 151 * k, 1.4, 11, 22);
  }
  // SFX intake faces the full mesh, AC end seated on the bottom bracket.
  const [px, py, pz] = ridgeMount.psu;
  const shelf = rect(70, 131, 2);
  hole(shelf, 0, 0, 55, 110, 3);
  add(psu, frame, plate(shelf, 2).rotateX(pi / 2), px, py - 1, pz, 'Ridge_SFX_seat');
  for (const k of signs) {
    box(psu, frame, px, 58, pz + k * 64, 70, 21, 2);
    box(psu, frame, -26, 109, pz + k * 64, 2, 124, 3);
    for (const j of signs) drum(psu, steel, px + j * 27, 46, pz + k * 59, 2.6, 2, 'y');
  }
  add(psu, black, new RoundedBoxGeometry(21, 20, 27, 2, 2), px - 1.25, 37.89, pz - 36, 'Ridge_AC_plug');
  for (const k of signs) box(psu, frame, -30, 57, pz + 64 * k, 12, 8, 2);
  wire(
    tray,
    black,
    [
      [24, 46, -166],
      [26, 38, -142],
      [27, 36, 23],
      [24, 37, 51],
      [12, 37, 54],
    ],
    3.5,
  );
  // ITX mounting rings, riser PCB and its two mating connectors.
  for (const [y, z] of itxPosts(ridgeMount.board, 1)) {
    drum(tray, steel, -42, y, z, 2.9, 6, 'x', 'Ridge_post_' + y + '_' + z);
    box(tray, frame, -45.5, y, z, 1, 10, 10);
  }
  for (const y of [38, 196]) box(tray, frame, -45.5, y, -82, 1, 9, 169);
  for (const z of [-146, -2]) box(tray, frame, -45.5, 117, z, 1, 154, 8);
  const [gx, gy, gz] = ridgeMount.gpu;
  box(tray, frame, 0, 210, gz, 85, 2, 132);
  add(tray, black, new RoundedBoxGeometry(10, 8, 99, 2, 1), gx, gy - 4, gz, 'Ridge_PCIe_seat');
  add(tray, black, new T.BoxGeometry(3, 18, 95), -30.36, 200, -78.5, 'Ridge_riser_input');
  box(tray, polymer, 0, 213, gz, 85, 4, 120);
  for (const z of [-136, -29]) drum(tray, steel, 38, 216, z, 2.6, 2, 'y');
  for (let j = 0; j < 26; j++) box(tray, steel, 38, 224.05, gz - 43 + j * 3.4, 0.8, 0.15, 1.2);
  for (const z of [-158, 10, 155]) box(tray, frame, 0, 210, z, 84, 6, 5);
  // Removable Aspect 140 assemblies. Blade sections twist from root to tip.
  for (const k of signs) {
    const x = ridgeMount.fanX,
      y = ridgeMount.fanY,
      z = k * 70;
    const surround = rect(139.8, 140, 5);
    surround.holes.push(new T.Path().absarc(0, 0, 67, 0, pi * 2));
    for (const a of signs) for (const b of signs) hole(surround, 62.25 * a, 62.25 * b, 5, 5, 2.5);
    add(
      fan,
      polymer,
      new T.ExtrudeGeometry(surround, { depth: 25, curveSegments: 28, bevelEnabled: false }).rotateY(pi / 2),
      x,
      y,
      z,
      'Ridge_fan_' + k,
    );
    drum(fan, polymer, x + 12, y, z, 18, 23, 'x');
    drum(fan, black, x + 0.45, y, z, 15, 0.7, 'x');
    for (const offset of [-2.2, 2.2]) {
      const mark = new T.BoxGeometry(0.2, 2.6, offset > 0 ? 10 : 7).rotateX(0.5);
      add(fan, steel, mark, x + 0.02, y + offset, z);
    }
    for (let i = 0; i < 7; i++) {
      const pts = [],
        idx = [];
      for (let j = 0; j <= 10; j++)
        for (let b = 0; b <= 5; b++) {
          const u = j / 10,
            v = b / 5 - 0.5,
            r = 16 + 49 * u - 5 * v * v;
          const a = (2 * pi * i) / 7 + 0.46 * u * u + v * (1.1 - 0.45 * u);
          pts.push(
            x + 12 + v * (20 - 7 * u) + 3 * Math.sin(pi * (v + 0.5)),
            y + r * Math.cos(a),
            z + r * Math.sin(a),
          );
          const n = j * 6 + b;
          if (j && b) idx.push(n - 7, n - 1, n, n - 7, n, n - 6);
        }
      const blade = new T.BufferGeometry();
      blade.setAttribute('position', new T.Float32BufferAttribute(pts, 3));
      blade.setIndex(idx);
      blade.computeVertexNormals();
      add(fan, polymer, blade, 0, 0, 0, 'Ridge_blades');
    }
    for (const a of signs)
      for (const b of signs) {
        wire(
          fan,
          polymer,
          [
            [x + 23, y + a * 10, z + b * 10],
            [x + 23, y + a * 51, z + b * 51],
          ],
          1.7,
        );
        drum(fan, steel, x - 1, y + 62.25 * a, z + 62.25 * b, 3, 2, 'x');
      }
  }
  polymer.side = T.DoubleSide;
  for (const k of signs) {
    const bar = rect(294, 14, 2);
    for (const center of [-70, 70]) {
      for (const j of signs) hole(bar, center + j * 62.25, 0, 10, 4, 2);
      hole(bar, center, 0, 75, 6, 3);
    }
    add(tray, frame, plate(bar, 1.4).rotateY(pi / 2), -45, 294 + 62.25 * k, 0);
    box(tray, frame, -45.2, 294, k * 144, 1.6, 130, 8);
  }
  finish();
}

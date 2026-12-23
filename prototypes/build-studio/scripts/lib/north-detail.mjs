// Standard North, gallery and manual p.6. Panel offsets estimated in mm.
// https://www.fractal-design.com/products/cases/north-series/
import * as T from 'three';
import { caseParts, rect, plate, hole } from './case-parts.mjs';
export function northDetail(
  { front, lid, floor, left, right, rear, tray, psu },
  { mat, primary: p, secondary: wood, black: b, perf, png, tiles, led },
) {
  const pi = Math.PI,
    q = pi / 2,
    trim = mat('SFF_North_Trim', 0xc89b61, 0.84, 0.26),
    leather = mat('North_Leather', 0x804526, 0, 0.66),
    glass = mat('SFF_Glass_North_LightTint', 0x656871, 0.08, 0.13),
    fan = mat('Aspect_Impeller', 0x303034, 0.13, 0.36);
  glass.transparent = true;
  glass.opacity = 0.27;
  glass.side = T.DoubleSide;
  const screen = perf.clone(),
    side = perf.clone();
  screen.name = 'SFF_North_Screen';
  side.name = 'SFF_North_Side';
  side.opacity = 0;
  for (const m of [screen, side]) tiles.set(m.name, tiles.get(perf.name));
  perf.name = 'North_Dust';
  tiles.set(perf.name, tiles.get('SFF_Perf_Mesh'));
  perf.color.set(0x19191b);
  wood.metalness = 0.01;
  wood.roughness = 0.53;
  tiles.set(
    wood.name,
    png(512, (x, y) => {
      const u = x + 0.004 * Math.sin(y * 2 * pi + x * 20) + 0.007 * Math.sin(4 * pi * y + 12 * x);
      const v = Math.round(
        214 +
          15 * Math.sin(493 * u) +
          12 * Math.sin(125 * u + Math.sin(80 * u)) +
          11 * Math.sin(1853 * u + 4 * y) +
          9 * Math.cos(3171 * x + 66 * y),
      );
      return [v, v, v, 255];
    }),
  );
  const { add, box, drum, finish } = caseParts(wood, perf, screen, side);
  function sheet(g, m, x, y, z, w, h, axis = 'z', pitch = 16) {
    const a = new T.PlaneGeometry(w, h),
      uv = a.attributes.uv;
    for (let i = 0; i < 4; i++) uv.setXY(i, (uv.getX(i) * w) / pitch, (uv.getY(i) * h) / pitch);
    if (axis === 'x') a.rotateY(q);
    if (axis === 'y') a.rotateX(-q);
    add(g, m, a, x, y, z);
  }
  left.name = left.userData.label = 'P04_North';
  front.userData.travel = [0, -145, 0];
  front.userData.travelSpace = 'blender';
  lid.userData.travel = [0, 0, 135];
  lid.userData.travelSpace = 'blender';
  floor.userData.travel = [0, 0, -90];
  floor.userData.travelSpace = 'blender';
  rear.userData.travel = [0, 120, 0];
  rear.userData.travelSpace = 'blender';
  const bezel = rect(214, 451, 10);
  hole(bezel, 0, 0, 192, 430, 7);
  add(front, p, plate(bezel, 24, 0.5), 0, 243, 211.5);
  const inset = rect(193, 431, 7);
  hole(inset, 0, 0, 183, 423, 5);
  add(front, b, plate(inset, 17), 0, 243, 211);
  sheet(front, perf, 0, 243, 204, 186, 426, 'z', 10);
  for (let i = 0; i < 10; i++) {
    const a = plate(rect(9.6, 424, 1), 13, 0.6),
      { position: v, uv } = a.attributes;
    for (let j = 0; j < v.count; j++) uv.setXY(j, i / 10 + v.getX(j) / 115, 0.5 + v.getY(j) / 428);
    add(front, wood, a, (i - 4.5) * 18.6, 243, 216.5, 'North_Timber_' + (i + 1));
  }
  const intake = rect(205, 442, 3);
  for (const y of [215, 355]) {
    hole(intake, 0, y - 241, 135, 135, 38);
    const frame = rect(140, 140, 5);
    hole(frame, 0, 0, 135, 135, 65);
    add(tray, b, plate(frame, 25), 0, y, 185, 'Aspect_140_' + y);
    drum(tray, b, 0, y, 185, 21, 24);
    drum(tray, fan, 0, y, 197, 16, 0.8);
    for (let i = 0; i < 7; i++) {
      const blade = new T.Shape();
      blade.moveTo(16, -7);
      blade.quadraticCurveTo(48, -32, 63, -16);
      blade.quadraticCurveTo(68, 1, 61, 22);
      blade.quadraticCurveTo(43, 2, 16, 6);
      add(
        tray,
        fan,
        plate(blade, 1.2)
          .rotateX(0.38)
          .rotateZ((i * 2 * pi) / 7),
        0,
        y,
        186,
      );
    }
    for (const x of [-62.25, 62.25])
      for (const t of [-62.25, 62.25]) {
        drum(tray, fan, x, y + t, 200, 4, 2);
        add(
          tray,
          b,
          new T.BoxGeometry(4, 77, 3).rotateZ((-Math.sign(x * t) * pi) / 4),
          x * 0.52,
          y + t * 0.52,
          174.5,
        );
      }
  }
  add(tray, p, plate(intake, 2), 0, 241, 198.5);
  for (const k of [-1, 1]) {
    box(tray, p, k * 100, 241, 187, 6, 443, 20, 1);
    box(tray, p, k * 100, 241, -214, 6, 443, 11, 1);
    box(tray, p, k * 98, 456, -11, 10, 14, 411, 1);
    box(tray, p, k * 98, 26, -11, 10, 12, 411, 1);
    for (const z of [-172, 154]) {
      drum(floor, b, k * 79, 2, z, 15, 4, 'y', 'Rubber_pads');
      drum(floor, trim, k * 79, 10.5, z, 16, 13, 'y');
      drum(floor, b, k * 79, 17, z, 17, 2, 'y');
    }
    for (const y of [42, 436]) drum(rear, b, k * 97, y, -221.5, 5, 4);
  }
  const base = rect(208, 419, 3);
  hole(base, 0, -116, 147, 160, 4);
  add(floor, p, plate(base, 2).rotateX(q), 0, 19, -10);
  sheet(floor, perf, 0, 17.5, -126, 150, 164, 'y');
  box(right, p, 106, 241, -10, 3, 446, 419, 1);
  box(left, p, -106, 241, 154, 3, 446, 91, 1);
  const rim = rect(327, 446, 2);
  hole(rim, 0, 0, 304, 421, 3);
  add(left, p, plate(rim, 3).rotateY(q), -106, 241, -55.5);
  box(left, glass, -105, 241, -55.5, 3, 424, 307);
  sheet(left, side, -106.6, 241, -55.5, 306, 423, 'x', 11);
  const top = rect(214, 420, 3);
  hole(top, 0, -40, 194, 321, 5);
  // North gallery, top I/O close-up. The lid's local Y becomes world Z.
  const ioZ = 158;
  const contact = mat('North_Contacts', 0xe7ad50, 0.8, 0.24);
  const ink = mat('North_Legends', 0x84878a, 0.1, 0.6);
  const socket = mat('North_Insulator', 0x090a0c, 0.08, 0.61);
  function circle(radius, x = 0, z = 0) {
    return new T.Shape(
      Array.from(
        { length: 64 },
        (_, i) => new T.Vector2(x + radius * Math.cos((i * pi) / 32), z + radius * Math.sin((i * pi) / 32)),
      ),
    );
  }
  function cut(x, w, d, r) {
    if (w === d) top.holes.push(circle(r, x, ioZ + 10));
    else hole(top, x, ioZ + 10, w, d, r);
  }
  function collar(x, w, d, r, thickness, y, height, m, name) {
    const profile = w === d ? circle(r) : rect(w, d, r);
    if (w === d) profile.holes.push(circle(r - thickness));
    else hole(profile, 0, 0, w - 2 * thickness, d - 2 * thickness, Math.max(0.08, r - thickness));
    add(lid, m, plate(profile, height, 0.055).rotateX(q), x, y, ioZ, name);
  }
  // Black recess and separate machined push button.
  cut(-66, 18, 18, 9);
  drum(lid, socket, -66, 465.5, ioZ, 8.85, 3, 'y');
  add(lid, trim, plate(circle(7.625), 2.2, 0.32).rotateX(q), -66, 467.75, ioZ, 'North_Power');
  const mark = new T.Shape();
  mark.moveTo(-1.15, 2.45);
  for (const [x, z] of [
    [-0.25, 0.25],
    [-1.3, 0.25],
    [0.85, -2.45],
    [0.2, -0.36],
    [1.36, -0.36],
  ])
    mark.lineTo(x, z);
  mark.closePath();
  add(lid, b, plate(mark, 0.15).rotateX(q), -66, 468.925, ioZ);
  for (const x of [-44, -29]) {
    cut(x, 7.65, 7.65, 3.825);
    collar(x, 7.35, 7.35, 3.675, 0.55, 466, 4, b, 'North_Jack_Gaskets');
    collar(x, 5.97, 5.97, 2.985, 1.1, 467.36, 1.4, trim, 'North_Jack_Rims');
    collar(x, 5.6, 5.6, 2.8, 0.92, 460.8, 11.7, socket, 'North_Jack_Bores');
    drum(lid, socket, x, 454.6, ioZ, 2.9, 0.9, 'y');
    for (const y of [458, 462, 465])
      add(lid, contact, new T.TorusGeometry(1.87, 0.13, 6, 28).rotateX(q), x, y, ioZ);
  }
  // Recessed connector shells. Keep the central blades clear of the lips.
  for (const x of [-11, 11, 32]) {
    const c = x === 32,
      w = c ? 9.25 : 14.1,
      d = c ? 3.65 : 6.55,
      r = c ? 1.82 : 0.58;
    const id = c ? 'USB_C' : x < 0 ? 'USB_A1' : 'USB_A2';
    cut(x, w + 1.55, d + 1.55, r + 0.75);
    collar(x, w + 1.25, d + 1.25, r + 0.625, 0.47, 465.95, 4, b, id + '_Surround');
    collar(x, w, d, r, 0.35, 467.39, 1.2, trim, id + '_Lip');
    const depth = c ? 7.5 : 13;
    collar(x, w, d, r, 0.35, 466.73 - depth / 2, depth, socket, id + '_Cavity');
    box(lid, socket, x, 466.3 - depth, ioZ, w, 0.9, d);
    const z = ioZ - (c ? 0 : 1.32);
    box(lid, fan, x, 466.8 - depth / 2, z, c ? 6.65 : 11.4, depth, c ? 0.68 : 1.65, 0.21);
    for (const sign of c ? [-1, 1] : [1]) {
      const n = c ? 12 : 4;
      for (let j = 0; j < n; j++) {
        const u = x + (j - (n - 1) / 2) * (c ? 0.5 : 2.52);
        box(lid, contact, u, 464.1, z + sign * (c ? 0.35 : 0.84), c ? 0.25 : 0.94, c ? 3.45 : 4.8, 0.09);
      }
    }
    if (!c)
      for (const offset of [-3.45, 3.45])
        box(lid, trim, x + offset, 463.6, ioZ + 2.79, 1.6, 3.9, 0.23, 0.1);
  }
  for (const [start, end] of [
    [-57, -47.83],
    [-40.17, -32.83],
    [-25.17, -18.83],
    [-3.17, 3.17],
    [18.83, 26.6],
    [37.4, 50],
  ])
    box(lid, socket, (start + end) / 2, 468.04, ioZ, end - start, 0.08, 1.05);
  hole(top, 62, 168, 23.9, 1.42, 0.4);
  box(lid, trim, 62, 467.72, ioZ, 23.6, 0.54, 1.1, 0.18);
  box(lid, led, 62, 468, ioZ, 22.6, 0.08, 0.44);
  // Printed headset, microphone and USB symbols on the front edge.
  const stroke = (x, z, u, v, width = 0.31) => {
    const geo = new T.BoxGeometry(Math.hypot(u - x, v - z), 0.06, width).rotateY(-Math.atan2(v - z, u - x));
    add(lid, ink, geo, (x + u) / 2, 468.04, (z + v) / 2);
  };
  function arc(x, z, r, angle) {
    add(lid, ink, new T.TorusGeometry(r, 0.15, 6, 28, pi).rotateZ(angle).rotateX(q), x, 468.04, z);
  }
  arc(-44, 166.7, 1.87, pi);
  for (const x of [-45.65, -42.35]) stroke(x, 166.5, x, 168.2, 0.74);
  arc(-29, 166.4, 1.55, 0);
  stroke(-29, 164.3, -29, 166.95, 1.36);
  stroke(-29, 168, -29, 168.9);
  stroke(-30, 168.9, -28, 168.9);
  for (const x of [-11, 11, 32]) {
    stroke(x, 165, x, 169);
    stroke(x, 168, x - 1.35, 166.75);
    stroke(x - 1.35, 166.75, x - 1.35, 165.75);
    stroke(x, 167.4, x + 1.25, 166.35);
    stroke(x + 1.25, 166.35, x + 1.25, 165.4, 0.53);
    drum(lid, ink, x, 468.04, 169, 0.48, 0.08, 'y');
    drum(lid, ink, x - 1.35, 468.04, 165.75, 0.34, 0.08, 'y');
    for (const k of [-1, 1]) stroke(x, 164.55, x + k * 0.54, 165.55);
  }
  add(lid, p, plate(top, 4, 0.12).rotateX(q), 0, 466, -10);
  sheet(lid, screen, 0, 467, -50, 196, 323, 'y', 11);
  for (const x of [-72.5, 32.5]) {
    const rail = rect(10, 289, 2);
    for (const z of [-102.5, 2.5, 17.5, 122.5]) hole(rail, 0, z - 10, 4, 13, 2);
    add(tray, p, plate(rail, 1).rotateX(q), x, 463.5, 10);
  }
  box(lid, leather, 0, 465, -208, 21, 4, 31, 1.9);
  drum(lid, trim, 0, 467, -198, 3, 0.8, 'y');
  const wall = rect(381, 343, 3);
  hole(wall, 89, 71, 146, 145, 6);
  for (const h of [-69, 68]) {
    hole(wall, -85, h, 37, 108, 7);
    const seal = rect(40, 112, 6);
    hole(seal, 0, 0, 6, 97, 2);
    add(tray, b, plate(seal, 4).rotateY(q), 83, 283 + h, 60);
  }
  add(tray, p, plate(wall, 2).rotateY(q), 83, 283, -25);
  for (const v of [7, 155, 298])
    for (const u of v === 298 ? [7, 155, 237] : [7, 237])
      drum(tray, trim, 78.75, 418 - v, u - 212.5, 3, 6.5, 'x', 'ATX_standoffs');
  for (const z of [-154, -70]) {
    const sled = rect(77, 112, 3);
    hole(sled, 0, 0, 51, 77, 4);
    add(tray, p, plate(sled, 3).rotateY(q), 86, 181, z);
    for (const t of [-30, 30]) for (const y of [134, 228]) drum(tray, b, 89, y, z + t, 2.6, 3, 'x');
  }
  // Removable drive trays on the floor, ahead of the PSU.
  for (const y of [24, 58]) {
    const sled = rect(114, 158, 4);
    hole(sled, 0, 0, 82, 113, 5);
    add(psu, p, plate(sled, 2).rotateX(q), 0, y, 46);
    for (const k of [-1, 1]) {
      box(psu, p, 56 * k, y + 10, 46, 2, 20, 157, 1);
      for (const z of [-15, 45, 99]) drum(psu, b, 58 * k, y + 9, z, 3, 2, 'x');
    }
  }
  box(psu, p, -99, 65, -42, 2, 90, 355, 1);
  box(psu, p, 0, 65, 134, 198, 90, 2);
  const deck = rect(198, 355, 1);
  hole(deck, 0, -77, 165, 163, 5);
  hole(deck, 29, 70, 83, 28, 5);
  add(psu, p, plate(deck, 2).rotateX(q), 0, 109, -42);
  sheet(psu, screen, 0, 109, -119, 168, 165, 'y');
  const back = rect(206, 444, 2);
  // The I/O shield and first expansion opening share an edge.
  back.holes.push(
    new T.Path(
      [
        [28.5, 178],
        [77.5, 178],
        [77.5, 18],
        [70.5, 18],
        [70.5, 5.2],
        [-75.5, 5.2],
        [-75.5, 24],
        [28.5, 24],
      ].map(([x, y]) => new T.Vector2(x, y)),
    ),
  );
  hole(back, 0, -178, 144, 79, 1);
  for (const x of [-73.5, 73.5]) for (const y of [22, 104]) drum(rear, b, x, y, -222.5, 2, 2);
  for (const x of [-76.5, 71.5]) box(rear, p, x, 193, -216, 2, 143, 9);
  for (const y of [222, 264]) box(rear, p, -24, y, -216, 103, 1.5, 9);
  hole(back, -34.5, 103, 119, 119, 9);
  sheet(rear, screen, -34.5, 344, -220.5, 120, 120);
  for (const x of [-87, 18]) for (const y of [291.5, 396.5]) drum(rear, b, x, y, -222.5, 3.5, 2);
  for (let i = 0; i < 7; i++) {
    const y = 255.6 - i * 20.32;
    if (i) hole(back, -2.5, y - 241, 146, 18.8, 1);
    if (i >= 2) sheet(rear, screen, -2.5, y, -220.5, 147, 19);
    drum(rear, b, -81, y, -222, 3.6, 3);
  }
  add(rear, p, plate(back, 1), 0, 241, -221);
  box(rear, p, -89, 193, -222, 6, 145, 2, 1);
  finish();
}

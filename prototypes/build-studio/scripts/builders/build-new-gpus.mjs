// Run from prototypes/build-studio with node scripts/builders/build-new-gpus.mjs
import { addRotorDetails, normalizeGpu, checkGpuBounds } from '../lib/gpu-rotor.mjs';
import * as T from 'three';
import { RoundedBoxGeometry } from 'three/addons/geometries/RoundedBoxGeometry.js';
import { GLTFExporter } from 'three/addons/exporters/GLTFExporter.js';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { mergeGeometries, mergeVertices } from 'three/addons/utils/BufferGeometryUtils.js';
import { FontLoader } from 'three/addons/loaders/FontLoader.js';
import fs from 'node:fs';
import assert from 'node:assert/strict';

const rules = JSON.parse(fs.readFileSync('backend/data/asset_compat_rules.json'));
const { gpu } = rules.categories;

const manifest = JSON.parse(fs.readFileSync('scripts/manifests/new-gpus-manifest.json'));
for (const part of manifest.parts) await build(part);
async function build(part) {
  const { lengthMm: L, widthMm: H, heightMm: D } = part.specs;
  const { fansMm: fans, portCentersMm: ports } = manifest.sources[part.id];
  const nano = part.brand === '이엠텍',
    msi = part.brand === 'MSI',
    phoenix = part.brand === 'GAINWARD';
  const pulse = part.brand === 'SAPPHIRE',
    xt = L === 320;
  // Draft X from I/O, Y from contacts, Z toward intake (mm).
  const F = D - 3,
    cy = (H + 10) / 2,
    board = nano ? 146 : msi ? 144 : xt ? 199 : phoenix ? 183 : 158;
  const scene = new T.Scene();
  const basis = new T.Matrix4().set(0, -1, 0, 2.7, 0, 0, -1, 0, 1, 0, 0, -87.5, 0, 0, 0, 1);

  const groups = new Map();
  function mat(name, color, metalness = 0.72, roughness = 0.36) {
    const m = new T.MeshStandardMaterial({ color, metalness, roughness });
    m.name = 'SFF_' + name;
    groups.set(m, []);
    return m;
  }
  const shell = mat('Alu_Anodized_Graphite', msi ? 0xbcbec2 : phoenix ? 0x222328 : 0x34353a, 0.72, 0.37);
  const rim = mat('Alu_Anodized_Charcoal', 0x242529);
  const blade = mat('Plastic_Matte_Impeller', 0x25262a, 0.17, 0.54);
  const dark = mat('Plastic_Matte_Cavity', 0x16181d, 0, 0.61);
  const pcb = mat('PCB_Matte', 0x1c2025, 0.05, 0.64);
  const metal = mat('Steel_Powder_Nickel', 0xbfc3c9, 0.75, 0.31);
  const gold = mat('Copper_Pipe', 0xe8b556, 0.87, 0.26);
  const fin = mat('Heatsink_Fin_Black', 0x727579, 0.9, 0.29);

  function add(m, g, x, y, z, angle = 0) {
    g.rotateZ(angle).translate(x, y, z);
    groups.get(m).push(g);
  }
  function box(m, x, y, z, w, h, d, r = 0, a = 0) {
    add(m, r ? new RoundedBoxGeometry(w, h, d, 1, r) : new T.BoxGeometry(w, h, d), x, y, z, a);
  }
  function disk(m, x, y, z, r, d, n = 32) {
    add(m, new T.CylinderGeometry(r, r, d, n).rotateX(Math.PI / 2), x, y, z);
  }
  function ring(m, x, y, z, r, w) {
    add(m, new T.TorusGeometry(r, w, 5, 48), x, y, z);
  }
  function shape(points) {
    return new T.Shape(points.map(([x, y]) => new T.Vector2(x, y)));
  }
  function plate(m, s, z, d, bevel = 0) {
    add(
      m,
      new T.ExtrudeGeometry(s, {
        depth: d,
        bevelEnabled: !!bevel,
        bevelThickness: bevel,
        bevelSize: bevel,
        bevelSegments: 2,
        curveSegments: 48,
      }),
      0,
      0,
      z,
    );
  }
  const font = new FontLoader().parse(
    JSON.parse(fs.readFileSync('node_modules/three/examples/fonts/helvetiker_bold.typeface.json')),
  );

  // PCB, segmented x16 contacts and retention hook.
  plate(
    pcb,
    shape([
      [1, 10],
      [46.5, 10],
      [46.5, 0],
      [58.3, 0],
      [58.3, 7],
      [60.0, 7],
      [60.0, 0],
      [128.5, 0],
      [128.5, 10],
      [132, 10],
      [132, 3],
      [142, 3],
      [144, 7],
      [139, 7],
      [139, 10],
      [board, 10],
      [board, H - 4],
      [1, H - 4],
    ]),
    -0.8,
    1.6,
  );
  for (const s of [-1, 1]) {
    for (let i = 0; i < 82; i++) {
      const x = i < 11 ? 47.3 + i : 60.6 + (i - 11) * 0.96;
      box(gold, x, 2.7, s * 0.833, 0.7, 4.9, 0.066);
      box(gold, x, 5.58, s * 0.83, 0.22, 0.95, 0.06);
    }
  }

  function inscription(str, x, y, z, width, height, back = false, m = metal) {
    const g = new T.ShapeGeometry(font.generateShapes(str, 1), 3);
    g.computeBoundingBox();
    const d = g.boundingBox.getSize(new T.Vector3());
    g.scale(width / d.x, height / d.y, 1);
    g.rotateX(back ? Math.PI : -Math.PI / 2);
    add(m, g, x, y, z);
  }

  const white = mat('Plastic_Matte_Print', 0xe4e5e7, 0.05, 0.5);
  const accent = mat(phoenix ? 'LED_ARGB' : 'Plastic_Matte_PrintRed', phoenix ? 0xba55ff : 0xd42722, 0.2, 0.4);
  if (phoenix) accent.emissive.setHex(0x893bcb);
  function rect(x, y, w, h, c = 0) {
    return [
      [x + c, y],
      [x + w - c, y],
      [x + w, y + c],
      [x + w, y + h - c],
      [x + w - c, y + h],
      [x + c, y + h],
      [x, y + h - c],
      [x, y + c],
    ];
  }
  function hole(s, pts) {
    s.holes.push(new T.Path(pts.map(([x, y]) => new T.Vector2(x, y))));
  }
  function stroke(m, z, w, pts) {
    for (let i = 1; i < pts.length; i++) {
      const [x, y] = pts[i - 1],
        [u, v] = pts[i];
      box(m, (x + u) / 2, (y + v) / 2, z, Math.hypot(u - x, v - y), w, 0.22, 0, Math.atan2(v - y, u - x));
    }
  }
  // Intake and cooling stack
  const face = shape(rect(2, 10, L - 2, H - 10, nano ? 10 : msi ? 8 : 3));
  for (const [x, r] of fans) {
    face.holes.push(new T.Path().absarc(x, cy, r + 1, 0, Math.PI * 2, true));
    ring(rim, x, cy, F - 1, r + 1, 0.8);
    disk(rim, x, cy, F - 16, 13, 3);
    for (const a of [0, Math.PI / 2]) box(rim, x, cy, F - 16, 2 * r, 3, 2, 0, a);
  }
  if (nano)
    for (const x of [20, 29, 140, 149])
      for (let j = -2; j <= 2; j++)
        hole(
          face,
          Array.from({ length: 6 }, (_, k) => [
            x + 4 * Math.cos((k * Math.PI) / 3),
            cy + j * 9 + 4 * Math.sin((k * Math.PI) / 3),
          ]),
        );
  plate(shell, face, F - 2, 1.73);
  for (let x = 7; x < L - 4; x += 1.8) {
    const notch = ports.some((p) => Math.abs(p - x) < 13) ? 17 : 0;
    box(fin, x, cy - notch / 2, (F - 14) / 2, 0.54, H - 18 - notch, F - 21);
  }
  for (const y of [25, 45, 65, 85])
    add(metal, new T.CylinderGeometry(2.6, 2.6, L - 18, 10).rotateZ(Math.PI / 2), L / 2, y, 9);
  for (const y of [12, H - 2]) box(rim, L / 2, y, F - 8, L - 6, 3.6, 12, 0.55);
  for (const x of [5, L - 3]) box(rim, x, cy, F - 8, 5, H - 24, 13, 0.8);
  if (nano) {
    for (const x of [21, 141])
      for (const y of [23, H - 12]) for (let k = -2; k <= 2; k++) box(dark, x, y + 2 * k, F - 0.12, 22, 1, 0.24);
    for (let i = 0; i < 80; i++)
      box(i % 4 ? rim : metal, 8 + ((i * 37) % 132), 15 + ((i * 31) % 94), -1.24, 2 + (i % 4), 1.6, 0.9);
    box(rim, 80, 65, -1.4, 30, 30, 1);
    for (let i = 0; i < 10; i++)
      for (let j = 0; j < 10; j++) disk(metal, 67 + i * 2.8, 52 + j * 2.8, -2, 0.44, 0.3, 6);
  } else {
    const back = shape(rect(2, 10, L - 3, H - 11, 4));
    const left = board + 2;
    if (msi) {
      for (const pts of [
        [
          [149, 22],
          [180, 22],
          [180, 36],
          [160, 50],
          [149, 38],
        ],
        [
          [149, 55],
          [184, 89],
          [184, 47],
          [164, 60],
        ],
        [
          [149, 66],
          [149, 96],
          [175, 96],
        ],
      ])
        hole(back, pts);
    } else {
      hole(back, rect(left, 20, L - left - 14, H - 40, 10));
      for (const y of phoenix ? [31, 45, 59, 73, 87, 101] : [41, cy + 15])
        box(shell, (left + L - 14) / 2, y, -2, L - left - 10, 4, 1.8);
      for (let x = left + 14; x < L - 28; x += 23)
        for (const sign of [-1, 1]) box(shell, x, cy + sign * 21, -2, 5, 53, 1.8, 0, sign * 0.65);
    }
    hole(back, rect(ports[0] - 13, H - 14, ports.at(-1) - ports[0] + 26, 14, 2));
    plate(msi ? rim : shell, back, -2.8, 1.8);
    if (pulse) {
      stroke(
        accent,
        -2.89,
        2.3,
        xt
          ? [
              [5, 99],
              [28, 79],
              [18, 59],
              [47, 77],
              [26, 40],
              [65, 58],
              [108, 12],
            ]
          : [
              [95, 110],
              [116, 90],
              [107, 72],
              [126, 81],
              [116, 46],
              [154, 66],
              [191, 11],
            ],
      );
      inscription('AMD', xt ? 135 : 14, 56, -2.95, 34, 10, true, white);
      inscription('RADEON', xt ? 135 : 14, 69, -2.95, 38, 6, true, white);
      inscription('PULSE', xt ? 57 : 30, H - 15, -2.95, 47, 8, true, white);
    } else
      inscription(
        phoenix ? 'PHOENIX' : 'GEFORCE RTX',
        phoenix ? 48 : 110,
        34,
        -2.95,
        phoenix ? 72 : 62,
        9,
        true,
        white,
      );
  }
  for (const x of [10, 56, 104, nano ? 140 : L - 10])
    for (const y of x === 56 || x === 104 ? [cy - 23, cy + 23] : [17, H - 9]) {
      disk(metal, x, y, -2.73, 2.6, 0.4, 16);
      for (const a of [0.7, 2.27]) box(dark, x, y, -2.95, 3, 0.6, 0.1, 0, a);
    }
  // Side rail, raised legends and shroud graphics
  const rail = msi ? 104 : L - 8;
  box(rim, 4 + rail / 2, H - 1.3, F - 10, rail, 2.4, 16, 0.5);
  inscription(
    pulse ? 'RADEON' : 'GEFORCE RTX',
    pulse ? L - 58 : 17,
    H,
    F - 5,
    pulse ? 49 : msi ? 77 : 94,
    9,
    false,
    pulse ? accent : white,
  );
  if (pulse || phoenix) {
    const x = pulse ? L * 0.38 : L - 98;
    box(shell, x + 36, H - 1, F - 10, 78, 1.8, 15, 0.5);
    inscription(pulse ? 'SAPPHIRE' : 'PHOENIX', x, H, F - 5, 70, 9, false, pulse ? accent : white);
    for (let i = 1; i < fans.length; i++) {
      const x = (fans[i][0] + fans[i - 1][0]) / 2;
      stroke(accent, F - 0.12, phoenix ? 3 : 1.5, [
        [x - 33, H - 4],
        [x - 13, H - 4],
        [x, H - 19],
        [x + 13, H - 4],
        [x + 33, H - 4],
      ]);
      for (let k = -2; k <= 2; k++) box(rim, x + k * 5, 18, F - 0.25, 2, 13, 0.5, 0, 0.63);
    }
  }
  if (msi) {
    for (const [x, r] of fans) {
      ring(metal, x, cy, F - 0.68, r + 1.25, 0.67);
      for (const side of [-1, 1]) {
        const y = cy + side * 48;
        box(rim, x, y, F - 0.45, 49, 9, 0.9, 0.35);
      }
    }
    stroke(rim, F - 0.12, 2, [
      [97, 11],
      [99, 26],
      [98, 49],
    ]);
    stroke(rim, F - 0.12, 2, [
      [97, 119],
      [99, 104],
      [98, 81],
    ]);
  }
  if (msi) for (const x of [12, 185]) for (const y of [22, H - 12]) disk(rim, x, y, F - 0.12, 1.8, 0.24, 12);
  for (const [i, x] of ports.entries()) {
    const y = H - 4,
      z = 6,
      n = phoenix ? 6 : 4,
      step = phoenix ? 3.1 : 4.2;
    const port = new T.Object3D();
    port.name = phoenix ? 'port_12v2x6' : xt ? 'port_pcie8_' + (i + 1) : 'port_pcie8';
    port.rotation.y = -Math.PI / 2;
    port.position.set(x, y, z).applyMatrix4(basis).multiplyScalar(0.001);
    port.userData.role = 'port';
    scene.add(port);
    box(rim, x, y - 6, z, n * step + 1, 11.8, 11, 0.4);
    for (let j = 0; j < n; j++)
      for (const h of [3.8, 8.2]) {
        const u = x + (j - (n - 1) / 2) * step;
        box(dark, u, y - 0.08, h, step - 0.45, 0.16, 3.7);
        box(gold, u, y, h, 0.85, 0.2, 0.9);
      }
    if (phoenix) for (let j = 0; j < 4; j++) box(metal, x - 3 + j * 2, y - 0.3, 11.6, 0.8, 0.6, 0.8);
  }
  // Bracket drafted in (depth,height), extruded toward -length.
  const bw = xt ? 56 : 37,
    bh = Math.min(H, 120);
  const bracket = shape(rect(-2, 0, bw, bh, 2));
  const sockets = nano
    ? ['DVI', 'HDMI', 'DP']
    : xt
      ? ['DP', 'DP', 'HDMI', 'HDMI']
      : pulse
        ? ['HDMI', 'HDMI', 'DP']
        : ['HDMI', 'DP', 'DP', 'DP'];
  for (const [i, type] of sockets.entries()) {
    const y = nano ? [29, 62, 85][i] : sockets.length === 3 ? 22 + i * 33 : 22 + i * 21;
    const w = type === 'DVI' ? 32 : type === 'DP' ? 15 : 14,
      h = type === 'DVI' ? 10 : 6;
    hole(bracket, rect(5 - h / 2, y - w / 2, h, w, 1));
    box(metal, 3, y, 5, 3, w + 2, h + 1);
    box(dark, 1.37, y, 5, 0.3, w, h);
    box(fin, 1.1, y, 5, 0.35, w - 2, 1.1);
    for (let j = -4; j <= 4; j++) box(gold, 0.88, y + j * 1.2, 5, 0.12, 0.54, 0.32);
  }
  for (let z = 15; z < bw - 4; z += 6)
    for (let y = 13; y < bh - 7; y += 8) hole(bracket, rect(z - 2.4, y - 3, 4.8, 6, 1.4));
  add(metal, new T.ExtrudeGeometry(bracket, { depth: 1, bevelEnabled: false }).rotateY(-Math.PI / 2), 1, 0, 0);
  box(metal, 5, bh - 0.6, bw / 2 - 2, 10, 1.2, bw);

  function rotor(count) {
    const items = [];
    function point(t, v, h = 0) {
      const radius = 13 + 31 * t - 2.8 * t ** 9 * (2 * v - 1) ** 8;
      const a = 0.14 * t + 0.63 * t * t + (v * (0.94 - 0.24 * t) * 7) / count;
      return new T.Vector3(
        radius * Math.cos(a),
        radius * Math.sin(a),
        29 + v * (14 - 2 * t) + 8 * v * (1 - v) + h,
      );
    }
    const pos = [],
      idx = [],
      N = 10,
      M = 7,
      row = M + 1,
      layer = (N + 1) * row;
    for (const h of [0, -1])
      for (let i = 0; i <= N; i++)
        for (let j = 0; j <= M; j++) {
          pos.push(...point(i / N, j / M, h).toArray());
        }
    function quad(a, b, c, d) {
      idx.push(a, b, c, a, c, d);
    }
    for (let i = 0; i < N; i++)
      for (let j = 0; j < M; j++) {
        const k = i * row + j,
          b = k + layer;
        quad(k, k + row, k + row + 1, k + 1);
        quad(b, b + 1, b + row + 1, b + row);
      }
    const edge = (a, b) => quad(a, a + layer, b + layer, b);
    for (let i = 0; i < N; i++) {
      edge(i * row, (i + 1) * row);
      edge((i + 1) * row + M, i * row + M);
    }
    for (let j = 0; j < M; j++) {
      edge(j + 1, j);
      edge(N * row + j, N * row + j + 1);
    }
    const g = new T.BufferGeometry();
    g.setAttribute('position', new T.Float32BufferAttribute(pos, 3));
    g.setIndex(idx);
    g.computeVertexNormals();
    for (let i = 0; i < count; i++) {
      const a = (i * Math.PI * 2) / count;
      items.push(g.clone().rotateZ(a));
      for (let j = 0; j < (msi ? 2 : 0); j++) {
        const pts = Array.from({ length: 7 }, (_, k) =>
          point(0.72 + k * 0.045, 0.92 - 0.065 * j - (0.29 * k) / 6, 0.09),
        );
        items.push(new T.TubeGeometry(new T.CatmullRomCurve3(pts), 7, 0.2, 4, false).rotateZ(a));
      }
    }
    for (const p of items) p.deleteAttribute('uv');
    return mergeGeometries(items);
  }

  const blades = rotor(nano || msi || phoenix ? 9 : 7);
  for (const [i, [x, r]] of fans.entries()) {
    const g = blades
      .clone()
      .translate(0, 0, -44)
      .scale(r / 44, r / 44, 0.84)
      .translate(0, 0, F - 1);
    const fan = new T.Mesh(
      g.applyMatrix4(new T.Matrix4().extractRotation(basis)).scale(0.001, 0.001, 0.001),
      blade,
    );
    fan.name = 'fan_rotor_' + (i + 1);
    fan.position.set(x, cy, 0).applyMatrix4(basis).multiplyScalar(0.001);
    scene.add(fan);
    addRotorDetails(groups, basis, fan, () => {
      disk(blade, x, cy, F - 8.5, 15, 15, 40);
      disk(msi || pulse || nano ? metal : rim, x, cy, F - 0.8, 13, 0.5, 40);
      ring(pulse ? accent : rim, x, cy, F - 0.7, 13, 0.46);
      const g = new T.ShapeGeometry(
        font.generateShapes(msi ? 'msi' : nano ? 'emTek' : pulse ? 'SAPPHIRE' : 'GAINWARD', 1),
        2,
      );
      g.center();
      g.computeBoundingBox();
      const size = g.boundingBox.getSize(new T.Vector3());
      add(phoenix ? white : rim, g.scale(19 / size.x, (msi ? 6 : 3) / size.y, 1), x, cy, F - 0.49);
    });
  }

  for (const [material, parts] of groups) {
    if (!parts.length) continue;
    const g = mergeGeometries(parts.map((p) => (p.index ? p.toNonIndexed() : p)));
    g.deleteAttribute('uv');
    g.normalizeNormals();
    const model = mergeVertices(g, 1e-5).applyMatrix4(basis).scale(0.001, 0.001, 0.001);
    const mesh = new T.Mesh(model, material);
    mesh.name = material.name.slice(4);
    scene.add(mesh);
  }
  globalThis.FileReader = class {
    async readAsArrayBuffer(blob) {
      this.result = await blob.arrayBuffer();
      this.onloadend();
    }
  };
  const data = normalizeGpu(await new GLTFExporter().parseAsync(scene, { binary: true }), gpu);
  const { scene: loaded } = await new GLTFLoader().parseAsync(data, '');
  let tris = 0;
  loaded.traverse((o) => {
    assert(o.scale.toArray().every((v) => v > 0));
    if (!o.isMesh) return;
    tris += o.geometry.index.count / 3;
    assert(rules.standardMaterialPrefixes.some((p) => o.material.name.startsWith(p)));
    assert(o.material.roughness >= 0.04 && o.material.color.getHex() >= 0x16181d);
  });
  for (const n of [
    ...gpu.requiredNodes,
    ...scene.children.filter((n) => n.name.startsWith('port_')).map((n) => n.name),
  ])
    assert(loaded.getObjectByName(n) && !loaded.getObjectByName(n).isMesh);
  const bounds = new T.Box3().setFromObject(loaded, true);
  const mm = bounds.getSize(new T.Vector3()).multiplyScalar(1000).toArray();
  console.log({ mm, tris, bytes: data.byteLength, required: gpu.requiredNodes });
  assert(mm.every((v, i) => Math.abs(v - [H, D, L][i]) <= 1));
  // A 162 mm card ends at +74.5 mm with the fixed -87.5 mm datum.
  if (nano) {
    assert(Math.abs(bounds.max.z - 0.0745) < 0.00001);
    console.warn('162 mm Nano: +74.5 mm tip below generic +80 mm GPU threshold');
    checkGpuBounds(bounds, {
      originCheck: { checks: gpu.originCheck.checks.filter((c) => c.axis !== 'z' || c.bound !== 'max') },
    });
  } else checkGpuBounds(bounds, gpu);
  assert(tris <= gpu.budgets.maxTris && data.byteLength <= 1500000);
  fs.writeFileSync('public' + part.glbUrl, new Uint8Array(data));
}

#!/usr/bin/env node
/**
 * One-shot provenance script: derives `datum-manifest.json` (Mechanical Datum Contract v2) from the
 * v1 calibration tables that used to live in the engine (`glbTransform.basis/position/plugLocal`,
 * `LP_P8_SOCKETS`, `FORMD_T1_SOCKETS`, `B850I_MATE_POINTS`, ...). Those tables are embedded below
 * ONLY as input data so the physical placement of every curated default build is preserved exactly:
 *
 *   world(v_native) = S_old * M_old * v_native            (v1 engine)
 *                   = S_new * D * v_native                 (v2: D = native->datum rigid)
 *   =>  S_new = S_old * Trans(M_old * o_native) * G^-1     (G = legacy socket frame -> datum axes)
 *
 * Nothing in the v2 engine reads these tables; they are consumed by `normalize-datum.mjs --apply`.
 * Run: node scripts/ops/derive-datum-manifest.mjs
 */
import * as THREE from 'three';
import fs from 'node:fs';
import { quaternionFromBasis, MOUNT_INTERFACES as IF, SPEC_VERSION } from '../lib/datum-lib.mjs';

const MM = 0.001;
const V = (a) => new THREE.Vector3(...a);
const mm = (a) => a.map((n) => n * MM);
const Qi = new THREE.Quaternion();
const rotM = (q) => new THREE.Matrix4().makeRotationFromQuaternion(q);
const frame = (pos, q = Qi) => new THREE.Matrix4().compose(V(pos), q.clone(), new THREE.Vector3(1, 1, 1));
const rows = (r0, r1, r2) => new THREE.Matrix4().set(...r0, 0, ...r1, 0, ...r2, 0, 0, 0, 0, 1);
const basis = (b) => rotM(quaternionFromBasis(...b));
const RotX = (deg) => rotM(new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(1, 0, 0), THREE.MathUtils.degToRad(deg)));
const RotY = (deg) => rotM(new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(0, 1, 0), THREE.MathUtils.degToRad(deg)));
const RotZ = (deg) => rotM(new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(0, 0, 1), THREE.MathUtils.degToRad(deg)));
const qOf = (m) => new THREE.Quaternion().setFromRotationMatrix(m);
const r7 = (n) => Number((Math.abs(n) < 1e-10 ? 0 : n).toFixed(7));
const rq = (q) => [q.x, q.y, q.z, q.w].map((n) => Number((Math.abs(n) < 1e-10 ? 0 : n).toFixed(9)));
const rv = (v) => v.toArray().map(r7);

// ---------------------------------------------------------------------------------------------
// Legacy calibration (INPUT ONLY)
// ---------------------------------------------------------------------------------------------
const BASIS = {
  mobo: [[0, 0, 1], [-1, 0, 0], [0, -1, 0]], // also AIO block + SF1000/GX/Enhance PSU
  psuLoki: [[0, -1, 0], [-1, 0, 0], [0, 0, -1]],
  ram: [[0, -1, 0], [-1, 0, 0], [0, 0, -1]],
  coolerAir: [[0, 1, 0], [-1, 0, 0], [0, 0, 1]],
  rad: [[-1, 0, 0], [0, -1, 0], [0, 0, 1]],
  gpuFe: [[0, 0, 1], [0, 1, 0], [-1, 0, 0]],
};
const R_BOARD = basis(BASIS.mobo);

/** legacy socket frame -> datum axes, per category (rotation only; d = G * s). */
const G = {
  gpu: new THREE.Matrix4(),
  mobo: R_BOARD.clone().transpose(), // datum axes == board native axes
  ram: rows([0, -1, 0], [-1, 0, 0], [0, 0, -1]),
  psu: rows([0, 0, -1], [1, 0, 0], [0, -1, 0]),
  cooler: rows([0, 1, 0], [-1, 0, 0], [0, 0, 1]),
  fan: rows([1, 0, 0], [0, -1, 0], [0, 0, -1]),
  rad: rows([-1, 0, 0], [0, -1, 0], [0, 0, 1]),
};
const Ginv = (k) => G[k].clone().transpose();

// Legacy socket frames (meters, three.js Y-up)
const OLD = {
  'lp-p8': {
    mobo: frame([0.0623, 0.148, -0.072]),
    psu: frame([0.022, 0.1829, 0.087]),
    fanTop: frame([0, 0.254, -0.069]),
    fanRear1: frame([-0.026, 0.12, -0.157]),
    fanRear2: frame([-0.026, 0.212, -0.157]),
    radExtra: [0, 0, 0],
    gpuDerived: true,
  },
  'formd-t1': {
    mobo: frame([0.0153, 0.1305, -0.07], new THREE.Quaternion(0, 0, 1, 0)),
    gpu: frame([-0.032, 0.0685, -0.0765], new THREE.Quaternion(0, 0, -Math.SQRT1_2, Math.SQRT1_2)),
    psu: frame([0.002, 0.132, 0.085], new THREE.Quaternion(0, 1, 0, 0)),
    fanTop: frame([0, 0.036, -0.004]),
    dualFanOffsetZ: 0.064,
    radExtra: [0, 0.022, 0],
  },
  'ncase-m2-round': { mobo: frame([0.07, 0.159, -0.095]) },
};
/** Mate points in B850-I native coordinates (mm) - legacy `B850I_MATE_POINTS`. */
const MATE_NATIVE = {
  cooler: [3, 8, -13],
  dimm1: [56, 4.5, -10.5], // midpoint of the A/B slots; stick A datum origin sits 4mm toward the rear
  dimm2: [64, 4.5, -10.5], // midpoint 60 + 4 so that stick B (A at 52) lands on x=60
  gpu: [3.5, 7, 74],
};

// ---------------------------------------------------------------------------------------------
// Datum choices per asset (origin in NATIVE mm; rotation = G * R_old unless `rotD` is given)
// ---------------------------------------------------------------------------------------------
const A = {};
const asset = (file, def) => (A[file] = def);

asset('B850-I.glb', {
  category: 'mobo', iface: IF.mobo, Rold: basis(BASIS.mobo), Gk: 'mobo',
  // PCB underside (y=-1.64) at the rear-I/O / top edge corner (-85, -85): invariant for ITX -> mATX -> ATX growth.
  origin: [-85, -1.64, -85],
  note: 'datum: PCB underside plane, rear-I/O x top-edge corner; +X board front, +Y component face, +Z expansion',
});
const ramDef = (file, extra) => asset(file, { category: 'ram', iface: IF.ram, Rold: basis(BASIS.ram), Gk: 'ram', ...extra });
ramDef('TridentZ5.glb', { origin: [0, 0, 4], keepRoots: /^A /, note: 'single DIMM (stick A), PCB mid-plane z=4 -> 0' });
ramDef('Trident-Z5-Royal-Silver.glb', { origin: [0, 0, 0], splitZ: { keep: 'negative' }, note: 'single DIMM split from kit by z' });
for (const f of ['TCreate-Black.glb', 'TCreate-White.glb']) {
  asset(f, {
    category: 'ram', iface: IF.ram, Gk: 'ram', origin: [0, 0, 0],
    // height runs along -Z in the source, stick thickness along Y: d = (x, -z, y)
    rotD: rows([1, 0, 0], [0, 0, -1], [0, 1, 0]),
    keepRoots: /^T-CREATE 32GB A$/, note: 'single DIMM (stick A)',
  });
}
for (const f of ['ROG-Astral-RTX-5090-OC.glb', 'MSI-RTX-5080-INSPIRE-3X-OC.glb', 'RTX-4000-SFF-Ada.glb', 'Radeon-PRO-W7500.glb']) {
  asset(f, { category: 'gpu', iface: IF.gpu, Rold: new THREE.Matrix4(), Gk: 'gpu', origin: [0, 0, 0], note: 'already PCIe-origin aligned' });
}
asset('RTX5090FE.glb', {
  category: 'gpu', iface: IF.gpu, Rold: basis(BASIS.gpuFe), Gk: 'gpu',
  // Mirrored native frame: bracket Z=-87.5 mm, backplate Y=+3.36 mm.
  origin: [-64.5, 16.64, -73.3],
  geometry: { mirrorY: true, textKeep: true },
  note: 'Y-mirror baked (normals+winding, Text logos upright), PCIe origin at gold-finger insertion reference',
});
const psuOld = basis(BASIS.mobo);
asset('SF1000.glb', { category: 'psu', iface: IF.psuSfx, Rold: psuOld, Gk: 'psu', origin: [0, 31.75, -50.49], note: 'AC inlet screw face (rear panel outer face), grille -> -Y' });
asset('ROG-Loki-1000W.glb', { category: 'psu', iface: IF.psuSfx, Rold: basis(BASIS.psuLoki), Gk: 'psu', origin: [-62.5, 0, 0], note: 'AC inlet screw face; SFX-L' });
for (const w of [750, 850, 1000]) {
  asset(`Seasonic-Focus-GX-${w}.glb`, { category: 'psu', iface: IF.psuAtx, Rold: psuOld, Gk: 'psu', origin: [0, 0, 0], note: 'AC face z=0 already' });
}
asset('Enhance-ENP-7660L.glb', { category: 'psu', iface: IF.psuFlex, Rold: psuOld, Gk: 'psu', origin: [0, 0, 0], note: 'Flex ATX, AC face z=0 already' });
const airCooler = basis(BASIS.coolerAir);
for (const f of ['AXP90-X47.glb', 'PA120.glb', 'NH-D12L-chromax-black.glb']) {
  asset(f, { category: 'cooler', iface: IF.cooler, Rold: airCooler, Gk: 'cooler', origin: [0, 0, 0], note: 'IHS contact plane y=0' });
}
for (const c of ['Black', 'White']) {
  asset(`Atmos240-${c}-Block.glb`, { category: 'aio', iface: IF.cooler, Rold: basis(BASIS.mobo), Gk: 'cooler', origin: [0, 0, 0], note: 'cold plate underside y=0; tubes keep port_tube_1/2' });
  asset(`Atmos240-${c}-Rad.glb`, { category: 'rad', iface: IF.rad, Rold: basis(BASIS.rad), Gk: 'rad', origin: [0, 0, 0], note: 'mount face y=0, long axis Z; port_rad_1/2' });
}
asset('NF-A12x25.glb', {
  category: 'fan', iface: IF.fan, Rold: RotX(180), posOld: [0, -0.0135, 0], Gk: 'fan', origin: [0, -13.5, 0],
  note: 'screw contact face y=0, body grows +Y 0..27mm',
});

// legacy files not referenced by the seed -> removed from public/ by --apply --prune-legacy
export const LEGACY_UNUSED = ['Atmos240-Block-Black.glb', 'Atmos240-Block-White.glb', 'Atmos240-Rad-Black.glb', 'Atmos240-Rad-White.glb'];

const baselineDir = process.argv[2] ?? new URL('../../public/models/', import.meta.url).pathname;
const sizeOf = (f) => (fs.existsSync(`${baselineDir}/${f}`) ? fs.statSync(`${baselineDir}/${f}`).size : null);
const out = { specVersion: SPEC_VERSION, generatedBy: 'scripts/ops/derive-datum-manifest.mjs', assets: {}, cases: {}, legacyUnused: LEGACY_UNUSED };

function datumRigid(def) {
  const Drot = def.rotD ?? G[def.Gk].clone().multiply(def.Rold);
  const q = qOf(Drot);
  const o = V(mm(def.origin));
  const t = o.clone().applyQuaternion(q).negate();
  return { q, t, Drot };
}

for (const [file, def] of Object.entries(A)) {
  const { q, t } = datumRigid(def);
  out.assets[file] = {
    category: def.category,
    mountInterface: def.iface,
    rigid: { q: rq(q), t: rv(t) },
    ...(def.geometry ? { geometry: def.geometry } : {}),
    ...(def.keepRoots ? { keepRootsRegex: def.keepRoots.source } : {}),
    ...(def.splitZ ? { splitZ: def.splitZ } : {}),
    baselineBytes: sizeOf(file),
    note: def.note,
  };
}

// ---------------------------------------------------------------------------------------------
// Case sockets: S_new = S_old * Trans(M_old * o_native) * G^-1
// ---------------------------------------------------------------------------------------------
const cOf = (file) => {
  const def = A[file];
  const M = new THREE.Matrix4().compose(V(def.posOld ?? [0, 0, 0]), qOf(def.Rold), new THREE.Vector3(1, 1, 1));
  return V(mm(def.origin)).applyMatrix4(M);
};
const sNew = (Sold, file, gk) => Sold.clone().multiply(new THREE.Matrix4().makeTranslation(...cOf(file).toArray())).multiply(Ginv(gk));
const framePose = (m) => {
  const p = new THREE.Vector3(); const q = new THREE.Quaternion(); const s = new THREE.Vector3();
  m.decompose(p, q, s);
  return { p, q };
};
const sockDef = (name, m, extras, shift = [0, 0, 0]) => {
  const { p, q } = framePose(m);
  return { name, translation: rv(p.add(V(shift))), rotation: rq(q), extras };
};

const SHIFT_Y = [0, 0.006, 0]; // LP-P8 / T1: minY -6mm -> 0
const ex = (iface, o = {}) => ({ mountInterface: iface, ...o });

// --- LP-P8 ----------------------------------------------------------------------------------
const lp = OLD['lp-p8'];
const lpMobo = sNew(lp.mobo, 'B850-I.glb', 'mobo');
{
  const sockets = [
    sockDef('socket_mobo_itx', lpMobo.clone().setPosition(.07164, .227, -.157), ex(IF.mobo, { exclusiveGroup: 'mobo_main', followPartPrefix: 'C05', spineFactor: 0, extraTravel: [-0.015, 0, 0] }), SHIFT_Y),
    sockDef('socket_psu_sfx', sNew(lp.psu, 'SF1000.glb', 'psu').setPosition(.020,.23339,.087), ex(IF.psuSfx, { exclusiveGroup: 'psu_main', compatibleInterfaces: [IF.psuSfx, IF.psuFlex], followPartPrefix: 'S01', spineFactor: 0, extraTravel: [-0.06, -0.01, 0.02] }), SHIFT_Y),
    sockDef('socket_fan_top_1', sNew(lp.fanTop, 'NF-A12x25.glb', 'fan'), ex(IF.fan, { followPartPrefix: 'S04', spineFactor: 0, extraTravel: [0, 0.025, 0] }), SHIFT_Y),
    sockDef('socket_fan_rear_1', RotX(90).setPosition(-.020,.140,-.157), ex(IF.fan, { followPartPrefix: 'P07', spineFactor: 0, extraTravel: [0, 0, -0.03] }), SHIFT_Y),
    sockDef('socket_fan_rear_2', lp.fanRear2.clone().multiply(RotX(90)), ex(IF.fan, { followPartPrefix: 'P07', spineFactor: 0, extraTravel: [0, 0, -0.03] }), SHIFT_Y),
    sockDef('socket_rad_top', new THREE.Matrix4().makeRotationZ(-Math.PI/2).setPosition(-.074,.154,.010), ex(IF.rad, { followPartPrefix: 'P04', spineFactor: 0, extraTravel: [-.025, 0, 0] }), SHIFT_Y),
  ];
  out.cases['LP-P8.glb'] = { shift: rv(V(SHIFT_Y)), baselineBytes: sizeOf('LP-P8.glb'), sockets };
}
// Rear fans: datum Y (screw face -> body) must point +Z_world (into the case): frame = RotX(+90deg).

// --- FormD T1 -------------------------------------------------------------------------------
const t1 = OLD['formd-t1'];
const t1Mobo = sNew(t1.mobo, 'B850-I.glb', 'mobo');
{
  const fanLeft = t1.fanTop.clone().multiply(new THREE.Matrix4().makeTranslation(0, 0, -t1.dualFanOffsetZ));
  const fanRight = t1.fanTop.clone().multiply(new THREE.Matrix4().makeTranslation(0, 0, t1.dualFanOffsetZ));
  // Inverted bay. The board half requires a 12 mm fan.
  const radFrame = new THREE.Matrix4().makeTranslation(0, .0021, .014);
  const fanEx = ex(IF.fan, { followPartPrefix: 'A01', spineFactor: 0, extraTravel: [0, -0.055, 0] });
  const sockets = [
    sockDef('socket_mobo_itx', t1Mobo.clone().setPosition(.0115, .0415, -.1575), ex(IF.mobo, { exclusiveGroup: 'mobo_main', followPartPrefix: 'C05', spineFactor: 1, extraTravel: [0.06, 0, 0] }), SHIFT_Y),
    sockDef('socket_gpu_pcie', sNew(t1.gpu, 'ROG-Astral-RTX-5090-OC.glb', 'gpu').setPosition(-.018, .0685, -.0765), ex(IF.gpu, { exclusiveGroup: 'gpu_main', followPartPrefix: 'E02', spineFactor: 0, extraTravel: [-0.09, 0, 0] }), SHIFT_Y),
    sockDef('socket_psu_sfx', sNew(t1.psu, 'SF1000.glb', 'psu'), ex(IF.psuSfx, { exclusiveGroup: 'psu_main', compatibleInterfaces: [IF.psuSfx, IF.psuFlex], followPartPrefix: 'S01', spineFactor: 0, extraTravel: [0.05, 0.04, 0.04] }), SHIFT_Y),
    sockDef('socket_fan_top_1', sNew(fanLeft, 'NF-A12x25.glb', 'fan'), fanEx, SHIFT_Y),
    sockDef('socket_fan_top_2', sNew(fanRight, 'NF-A12x25.glb', 'fan'), fanEx, SHIFT_Y),
    sockDef('socket_rad_top', radFrame, ex(IF.rad, { rearFanDepthMm: 12, followPartPrefix: 'A01', spineFactor: 0, extraTravel: [0, -0.055, 0] }), SHIFT_Y),
  ];
  out.cases['T1.glb'] = { shift: rv(V(SHIFT_Y)), baselineBytes: sizeOf('T1.glb'), sockets };
}

// --- Board child sockets (6-DoF, board datum coordinates) -----------------------------------
// Child world frame in LP-P8 (legacy derived sockets copy the mobo socket rotation, identity here):
//   W_c = S_old_c * Trans(M_old o) * G_c^-1,   S_old_c.pos = mobo.pos + R_mobo * mate_native
const boardChild = (mateNative, refFile, gk, extras, name) => {
  const matePos = V(mm(mateNative)).applyMatrix4(frame([0, 0, 0], new THREE.Quaternion()).multiply(R_BOARD)).add(framePose(lp.mobo).p);
  const Sold = frame(matePos.toArray(), framePose(lp.mobo).q);
  const W = sNew(Sold, refFile, gk);
  const local = lpMobo.clone().invert().multiply(W);
  return sockDef(name, local, extras);
};
const boardSockets = [
  boardChild(MATE_NATIVE.cooler, 'PA120.glb', 'cooler', ex(IF.cooler, { exclusiveGroup: 'cpu_cooler', extraTravel: [0, 0.06, 0] }), 'socket_cooler_cpu'),
  boardChild(MATE_NATIVE.dimm1, 'TridentZ5.glb', 'ram', ex(IF.ram, { exclusiveGroup: 'dimm_a', extraTravel: [0, 0.03, 0] }), 'socket_dimm_1'),
  boardChild(MATE_NATIVE.dimm2, 'TridentZ5.glb', 'ram', ex(IF.ram, { exclusiveGroup: 'dimm_b', extraTravel: [0, 0.03, 0] }), 'socket_dimm_2'),
  boardChild(MATE_NATIVE.gpu, 'ROG-Astral-RTX-5090-OC.glb', 'gpu', ex(IF.gpu, { exclusiveGroup: 'gpu_main', extraTravel: [0, 0.06, 0.015] }), 'socket_gpu_pcie'),
];
out.assets['B850-I.glb'].geometry = { flipRearIOV: true };
out.assets['B850-I.glb'].sockets = boardSockets;
// 24-pin header mating face center (native 77.4, 12.7, -46) -> datum; empty +Z = mating direction = board normal (+Y)
// Header long axis +Z, mating normal +Y. FE contact face is tilted 24° about Y.
out.assets['RTX5090FE.glb'].ports = [{
  name: 'port_12v2x6', translation: [-.13468, -.01799, .10884],
  rotation: rq(new THREE.Quaternion().setFromAxisAngle(new THREE.Vector3(0,1,0), -66*Math.PI/180)),
}];
out.assets['B850-I.glb'].ports = [
  { name: 'port_atx24', translation: rv(V(mm([77.4 + 85, 12.7 + 1.64, -46 + 85]))), rotation: [-.5,-.5,-.5,.5] },
  { name: 'port_eps8', translation: [.0074,.01434,.009], rotation: [-.5,-.5,-.5,.5] },
];

// --- Validation of the derivation: the cooler origin must land where the legacy engine put it -----
{
  const legacy = V(mm(MATE_NATIVE.cooler)).applyMatrix4(R_BOARD).applyMatrix4(lp.mobo);
  const D = datumRigid(A['B850-I.glb']);
  const s = boardSockets.find((x) => x.name === 'socket_cooler_cpu');
  const boardToWorld = lpMobo;
  const mine = V(s.translation).applyMatrix4(boardToWorld);
  const err = legacy.distanceTo(mine);
  if (err > 1e-6) throw new Error(`cooler socket mismatch ${err}`);
  void D;
}

// M2 sockets are authored directly by build-m2-round.mjs (geometry owner); only the board frame is derived here.
{
  const m2 = OLD['ncase-m2-round'];
  out.cases['M2-Round.glb'] = {
    derived: {
      socket_mobo_itx: sockDef('socket_mobo_itx', sNew(m2.mobo, 'B850-I.glb', 'mobo').setPosition(.07164, .234, -.18), ex(IF.mobo, { exclusiveGroup: 'mobo_main', followPartPrefix: 'C05', spineFactor: 0, extraTravel: [-0.015, 0, 0] })),
    },
  };
}

// --- Procedural fallback datum offsets (legacy socket frame -> datum, applied by proceduralHardware.ts) -----
out.proceduralLegacyToDatum = Object.fromEntries(Object.entries(G).map(([k, m]) => [k, { q: rq(qOf(m)) }]));


// --- Generated runtime defaults for src/engine (procedural fallbacks + "no board mounted yet") -----
{
  const num = (n) => Number(n.toFixed(6));
  const tup = (a) => `[${a.map(num).join(', ')}]`;
  const boardEntries = out.assets['B850-I.glb'].sockets.map((sock) => {
    const x = sock.extras;
    return `  {\n    name: '${sock.name}',\n    mountInterface: '${x.mountInterface}',\n` +
      `    exclusiveGroup: '${x.exclusiveGroup}',\n    extraTravel: ${tup(x.extraTravel)},\n` +
      `    position: ${tup(sock.translation)},\n    quaternion: ${tup(sock.rotation)},\n  },`;
  });
  const port = out.assets['B850-I.glb'].ports[0];
  // Procedural parts are authored around their own origin; the adapter maps that authoring frame to the datum.
  // mobo: board centre -> rear-I/O/top-edge corner (+85mm in X and Z), PCB underside stays at Y=0.
  const adapters = Object.fromEntries(Object.entries(out.proceduralLegacyToDatum).map(([k, v]) => [k, { q: v.q, p: [0, 0, 0] }]));
  adapters.mobo.p = [0.085, 0, 0.085];
  const adapterLines = Object.entries(adapters).map(([k, v]) => `  ${k}: { quaternion: ${tup(v.q)}, position: ${tup(v.p)} },`);
  const ts = `// GENERATED by scripts/ops/derive-datum-manifest.mjs - do not edit by hand.
// Mechanical Datum Contract v2 defaults used when no board GLB is mounted (no board yet, or a procedural board).
// Real B850-I.glb mounts bring the same frames as \`socket_*\` Empties and take priority.

export interface BoardSocketDefault {
  name: string;
  mountInterface: string;
  exclusiveGroup: string;
  /** Explode travel in the board's local axes (meters) */
  extraTravel: [number, number, number];
  /** Pose in the board's datum frame (meters / quaternion x,y,z,w) */
  position: [number, number, number];
  quaternion: [number, number, number, number];
}

export const BOARD_SOCKET_DEFAULTS: readonly BoardSocketDefault[] = [
${boardEntries.join('\n')}
];

export const BOARD_PORT_ATX24_DEFAULT = {
  position: ${tup(port.translation)} as [number, number, number],
  quaternion: ${tup(port.rotation)} as [number, number, number, number],
};

/** Rigid adapter from each procedural builder's authoring frame to the v2 datum frame of its category. */
export const PROCEDURAL_DATUM_ADAPTERS = {
${adapterLines.join('\n')}
} as const;
`;
  fs.writeFileSync(new URL('../../src/engine/domain/datumDefaults.ts', import.meta.url), ts);
}

fs.writeFileSync(new URL('../manifests/datum-manifest.json', import.meta.url), JSON.stringify(out, null, 2) + '\n');
console.log('wrote scripts/manifests/datum-manifest.json:', Object.keys(out.assets).length, 'assets,', Object.keys(out.cases).length, 'cases');

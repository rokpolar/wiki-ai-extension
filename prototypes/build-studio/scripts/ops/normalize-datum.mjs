#!/usr/bin/env node
/**
 * Mechanical Datum Contract v2 - normalizer + auditor CLI.
 *
 *   node scripts/ops/normalize-datum.mjs --audit [--json]
 *   node scripts/ops/normalize-datum.mjs --apply [--from DIR] [--only A.glb,B.glb] [--dry-run] [--prune-legacy]
 *   node scripts/ops/normalize-datum.mjs --apply-file in.glb --category psu [--mount psu.atx.v1] \
 *        [--points "ox,oy,oz;xx,xy,xz;px,py,pz"] [--out out.glb]
 *
 * `--apply` reads the manifest (`datum-manifest.json`, mm-derived native->datum rigids + 6-DoF sockets),
 * rewrites ONLY the glTF JSON chunk for rigid (det=+1) moves, so `EXT_meshopt_compression` payloads and
 * file sizes are preserved byte-for-byte. Geometry rewrites (Y-mirror bake, RAM kit -> single DIMM) are
 * delegated to `datum-geometry.mjs` and re-encoded with Meshopt.
 *
 * Pure functions for community / Blender pipelines are re-exported below:
 *   normalizeGlbBuffer, rigidFromThreePoints, rigidFromOriginAndRotation, auditGlbBuffer
 */
import { caseDetails } from '../lib/case-details.mjs';
import { fitRearPanel } from '../lib/rear-panel.mjs';
import fs from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import * as THREE from 'three';
import {
  CATEGORY_INTERFACE, COMPAT_RULES, MATE_NODE, MOUNT_INTERFACES, SPEC_VERSION,
  activeScene, canonicalMountInterface, composeRigid, isNormalized, normalizeGlbBuffer, parseGlb, serializeGlb, rigidFromOriginAndRotation, rigidFromThreePoints,
} from '../lib/datum-lib.mjs';
import { GlbEditor, bakeMirrorY, keepRootsMatching, ready as geometryReady, splitMeshesByWorldZ } from '../lib/datum-geometry.mjs';
import { bounds, loadGlb } from './inspect-glb.mjs';

export { normalizeGlbBuffer, rigidFromThreePoints, rigidFromOriginAndRotation, MOUNT_INTERFACES, SPEC_VERSION };

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '../..');
const MODELS = path.join(ROOT, 'public', 'models');
const SEED = path.join(ROOT, 'backend', 'data', 'sffwiki_seed.json');
const MANIFEST_PATH = path.join(ROOT, 'scripts', 'manifests', 'datum-manifest.json');
const KNOWN_INTERFACES = new Set([
  ...Object.values(COMPAT_RULES.mountInterfaces),
  ...COMPAT_RULES.datumNodes.extraSocketInterfaces,
  ...COMPAT_RULES.socketFanExtrasSchema.sizesMm.map((mm) => `fan.${mm}.v1`),
  ...COMPAT_RULES.socketFanExtrasSchema.radSupportMm.map((mm) => `rad.${mm}.v1`),
]);
const KNOWN_SOCKETS = /^socket_(mobo_itx|cpu|psu_(sfx|sfx_side|atx)|gpu_[a-z0-9_]+|fan_(top|rear|front|bottom|side)_\d+|rad_top|cooler_cpu|dimm_\d+)$/;

// ---------------------------------------------------------------------------------------------
// Audit
// ---------------------------------------------------------------------------------------------
const mmv = (v) => v.map((n) => +(n * 1).toFixed(3));

/** Category datum rules in DATUM coordinates (mm). Returns error strings. */
const RULES = {
  case: (b) => [Math.abs(b.min[1]) > 0.5 && `case minY must be 0 (got ${b.min[1]})`],
  mobo: (b) => [
    (b.min[1] < -8 || b.min[1] > 0.5) && `mobo PCB underside must sit at Y=0 (minY ${b.min[1]}; rear-side M.2 may hang <= 8mm below)`,
    (b.min[0] < -12 || b.min[0] > 1) && `mobo rear-I/O edge must sit at X~0 (minX ${b.min[0]})`,
    (b.min[2] < -3 || b.min[2] > 1) && `mobo top edge must sit at Z~0 (minZ ${b.min[2]})`,
  ],
  psu: (b) => [
    (b.min[2] < -5 || b.min[2] > 0.5) && `psu AC face must sit at Z=0, body grows +Z (minZ ${b.min[2]}; AC inlet/rocker may protrude <= 5mm)`,
    (Math.abs((b.min[0] + b.max[0]) / 2) > 6 || Math.abs((b.min[1] + b.max[1]) / 2) > 6) && 'psu must be centered on the AC face (X,Y)',
    b.max[2] < 40 && 'psu body must extend along +Z',
  ],
  gpu: (b, lengthMm) => [
    b.max[0] > 6 && `gpu card edge must not pass the PCIe origin (maxX ${b.max[0]})`,
    b.max[1] > 12 && `gpu backplate must sit at +Y~0..12 (maxY ${b.max[1]})`,
    b.min[2] > -60 && `gpu bracket must be toward -Z (minZ ${b.min[2]})`,
    // The bracket sits 87.5 mm behind the PCIe origin. Allow 0.5 mm of mesh tolerance.
    b.max[2] < Math.min(80, (lengthMm ?? 168) - 87.5 - 0.5) && `gpu length must extend +Z (maxZ ${b.max[2]})`,
  ],
  cooler: (b) => [Math.abs(b.min[1]) > 2 && `cooler IHS plane must be Y=0 (minY ${b.min[1]})`, b.max[1] < 15 && 'cooler grows +Y'],
  aio: (b) => [Math.abs(b.min[1]) > 2 && `AIO cold plate underside must be Y=0 (minY ${b.min[1]})`],
  rad: (b) => [Math.abs(b.min[1]) > 0.5 && `radiator mount face must be Y=0 (minY ${b.min[1]})`, (b.max[2] - b.min[2]) < b.max[0] - b.min[0] && 'radiator long axis must be Z'],
  ram: (b) => [
    (b.min[1] < -0.5 || b.min[1] > 2) && `DIMM gold-finger bottom must be Y=0 (minY ${b.min[1]})`,
    Math.abs((b.min[2] + b.max[2]) / 2) > 3 && 'DIMM must be centered on its module thickness (Z)',
    b.max[2] - b.min[2] > 12 && `a RAM GLB must hold exactly ONE module (thickness ${(b.max[2] - b.min[2]).toFixed(1)}mm)`,
    Math.abs((b.min[0] + b.max[0]) / 2) > 3 && 'DIMM must be centered along its length (X)',
  ],
  fan: (b) => [
    Math.abs(b.min[1]) > 0.5 && `fan screw face must be Y=0 (minY ${b.min[1]})`,
    (b.max[1] < 8 || b.max[1] > 45) && `fan body must grow +Y (maxY ${b.max[1]})`,
    (Math.abs((b.min[0] + b.max[0]) / 2) > 3 || Math.abs((b.min[2] + b.max[2]) / 2) > 3) && 'fan must be centered on the mounting face',
  ],
};

function nodeChecks(json, errors) {
  json.nodes.forEach((n, i) => {
    const label = `node ${i} "${n.name ?? ''}"`;
    if (n.rotation) {
      const len = Math.hypot(...n.rotation);
      if (!n.rotation.every(Number.isFinite) || Math.abs(len - 1) > 1e-3) errors.push(`${label}: rotation is not a unit quaternion (|q|=${len.toFixed(5)})`);
    }
    if (n.scale && n.scale.some((s) => !(s > 0))) errors.push(`${label}: negative/zero scale ${JSON.stringify(n.scale)} (bake mirrors into vertices)`);
    if (n.matrix) {
      const m = new THREE.Matrix4().fromArray(n.matrix);
      if (m.determinant() <= 0) errors.push(`${label}: matrix has det <= 0`);
    }
  });
}

/**
 * Audit one GLB buffer against the v2 contract.
 * @returns {{errors:string[], warnings:string[], info:object}}
 */
export async function auditGlbBuffer(buf, { category, expectedInterface, baselineBytes, lengthMm, file = 'asset.glb', expectSockets } = {}) {
  const errors = []; const warnings = [];
  let parsed;
  try { parsed = parseGlb(buf); } catch (e) { return { errors: [`container: ${e.message}`], warnings, info: {} }; }
  const { json, bin } = parsed;
  if (bin && bin.length % 4) errors.push('BIN chunk is not 4-byte aligned');
  if (json.scenes?.[json.scene ?? 0] === undefined) { errors.push('no default scene'); return { errors, warnings, info: {} }; }
  nodeChecks(json, errors);
  const roots = activeScene(json).nodes.map((i) => json.nodes[i]);
  const mate = roots.find((n) => n.name === MATE_NODE);
  const info = { bytes: buf.length };
  if (!mate) errors.push(`missing root Empty "${MATE_NODE}"`);
  else {
    const t = mate.translation ?? [0, 0, 0]; const r = mate.rotation ?? [0, 0, 0, 1]; const s = mate.scale ?? [1, 1, 1];
    if (t.some((v) => Math.abs(v) > 1e-9)) errors.push(`${MATE_NODE}.translation must be [0,0,0] (got ${JSON.stringify(t)})`);
    if (Math.abs(r[0]) + Math.abs(r[1]) + Math.abs(r[2]) > 1e-6 || Math.abs(r[3] - 1) > 1e-6) errors.push(`${MATE_NODE}.rotation must be identity (got ${JSON.stringify(r)})`);
    if (s.some((v) => Math.abs(v - 1) > 1e-9)) errors.push(`${MATE_NODE}.scale must be [1,1,1]`);
    const ex = mate.extras ?? {};
    if (ex.role !== 'mate') errors.push(`${MATE_NODE}.extras.role must be "mate"`);
    if (ex.assetSpecVersion !== SPEC_VERSION) errors.push(`${MATE_NODE}.extras.assetSpecVersion must be "${SPEC_VERSION}"`);
    const declared = canonicalMountInterface(ex.mountInterface);
    if (!KNOWN_INTERFACES.has(declared)) errors.push(`${MATE_NODE}.extras.mountInterface "${ex.mountInterface}" is not in the v2 vocabulary`);
    else if (expectedInterface && declared !== canonicalMountInterface(expectedInterface)) errors.push(`mountInterface ${ex.mountInterface} != expected ${expectedInterface}`);
    info.mountInterface = ex.mountInterface;
  }
  // sockets
  const sockets = json.nodes.filter((n) => n.extras?.role === 'socket' || /^socket_/.test(n.name ?? ''));
  info.sockets = sockets.map((s) => s.name);
  for (const s of sockets) {
    const ex = s.extras ?? {};
    if (ex.role !== 'socket') errors.push(`${s.name}: extras.role must be "socket"`);
    if (!KNOWN_INTERFACES.has(ex.mountInterface)) errors.push(`${s.name}: unknown mountInterface "${ex.mountInterface}"`);
    if (!KNOWN_SOCKETS.test(s.name)) warnings.push(`${s.name}: non-standard socket name`);
    if (!s.rotation) warnings.push(`${s.name}: no rotation (identity frame)`);
    if (ex.extraTravel && !(Array.isArray(ex.extraTravel) && ex.extraTravel.length === 3)) errors.push(`${s.name}: extraTravel must be [x,y,z]`);
  }
  for (const need of expectSockets ?? []) if (!sockets.some((s) => s.name === need)) errors.push(`missing required ${need}`);
  // legacy leftovers
  if (json.nodes.some((n) => /^mate_(am5|ddr5|pcie)$/.test(n.name ?? ''))) errors.push('legacy mate_am5/mate_ddr5/mate_pcie Empties must be socket_* frames now');
  // world bounds in datum frame (mesh only)
  if (category && RULES[category]) {
    const { scene } = await loadGlb(buf, true);
    const meshRoot = new THREE.Group();
    scene.traverse((o) => { if (o.isMesh) meshRoot.add(o.clone()); });
    scene.updateMatrixWorld(true);
    const box = new THREE.Box3().setFromObject(scene, true);
    const b = { min: box.min.toArray().map((v) => v * 1000), max: box.max.toArray().map((v) => v * 1000) };
    info.bounds = { min: mmv(b.min), max: mmv(b.max) };
    for (const e of RULES[category](b, lengthMm).filter(Boolean)) errors.push(e);
  }
  if (baselineBytes && buf.length > baselineBytes * 1.15 + 16384) errors.push(`file size ${buf.length} grew >15% over baseline ${baselineBytes} (Meshopt lost?)`);
  else if (buf.length > 5 * 1024 * 1024 && !(baselineBytes && buf.length <= baselineBytes + 16384)) errors.push(`file size ${buf.length} exceeds the 5MB part budget`);
  else if (buf.length > 5 * 1024 * 1024) warnings.push(`file size ${(buf.length / 1048576).toFixed(2)}MB exceeds the 5MB budget (grandfathered baseline, not increased)`);
  void file;
  return { errors, warnings, info };
}

// ---------------------------------------------------------------------------------------------
// Manifest-driven apply
// ---------------------------------------------------------------------------------------------
const readManifest = () => JSON.parse(fs.readFileSync(MANIFEST_PATH, 'utf8'));

// Quantization puts the mesh origin at the bounds midpoint. Restore the measured
// shaft datum on a parent, preserving every compressed vertex and its world position.
export function restoreRotorDatum(file, buffer) {
  const shaft = {
    'SF1000.glb': { name: 'F02 곡면 임펠러', x: 0, z: .05049 },
    'PA120.glb': { name: '14  Rotor', x: 0, y: .075 },
  }[file];
  if (!shaft) return buffer;
  const parsed = parseGlb(buffer);
  const { nodes } = parsed.json;
  const node = nodes.find(n => n.name === shaft.name);
  if (!node || node.mesh == null) return buffer;
  const translation = ['x','y','z'].map((axis, i) => shaft[axis] ?? node.translation[i]);
  const child = { mesh: node.mesh, rotation: node.rotation, scale: node.scale,
    translation: node.translation.map((x, i) => x - translation[i]) };
  delete node.mesh;
  delete node.rotation;
  delete node.scale;
  node.translation = translation;
  node.children = [nodes.push(child) - 1];
  return serializeGlb(parsed);
}

async function buildAsset(file, srcDir, manifest) {
  const src = fs.readFileSync(path.join(srcDir, file));
  const entry = manifest.assets[file];
  const caseEntry = manifest.cases[file];
  if (caseEntry?.sockets) {
    const shift = { q: [0, 0, 0, 1], t: caseEntry.shift };
    await geometryReady();
    const editor = new GlbEditor(src);
    fitRearPanel(editor, file, caseEntry.sockets);
    return caseDetails(normalizeGlbBuffer(editor.build(), {
      rigid: shift, mountInterface: MOUNT_INTERFACES.case, sockets: caseEntry.sockets,
      mateExtras: { category: 'case' },
    }), file);
  }
  if (!entry) throw new Error(`no manifest entry for ${file}`);
  let buffer = src;
  let rigid = entry.rigid;
  if (entry.geometry || entry.keepRootsRegex || entry.splitZ) {
    await geometryReady();
    const ed = new GlbEditor(src);
    if (entry.keepRootsRegex) keepRootsMatching(ed, new RegExp(entry.keepRootsRegex));
    if (entry.geometry?.flipRearIOV) {
      // On the -X rear face U runs along +Z, but image rows must run down (-Y).
      const face = ed.json.meshes.flatMap(m => m.primitives).find(p => ed.json.materials[p.material]?.name === 'IO');
      const id = face.attributes.TEXCOORD_0;
      const uv = ed.readAccessor(id);
      if (!(uv instanceof Uint16Array)) throw new Error('Expected normalized U16 rear UVs');
      for (let i = 1; i < uv.length; i += 2) uv[i] = 65535 - uv[i];
      ed.writeAccessor(id, uv);
      ed.prune();
    }
    if (entry.geometry?.mirrorY) bakeMirrorY(ed);
    if (entry.splitZ) splitMeshesByWorldZ(ed, { keep: entry.splitZ.keep, zWorld: 0 });
    buffer = ed.build();
    if (entry.splitZ) {
      // recenter the carved module on its own thickness (native z), keep rotation/origin of the manifest
      const { scene } = await loadGlb(buffer, true);
      const box = new THREE.Box3().setFromObject(scene, true);
      const c = box.getCenter(new THREE.Vector3());
      const shiftNative = { q: [0, 0, 0, 1], t: [0, 0, -c.z] };
      rigid = composeRigid(rigid, shiftNative);
    }
  }
  return restoreRotorDatum(file, normalizeGlbBuffer(buffer, {
    rigid,
    mountInterface: entry.mountInterface,
    sockets: entry.sockets,
    ports: entry.ports,
    mateExtras: { category: entry.category },
  }));
}

async function apply(opts) {
  const manifest = readManifest();
  const srcDir = opts.from ? path.resolve(opts.from) : MODELS;
  const only = opts.only ? new Set(opts.only.split(',')) : null;
  const files = [...Object.keys(manifest.assets).filter(f => !manifest.assets[f].preNormalized), ...Object.keys(manifest.cases).filter((f) => manifest.cases[f].sockets)];
  const rows = [];
  for (const file of files) {
    if (only && !only.has(file)) continue;
    const srcPath = path.join(srcDir, file);
    const before = fs.statSync(srcPath).size;
    if (!opts.from && isNormalized(parseGlb(fs.readFileSync(srcPath)).json)) { rows.push([file, before, before, 'already v2']); continue; }
    const out = await buildAsset(file, srcDir, manifest);
    if (!opts.dryRun) fs.writeFileSync(path.join(MODELS, file), out);
    rows.push([file, before, out.length, opts.dryRun ? 'dry-run' : 'normalized']);
  }
  if (opts.pruneLegacy) {
    for (const f of manifest.legacyUnused ?? []) {
      const p = path.join(MODELS, f);
      if (fs.existsSync(p)) { if (!opts.dryRun) fs.unlinkSync(p); rows.push([f, fs.existsSync(p) ? fs.statSync(p).size : 0, 0, 'legacy removed']); }
    }
  }
  console.log('file'.padEnd(36), 'before'.padStart(10), 'after'.padStart(10), 'delta'.padStart(9), 'status');
  for (const [f, b, a, s] of rows) console.log(f.padEnd(36), String(b).padStart(10), String(a).padStart(10), `${a - b >= 0 ? '+' : ''}${a - b}`.padStart(9), s);
}

async function audit(opts) {
  const manifest = readManifest();
  const seed = JSON.parse(fs.readFileSync(SEED, 'utf8'));
  const referenced = new Set();
  const categoryByFile = new Map();
  const ifaceByFile = new Map();
  for (const p of seed.parts) {
    for (const url of [p.glbUrl, p.radiatorGlbUrl]) {
      if (!url) continue;
      const f = path.basename(url);
      referenced.add(f);
      const m = manifest.assets[f];
      categoryByFile.set(f, m?.category ?? (p.category === 'fan_top' || p.category === 'fan_rear' ? 'fan' : p.category));
      if (url === p.radiatorGlbUrl) categoryByFile.set(f, 'rad');
      ifaceByFile.set(f, m?.mountInterface ?? (url === p.radiatorGlbUrl ? MOUNT_INTERFACES.rad : p.mountInterface));
    }
  }
  for (const c of seed.cases) { const f = path.basename(c.glbUrl); referenced.add(f); categoryByFile.set(f, 'case'); ifaceByFile.set(f, MOUNT_INTERFACES.case); }
  let errorCount = 0; let warnCount = 0;
  const report = [];
  const caseSockets = {
    'Dan-A4-H2O.glb': ['socket_mobo_itx', 'socket_gpu_pcie', 'socket_psu_sfx', 'socket_fan_top_1', 'socket_fan_top_2', 'socket_rad_top'],
    'LP-P8.glb': ['socket_mobo_itx', 'socket_psu_sfx', 'socket_fan_top_1', 'socket_fan_rear_1', 'socket_rad_top'],
    'T1.glb': ['socket_mobo_itx', 'socket_gpu_pcie', 'socket_psu_sfx', 'socket_fan_top_1', 'socket_fan_top_2', 'socket_rad_top'],
    'M2-Round.glb': ['socket_psu_sfx_side', 'socket_gpu_vertical', 'socket_mobo_itx', 'socket_psu_sfx', 'socket_psu_atx', 'socket_fan_top_1', 'socket_fan_rear_1', 'socket_rad_top'],
  };
  for (const chassis of seed.cases) {
    const file = path.basename(chassis.glbUrl);
    caseSockets[file] ??= [
      'socket_mobo_itx', 'socket_gpu_pcie', 'socket_psu_sfx',
      ...(chassis.supportedPsuFormFactors.includes('ATX') ? ['socket_psu_atx'] : []),
      ...(chassis.radSupportMm.length ? ['socket_rad_top'] : []),
      ...Object.entries(chassis.fanSupport ?? {}).flatMap(([zone, mounts]) =>
        mounts.map((_, i) => `socket_fan_${zone}_${i + 1}`)),
    ];
  }
  for (const adapter of seed.adapters) {
    const f = path.basename(adapter.glbUrl);
    referenced.add(f);
    categoryByFile.set(f, 'adapter');
    ifaceByFile.set(f, adapter.mountInterface);
    caseSockets[f] = [adapter.childSocket];
  }
  const boardSockets = ['socket_cooler_cpu', 'socket_dimm_1', 'socket_dimm_2', 'socket_gpu_pcie'];
  for (const file of [...referenced].sort()) {
    const p = path.join(MODELS, file);
    if (!fs.existsSync(p)) { report.push({ file, errors: ['referenced by seed but missing from public/models'], warnings: [] }); errorCount++; continue; }
    const category = categoryByFile.get(file);
    const baseline = manifest.assets[file]?.baselineBytes ?? manifest.cases[file]?.baselineBytes;
    const r = await auditGlbBuffer(fs.readFileSync(p), {
      category, lengthMm: seed.parts.find(part => part.glbUrl === "/models/" + file)?.specs.lengthMm, expectedInterface: ifaceByFile.get(file), baselineBytes: baseline, file,
      expectSockets: caseSockets[file] ?? (category === 'mobo' ? boardSockets : []),
    });
    // category-specific required ports
    if (category === 'rad' || file.endsWith('-Rad.glb')) for (const port of ['port_rad_1', 'port_rad_2']) { const { json } = parseGlb(fs.readFileSync(p)); if (!json.nodes.some((n) => n.name === port)) r.errors.push(`missing ${port}`); }
    if (category === 'aio' || file.endsWith('-Block.glb')) for (const port of ['port_tube_1', 'port_tube_2']) { const { json } = parseGlb(fs.readFileSync(p)); if (!json.nodes.some((n) => n.name === port)) r.errors.push(`missing ${port}`); }
    errorCount += r.errors.length; warnCount += r.warnings.length;
    report.push({ file, category, bytes: baseline ? `${r.info.bytes} (baseline ${baseline})` : r.info.bytes, ...r });
  }
  // legacy fields in seed / src
  const seedText = fs.readFileSync(SEED, 'utf8');
  const legacyHits = (seedText.match(/glbTransform|radiatorGlbTransform|plugLocal/g) ?? []).length;
  if (legacyHits) { errorCount += legacyHits; report.push({ file: 'sffwiki_seed.json', errors: [`${legacyHits} legacy glbTransform fields remain`], warnings: [] }); }
  const unused = fs.readdirSync(MODELS).filter((f) => f.endsWith('.glb') && !referenced.has(f));
  for (const f of unused) { warnCount++; report.push({ file: f, errors: [], warnings: ['not referenced by the seed (legacy/unused)'] }); }
  if (opts.json) console.log(JSON.stringify(report, null, 2));
  else {
    for (const r of report) {
      const tag = r.errors.length ? 'FAIL' : r.warnings.length ? 'warn' : ' ok ';
      console.log(`[${tag}] ${r.file.padEnd(34)} ${String(r.category ?? '').padEnd(7)} ${r.info?.bounds ? JSON.stringify(r.info.bounds.min) + '..' + JSON.stringify(r.info.bounds.max) : ''}`);
      r.errors.forEach((e) => console.log(`        ERROR ${e}`));
      r.warnings.forEach((w) => console.log(`        warn  ${w}`));
    }
    console.log(`\naudit: ${referenced.size} seed-referenced GLBs, ${errorCount} errors, ${warnCount} warnings`);
  }
  return errorCount;
}

async function applyFile(opts) {
  const input = fs.readFileSync(opts.applyFile);
  const category = opts.category;
  if (!category) throw new Error('--category required');
  const mountInterface = opts.mount ?? CATEGORY_INTERFACE[category];
  const rule = COMPAT_RULES.categories[category];
  const accepted = rule ? rule.mountInterfaces ?? [rule.mountInterface] : [...KNOWN_INTERFACES];
  if (!accepted.includes(canonicalMountInterface(mountInterface))) {
    throw new Error(`--mount for ${category} must be one of ${accepted.join(', ')} (got ${mountInterface ?? 'nothing'})`);
  }
  let rigid;
  if (opts.points) {
    const [o, x, p] = opts.points.split(';').map((s) => s.split(',').map(Number));
    rigid = rigidFromThreePoints(o.map((n) => n * 0.001), x.map((n) => n * 0.001), p.map((n) => n * 0.001));
  }
  const out = normalizeGlbBuffer(input, { rigid, mountInterface, mateExtras: { category } });
  const target = opts.out ?? opts.applyFile.replace(/\.glb$/, '.v2.glb');
  fs.writeFileSync(target, out);
  console.log(`wrote ${target} (${out.length} B)`);
}

function parseArgs(argv) {
  const o = {};
  for (let i = 0; i < argv.length; i++) {
    const a = argv[i];
    const next = () => argv[++i];
    if (a === '--audit') o.audit = true;
    else if (a === '--apply') o.apply = true;
    else if (a === '--apply-file') o.applyFile = next();
    else if (a === '--from') o.from = next();
    else if (a === '--only') o.only = next();
    else if (a === '--dry-run') o.dryRun = true;
    else if (a === '--prune-legacy') o.pruneLegacy = true;
    else if (a === '--json') o.json = true;
    else if (a === '--category') o.category = next();
    else if (a === '--mount') o.mount = next();
    else if (a === '--points') o.points = next();
    else if (a === '--out') o.out = next();
  }
  return o;
}

if (import.meta.url === `file://${process.argv[1]}`) {
  const opts = parseArgs(process.argv.slice(2));
  if (opts.apply) await apply(opts);
  if (opts.applyFile) await applyFile(opts);
  if (opts.audit) process.exitCode = (await audit(opts)) ? 1 : 0;
  if (!opts.apply && !opts.audit && !opts.applyFile) {
    console.log('usage: normalize-datum.mjs --audit | --apply [--from DIR] [--only a.glb] [--dry-run] [--prune-legacy] | --apply-file in.glb --category C');
  }
}
void bounds;

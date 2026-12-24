/**
 * Mechanical Datum Contract v2 - GLB toolkit (pure functions, no side effects).
 *
 * Everything here operates on the glTF 2.0 JSON chunk. The BIN chunk is carried through
 * byte-for-byte, so `EXT_meshopt_compression` payloads (and therefore file sizes) are preserved for
 * every rigid (det = +1) normalization. Geometry rewriting lives in `datum-geometry.mjs`.
 *
 * Conventions: right-handed, 1 unit = 1 m. A "rigid" is `{ q: [x,y,z,w], t: [x,y,z] }` meaning
 * `p_datum = R(q) * p_native + t` (meters).
 */
import { readFileSync } from 'node:fs';
import * as THREE from 'three';
import { normalizeCaseMotion } from '../../src/engine/domain/caseMotion.mjs';

export const SPEC_VERSION = '2.0';
export const MATE_NODE = 'mate_primary';
export const GLB_MAGIC = 0x46546c67;
const CHUNK_JSON = 0x4e4f534a;
const CHUNK_BIN = 0x004e4942;

/** The rules the server and the browser validate against. */
export const COMPAT_RULES = JSON.parse(
  readFileSync(new URL('../../backend/data/asset_compat_rules.json', import.meta.url), 'utf8'));

/** Canonical mountInterface vocabulary (parent socket <-> child mate_primary). */
export const MOUNT_INTERFACES = Object.freeze({ ...COMPAT_RULES.mountInterfaces });

/** The current name of a mount that a model may still declare under an older one. */
export function canonicalMountInterface(name) {
  const aliases = COMPAT_RULES.mountInterfaceAliases;
  return Object.hasOwn(aliases, name) ? aliases[name] : name;
}

/** Category -> default mountInterface. A PSU has none: its form factor decides. */
export const CATEGORY_INTERFACE = Object.freeze({
  case: MOUNT_INTERFACES.case,
  mobo: MOUNT_INTERFACES.mobo,
  gpu: MOUNT_INTERFACES.gpu,
  cooler: MOUNT_INTERFACES.cooler,
  aio: MOUNT_INTERFACES.cooler,
  ram: MOUNT_INTERFACES.ram,
  fan_top: MOUNT_INTERFACES.fan,
  fan_rear: MOUNT_INTERFACES.fan,
  fan: MOUNT_INTERFACES.fan,
  rad: MOUNT_INTERFACES.rad,
});

const align4 = (n) => (n + 3) & ~3;

// ---------------------------------------------------------------------------------------------
// Container IO
// ---------------------------------------------------------------------------------------------

/** Parse a GLB into `{ json, bin }`. `bin` is the exact BIN payload (including its padding) or null. */
export function parseGlb(input) {
  const buf = Buffer.isBuffer(input) ? input : Buffer.from(input);
  if (buf.length < 20 || buf.readUInt32LE(0) !== GLB_MAGIC) throw new Error('not a GLB (bad magic)');
  if (buf.readUInt32LE(4) !== 2) throw new Error('unsupported GLB version');
  const total = buf.readUInt32LE(8);
  if (total !== buf.length) throw new Error(`GLB length header ${total} != file size ${buf.length}`);
  let offset = 12;
  let json = null;
  let bin = null;
  while (offset + 8 <= buf.length) {
    const length = buf.readUInt32LE(offset);
    const type = buf.readUInt32LE(offset + 4);
    if (length % 4 !== 0) throw new Error(`chunk length ${length} is not 4-byte aligned`);
    const data = buf.subarray(offset + 8, offset + 8 + length);
    if (type === CHUNK_JSON) json = JSON.parse(data.toString('utf8'));
    else if (type === CHUNK_BIN && !bin) bin = data;
    offset += 8 + length;
  }
  if (!json) throw new Error('GLB has no JSON chunk');
  return { json, bin };
}

/** Serialize `{ json, bin }` into a spec-compliant GLB (JSON padded with 0x20, BIN with 0x00). */
export function serializeGlb({ json, bin }) {
  const jsonBytes = Buffer.from(JSON.stringify(json), 'utf8');
  const jsonLen = align4(jsonBytes.length);
  const jsonChunk = Buffer.alloc(jsonLen, 0x20);
  jsonBytes.copy(jsonChunk);
  const binLen = bin ? align4(bin.length) : 0;
  const total = 12 + 8 + jsonLen + (bin ? 8 + binLen : 0);
  const out = Buffer.alloc(total);
  out.writeUInt32LE(GLB_MAGIC, 0);
  out.writeUInt32LE(2, 4);
  out.writeUInt32LE(total, 8);
  out.writeUInt32LE(jsonLen, 12);
  out.writeUInt32LE(CHUNK_JSON, 16);
  jsonChunk.copy(out, 20);
  if (bin) {
    const at = 20 + jsonLen;
    out.writeUInt32LE(binLen, at);
    out.writeUInt32LE(CHUNK_BIN, at + 4);
    bin.copy(out, at + 8);
  }
  return out;
}

// ---------------------------------------------------------------------------------------------
// Rigid transforms
// ---------------------------------------------------------------------------------------------

export const IDENTITY_RIGID = Object.freeze({ q: [0, 0, 0, 1], t: [0, 0, 0] });

export function rigidToMatrix4({ q, t }) {
  return new THREE.Matrix4().compose(
    new THREE.Vector3(...t),
    new THREE.Quaternion(...q).normalize(),
    new THREE.Vector3(1, 1, 1)
  );
}

export function matrix4ToRigid(m) {
  const t = new THREE.Vector3();
  const q = new THREE.Quaternion();
  const s = new THREE.Vector3();
  m.decompose(t, q, s);
  if (Math.abs(s.x - 1) > 1e-6 || Math.abs(s.y - 1) > 1e-6 || Math.abs(s.z - 1) > 1e-6) {
    throw new Error(`matrix is not rigid (scale ${s.toArray()})`);
  }
  return { q: q.toArray(), t: t.toArray() };
}

/** Rotation matrix whose columns are the given orthonormal basis vectors (right-handed required). */
export function quaternionFromBasis(bx, by, bz) {
  const m = new THREE.Matrix4().makeBasis(new THREE.Vector3(...bx), new THREE.Vector3(...by), new THREE.Vector3(...bz));
  if (m.determinant() < 0.999) throw new Error('basis is not a proper rotation (det != +1)');
  return new THREE.Quaternion().setFromRotationMatrix(m);
}

/**
 * Build the native->datum rigid from three points measured in native coordinates:
 * `origin` (datum O), `onX` (any point on the +X half-axis) and `inXY` (any point in the +Y half-plane of XY).
 * This is the "3-point frame" used for community uploads / Blender authored parts.
 */
export function rigidFromThreePoints(origin, onX, inXY) {
  const o = new THREE.Vector3(...origin);
  const x = new THREE.Vector3(...onX).sub(o).normalize();
  const yRaw = new THREE.Vector3(...inXY).sub(o);
  const y = yRaw.sub(x.clone().multiplyScalar(yRaw.dot(x))).normalize();
  const z = new THREE.Vector3().crossVectors(x, y);
  const datumToNative = new THREE.Matrix4().makeBasis(x, y, z); // columns: datum axes in native coords
  const R = datumToNative.clone().transpose(); // native -> datum
  const q = new THREE.Quaternion().setFromRotationMatrix(R);
  const t = o.clone().applyMatrix4(R).negate();
  return { q: q.toArray(), t: t.toArray() };
}

/** `D` expressed from a datum-origin point (native coords) and rotation: p_d = R (p_n - o_n). */
export function rigidFromOriginAndRotation(originNative, q) {
  const Q = new THREE.Quaternion(...q).normalize();
  const t = new THREE.Vector3(...originNative).applyQuaternion(Q).negate();
  return { q: Q.toArray(), t: t.toArray() };
}

export function composeRigid(a, b) {
  // result = a * b  (apply b first)
  return matrix4ToRigid(rigidToMatrix4(a).multiply(rigidToMatrix4(b)));
}

export function invertRigid(a) {
  return matrix4ToRigid(rigidToMatrix4(a).invert());
}

// ---------------------------------------------------------------------------------------------
// glTF JSON helpers
// ---------------------------------------------------------------------------------------------

export function activeScene(json) {
  const scene = json.scenes?.[json.scene ?? 0];
  if (!scene) throw new Error('GLB has no default scene');
  return scene;
}

export function nodeLocalMatrix(node) {
  const m = new THREE.Matrix4();
  if (node.matrix) return m.fromArray(node.matrix);
  return m.compose(
    new THREE.Vector3(...(node.translation ?? [0, 0, 0])),
    new THREE.Quaternion(...(node.rotation ?? [0, 0, 0, 1])),
    new THREE.Vector3(...(node.scale ?? [1, 1, 1]))
  );
}

const round = (n) => (Math.abs(n) < 1e-12 ? 0 : Number(n.toPrecision(12)));
const roundVec = (v) => v.map(round);

/** Write a (possibly sheared-free) matrix back as TRS, dropping `matrix` and identity channels. */
export function setNodeMatrix(node, m) {
  const t = new THREE.Vector3();
  const q = new THREE.Quaternion();
  const s = new THREE.Vector3();
  m.decompose(t, q, s);
  delete node.matrix;
  delete node.translation;
  delete node.rotation;
  delete node.scale;
  const tv = roundVec(t.toArray());
  const qv = roundVec(q.normalize().toArray());
  const sv = roundVec(s.toArray());
  if (tv.some((n) => n !== 0)) node.translation = tv;
  if (!(qv[0] === 0 && qv[1] === 0 && qv[2] === 0 && qv[3] === 1)) node.rotation = qv;
  if (sv.some((n) => n !== 1)) node.scale = sv;
}

/** Pre-multiply every scene root by `D` (rigid). No wrapper nodes, no BIN changes. */
export function applyRigidToSceneRoots(json, rigid) {
  const D = rigidToMatrix4(rigid);
  for (const index of activeScene(json).nodes) {
    const node = json.nodes[index];
    setNodeMatrix(node, D.clone().multiply(nodeLocalMatrix(node)));
  }
}

/** Append a root-level Empty with explicit TRS (+ extras). Returns the new node index. */
export function addRootEmpty(json, { name, translation = [0, 0, 0], rotation = [0, 0, 0, 1], extras }) {
  const node = {
    name,
    translation: roundVec(translation),
    rotation: roundVec(new THREE.Quaternion(...rotation).normalize().toArray()),
    scale: [1, 1, 1],
  };
  if (extras) node.extras = extras;
  json.nodes.push(node);
  const index = json.nodes.length - 1;
  activeScene(json).nodes.push(index);
  return index;
}

export function findRootNode(json, name) {
  return activeScene(json).nodes.find((i) => json.nodes[i].name === name);
}

/** World-space (scene) matrix of a node found by name anywhere in the hierarchy. */
export function nodeWorldMatrix(json, name) {
  const parent = new Map();
  json.nodes.forEach((n, i) => (n.children ?? []).forEach((c) => parent.set(c, i)));
  const target = json.nodes.findIndex((n) => n.name === name);
  if (target < 0) return null;
  const chain = [];
  for (let i = target; i !== undefined; i = parent.get(i)) chain.push(i);
  const m = new THREE.Matrix4();
  for (const i of chain.reverse()) m.multiply(nodeLocalMatrix(json.nodes[i]));
  return m;
}

/** Remove any previous mate/socket/datum Empties (idempotent re-apply on top of a source file). */
export function stripDatumEmpties(json) {
  const scene = activeScene(json);
  scene.nodes = scene.nodes.filter((i) => {
    const n = json.nodes[i];
    const role = n.extras?.role;
    return !(role === 'mate' || role === 'socket' || n.name === MATE_NODE || /^socket_/.test(n.name ?? ''));
  });
}

export function isNormalized(json) {
  const mate = json.nodes.find((n) => n.name === MATE_NODE);
  return mate?.extras?.assetSpecVersion === SPEC_VERSION;
}

/** Set scene-level marker extras without clobbering existing scene extras. */
export function stampScene(json, info) {
  const scene = activeScene(json);
  scene.extras = { ...(scene.extras ?? {}), datum: { assetSpecVersion: SPEC_VERSION, ...info } };
}

// ---------------------------------------------------------------------------------------------
// Public normalizer
// ---------------------------------------------------------------------------------------------

/**
 * Normalize one GLB buffer to the v2 datum contract.
 *
 * @param {Buffer|Uint8Array} input source GLB
 * @param {object} spec
 * @param {{q:number[],t:number[]}} [spec.rigid] native -> datum rigid (meters). Defaults to identity.
 * @param {string} [spec.mountInterface] child interface -> writes `mate_primary` Empty
 * @param {Array<{name:string, translation:number[], rotation?:number[], extras?:object}>} [spec.sockets]
 *   6-DoF socket Empties in DATUM coordinates (meters) -> `socket_*` root Empties
 * @param {Array<{name:string, translation:number[], rotation?:number[]}>} [spec.ports] port Empties in DATUM coordinates
 * @param {object} [spec.mateExtras] extra fields merged into mate_primary extras
 * @returns {Buffer} new GLB (BIN chunk untouched)
 */
export function normalizeGlbBuffer(input, spec) {
  const parsed = parseGlb(input);
  const { json } = parsed;
  stripDatumEmpties(json);
  if (spec.mountInterface === MOUNT_INTERFACES.case) {
    for (const node of json.nodes) {
      if (node.extras?.part == null) continue;
      const motion = normalizeCaseMotion(node.extras, node.name);
      if (motion) node.extras = motion;
    }
  }
  if (spec.rigid) applyRigidToSceneRoots(json, spec.rigid);
  for (const port of spec.ports ?? []) {
    if (json.nodes.some((n) => n.name === port.name)) continue;
    addRootEmpty(json, { name: port.name, translation: port.translation, rotation: port.rotation, extras: { role: 'port' } });
  }
  if (spec.mountInterface) {
    addRootEmpty(json, {
      name: MATE_NODE,
      extras: {
        role: 'mate',
        mountInterface: spec.mountInterface,
        assetSpecVersion: SPEC_VERSION,
        ...(spec.mateExtras ?? {}),
      },
    });
  }
  for (const socket of spec.sockets ?? []) {
    addRootEmpty(json, {
      name: socket.name,
      translation: socket.translation,
      rotation: socket.rotation,
      extras: { role: 'socket', assetSpecVersion: SPEC_VERSION, ...socket.extras },
    });
  }
  stampScene(json, { mountInterface: spec.mountInterface ?? null });
  json.asset = { ...json.asset, extras: { ...(json.asset?.extras ?? {}), assetSpecVersion: SPEC_VERSION } };
  return serializeGlb(parsed);
}

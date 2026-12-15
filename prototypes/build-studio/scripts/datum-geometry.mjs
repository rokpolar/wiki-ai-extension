/**
 * Geometry-level GLB edits that cannot be expressed as a rigid scene-root transform.
 * Used ONLY by the few assets that need it (Y-mirror bake, RAM kit -> single DIMM).
 * All vertex data stays Meshopt-compressed (EXT_meshopt_compression) so file sizes stay in budget.
 */
import { createHash } from 'node:crypto';
import { MeshoptEncoder } from 'meshoptimizer';
import { MeshoptDecoder } from 'three/addons/libs/meshopt_decoder.module.js';
import * as THREE from 'three';
import { parseGlb, serializeGlb, activeScene, nodeLocalMatrix } from './datum-lib.mjs';

const EXT = 'EXT_meshopt_compression';
const align4 = (n) => (n + 3) & ~3;
const COMP = {
  5120: { size: 1, Array: Int8Array, get: 'getInt8', set: 'setInt8' },
  5121: { size: 1, Array: Uint8Array, get: 'getUint8', set: 'setUint8' },
  5122: { size: 2, Array: Int16Array, get: 'getInt16', set: 'setInt16' },
  5123: { size: 2, Array: Uint16Array, get: 'getUint16', set: 'setUint16' },
  5125: { size: 4, Array: Uint32Array, get: 'getUint32', set: 'setUint32' },
  5126: { size: 4, Array: Float32Array, get: 'getFloat32', set: 'setFloat32' },
};
const NCOMP = { SCALAR: 1, VEC2: 2, VEC3: 3, VEC4: 4, MAT2: 4, MAT3: 9, MAT4: 16 };

export async function ready() {
  await Promise.all([MeshoptEncoder.ready, MeshoptDecoder.ready]);
}

/** Editable GLB: bufferView payloads are kept as (compressed) Buffers. */
export class GlbEditor {
  constructor(input) {
    const { json, bin } = parseGlb(input);
    this.json = json;
    json.extensionsUsed ??= [];
    this.views = (json.bufferViews ?? []).map((view) => {
      const ext = view.extensions?.[EXT];
      if (ext) {
        return { meta: { ...view, extensions: { [EXT]: { ...ext } } }, data: Buffer.from(bin.subarray(ext.byteOffset, ext.byteOffset + ext.byteLength)), meshopt: true };
      }
      const off = view.byteOffset ?? 0;
      return { meta: { ...view }, data: Buffer.from(bin.subarray(off, off + view.byteLength)), meshopt: false };
    });
    this.rawCache = new Map();
  }

  /** Decoded (uncompressed) bytes of a view. */
  rawView(index) {
    if (this.rawCache.has(index)) return this.rawCache.get(index);
    const view = this.views[index];
    let raw;
    if (view.meshopt) {
      const e = view.meta.extensions[EXT];
      raw = new Uint8Array(e.count * e.byteStride);
      MeshoptDecoder.decodeGltfBuffer(raw, e.count, e.byteStride, view.data, e.mode, e.filter);
    } else {
      raw = new Uint8Array(view.data);
    }
    this.rawCache.set(index, raw);
    return raw;
  }

  accessorInfo(i) {
    const a = this.json.accessors[i];
    const c = COMP[a.componentType];
    const n = NCOMP[a.type];
    const view = this.views[a.bufferView];
    const stride = view.meta.byteStride ?? view.meta.extensions?.[EXT]?.byteStride ?? c.size * n;
    return { a, c, n, stride };
  }

  /** Decode an accessor to a plain (raw, un-normalized) typed array of count*n elements. */
  readAccessor(i) {
    const { a, c, n, stride } = this.accessorInfo(i);
    const raw = this.rawView(a.bufferView);
    const dv = new DataView(raw.buffer, raw.byteOffset, raw.byteLength);
    const out = new c.Array(a.count * n);
    const base = a.byteOffset ?? 0;
    for (let e = 0; e < a.count; e++) {
      for (let k = 0; k < n; k++) out[e * n + k] = dv[c.get](base + e * stride + k * c.size, true);
    }
    return out;
  }

  /** Replace an accessor's data with a NEW compressed bufferView (old view left for prune()). */
  writeAccessor(i, data, { mode = 'ATTRIBUTES', filter } = {}) {
    const { a, c, n } = this.accessorInfo(i);
    const count = data.length / n;
    const stride = mode === 'TRIANGLES' ? c.size : align4(c.size * n);
    const raw = new Uint8Array(count * stride);
    const dv = new DataView(raw.buffer);
    for (let e = 0; e < count; e++) for (let k = 0; k < n; k++) dv[c.set](e * stride + k * c.size, data[e * n + k], true);
    let payload;
    if (filter === 'OCTAHEDRAL') {
      // data: int8/int16 normalized octahedral-decoded normals (x,y,z,w) -> float -> oct filter
      const bits = c.size === 1 ? 8 : 16;
      const maxv = c.size === 1 ? 127 : 32767;
      const f = new Float32Array(count * 4);
      for (let e = 0; e < count; e++) for (let k = 0; k < 3; k++) f[e * 4 + k] = data[e * n + k] / maxv;
      for (let e = 0; e < count; e++) {
        const l = Math.hypot(f[e * 4], f[e * 4 + 1], f[e * 4 + 2]) || 1;
        f[e * 4] /= l; f[e * 4 + 1] /= l; f[e * 4 + 2] /= l; f[e * 4 + 3] = n > 3 ? data[e * n + 3] / maxv : 1;
      }
      const filtered = MeshoptEncoder.encodeFilterOct(f, count, stride, bits);
      payload = Buffer.from(MeshoptEncoder.encodeGltfBuffer(filtered, count, stride, 'ATTRIBUTES'));
    } else {
      payload = Buffer.from(MeshoptEncoder.encodeGltfBuffer(raw, count, stride, mode));
    }
    const ext = { buffer: 0, byteOffset: 0, byteLength: payload.length, mode, byteStride: stride, count };
    if (filter) ext.filter = filter;
    const meta = {
      buffer: 1,
      byteOffset: 0,
      byteLength: count * stride,
      ...(mode === 'TRIANGLES' ? { target: 34963 } : { target: 34962, byteStride: stride }),
      extensions: { [EXT]: ext },
    };
    this.views.push({ meta, data: payload, meshopt: true });
    this.json.bufferViews.push({});
    a.bufferView = this.views.length - 1;
    a.byteOffset = 0;
    a.count = count;
    if (a.min || a.max) this.recomputeBounds(i, data);
    return a.bufferView;
  }

  /** Re-encode several index accessors into ONE shared TRIANGLES view (keeps the codec's ratio). */
  writeIndexBatch(entries) {
    const byType = new Map();
    for (const e of entries) {
      const ct = this.json.accessors[e.acc].componentType;
      if (!byType.has(ct)) byType.set(ct, []);
      byType.get(ct).push(e);
    }
    for (const [ct, list] of byType) {
      const c = COMP[ct];
      const total = list.reduce((n, e) => n + e.data.length, 0);
      const all = new c.Array(total);
      let at = 0;
      for (const e of list) { all.set(e.data, at); e.offset = at; at += e.data.length; }
      const raw = new Uint8Array(all.buffer, all.byteOffset, all.byteLength);
      const payload = Buffer.from(MeshoptEncoder.encodeGltfBuffer(raw, total, c.size, 'TRIANGLES'));
      const ext = { buffer: 0, byteOffset: 0, byteLength: payload.length, mode: 'TRIANGLES', byteStride: c.size, count: total };
      this.views.push({ meta: { buffer: 1, byteOffset: 0, byteLength: total * c.size, target: 34963, extensions: { [EXT]: ext } }, data: payload, meshopt: true });
      this.json.bufferViews.push({});
      for (const e of list) {
        const a = this.json.accessors[e.acc];
        a.bufferView = this.views.length - 1;
        a.byteOffset = e.offset * c.size;
        a.count = e.data.length;
      }
    }
  }

  recomputeBounds(i, data) {
    const { a, n } = this.accessorInfo(i);
    if (!(a.type === 'VEC3' && a.min)) return;
    const mn = Array(n).fill(Infinity);
    const mx = Array(n).fill(-Infinity);
    for (let e = 0; e < data.length / n; e++) for (let k = 0; k < n; k++) {
      mn[k] = Math.min(mn[k], data[e * n + k]);
      mx[k] = Math.max(mx[k], data[e * n + k]);
    }
    a.min = mn; a.max = mx;
  }

  /** Drop unreachable nodes/meshes/materials/textures/images/accessors/views; compact indices. */
  prune() {
    const j = this.json;
    for (const k of ['animations', 'skins', 'cameras']) if (j[k]?.length) throw new Error(`prune: ${k} unsupported`);
    const scene = activeScene(j);
    const keepNode = new Set();
    const walk = (i) => { if (keepNode.has(i)) return; keepNode.add(i); (j.nodes[i].children ?? []).forEach(walk); };
    scene.nodes.forEach(walk);
    const keepMesh = new Set(); const keepMat = new Set(); const keepAcc = new Set();
    for (const i of keepNode) {
      const m = j.nodes[i].mesh;
      if (m === undefined || keepMesh.has(m)) continue;
      keepMesh.add(m);
      for (const p of j.meshes[m].primitives) {
        if (p.material !== undefined) keepMat.add(p.material);
        if (p.indices !== undefined) keepAcc.add(p.indices);
        Object.values(p.attributes).forEach((x) => keepAcc.add(x));
        (p.targets ?? []).forEach((t) => Object.values(t).forEach((x) => keepAcc.add(x)));
      }
    }
    const keepTex = new Set();
    const scanTex = (obj) => {
      if (!obj || typeof obj !== 'object') return;
      for (const [k, v] of Object.entries(obj)) {
        if (v && typeof v === 'object' && Number.isInteger(v.index) && /texture$/i.test(k)) keepTex.add(v.index);
        else scanTex(v);
      }
    };
    keepMat.forEach((i) => scanTex(j.materials[i]));
    const keepImg = new Set();
    const texSource = (t) => [t.source, t.extensions?.EXT_texture_webp?.source, t.extensions?.KHR_texture_basisu?.source].filter((x) => x !== undefined);
    keepTex.forEach((i) => texSource(j.textures[i]).forEach((s) => keepImg.add(s)));
    const keepView = new Set();
    keepAcc.forEach((i) => keepView.add(j.accessors[i].bufferView));
    keepImg.forEach((i) => { if (j.images[i].bufferView !== undefined) keepView.add(j.images[i].bufferView); });

    const remap = (set) => { const m = new Map(); [...set].sort((a, b) => a - b).forEach((old, idx) => m.set(old, idx)); return m; };
    const nodeMap = remap(keepNode); const meshMap = remap(keepMesh); const matMap = remap(keepMat);
    const texMap = remap(keepTex); const imgMap = remap(keepImg); const accMap = remap(keepAcc); const viewMap = remap(keepView);
    const pick = (arr, set) => [...set].sort((a, b) => a - b).map((i) => arr[i]);

    const newNodes = pick(j.nodes, keepNode).map((n) => {
      const c = { ...n };
      if (c.children) c.children = c.children.map((x) => nodeMap.get(x));
      if (c.mesh !== undefined) c.mesh = meshMap.get(c.mesh);
      return c;
    });
    const newMeshes = pick(j.meshes, keepMesh).map((m) => ({
      ...m,
      primitives: m.primitives.map((p) => ({
        ...p,
        attributes: Object.fromEntries(Object.entries(p.attributes).map(([k, v]) => [k, accMap.get(v)])),
        ...(p.indices !== undefined ? { indices: accMap.get(p.indices) } : {}),
        ...(p.material !== undefined ? { material: matMap.get(p.material) } : {}),
      })),
    }));
    const fixTex = (obj) => {
      if (!obj || typeof obj !== 'object') return obj;
      if (Array.isArray(obj)) return obj.map(fixTex);
      const o = {};
      for (const [k, v] of Object.entries(obj)) {
        o[k] = v && typeof v === 'object' && Number.isInteger(v.index) && /texture$/i.test(k) ? { ...v, index: texMap.get(v.index) } : fixTex(v);
      }
      return o;
    };
    const newMats = pick(j.materials ?? [], keepMat).map(fixTex);
    const newTex = pick(j.textures ?? [], keepTex).map((t) => {
      const c = JSON.parse(JSON.stringify(t));
      if (c.source !== undefined) c.source = imgMap.get(c.source);
      for (const key of ['EXT_texture_webp', 'KHR_texture_basisu']) if (c.extensions?.[key]) c.extensions[key].source = imgMap.get(c.extensions[key].source);
      return c;
    });
    const newImgs = pick(j.images ?? [], keepImg).map((im) => ({ ...im, ...(im.bufferView !== undefined ? { bufferView: viewMap.get(im.bufferView) } : {}) }));
    const newAcc = pick(j.accessors, keepAcc).map((a) => ({ ...a, bufferView: viewMap.get(a.bufferView) }));
    const newViews = [...keepView].sort((a, b) => a - b).map((i) => this.views[i]);

    j.scenes[j.scene ?? 0].nodes = scene.nodes.map((x) => nodeMap.get(x));
    j.nodes = newNodes; j.meshes = newMeshes;
    if (j.materials) j.materials = newMats;
    if (j.textures) j.textures = newTex;
    if (j.images) j.images = newImgs;
    j.accessors = newAcc;
    // rebuild raw cache keys
    const oldRaw = this.rawCache; this.rawCache = new Map();
    [...keepView].sort((a, b) => a - b).forEach((old, idx) => { if (oldRaw.has(old)) this.rawCache.set(idx, oldRaw.get(old)); });
    this.views = newViews;
    j.bufferViews = newViews.map(() => ({}));
    return this;
  }

  /** Serialize: lays out compressed payloads in the BIN chunk and refreshes every bufferView record. */
  build() {
    const j = this.json;
    let binSize = 0; let fallback = 0;
    const parts = [];
    const placed = new Map(); // identical payloads (e.g. a texture shared by two images) are stored once
    j.bufferViews = this.views.map((view) => {
      const meta = JSON.parse(JSON.stringify(view.meta));
      const hash = createHash('sha1').update(view.data).digest('hex');
      let at = placed.get(hash);
      if (at === undefined) {
        at = binSize;
        placed.set(hash, at);
        parts.push(view.data, Buffer.alloc(align4(view.data.length) - view.data.length));
        binSize += align4(view.data.length);
      }
      if (view.meshopt) {
        meta.extensions[EXT].byteOffset = at;
        meta.extensions[EXT].byteLength = view.data.length;
        meta.buffer = 1;
        meta.byteOffset = fallback;
        fallback += align4(meta.byteLength);
      } else {
        meta.buffer = 0;
        meta.byteOffset = at;
        meta.byteLength = view.data.length;
      }
      return meta;
    });
    j.buffers[0].byteLength = binSize;
    if (j.buffers[1]) j.buffers[1].byteLength = fallback;
    return serializeGlb({ json: j, bin: Buffer.concat(parts) });
  }
}

// ---------------------------------------------------------------------------------------------
// Operations
// ---------------------------------------------------------------------------------------------

/** Keep only scene roots whose name matches `re`. */
export function keepRootsMatching(editor, re) {
  const scene = activeScene(editor.json);
  scene.nodes = scene.nodes.filter((i) => re.test(editor.json.nodes[i].name ?? ''));
  if (!scene.nodes.length) throw new Error(`keepRoots(${re}) removed everything`);
  editor.prune();
}

/**
 * Permanent Y-mirror of the whole model (det -1 baked into vertices), preserving what the v1 runtime did:
 *  - every non-root node: translation.y -> -y, rotation q -> (-x, y, -z, w)
 *  - mesh vertices/normals y -> -y, triangle winding reversed
 *  - nodes named /^Text/ keep un-mirrored glyph geometry (position.y negated; `Text`/`Text.001` also x += pi)
 */
export function bakeMirrorY(editor) {
  const j = editor.json;
  const isText = (n) => /^text/i.test(n.name ?? '');
  const flipNodes = new Set();
  const textMeshes = new Set();
  const visit = (i) => {
    const n = j.nodes[i];
    if (isText(n)) {
      if (n.mesh !== undefined) textMeshes.add(n.mesh);
      const t = n.translation ?? [0, 0, 0];
      n.translation = [t[0], -t[1], t[2]];
      if (n.name === 'Text' || n.name === 'Text.001') {
        const q = new THREE.Quaternion(...(n.rotation ?? [0, 0, 0, 1]));
        const e = new THREE.Euler().setFromQuaternion(q, 'XYZ');
        e.x += Math.PI;
        n.rotation = new THREE.Quaternion().setFromEuler(e).toArray();
      }
    } else {
      flipNodes.add(i);
      if (n.translation) n.translation = [n.translation[0], -n.translation[1], n.translation[2]];
      if (n.rotation) n.rotation = [-n.rotation[0], n.rotation[1], -n.rotation[2], n.rotation[3]];
      if (n.matrix) throw new Error('bakeMirrorY: matrix nodes unsupported');
    }
    (n.children ?? []).forEach(visit);
  };
  // roots stay untouched (legacy `obj !== root`), only their descendants/meshes are mirrored
  for (const r of activeScene(j).nodes) {
    const n = j.nodes[r];
    if (isText(n)) { visit(r); continue; }
    flipNodes.add(r);
    if (n.translation) n.translation = [n.translation[0], -n.translation[1], n.translation[2]];
    if (n.rotation) n.rotation = [-n.rotation[0], n.rotation[1], -n.rotation[2], n.rotation[3]];
    (n.children ?? []).forEach(visit);
  }
  const meshes = new Set();
  for (const i of flipNodes) if (j.nodes[i].mesh !== undefined && !textMeshes.has(j.nodes[i].mesh)) meshes.add(j.nodes[i].mesh);
  // Group by index accessor: vertex permutations depend only on the (flipped) index stream, and several
  // primitives may legitimately share normals/UVs/indices while differing in POSITION.
  const perms = new Map(); // idxAcc -> { newIdx, used }
  const attrIdx = new Map(); // attribute accessor -> idxAcc it is permuted with
  for (const m of meshes) for (const p of j.meshes[m].primitives) {
    for (const ai of Object.values(p.attributes)) {
      if (attrIdx.has(ai) && attrIdx.get(ai) !== p.indices) throw new Error('bakeMirrorY: accessor shared by different index streams');
      attrIdx.set(ai, p.indices);
    }
    if (perms.has(p.indices)) continue;
    const idx = editor.readAccessor(p.indices);
    for (let t = 0; t < idx.length; t += 3) { const x = idx[t + 1]; idx[t + 1] = idx[t + 2]; idx[t + 2] = x; }
    // Reversing winding changes the order in which vertices are first referenced; re-sort the vertex
    // stream by first use so the Meshopt index/vertex codecs keep their original compression ratio.
    const order = new Map(); const used = [];
    for (const vi of idx) if (!order.has(vi)) { order.set(vi, used.length); used.push(vi); }
    const newIdx = new idx.constructor(idx.length);
    for (let k = 0; k < idx.length; k++) newIdx[k] = order.get(idx[k]);
    perms.set(p.indices, { newIdx, used });
  }
  const attrName = new Map();
  for (const m of meshes) for (const p of j.meshes[m].primitives) for (const [name, ai] of Object.entries(p.attributes)) attrName.set(ai, name);
  for (const [ai, idxAcc] of attrIdx) {
    const { used } = perms.get(idxAcc);
    const attr = attrName.get(ai);
    const n = NCOMP[j.accessors[ai].type];
    const src = editor.readAccessor(ai);
    const data = new src.constructor(used.length * n);
    used.forEach((vi, k) => { for (let c = 0; c < n; c++) data[k * n + c] = src[vi * n + c]; });
    if (attr === 'POSITION' || attr === 'NORMAL' || attr === 'TANGENT') {
      for (let e = 0; e < used.length; e++) {
        const y = data[e * n + 1];
        data[e * n + 1] = y === -32768 ? 32767 : -y;
        if (attr === 'TANGENT') data[e * n + 3] = -data[e * n + 3];
      }
    }
    const meta = editor.views[j.accessors[ai].bufferView].meta.extensions?.[EXT];
    editor.writeAccessor(ai, data, { filter: attr === 'NORMAL' && meta?.filter === 'OCTAHEDRAL' ? 'OCTAHEDRAL' : undefined });
  }
  // Re-emit EVERY index accessor (mirrored or not) into one fresh shared view, otherwise the old shared view
  // would stay alive for the un-mirrored Text meshes together with all its now-stale mirrored ranges.
  const batch = [...perms].map(([acc, { newIdx }]) => ({ acc, data: newIdx }));
  const untouched = new Set(j.meshes.flatMap((m) => m.primitives.map((p) => p.indices)).filter((a) => !perms.has(a)));
  for (const acc of untouched) batch.push({ acc, data: editor.readAccessor(acc) });
  editor.writeIndexBatch(batch);
  editor.prune();
}

/**
 * Keep only the triangles of every mesh whose centroid lies on one side of `z = zWorld` (scene frame).
 * Used to carve a single DIMM out of a merged 2-DIMM kit mesh. Requires a single mesh node under the scene root.
 */
export function splitMeshesByWorldZ(editor, { keep = 'negative', zWorld = 0 } = {}) {
  const j = editor.json;
  const scene = activeScene(j);
  const world = new Map();
  const walk = (i, parent) => {
    const m = parent.clone().multiply(nodeLocalMatrix(j.nodes[i]));
    world.set(i, m);
    (j.nodes[i].children ?? []).forEach((c) => walk(c, m));
  };
  scene.nodes.forEach((r) => walk(r, new THREE.Matrix4()));
  const done = new Set();
  for (const [ni, M] of world) {
    const mesh = j.nodes[ni].mesh;
    if (mesh === undefined) continue;
    if (done.has(mesh)) throw new Error('splitMeshesByWorldZ: shared meshes unsupported');
    done.add(mesh);
    for (const p of j.meshes[mesh].primitives) {
      const posAcc = p.attributes.POSITION;
      const info = editor.accessorInfo(posAcc);
      const pos = editor.readAccessor(posAcc);
      const norm = info.a.normalized ? 1 / (info.c.size === 2 ? 32767 : 127) : 1;
      const idxAcc = p.indices;
      const idx = editor.readAccessor(idxAcc);
      const v = new THREE.Vector3();
      const zOf = (i) => v.set(pos[i * 3] * norm, pos[i * 3 + 1] * norm, pos[i * 3 + 2] * norm).applyMatrix4(M).z;
      const keptTris = [];
      for (let t = 0; t < idx.length; t += 3) {
        const zc = (zOf(idx[t]) + zOf(idx[t + 1]) + zOf(idx[t + 2])) / 3;
        if (keep === 'negative' ? zc < zWorld : zc >= zWorld) keptTris.push(idx[t], idx[t + 1], idx[t + 2]);
      }
      // compact vertices
      const remap = new Map(); const used = [];
      const newIdx = keptTris.map((vi) => { if (!remap.has(vi)) { remap.set(vi, used.length); used.push(vi); } return remap.get(vi); });
      for (const [attr, ai] of Object.entries(p.attributes)) {
        const n = NCOMP[j.accessors[ai].type];
        const src = editor.readAccessor(ai);
        const out = new src.constructor(used.length * n);
        used.forEach((vi, k) => { for (let c = 0; c < n; c++) out[k * n + c] = src[vi * n + c]; });
        const filter = attr === 'NORMAL' && editor.views[j.accessors[ai].bufferView].meta.extensions?.[EXT]?.filter === 'OCTAHEDRAL' ? 'OCTAHEDRAL' : undefined;
        editor.writeAccessor(ai, out, { filter });
      }
      const idxOut = new idx.constructor(newIdx);
      editor.writeAccessor(idxAcc, idxOut, { mode: 'TRIANGLES' });
    }
  }
  editor.prune();
}

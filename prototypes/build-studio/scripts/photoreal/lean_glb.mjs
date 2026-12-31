#!/usr/bin/env node
// Error-bounded geometry reduction for photo renders. Writes a new, uncompressed GLB; the source is never changed.
//
//   node lean_glb.mjs OUT_DIR ERROR_MM MODEL.glb [MODEL.glb ...]
//
// Nodes, names, extras, sockets, materials and images are copied untouched, so the rig cannot tell the difference.
// Skipped: primitives with a base-colour, emissive or occlusion texture (logos must not swim), alpha-mapped sheets
// (the rig punches them as authored), morph/skin data, and anything under 200 triangles. Tiling normal and
// roughness maps are fine: a corner keeps the UV of the original vertex whose normal matches its new face.
import { readFileSync, writeFileSync, mkdirSync } from 'node:fs';
import { basename, join } from 'node:path';
import { createHash } from 'node:crypto';
import { MeshoptDecoder, MeshoptSimplifier } from './vendor/meshoptimizer/index.js'; // 1.3.0, MIT; 0.18 lacks Permissive
await Promise.all([MeshoptDecoder.ready, MeshoptSimplifier.ready]);

// T-junctions of CAD exports look like open borders and non-manifold edges; locking them would freeze most vertices.
const FLAGS = ['Permissive'];
const KEEP = /^SFF_Perf_Mesh|^SFF_Case_Fixed_Mesh|^T1 Perf|6061_Top|grille|perf|mesh/i;
const CREASE = Math.cos((35 * Math.PI) / 180), LOOSE = (5 * Math.PI) / 180, TRUST = Math.cos((8 * Math.PI) / 180);
const TYPES = { 5120: Int8Array, 5121: Uint8Array, 5122: Int16Array, 5123: Uint16Array, 5125: Uint32Array, 5126: Float32Array };
const WIDTH = { SCALAR: 1, VEC2: 2, VEC3: 3, VEC4: 4, MAT4: 16 };
const FULL = { 5120: 127, 5121: 255, 5122: 32767, 5123: 65535 };

function parse(path) {
  const raw = readFileSync(path);
  const size = raw.readUInt32LE(12);
  const json = JSON.parse(raw.subarray(20, 20 + size).toString());
  return { json, bin: raw.subarray(28 + size), bytes: raw.length };
}

function reader({ json, bin }) {
  const views = new Map();
  const view = (i) => {
    if (views.has(i)) return views.get(i);
    const v = json.bufferViews[i];
    const x = v.extensions?.EXT_meshopt_compression ?? v.extensions?.KHR_meshopt_compression;
    let data;
    if (x) {
      data = new Uint8Array(x.count * x.byteStride);
      const at = x.byteOffset ?? 0;
      MeshoptDecoder.decodeGltfBuffer(data, x.count, x.byteStride, new Uint8Array(bin.subarray(at, at + x.byteLength)), x.mode, x.filter);
    } else data = new Uint8Array(bin.subarray(v.byteOffset ?? 0, (v.byteOffset ?? 0) + v.byteLength));
    views.set(i, data);
    return data;
  };
  // Tightly packed copy of an accessor's own bytes, plus its element size.
  const packed = (i) => {
    const a = json.accessors[i];
    if (a.sparse || a.bufferView === undefined) throw new Error('sparse accessor');
    const v = json.bufferViews[a.bufferView], x = v.extensions?.EXT_meshopt_compression ?? v.extensions?.KHR_meshopt_compression;
    const item = TYPES[a.componentType].BYTES_PER_ELEMENT * WIDTH[a.type], stride = v.byteStride ?? x?.byteStride ?? item;
    const src = view(a.bufferView), out = new Uint8Array(item * a.count), at = a.byteOffset ?? 0;
    for (let k = 0; k < a.count; k++) out.set(src.subarray(at + k * (a.type === 'SCALAR' && !x ? (v.byteStride ?? item) : stride), at + k * (a.type === 'SCALAR' && !x ? (v.byteStride ?? item) : stride) + item), k * item);
    return { data: out, item, a };
  };
  const floats = (i) => {
    const { data, a } = packed(i), t = new TYPES[a.componentType](data.buffer);
    const f = Float32Array.from(t);
    if (a.normalized) for (let k = 0; k < f.length; k++) f[k] = Math.max(f[k] / FULL[a.componentType], -1);
    return f;
  };
  return { view, packed, floats };
}

function worldScales(json) {
  const scale = new Map(), parent = new Map();
  json.nodes.forEach((n, i) => n.children?.forEach((c) => parent.set(c, i)));
  json.nodes.forEach((n, i) => {
    if (n.mesh === undefined) return;
    let s = 1;
    for (let k = i; k !== undefined; k = parent.get(k)) {
      const m = json.nodes[k];
      s *= m.matrix ? Math.max(...[0, 4, 8].map((c) => Math.hypot(...m.matrix.slice(c, c + 3)))) : Math.max(...(m.scale ?? [1]).map(Math.abs));
    }
    scale.set(n.mesh, Math.max(scale.get(n.mesh) ?? 0, s));
  });
  return scale;
}

// Mean angle between authored corner normals and their faces, by area. Finely modelled parts stay under 4 degrees;
// coarse smooth-shaded tubes and seals sit at 11-19 and live from their normals, so they are left alone.
function looseness(index, pos, nrm) {
  let total = 0, sum = 0;
  for (let t = 0; t < index.length; t += 3) {
    const [a, b, c] = [index[t] * 3, index[t + 1] * 3, index[t + 2] * 3];
    const u = [0, 1, 2].map((k) => pos[b + k] - pos[a + k]), w = [0, 1, 2].map((k) => pos[c + k] - pos[a + k]);
    const x = [u[1] * w[2] - u[2] * w[1], u[2] * w[0] - u[0] * w[2], u[0] * w[1] - u[1] * w[0]], area = Math.hypot(...x);
    if (!area) continue;
    for (const v of [a, b, c]) sum += (area / 3) * Math.acos(Math.min(1, Math.abs(nrm[v] * x[0] + nrm[v + 1] * x[1] + nrm[v + 2] * x[2]) / area));
    total += area;
  }
  return total ? sum / total : 0;
}

// Weld by position so flat-shaded and beveled meshes can collapse, then give every corner of the result the
// original vertex at that position whose normal fits the new face best. Shading stays as authored.
function simplify(index, pos, nrm, errorM, scale) {
  const n = pos.length / 3, first = new Uint32Array(n), wedges = new Map(), seen = new Map();
  const grid = 5e-7 / scale;
  for (let i = 0; i < n; i++) {
    const key = `${Math.round(pos[3 * i] / grid)},${Math.round(pos[3 * i + 1] / grid)},${Math.round(pos[3 * i + 2] / grid)}`;
    const f = seen.get(key);
    if (f === undefined) { seen.set(key, i); first[i] = i; wedges.set(i, [i]); } else { first[i] = f; wedges.get(f).push(i); }
  }
  const welded = new Uint32Array(index.length);
  let fill = 0;
  for (let t = 0; t < index.length; t += 3) {
    const a = first[index[t]], b = first[index[t + 1]], c = first[index[t + 2]];
    if (a !== b && b !== c && a !== c) { welded[fill++] = a; welded[fill++] = b; welded[fill++] = c; }
  }
  const input = welded.slice(0, fill);
  const extent = MeshoptSimplifier.getScale(pos, 3);
  const [out] = MeshoptSimplifier.simplify(input, pos, 3, 0, errorM / scale / extent, FLAGS);
  // Collapsing a bevel leaves its tilted normals on the flat next to it. Rebuild what the shading should be from the
  // new faces (area and angle weighted, split at creases). Keep the authored normal where it agrees.
  const faces = out.length / 3, normal = new Float64Array(faces * 3), weight = new Float64Array(out.length), ring = new Map();
  const sub = (a, b) => [pos[3 * a] - pos[3 * b], pos[3 * a + 1] - pos[3 * b + 1], pos[3 * a + 2] - pos[3 * b + 2]];
  for (let f = 0; f < faces; f++) {
    const v = [out[3 * f], out[3 * f + 1], out[3 * f + 2]], u = sub(v[1], v[0]), w = sub(v[2], v[0]);
    const x = [u[1] * w[2] - u[2] * w[1], u[2] * w[0] - u[0] * w[2], u[0] * w[1] - u[1] * w[0]], twice = Math.hypot(...x) || 1e-30;
    for (let k = 0; k < 3; k++) {
      normal[3 * f + k] = x[k] / twice;
      const p = sub(v[(k + 1) % 3], v[k]), q = sub(v[(k + 2) % 3], v[k]);
      const c = (p[0] * q[0] + p[1] * q[1] + p[2] * q[2]) / (Math.hypot(...p) * Math.hypot(...q) || 1e-30);
      weight[3 * f + k] = twice * Math.acos(Math.min(1, Math.max(-1, c)));
      if (!ring.has(v[k])) ring.set(v[k], []);
      ring.get(v[k]).push(3 * f + k);
    }
  }
  const result = new Uint32Array(out.length), extra = [], made = new Map();
  for (let c = 0; c < out.length; c++) {
    const v = out[c], f = 3 * Math.floor(c / 3);
    const sum = [0, 0, 0];
    for (const o of ring.get(v)) {
      const g = 3 * Math.floor(o / 3);
      if (normal[f] * normal[g] + normal[f + 1] * normal[g + 1] + normal[f + 2] * normal[g + 2] < CREASE) continue;
      for (let k = 0; k < 3; k++) sum[k] += normal[g + k] * weight[o];
    }
    const length = Math.hypot(...sum) || 1, want = sum.map((x) => x / length);
    let best = v, dot = -2;
    for (const w of wedges.get(v)) {
      const d = nrm[3 * w] * want[0] + nrm[3 * w + 1] * want[1] + nrm[3 * w + 2] * want[2];
      if (d > dot) { dot = d; best = w; }
    }
    if (dot >= TRUST) { result[c] = best; continue; }
    const unit = want, key = `${best},${unit.map((x) => Math.round(x * 500))}`;
    if (!made.has(key)) { extra.push([best, unit]); made.set(key, n + extra.length - 1); }
    result[c] = made.get(key);
  }
  return { index: result, extra };
}

function lean(path, outDir, errorMm) {
  const glb = parse(path), { json } = glb, read = reader(glb), scales = worldScales(json);
  const chunks = [], views = [], accessors = [];
  let at = 0;
  const addView = (data, extra = {}) => {
    views.push({ buffer: 0, byteOffset: at, byteLength: data.length, ...extra });
    chunks.push(data);
    at += data.length;
    const pad = (4 - (at % 4)) % 4;
    if (pad) { chunks.push(new Uint8Array(pad)); at += pad; }
    return views.length - 1;
  };
  const cache = new Map();
  const addAccessor = (a, data, item) => {
    const key = createHash('sha1').update(`${a.componentType}${a.type}${a.normalized}`).update(data).digest('hex');
    if (cache.has(key)) return cache.get(key);
    // Vertex data must stay 4-byte aligned per element.
    const stride = Math.ceil(item / 4) * 4, count = data.length / item;
    let bytes = data;
    if (a.type !== 'SCALAR' && stride !== item) {
      bytes = new Uint8Array(stride * count);
      for (let i = 0; i < count; i++) bytes.set(data.subarray(i * item, i * item + item), i * stride);
    }
    const out = { bufferView: addView(bytes, a.type === 'SCALAR' ? {} : { byteStride: stride }), componentType: a.componentType, count, type: a.type };
    if (a.normalized) out.normalized = true;
    if (a.min) {
      const t = new TYPES[a.componentType](data.slice().buffer), w = WIDTH[a.type];
      out.min = Array.from({ length: w }, (_, k) => { let m = Infinity; for (let i = k; i < t.length; i += w) m = Math.min(m, t[i]); return m; });
      out.max = Array.from({ length: w }, (_, k) => { let m = -Infinity; for (let i = k; i < t.length; i += w) m = Math.max(m, t[i]); return m; });
    }
    accessors.push(out);
    cache.set(key, accessors.length - 1);
    return accessors.length - 1;
  };
  let before = 0, after = 0;
  json.meshes.forEach((mesh, m) => {
    for (const p of mesh.primitives) {
      const ids = Object.entries(p.attributes), mat = json.materials?.[p.material] ?? {};
      const src = p.indices === undefined ? null : read.packed(p.indices);
      const count = json.accessors[p.attributes.POSITION].count;
      const index = src ? Uint32Array.from(new TYPES[src.a.componentType](src.data.buffer)) : Uint32Array.from({ length: count }, (_, i) => i);
      before += index.length / 3;
      const textured = mat.occlusionTexture || mat.emissiveTexture || mat.pbrMetallicRoughness?.baseColorTexture;
      let next = { index, extra: [] };
      if ((p.mode ?? 4) === 4 && !p.targets && !textured && (mat.alphaMode ?? 'OPAQUE') === 'OPAQUE' && !KEEP.test(mat.name ?? '')
          && p.attributes.NORMAL !== undefined && p.attributes.JOINTS_0 === undefined && index.length >= 600) {
        const pos = read.floats(p.attributes.POSITION), nrm = read.floats(p.attributes.NORMAL);
        const tried = looseness(index, pos, nrm) < LOOSE ? simplify(index, pos, nrm, errorMm / 1000, scales.get(m) ?? 1) : next;
        if (tried.index.length < index.length * 0.9) next = tried;
      }
      after += next.index.length / 3;
      const slot = new Map(), order = [];
      const remap = next.index.map((v) => { if (!slot.has(v)) { slot.set(v, order.length); order.push(v); } return slot.get(v); });
      for (const [name, id] of ids) {
        const { data, item, a } = read.packed(id), out = new Uint8Array(order.length * item);
        const one = new TYPES[a.componentType](WIDTH[a.type]);
        order.forEach((v, i) => {
          const e = v >= count ? next.extra[v - count] : null;
          out.set(data.subarray((e ? e[0] : v) * item, (e ? e[0] : v) * item + item), i * item);
          if (e && name === 'NORMAL') {
            for (let k = 0; k < 3; k++) one[k] = a.componentType === 5126 ? e[1][k] : Math.round(e[1][k] * FULL[a.componentType]);
            out.set(new Uint8Array(one.buffer).subarray(0, item), i * item);
          }
        });
        p.attributes[name] = addAccessor(a, out, item);
      }
      const wide = order.length > 65535 ? Uint32Array.from(remap) : Uint16Array.from(remap);
      p.indices = addAccessor({ componentType: order.length > 65535 ? 5125 : 5123, type: 'SCALAR' }, new Uint8Array(wide.buffer), wide.BYTES_PER_ELEMENT);
    }
  });
  // Parts repeated with identical geometry become one shared mesh, i.e. one BVH in the renderer.
  const same = new Map(), target = json.meshes.map((mesh, i) => {
    const key = JSON.stringify([mesh.primitives, mesh.extras ?? null]);
    if (!same.has(key)) same.set(key, i);
    return same.get(key);
  });
  for (const n of json.nodes) if (n.mesh !== undefined) n.mesh = target[n.mesh];
  for (const image of json.images ?? []) if (image.bufferView !== undefined) image.bufferView = addView(read.view(image.bufferView));
  if (json.animations || json.skins) throw new Error('animated or skinned model');
  Object.assign(json, { accessors, bufferViews: views, buffers: [{ byteLength: at }] });
  for (const key of ['extensionsUsed', 'extensionsRequired']) if (json[key]) {
    json[key] = json[key].filter((e) => !/meshopt/.test(e));
    if (!json[key].length) delete json[key];
  }
  const text = Buffer.from(JSON.stringify(json)), head = Buffer.concat([text, Buffer.alloc((4 - (text.length % 4)) % 4, 32)]);
  const body = Buffer.concat(chunks), top = Buffer.alloc(20), mid = Buffer.alloc(8);
  top.write('glTF'); top.writeUInt32LE(2, 4); top.writeUInt32LE(28 + head.length + body.length, 8);
  top.writeUInt32LE(head.length, 12); top.write('JSON', 16);
  mid.writeUInt32LE(body.length, 0); mid.write('BIN\0', 4);
  mkdirSync(outDir, { recursive: true });
  writeFileSync(join(outDir, basename(path)), Buffer.concat([top, head, mid, body]));
  return { file: basename(path), before, after, shared: target.filter((t, i) => t !== i).length };
}

const [outDir, error, ...files] = process.argv.slice(2);
if (!files.length || !(Number(error) > 0)) { console.error('usage: lean_glb.mjs OUT_DIR ERROR_MM MODEL.glb ...'); process.exit(2); }
for (const f of files) {
  try { console.log(JSON.stringify(lean(f, outDir, Number(error)))); } catch (e) { console.log(JSON.stringify({ file: basename(f), error: e.message })); process.exitCode = 1; }
}

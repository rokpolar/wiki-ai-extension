// Run from the studio directory with an original GLB directory and an output directory.
import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import { execFileSync } from 'node:child_process';
import { createHash } from 'node:crypto';
import { gzipSync, brotliCompressSync, constants } from 'node:zlib';
import { MeshoptEncoder } from 'meshoptimizer';
import { MeshoptDecoder } from 'three/addons/libs/meshopt_decoder.module.js';

const [, , input, output] = process.argv;
assert(input && output && path.resolve(input) !== path.resolve(output),
  'Usage: node scripts/ops/optimize-hardware.mjs SOURCE_DIR DEST_DIR');
await Promise.all([MeshoptEncoder.ready, MeshoptDecoder.ready]);
const ext = 'EXT_meshopt_compression';
const webp = 'EXT_texture_webp';
const align = n => Math.ceil(n / 4) * 4;

function read(bytes) {
  assert.equal(bytes.toString('ascii', 0, 4), 'glTF');
  const end = 20 + bytes.readUInt32LE(12);
  const doc = JSON.parse(bytes.subarray(20, end));
  assert(doc.extensionsRequired.includes(ext));
  assert.equal(bytes.toString('ascii', end + 4, end + 8), 'BIN\0');
  const bin = bytes.subarray(end + 8);
  assert.equal(bin.length, align(doc.buffers[0].byteLength));
  const chunks = doc.bufferViews.map(view => {
    const { buffer, byteOffset = 0, byteLength } = view.extensions?.[ext] ?? view;
    assert.equal(buffer, 0);
    assert(byteOffset + byteLength <= bin.length);
    return bin.subarray(byteOffset, byteOffset + byteLength);
  });
  return { doc, chunks };
}

function write(doc, chunks) {
  const offsets = new Map();
  const parts = [];
  let size = 0;
  chunks.forEach((data, i) => {
    const view = doc.bufferViews[i];
    const ref = view.extensions?.[ext] ?? view;
    const hash = createHash('sha256').update(data).digest('hex');
    if (!offsets.has(hash)) {
      offsets.set(hash, size);
      parts.push(data, Buffer.alloc(align(data.length) - data.length));
      size += align(data.length);
    }
    ref.byteOffset = offsets.get(hash);
    ref.byteLength = data.length;
  });
  doc.buffers[0].byteLength = size;
  const json = Buffer.from(JSON.stringify(doc));
  const header = Buffer.alloc(20);
  header.write('glTF');
  header.writeUInt32LE(2, 4);
  header.writeUInt32LE(28 + align(json.length) + size, 8);
  header.writeUInt32LE(align(json.length), 12);
  header.write('JSON', 16);
  const bin = Buffer.alloc(8);
  bin.writeUInt32LE(size);
  bin.write('BIN', 4);
  return Buffer.concat([header, json, Buffer.alloc(align(json.length) - json.length, 32), bin, ...parts]);
}

function decode(e, data) {
  const raw = new Uint8Array(e.count * e.byteStride);
  MeshoptDecoder.decodeGltfBuffer(raw, e.count, e.byteStride, data, e.mode, e.filter);
  return raw;
}

// EXT_meshopt_compression EXPONENTIAL uses a signed 24-bit mantissa and 8-bit exponent.
function packUV(e, data) {
  assert.equal(e.byteStride, 8);
  assert(!e.filter);
  const uv = new Float32Array(decode(e, data).buffer);
  const words = Int32Array.from(uv, value => {
    const mantissa = Math.round(value * 8192);
    assert(Math.abs(mantissa) < 2 ** 23);
    return (-13 << 24) | (mantissa & 0xffffff);
  });
  const result = Buffer.from(MeshoptEncoder.encodeVertexBuffer(new Uint8Array(words.buffer), e.count, 8));
  if (result.length >= data.length) return data;
  e.filter = 'EXPONENTIAL';
  const restored = new Float32Array(decode(e, result).buffer);
  assert(uv.every((x, i) => Math.abs(x - restored[i]) <= 1 / 16384));
  return result;
}

function optimize(name, original) {
  const { doc, chunks } = read(original);
  const primitives = doc.meshes.flatMap(m => m.primitives);
  const triangles = primitives.reduce((sum, p) => sum + doc.accessors[p.indices].count / 3, 0);
  const uvViews = new Set();
  if (name === 'SF1000.glb') {
    for (const p of primitives) {
      const a = doc.accessors[p.attributes.TEXCOORD_0];
      if (!a) continue;
      assert(a.componentType === 5126 && a.type === 'VEC2');
      uvViews.add(a.bufferView);
    }
    for (const i of uvViews) {
      assert(doc.accessors.filter(a => a.bufferView === i).length === 1);
      chunks[i] = packUV(doc.bufferViews[i].extensions[ext], chunks[i]);
    }
  }
  for (const [source, image] of (doc.images ?? []).entries()) {
    assert.equal(image.mimeType, 'image/png');
    const png = chunks[image.bufferView];
    if (uvViews.size) assert(Math.max(png.readUInt32BE(16), png.readUInt32BE(20)) <= 512);
    const encoded = execFileSync('cwebp', ['-quiet', '-lossless', '-exact', '-m', '6', '-o', '-', '--', '-'],
      { input: png, maxBuffer: 16 << 20 });
    if (encoded.length >= png.length) continue;
    chunks[image.bufferView] = encoded;
    image.mimeType = 'image/webp';
    for (const t of doc.textures.filter(t => t.source === source)) {
      (t.extensions ??= {})[webp] = { source };
      delete t.source;
    }
    for (const list of [doc.extensionsUsed, doc.extensionsRequired]) if (!list.includes(webp)) list.push(webp);
  }
  const result = write(doc, chunks);
  const check = read(result);
  const before = read(original);
  for (const key of ['scenes', 'nodes', 'meshes', 'materials', 'accessors', 'extras']) {
    assert.deepEqual(check.doc[key], before.doc[key]);
  }
  check.chunks.forEach((data, i) => {
    assert(data.equals(chunks[i]));
    const e = check.doc.bufferViews[i].extensions?.[ext];
    if (!e) return;
    decode(e, data);
    if (!uvViews.has(i)) assert(data.equals(before.chunks[i]));
  });
  console.log(name, triangles, original.length, result.length, gzipSync(result, { level: 6 }).length,
    brotliCompressSync(result, { params: { [constants.BROTLI_PARAM_QUALITY]: 6 } }).length);
  return result.length < original.length ? result : original;
}

fs.mkdirSync(output, { recursive: true });
console.log('file triangles original packed gzip6 br6');
for (const name of ['SF1000.glb', 'B850-I.glb', 'PA120.glb', 'RTX5090FE.glb', 'TridentZ5.glb']) {
  const bytes = optimize(name, fs.readFileSync(path.join(input, name)));
  fs.writeFileSync(path.join(output, name), bytes);
}

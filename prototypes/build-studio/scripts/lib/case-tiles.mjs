import { parseGlb, serializeGlb } from './datum-lib.mjs';
import { crc32, deflateSync } from 'node:zlib';
// Embed repeatable RGBA tiles so the perforations survive offline viewing.
export function png(n, pixel) {
  const u = (v) => {
    const b = Buffer.alloc(4);
    b.writeUInt32BE(v);
    return b;
  };
  const chunk = (tag, data) => {
    const b = Buffer.concat([Buffer.from(tag), data]);
    return Buffer.concat([u(data.length), b, u(crc32(b))]);
  };
  const raw = Buffer.alloc(n * (4 * n + 1));
  for (let y = 0; y < n; y++)
    for (let x = 0; x < n; x++) raw.set(pixel(x / n, y / n), y * (4 * n + 1) + 1 + x * 4);
  return Buffer.concat([
    Buffer.from('89504e470d0a1a0a', 'hex'),
    chunk('IHDR', Buffer.concat([u(n), u(n), Buffer.from([8, 6, 0, 0, 0])])),
    chunk('IDAT', deflateSync(raw)),
    chunk('IEND', Buffer.alloc(0)),
  ]);
}
export function texture(bytes, tiles) {
  const { json: j, bin } = parseGlb(bytes),
    chunks = [bin];
  j.images = [];
  j.textures = [];
  for (const m of j.materials) {
    const tile = tiles.get(m.name);
    if (!tile) continue;
    const bufferView =
      j.bufferViews.push({ buffer: 0, byteOffset: Buffer.concat(chunks).length, byteLength: tile.length }) -
      1;
    chunks.push(tile, Buffer.alloc((4 - (tile.length % 4)) % 4));
    const source = j.images.push({ bufferView, mimeType: 'image/png' }) - 1;
    m.pbrMetallicRoughness.baseColorTexture = { index: j.textures.push({ source }) - 1 };
  }
  const data = Buffer.concat(chunks);
  j.buffers[0].byteLength = data.length;
  return serializeGlb({ json: j, bin: data });
}

// Run with no arguments for missing previews, with stems to refresh those
// previews, or with --all to refresh the entire catalog.
import { spawnSync } from 'node:child_process';
import { readdir, readFile, writeFile, mkdtemp, rename, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { MeshoptDecoder } from 'meshoptimizer';

const models = fileURLToPath(new URL('../../public/models/', import.meta.url));
const previews = fileURLToPath(new URL('../../public/previews/', import.meta.url));
const renderer = fileURLToPath(new URL('./render-preview-blender.py', import.meta.url));
const blender = '/Applications/Blender.app/Contents/MacOS/Blender';
const meshopt = 'EXT_meshopt_compression';
const jsonChunk = 0x4e4f534a;
const binChunk = 0x004e4942;

function chunk(type, bytes, padding = 0) {
  const length = Math.ceil(bytes.length / 4) * 4;
  const result = Buffer.alloc(8 + length, padding);
  result.writeUInt32LE(length, 0);
  result.writeUInt32LE(type, 4);
  bytes.copy(result, 8);
  return result;
}

async function prepareModel(source, destination) {
  const glb = await readFile(source);
  if (glb.toString('ascii', 0, 4) !== 'glTF' || glb.readUInt32LE(4) !== 2 ||
      glb.readUInt32LE(16) !== jsonChunk) {
    throw new Error('Expected a glTF 2.0 binary file');
  }

  const binOffset = 20 + glb.readUInt32LE(12);
  const document = JSON.parse(glb.toString('utf8', 20, binOffset));
  if (!document.extensionsUsed?.includes(meshopt)) return source;

  await MeshoptDecoder.ready;
  const buffers = document.buffers.map((buffer, index) => {
    if (buffer.uri) {
      if (!buffer.uri.startsWith('data:') || !buffer.uri.includes(';base64,')) {
        throw new Error('Compressed previews require embedded GLB buffers');
      }
      return Buffer.from(buffer.uri.split(',')[1], 'base64');
    }
    if (index === 0 && glb.readUInt32LE(binOffset + 4) === binChunk) {
      return glb.subarray(binOffset + 8, binOffset + 8 + glb.readUInt32LE(binOffset));
    }
    // A required meshopt extension can point the normal view at a placeholder.
    return undefined;
  });

  const views = [];
  let offset = 0;
  for (const view of document.bufferViews) {
    const compression = view.extensions?.[meshopt];
    const sourceView = compression ?? view;
    const start = sourceView.byteOffset ?? 0;
    const encoded = buffers[sourceView.buffer]?.subarray(start, start + sourceView.byteLength);
    if (encoded?.length !== sourceView.byteLength) {
      throw new Error('GLB buffer view points outside its embedded buffer');
    }

    let bytes = encoded;
    if (compression) {
      const { count, byteStride, mode, filter } = compression;
      bytes = Buffer.alloc(count * byteStride);
      MeshoptDecoder.decodeGltfBuffer(bytes, count, byteStride, encoded, mode, filter);
      delete view.extensions[meshopt];
      if (!Object.keys(view.extensions).length) delete view.extensions;
    }

    view.buffer = 0;
    view.byteOffset = offset;
    view.byteLength = bytes.length;
    const padding = (4 - bytes.length % 4) % 4;
    views.push(bytes, Buffer.alloc(padding));
    offset += bytes.length + padding;
  }

  document.buffers = [{ byteLength: offset }];
  for (const key of ['extensionsUsed', 'extensionsRequired']) {
    if (!document[key]) continue;
    document[key] = document[key].filter(name => name !== meshopt);
    if (!document[key].length) delete document[key];
  }

  const json = chunk(jsonChunk, Buffer.from(JSON.stringify(document)), 0x20);
  const binary = chunk(binChunk, Buffer.concat(views, offset));
  const header = Buffer.from(glb.subarray(0, 12));
  header.writeUInt32LE(header.length + json.length + binary.length, 8);
  await writeFile(destination, Buffer.concat([header, json, binary]));
  return destination;
}

async function render(stem) {
  const temp = await mkdtemp(join(tmpdir(), 'build-studio-preview-'));
  try {
    const source = await prepareModel(join(models, stem + '.glb'), join(temp, stem + '.glb'));
    const output = join(temp, stem + '.webp');
    const result = spawnSync(blender, [
      '--background', '--python-exit-code', '1', '--python', renderer, '--', source, output,
    ], { encoding: 'utf8' });
    if (result.error) throw result.error;
    if (result.status !== 0) {
      throw new Error(`Blender exited with ${result.status ?? result.signal}\n${result.stdout}${result.stderr}`);
    }

    const bytes = await readFile(output);
    if (bytes.length <= 5000 || bytes.toString('ascii', 0, 4) !== 'RIFF' ||
        bytes.toString('ascii', 8, 12) !== 'WEBP' || bytes.readUInt32LE(4) !== bytes.length - 8) {
      throw new Error('Blender did not produce a valid WebP preview over 5 KB');
    }
    await rename(output, join(previews, stem + '.webp'));
    console.log(`Rendered ${stem}.webp (${bytes.length} bytes)`);
  } finally {
    await rm(temp, { recursive: true, force: true });
  }
}

async function main(args) {
  const stems = (await readdir(models))
    .filter(filename => filename.endsWith('.glb'))
    .map(filename => filename.slice(0, -4))
    .sort();
  const all = args.length === 1 && args[0] === '--all';
  if (!all) {
    const unknown = args.filter(stem => !stems.includes(stem));
    if (unknown.length) throw new Error(`Unknown model or option: ${unknown.join(', ')}`);
  }

  const existing = new Set(await readdir(previews));
  const selected = all || !args.length ? stems : [...new Set(args)];
  let skipped = 0;
  let failed = 0;
  for (const stem of selected) {
    if (!args.length && existing.has(stem + '.webp')) {
      skipped++;
      continue;
    }
    console.log(`Rendering ${stem}…`);
    try {
      await render(stem);
    } catch (error) {
      failed++;
      console.error(`${stem}: ${error.message}`);
    }
  }
  console.log(`Rendered ${selected.length - skipped - failed}, skipped ${skipped} existing, failed ${failed}.`);
  if (failed) process.exitCode = 1;
}

main(process.argv.slice(2)).catch(error => {
  console.error(error.message);
  process.exitCode = 1;
});

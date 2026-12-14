import fs from 'node:fs';
import path from 'node:path';
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);

function resolveModule(pkgName) {
  const candidates = [
    path.resolve('prototypes/build-studio/node_modules'),
    path.resolve('node_modules'),
    '/Users/rokpolar/Documents/ChatGPT/wiki plugin/B850-I/node_modules',
    '/Users/rokpolar/Documents/ChatGPT/wiki plugin/T1/.web/node_modules',
  ];
  for (const dir of candidates) {
    const target = path.join(dir, pkgName);
    if (fs.existsSync(target)) {
      return require(target);
    }
  }
  return require(pkgName);
}

const { NodeIO } = resolveModule('@gltf-transform/core');
const { ALL_EXTENSIONS } = resolveModule('@gltf-transform/extensions');
const { meshopt } = resolveModule('@gltf-transform/functions');
const { MeshoptEncoder } = resolveModule('meshoptimizer');

const [, , inputPath, outputPath] = process.argv;
if (!inputPath || !outputPath) {
  console.error('Usage: node pack_glb.mjs <input.glb> <output.glb>');
  process.exit(1);
}

await MeshoptEncoder.ready;

const io = new NodeIO()
  .registerExtensions(ALL_EXTENSIONS)
  .registerDependencies({ 'meshopt.encoder': MeshoptEncoder });

const doc = await io.read(path.resolve(inputPath));
await doc.transform(
  meshopt({
    encoder: MeshoptEncoder,
    level: 'high',
    quantizePosition: 16,
    quantizeTexcoord: 16,
  })
);

await io.write(path.resolve(outputPath), doc);
const inBytes = fs.statSync(path.resolve(inputPath)).size;
const outBytes = fs.statSync(path.resolve(outputPath)).size;
console.log(`Packed ${path.basename(inputPath)} (${inBytes} B) -> ${outputPath} (${outBytes} B)`);

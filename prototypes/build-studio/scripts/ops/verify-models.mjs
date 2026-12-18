// Node smoke test for scene structure. Pixel decoding requires a browser or an image tool.
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { MeshoptDecoder } from 'three/addons/libs/meshopt_decoder.module.js';
import { Box3 } from 'three';
import fs from 'node:fs';
import assert from 'node:assert/strict';

globalThis.self = globalThis;
globalThis.createImageBitmap = async () => ({ width: 1, height: 1 });
globalThis.ProgressEvent ??= class {};

async function snapshot(file) {
  const bytes = new Uint8Array(fs.readFileSync(file));
  const loader = new GLTFLoader().setMeshoptDecoder(MeshoptDecoder);
  const { scene } = await loader.parseAsync(bytes.buffer, '');
  const bounds = new Box3().setFromObject(scene, true);
  const nodes = [];
  scene.traverse(o => {
    nodes.push([o.name, o.matrixWorld.toArray(), o.material?.name, o.geometry?.index?.count,
      o.material?.emissive?.getHex(), o.material?.normalMap?.isTexture, o.material?.map?.isTexture]);
  });
  return { nodes, bounds };
}

const [, , source, target] = process.argv;
assert(source && target, 'Usage: node scripts/ops/verify-models.mjs SOURCE_DIR DEST_DIR');
const files = fs.readdirSync(source).filter(name => name.endsWith('.glb'));
assert(files.length);
for (const name of files) {
  assert.deepEqual(await snapshot(target + '/' + name), await snapshot(source + '/' + name));
  console.log(name, 'OK');
}

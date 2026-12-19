#!/usr/bin/env node
// Dev tool: print node tree + world AABB (mm) of GLB files. Usage: node scripts/ops/inspect-glb.mjs file.glb [--tree] [--depth N]
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { MeshoptDecoder } from 'three/addons/libs/meshopt_decoder.module.js';
import { Box3, Vector3, Quaternion } from 'three';
import fs from 'node:fs';

globalThis.self = globalThis;
globalThis.createImageBitmap = async () => ({ width: 1, height: 1 });
globalThis.ProgressEvent ??= class {};

export async function loadGlb(file, isBuffer = false) {
  const bytes = new Uint8Array(isBuffer ? file : fs.readFileSync(file));
  const loader = new GLTFLoader().setMeshoptDecoder(MeshoptDecoder);
  const gltf = await loader.parseAsync(bytes.buffer.slice(bytes.byteOffset, bytes.byteOffset + bytes.byteLength), '');
  gltf.scene.updateMatrixWorld(true);
  return gltf;
}
const f = (v) => v.toArray().map((n) => +(n * 1000).toFixed(2));
export function bounds(obj) {
  const b = new Box3().setFromObject(obj, true);
  return b.isEmpty() ? null : { min: f(b.min), max: f(b.max), size: f(b.getSize(new Vector3())) };
}
if (import.meta.url === `file://${process.argv[1]}`) {
  const args = process.argv.slice(2);
  const tree = args.includes('--tree');
  const di = args.indexOf('--depth');
  const maxDepth = di >= 0 ? Number(args[di + 1]) : 2;
  for (const file of args.filter((a) => a.endsWith('.glb'))) {
    const { scene } = await loadGlb(file);
    console.log('==', file.split('/').pop(), fs.statSync(file).size, 'B');
    console.log(' scene bounds', JSON.stringify(bounds(scene)));
    scene.traverse((o) => {
      if (o === scene) return;
      let depth = 0; for (let p = o.parent; p && p !== scene; p = p.parent) depth++;
      const isEmpty = !o.isMesh && o.children.length === 0 && !o.isGroup;
      const show = tree ? depth <= maxDepth : (o.name.match(/^(socket_|port_|mate_)/) || depth === 0 && !o.isMesh);
      if (!show) return;
      const q = new Quaternion(); const p = new Vector3(); const s = new Vector3();
      o.matrixWorld.decompose(p, q, s);
      console.log(`${'  '.repeat(depth)}${o.name} [${o.type}] wpos=${JSON.stringify(f(p))} wq=${JSON.stringify(q.toArray().map((n) => +n.toFixed(4)))} ws=${JSON.stringify(s.toArray().map((n) => +n.toFixed(4)))} ud=${JSON.stringify(o.userData).slice(0, 120)} ${o.isMesh || o.isGroup ? JSON.stringify(bounds(o)) : ''}`);
    });
  }
}

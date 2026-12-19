import * as T from 'three';
import { execFileSync } from 'node:child_process';
import { mkdtempSync, readFileSync, rmSync } from 'node:fs';
import { join } from 'node:path';
import { tmpdir } from 'node:os';
import { fileURLToPath } from 'node:url';
import { GlbEditor, ready } from './datum-geometry.mjs';

function assemblies() {
  const dir = mkdtempSync(join(tmpdir(), 'terra-'));
  try {
    const file = join(dir, 'assemblies.json');
    const path = name => fileURLToPath(new URL(name, import.meta.url));
    const blender = process.env.BLENDER || (process.platform === 'darwin'
      ? '/Applications/Blender.app/Contents/MacOS/Blender' : 'blender');
    execFileSync(blender, ['-b', path('../assets/Terra.blend'), '--python-exit-code', '1',
      '-P', path('../ops/export-terra.py'), '--', file], { stdio: 'inherit' });
    return JSON.parse(readFileSync(file, 'utf8'));
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
}

export function terraDetail(groups, materials) {
  for (const group of Object.values(groups)) group.clear();
  for (const [key, color, metalness, roughness] of [
    ['Bright', 0xededeb, .76, .27], ['Etch', 0x999994, .55, .4],
    ['Steel', 0x878887, .86, .26], ['Gold', 0xd8ae64, .75, .28],
    ['Ink', 0x444449, .35, .47], ['Cable', 0x171619, .12, .5],
  ]) {
    materials[key] = new T.MeshStandardMaterial({ name: 'SFF_Case_Fixed_' + key, color, metalness, roughness });
  }
  for (const [group, material, name, rows, indices] of assemblies()) {
    const geo = new T.BufferGeometry();
    geo.setIndex(indices);
    geo.setAttribute('position', new T.Float32BufferAttribute(rows.flatMap(r => r.slice(0, 3)), 3));
    geo.setAttribute('normal', new T.Float32BufferAttribute(rows.flatMap(r => r.slice(3)), 3));
    geo.normalizeNormals();
    if (material === 'Walnut') {
      geo.setAttribute('uv', new T.Float32BufferAttribute(rows.flatMap(([x, y]) => [x / 153 + .5, y / 54]), 2));
    }
    if (!materials[material]) throw new Error('Unknown Terra material ' + material);
    const mesh = new T.Mesh(geo, materials[material]);
    mesh.name = name;
    groups[group].add(mesh);
  }
}

export async function packCase(bytes) {
  await ready();
  const editor = new GlbEditor(bytes);
  const j = editor.json;
  const ext = 'EXT_meshopt_compression';
  j.extensionsUsed.push(ext);
  (j.extensionsRequired ??= []).push(ext);
  j.buffers.push({ byteLength: 0, extensions: { [ext]: { fallback: true } } });
  // Store positions in hundredths of a millimetre and unit normals in signed bytes.
  j.extensionsUsed.push('KHR_mesh_quantization');
  j.extensionsRequired.push('KHR_mesh_quantization');
  for (const node of j.nodes) {
    if (node.mesh !== undefined) node.scale = [.01, .01, .01];
  }
  const positions = new Set(j.meshes.map(m => m.primitives[0].attributes.POSITION));
  const normals = new Set(j.meshes.map(m => m.primitives[0].attributes.NORMAL));
  j.accessors.forEach((a, i) => {
    const data = editor.readAccessor(i);
    if (positions.has(i)) {
      a.componentType = 5122;
      data.forEach((x, k) => { data[k] = Math.round(x * 100); });
    } else if (normals.has(i)) {
      a.componentType = 5120;
      a.normalized = true;
      data.forEach((x, k) => { data[k] = Math.round(x * 127); });
    }
    editor.writeAccessor(i, data, { mode: a.type === 'SCALAR' ? 'TRIANGLES' : 'ATTRIBUTES' });
  });
  return editor.prune().build();
}

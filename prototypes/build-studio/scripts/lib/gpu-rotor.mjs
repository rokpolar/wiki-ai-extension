import { normalizeGlbBuffer } from './datum-lib.mjs';
import assert from 'node:assert/strict';

import * as T from 'three';
import { mergeGeometries, mergeVertices } from 'three/addons/utils/BufferGeometryUtils.js';

// Capture only the geometry drafted inside draw(), before batching the static housing.
export function addRotorDetails(groups, basis, rotor, draw) {
  const starts = new Map([...groups].map(([material, parts]) => [material, parts.length]));
  draw();
  rotor.updateMatrix();
  const local = rotor.matrix.clone().invert().multiply(new T.Matrix4().makeScale(.001,.001,.001)).multiply(basis);
  for (const [material, parts] of groups) {
    const details = parts.splice(starts.get(material));
    if (!details.length) continue;
    const geometry = mergeGeometries(details.map(g => g.index ? g.toNonIndexed() : g));
    geometry.deleteAttribute('uv');
    const mesh = new T.Mesh(mergeVertices(geometry, 1e-5).applyMatrix4(local), material);
    mesh.name = 'Rotor_detail_' + material.name;
    rotor.add(mesh);
  }
}

export function normalizeGpu(raw, gpu) {
  return new Uint8Array(normalizeGlbBuffer(Buffer.from(raw), {
    mountInterface: gpu.mountInterface, mateExtras: { category: 'gpu' },
  })).buffer;
}

export function checkGpuBounds(bounds, gpu) {
  for (const {axis, bound, rangeMm: [min, max]} of gpu.originCheck.checks) {
    const value = bounds[bound][axis] * 1000;
    assert((min == null || value >= min) && (max == null || value <= max), bound + '.' + axis);
  }
}

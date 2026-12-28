import * as THREE from 'three';

/** Convert Blender Z-up mm vector to glTF/Three.js Y-up meters */
export function blenderMmToThree(xMm: number, yMm: number, zMm: number): THREE.Vector3 {
  return new THREE.Vector3(xMm * 0.001, zMm * 0.001, -yMm * 0.001);
}

/**
 * Generates clean world-scale box-projected UVs on meshes that have no TEXCOORD_0
 * (such as procedural bpy meshes from LP-P8.glb), enabling micro bead-blast
 * anodized aluminum roughness & bump maps without stretching.
 */
export function ensureBoxUVs(
  geometry: THREE.BufferGeometry,
  metersPerTile = 0.16,
  scale: THREE.Vector3 = new THREE.Vector3(1, 1, 1)
): void {
  // Explicit UVs (e.g. 'T1 Perf *' millimetre-pitched TEXCOORD_0) are preserved untouched
  if (geometry.attributes.uv) return;
  const pos = geometry.attributes.position;
  if (!pos) return;
  if (!geometry.attributes.normal) {
    geometry.computeVertexNormals();
  }
  const norm = geometry.attributes.normal;
  const uvs = new Float32Array(pos.count * 2);
  const invScale = 1 / metersPerTile;

  for (let i = 0; i < pos.count; i++) {
    // KHR_mesh_quantization moves the real size into node.scale: apply it before tiling
    const x = pos.getX(i) * scale.x;
    const y = pos.getY(i) * scale.y;
    const z = pos.getZ(i) * scale.z;
    const ax = Math.abs(norm.getX(i));
    const ay = Math.abs(norm.getY(i));
    const az = Math.abs(norm.getZ(i));

    let u: number;
    let v: number;
    if (ax >= ay && ax >= az) {
      u = z * invScale;
      v = y * invScale;
    } else if (ay >= ax && ay >= az) {
      u = x * invScale;
      v = z * invScale;
    } else {
      u = x * invScale;
      v = y * invScale;
    }
    uvs[i * 2] = u;
    uvs[i * 2 + 1] = v;
  }

  geometry.setAttribute('uv', new THREE.BufferAttribute(uvs, 2));
}

export function countTriangles(root: THREE.Object3D): { triangles: number; meshes: number } {
  let triangles = 0;
  let meshes = 0;
  root.traverse((obj) => {
    // Motion-blur discs come and go with the fan speed; they are not part of the model.
    if (obj.userData?.isFanBlur) return;
    if (obj instanceof THREE.Mesh) {
      meshes++;
      const geom = obj.geometry;
      if (geom.index) {
        triangles += geom.index.count / 3;
      } else if (geom.attributes.position) {
        triangles += geom.attributes.position.count / 3;
      }
    }
  });
  return { triangles: Math.round(triangles), meshes };
}

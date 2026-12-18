import * as THREE from 'three';

export type SavedAttrEntry = {
  geom: THREE.BufferGeometry;
  name: string;
  orig: THREE.BufferAttribute | THREE.InterleavedBufferAttribute;
};

/**
 * Temporarily dequantizes Meshopt-compressed attributes (position, normal, uv, tangent, color)
 * into Float32 BufferAttributes so StaticGeometryGenerator merges all geometries consistently (H2).
 */
export function dequantizeVisibleGeometries(scene: THREE.Scene, restored: SavedAttrEntry[]): void {
  const seen = new Set<THREE.BufferGeometry>();
  const attrNames = ['position', 'normal', 'uv', 'tangent', 'color'] as const;

  scene.traverseVisible((obj) => {
    if (!(obj instanceof THREE.Mesh) || !obj.geometry) return;
    const geom = obj.geometry as THREE.BufferGeometry;
    if (seen.has(geom)) return;
    seen.add(geom);

    for (const name of attrNames) {
      const attr = geom.getAttribute(name);
      if (!attr) continue;
      const isFloat32Buffer =
        attr instanceof THREE.BufferAttribute &&
        !attr.normalized &&
        attr.array instanceof Float32Array;
      if (isFloat32Buffer) continue;

      const count = attr.count;
      const itemSize = attr.itemSize;
      const f32 = new Float32Array(count * itemSize);
      for (let i = 0; i < count; i++) {
        const base = i * itemSize;
        for (let c = 0; c < itemSize; c++) {
          f32[base + c] = attr.getComponent(i, c);
        }
      }
      restored.push({ geom, name, orig: attr });
      geom.setAttribute(name, new THREE.BufferAttribute(f32, itemSize, false));
    }
  });
}

/** Restores original (compressed) attributes; idempotent. */
export function restoreDequantizedAttrs(restored: SavedAttrEntry[]): void {
  while (restored.length > 0) {
    const item = restored.pop()!;
    item.geom.setAttribute(item.name, item.orig);
  }
}

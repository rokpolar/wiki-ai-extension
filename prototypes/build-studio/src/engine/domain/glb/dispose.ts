import type * as THREE from 'three';

export function disposeThreeTree(
  root: THREE.Object3D,
  protectedTextures?: ReadonlySet<THREE.Texture>
): void {
  const geometries = new Set<THREE.BufferGeometry>();
  const materials = new Set<THREE.Material>();
  const textures = new Set<THREE.Texture>();

  root.traverse((obj) => {
    const inst = obj as THREE.InstancedMesh;
    if (inst.isInstancedMesh && typeof inst.dispose === 'function') {
      inst.dispose();
    }
    const skinned = obj as THREE.SkinnedMesh;
    if (skinned.isSkinnedMesh && skinned.skeleton) {
      skinned.skeleton.dispose();
    }
    const mesh = obj as THREE.Mesh;
    if (mesh.geometry) geometries.add(mesh.geometry);
    const matList = Array.isArray(mesh.material)
      ? mesh.material
      : mesh.material
        ? [mesh.material]
        : [];
    for (const mat of matList) {
      materials.add(mat);
      const rec = mat as unknown as Record<string, unknown>;
      for (const val of Object.values(rec)) {
        if (val && typeof val === 'object' && (val as THREE.Texture).isTexture) {
          textures.add(val as THREE.Texture);
        }
      }
    }
  });

  const protectedImages = new Set(protectedTextures && Array.from(protectedTextures, (tex) => tex.image));
  for (const g of geometries) g.dispose();
  for (const t of textures) {
    if (protectedTextures?.has(t)) continue;
    const img = t.image as { close?: () => void } | undefined;
    if (img && !protectedImages.has(img) && typeof img.close === 'function') {
      try {
        img.close();
      } catch {
        // ignore already-closed ImageBitmap
      }
    }
    t.dispose();
  }
  for (const m of materials) m.dispose();
}

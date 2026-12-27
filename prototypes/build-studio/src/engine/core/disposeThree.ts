import * as THREE from 'three';

export const TEXTURE_MAP_KEYS = [
  'map',
  'normalMap',
  'roughnessMap',
  'metalnessMap',
  'aoMap',
  'emissiveMap',
  'alphaMap',
  'bumpMap',
  'clearcoatMap',
  'clearcoatRoughnessMap',
  'clearcoatNormalMap',
  'specularIntensityMap',
  'specularColorMap',
  'anisotropyMap',
  'iridescenceMap',
  'iridescenceThicknessMap',
  'sheenColorMap',
  'sheenRoughnessMap',
  'transmissionMap',
  'thicknessMap',
  'envMap',
] as const;

/** Render-target textures (PMREM environments) belong to their target, never to a material using them. */
const isOwnedTexture = (value: unknown, shared?: ReadonlySet<THREE.Texture>): value is THREE.Texture =>
  value instanceof THREE.Texture && !value.isRenderTargetTexture && !shared?.has(value);

export function disposeMaterialTextures(
  material: THREE.Material,
  sharedTextures?: ReadonlySet<THREE.Texture>
): void {
  for (const key of TEXTURE_MAP_KEYS) {
    const tex = (material as unknown as Record<string, unknown>)[key];
    if (isOwnedTexture(tex, sharedTextures)) {
      tex.dispose();
    }
  }
}

export function disposeObject3D(
  root: THREE.Object3D,
  sharedTextures?: ReadonlySet<THREE.Texture>
): void {
  const geometries = new Set<THREE.BufferGeometry>();
  const materials = new Set<THREE.Material>();
  const textures = new Set<THREE.Texture>();

  root.traverse((obj) => {
    if (obj instanceof THREE.Mesh) {
      if (obj.geometry) geometries.add(obj.geometry);
      const mats = Array.isArray(obj.material) ? obj.material : [obj.material];
      for (const m of mats) {
        if (!m) continue;
        materials.add(m);
        for (const key of TEXTURE_MAP_KEYS) {
          const tex = (m as unknown as Record<string, unknown>)[key];
          if (isOwnedTexture(tex, sharedTextures)) {
            textures.add(tex);
          }
        }
      }
    }
  });

  for (const g of geometries) g.dispose();
  for (const t of textures) t.dispose();
  for (const m of materials) m.dispose();
}

export function stripSandboxLightsAndCameras(root: THREE.Object3D): number {
  const stripped: Array<THREE.Light | THREE.Camera> = [];
  root.traverse((obj) => {
    if (obj instanceof THREE.Light || obj instanceof THREE.Camera) stripped.push(obj);
  });
  for (const obj of stripped) {
    obj.removeFromParent();
    if (obj instanceof THREE.Light) obj.dispose();
  }
  return stripped.length;
}

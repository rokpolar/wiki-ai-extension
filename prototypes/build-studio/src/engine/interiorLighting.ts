import * as THREE from 'three';
import { QUALITY_SETTINGS } from './gpuProfile';
import { isControllableRgbMaterial, type InteriorRgbSample } from './rgbController';
import type { QualityTier, StudioConfig } from './types';

function isSmokedGlassName(name: string): boolean {
  return /smoke|tint|dark/i.test(name);
}

export function configureGlass(mat: THREE.MeshPhysicalMaterial, tier: QualityTier, opacity = 1, enabled = true) {
  const transmit = enabled && QUALITY_SETTINGS[tier].glassTransmission;
  const smoke = isSmokedGlassName(mat.name);
  const nextTransparent = !transmit || opacity < 0.999;
  const transparentChanged = mat.transparent !== nextTransparent;

  // Real dark smoked tempered glass: crisp mirror-like reflections obscure the dark
  // interior at viewing angles while keeping straight-through details razor sharp
  // (no frosted blur and no pale milky semi-transparent veil).
  mat.transmission = transmit ? (smoke ? 0.92 : 0.96) : 0;
  mat.color.set(
    transmit
      ? (smoke ? '#8c96a2' : '#dfe7ee')
      : (smoke ? '#0c1016' : '#182028')
  );
  mat.opacity = transmit ? opacity : opacity * (smoke ? 0.38 : 0.22);
  mat.transparent = nextTransparent;
  mat.metalness = transmit ? 0 : (smoke ? 0.14 : 0.08);
  mat.roughness = 0.005;
  mat.clearcoat = 1;
  mat.clearcoatRoughness = 0.008;
  mat.specularIntensity = 1;
  mat.envMapIntensity = enabled ? (smoke ? 2.5 : 2.1) : 1.4;
  if (transparentChanged) mat.needsUpdate = true;
}

export function createTemperedGlass(name: string, tier: QualityTier) {
  const smoke = isSmokedGlassName(name);
  const mat = new THREE.MeshPhysicalMaterial({
    name,
    color: smoke ? '#8c96a2' : '#dfe7ee',
    ior: 1.56,
    roughness: 0.005,
    metalness: 0,
    attenuationColor: new THREE.Color(smoke ? '#141a22' : '#cfdce0'),
    attenuationDistance: smoke ? 0.018 : 0.16,
    thickness: 0.0035,
    clearcoat: 1,
    clearcoatRoughness: 0.008,
    specularIntensity: 1,
    transparent: false,
    depthWrite: false,
    fog: false,
    side: THREE.FrontSide,
    forceSinglePass: true,
  });
  configureGlass(mat, tier);
  return mat;
}

type Drive = { powerOn: boolean; rgbEnabled: boolean; rtLightingEnabled: boolean; qualityTier: QualityTier };

export class InteriorRgbLighting {
  readonly lights = [0.32, 0.28, 0.38].map(distance => new THREE.PointLight(0xffffff, 0, distance, 2));
  private targets = this.lights.map(() => ({
    position: new THREE.Vector3(), color: new THREE.Color(), weight: 0, count: 0,
  }));
  private color = new THREE.Color();
  private position = new THREE.Vector3();

  constructor(private root: THREE.Object3D) {
    for (const light of this.lights) {
      light.visible = false;
      light.userData.hideInPathtrace = true;
      root.add(light);
    }
  }

  // Omit dt for an immediate sync. The interactive loop keeps drawing until fades settle.
  sync(samples: readonly InteriorRgbSample[], state: Drive, dt = Infinity): boolean {
    const cap = QUALITY_SETTINGS[state.qualityTier].maxInteriorLights;
    const alpha = 1 - Math.exp(-14 * dt);
    for (const target of this.targets) {
      target.weight = target.count = 0;
      target.color.setRGB(0, 0, 0);
      target.position.setScalar(0);
    }
    if (state.powerOn && state.rgbEnabled && state.rtLightingEnabled) {
      for (const sample of samples) {
        if (sample.intensity <= 0) continue;
        const slot = sample.zone === 'gpu' ? 1 : ['fans', 'case_interior'].includes(sample.zone) ? 2 : 0;
        const target = this.targets[slot % cap];
        target.weight += sample.intensity;
        target.count++;
        target.position.addScaledVector(this.position.fromArray(sample.position), sample.intensity);
        target.color.add(this.color.set(sample.color).multiplyScalar(sample.intensity));
      }
    }
    let moving = false;
    this.lights.forEach((light, i) => {
      const t = this.targets[i];
      if (t.weight) {
        this.root.worldToLocal(t.position.divideScalar(t.weight));
        t.color.multiplyScalar(1 / t.weight);
        const blend = light.visible ? alpha : 1;
        light.position.lerp(t.position, blend);
        light.color.lerp(t.color, blend);
        if (light.position.distanceToSquared(t.position) > 1e-8 ||
            Math.max(Math.abs(light.color.r - t.color.r), Math.abs(light.color.g - t.color.g),
              Math.abs(light.color.b - t.color.b)) > 0.001) moving = true;
      }
      // Average instead of summing so subdividing an LED strip doesn't brighten the chamber.
      const intensity = t.count ? Math.min(0.045, 0.009 * t.weight / t.count) : 0;
      light.intensity = THREE.MathUtils.lerp(light.intensity, intensity, i >= cap ? 1 : alpha);
      if (Math.abs(light.intensity - intensity) < 0.00001) light.intensity = intensity;
      else moving = true;
      light.visible = light.intensity > 0;
    });
    return moving;
  }
}

// Carry the controller's current animated zone colors into the frozen snapshot.
export function preparePathtraceLighting(scene: THREE.Scene, config: StudioConfig) {
  const saved = new Map<THREE.MeshStandardMaterial, number>();
  const glassMeshes: THREE.Mesh[] = [];
  scene.traverseVisible(obj => {
    if (!(obj instanceof THREE.Mesh)) return;
    const materials: THREE.Material[] = Array.isArray(obj.material) ? obj.material : [obj.material];
    if (obj.userData._isGlass || materials.some(mat => /glass/i.test(mat.name))) glassMeshes.push(obj);
    for (const mat of materials) {
      if (!isControllableRgbMaterial(mat) || saved.has(mat)) continue;
      saved.set(mat, mat.emissiveIntensity);
      mat.emissiveIntensity *= config.systemPowerOn && config.rgbEnabled && config.rgbConfig.effect !== 'off'
        ? (config.rtLightingEnabled ? 1.25 : 1) : 0;
    }
  });
  return { glassMeshes, restore: () => saved.forEach((value, mat) => { mat.emissiveIntensity = value; }) };
}

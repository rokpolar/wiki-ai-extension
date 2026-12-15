import * as THREE from 'three';
import { QUALITY_SETTINGS } from './gpuProfile';
import { isControllableRgbMaterial, type InteriorRgbSample } from './rgbController';
import type { QualityTier, StudioConfig } from './types';

export function configureGlass(mat: THREE.MeshPhysicalMaterial, tier: QualityTier, opacity = 1, enabled = true) {
  const transmit = enabled && QUALITY_SETTINGS[tier].glassTransmission;
  mat.transmission = transmit ? 0.78 : 0;
  mat.opacity = opacity * (transmit ? 1 : 0.24);
  mat.envMapIntensity = enabled ? (transmit ? 1.65 : 1.5) : 0.8;
  mat.clearcoat = enabled ? 1 : 0;
}

export function createTemperedGlass(name: string, tier: QualityTier) {
  // Three derives reflectivity from IOR. Setting both would change the refraction angle.
  const mat = new THREE.MeshPhysicalMaterial({
    name, color: '#b5c7d6', ior: 1.52, roughness: 0.045, metalness: 0,
    attenuationColor: new THREE.Color('#202a34'), attenuationDistance: 0.14,
    thickness: 0.004, clearcoatRoughness: 0.03, specularIntensity: 1,
    transparent: true, depthWrite: false, fog: false, side: THREE.DoubleSide,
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

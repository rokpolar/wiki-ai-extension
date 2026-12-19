import { QUALITY_SETTINGS } from '../core/gpuProfile';
import * as THREE from 'three';
import { isControllableRgbMaterial, type InteriorRgbSample } from '../simulation/rgbController';
import type { QualityTier, StudioConfig } from '../domain/types';

function isSmokedGlassName(name: string): boolean {
  return /smoke|tint|dark/i.test(name);
}

export function configureGlass(mat: THREE.MeshPhysicalMaterial, _tier: QualityTier, opacity = 1, enabled = true) {
  const smoke = isSmokedGlassName(mat.name);
  const key = 'thin-glass-' + smoke;
  mat.transmission = 0;
  mat.thickness = 0;
  mat.color.set(smoke ? '#e8edf2' : '#f9fbfd');
  mat.opacity = opacity;
  mat.transparent = true;
  mat.depthWrite = false;
  mat.blending = THREE.CustomBlending;
  mat.blendSrc = THREE.OneFactor;
  mat.blendDst = THREE.OneMinusSrcAlphaFactor;
  mat.blendEquation = THREE.AddEquation;
  mat.userData.singlePassPhysicalGlass = true;
  // Replace the diffuse output but retain Three's tone mapping and output encoding.
  if (mat.customProgramCacheKey() !== key) {
    mat.customProgramCacheKey = () => key;
    mat.onBeforeCompile = shader => {
      shader.fragmentShader = shader.fragmentShader.replace('#include <opaque_fragment>', `
        float edge = 1.0 - clamp(dot(normal, geometryViewDir), 0.0, 1.0);
        float F = 0.04 + 0.96 * pow(edge, 5.0);
        float transmittance = ${smoke ? '0.82' : '0.95'} - 0.035 * edge * edge;
        totalSpecular *= mix(vec3(1.0), vec3(0.90, 1.0, 0.97), edge * edge);
        gl_FragColor = vec4(totalSpecular, clamp(1.0 - (1.0 - F) * transmittance, 0.0, 1.0));
      `).replace('#include <dithering_fragment>', `
        #include <dithering_fragment>
        gl_FragColor *= opacity;
      `);
    };
    mat.needsUpdate = true;
  }
  mat.metalness = 0;
  mat.roughness = 0;
  mat.ior = 1.5;
  mat.clearcoat = 0;
  mat.clearcoatRoughness = 0;
  mat.specularIntensity = 1;
  mat.envMapIntensity = enabled ? (smoke ? 0.72 : 0.62) : 0.62;
}

export function createTemperedGlass(name: string, tier: QualityTier) {
  const smoke = isSmokedGlassName(name);
  const mat = new THREE.MeshPhysicalMaterial({
    name,
    color: smoke ? '#e8edf2' : '#f9fbfd',
    ior: 1.5,
    roughness: 0,
    metalness: 0,
    transmission: 0,
    thickness: 0,
    clearcoat: 0,
    clearcoatRoughness: 0,
    specularIntensity: 1,
    specularColor: new THREE.Color('#ffffff'),
    envMapIntensity: smoke ? 0.72 : 0.62,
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
  const revert = new Map<THREE.MeshPhysicalMaterial, () => void>();
  const glassMeshes: THREE.Mesh[] = [];
  scene.traverseVisible(obj => {
    if (!(obj instanceof THREE.Mesh)) return;
    const materials: THREE.Material[] = Array.isArray(obj.material) ? obj.material : [obj.material];
    if (obj.userData._isGlass || materials.some(mat => mat.userData.singlePassPhysicalGlass || /glass/i.test(mat.name))) glassMeshes.push(obj);
    for (const mat of materials) {
      if (mat instanceof THREE.MeshPhysicalMaterial && mat.userData.singlePassPhysicalGlass && !revert.has(mat)) {
        const { transmission, transparent, blending, opacity } = mat;
        revert.set(mat, () => {
          Object.assign(mat, { transmission, transparent, blending, opacity });
          mat.needsUpdate = true;
        });
        Object.assign(mat, { transmission: 1, transparent: false, blending: THREE.NormalBlending, opacity: 1 });
        mat.needsUpdate = true;
      }
      if (!isControllableRgbMaterial(mat) || saved.has(mat)) continue;
      saved.set(mat, mat.emissiveIntensity);
      mat.emissiveIntensity *= config.systemPowerOn && config.rgbEnabled && config.rgbConfig.effect !== 'off'
        ? (config.rtLightingEnabled ? 1.25 : 1) : 0;
    }
  });
  return { glassMeshes, restore: () => {
    revert.forEach(restore => restore());
    saved.forEach((value, mat) => { mat.emissiveIntensity = value; });
  } };
}

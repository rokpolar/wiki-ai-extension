import * as THREE from 'three';
import { STUDIO_PRESETS, kelvinToTintRgb } from '../domain/presets';
import { buildStudioEnvMap, createBackdropGradientTexture } from './studioEnvironment';
import type { StudioConfig } from '../domain/types';

type PresetId = StudioConfig['preset'];

/** The engine's four-light studio rig. */
export interface StudioLightRig {
  readonly hemiLight: THREE.HemisphereLight;
  readonly keyLight: THREE.DirectionalLight;
  readonly fillLight: THREE.DirectionalLight;
  readonly rimLight: THREE.DirectionalLight;
}

/** Cached PMREM softbox env map per preset and 200 K colour-temperature bucket (LRU of 10 render targets). */
export function getOrBuildEnvMap(
  cache: Map<string, THREE.WebGLRenderTarget>,
  pmremGenerator: THREE.PMREMGenerator,
  presetId: PresetId,
  colorTempK: number,
): THREE.Texture {
  const bucketK = Math.round(colorTempK / 200) * 200;
  const key = `${presetId}:${bucketK}`;
  let rt = cache.get(key);
  if (!rt) {
    if (cache.size >= 10) {
      const oldestKey = cache.keys().next().value;
      if (oldestKey) {
        cache.get(oldestKey)?.dispose();
        cache.delete(oldestKey);
      }
    }
    rt = buildStudioEnvMap(pmremGenerator, STUDIO_PRESETS[presetId], bucketK);
    cache.set(key, rt);
  }
  return rt.texture;
}

/** Photographic cyclorama dome gradient with studio spotlight pools for `presetId`. */
export function createPresetBackdropTexture(presetId: PresetId): THREE.CanvasTexture {
  const preset = STUDIO_PRESETS[presetId];
  return createBackdropGradientTexture(
    preset.backdropTopHex,
    preset.backdropMidHex,
    preset.backdropBottomHex,
    preset.backdropSpotHex
  );
}

/** Positions and intensities of the rig for `presetId` (colours are applied by `applyColorTemperature`). */
export function applyPresetLights(rig: StudioLightRig, presetId: PresetId): void {
  const preset = STUDIO_PRESETS[presetId];
  rig.hemiLight.color.set(preset.hemiSky);
  rig.hemiLight.groundColor.set(preset.hemiGround);
  rig.hemiLight.intensity = preset.hemiIntensity;

  rig.keyLight.position.set(...preset.keyLight.position);
  rig.keyLight.intensity = preset.keyLight.intensity;

  rig.fillLight.position.set(...preset.fillLight.position);
  rig.fillLight.intensity = preset.fillLight.intensity;

  rig.rimLight.position.set(...preset.rimLight.position);
  rig.rimLight.intensity = preset.rimLight.intensity;
}

/** Tints key / fill / rim preset colours by the black-body colour of `kelvin`. */
export function applyColorTemperature(rig: StudioLightRig, presetId: PresetId, kelvin: number): void {
  const preset = STUDIO_PRESETS[presetId];
  const [tr, tg, tb] = kelvinToTintRgb(kelvin);
  const tint = new THREE.Color(tr, tg, tb);

  rig.keyLight.color.set(preset.keyLight.color).multiply(tint);
  rig.fillLight.color.set(preset.fillLight.color).multiply(tint);
  rig.rimLight.color.set(preset.rimLight.color).multiply(tint);
}

/** A case whose shell (translated by its root, padded for explode / open panels) must fall inside the shadow map. */
export interface ShadowCasterUnit {
  readonly root: THREE.Object3D;
  readonly bounds: THREE.Box3;
  readonly padding: number;
}

/**
 * Tightens the key light's orthographic shadow frustum around every visible case (plus its floor-projected shadow)
 * and derives texel-matched bias / normal bias / PCF radius.
 */
export function fitShadowCamera(light: THREE.DirectionalLight, units: readonly ShadowCasterUnit[], floorY: number): void {
  const cam = light.shadow.camera;
  light.updateMatrixWorld();
  light.target.updateMatrixWorld();
  light.shadow.updateMatrices(light);
  const bounds = new THREE.Box3();
  const lightDir = new THREE.Vector3()
    .subVectors(light.target.position, light.position)
    .normalize();
  const corner = new THREE.Vector3();
  for (const unit of units) {
    if (!unit.root.visible || unit.bounds.isEmpty()) continue;
    const box = unit.bounds.clone().translate(unit.root.position);
    box.expandByScalar(unit.padding);
    bounds.union(box.clone().applyMatrix4(cam.matrixWorldInverse));
    // Extend cam.far to cover the floor-projected shadow of tall ATX & compare builds without widening X/Y
    if (lightDir.y < -0.05) {
      const t = Math.max(0, (floorY - box.max.y) / lightDir.y);
      for (const x of [box.min.x, box.max.x]) {
        for (const z of [box.min.z, box.max.z]) {
          corner.set(x + lightDir.x * t, floorY, z + lightDir.z * t).applyMatrix4(cam.matrixWorldInverse);
          bounds.expandByPoint(corner);
        }
      }
    }
  }
  if (bounds.isEmpty()) return;
  cam.left = bounds.min.x;
  cam.right = bounds.max.x;
  cam.bottom = bounds.min.y;
  cam.top = bounds.max.y;
  cam.near = Math.max(.005, -bounds.max.z - 0.02);
  cam.far = Math.max(cam.near + .1, -bounds.min.z + 0.06);
  cam.updateProjectionMatrix();
  const texel = Math.max(cam.right - cam.left, cam.top - cam.bottom) / light.shadow.mapSize.x;
  light.shadow.normalBias = THREE.MathUtils.clamp(texel * 1.5, .00025, .0014);
  light.shadow.bias = -.18 * texel / (cam.far - cam.near);
  light.shadow.radius = THREE.MathUtils.clamp(.00085 / texel, 1.4, 3.2);
}

import { QUALITY_SETTINGS } from '../core/gpuProfile';
import * as THREE from 'three';
import { isControllableRgbMaterial, type InteriorRgbSample } from '../simulation/rgbController';
import type { QualityTier, StudioConfig } from '../domain/types';

/** Width of the highlighted ground edge of a pane. */
const GLASS_RIM_M = '0.0016';

/**
 * Stores each vertex's position in the pane's own plane plus the pane half extents, in metres (`glassRim`), so
 * the glass shader can find the pane perimeter. Panes without the attribute simply get no edge highlight.
 */
export function addGlassRimAttribute(mesh: THREE.Mesh): void {
  const { geometry } = mesh;
  const position = geometry.getAttribute('position');
  if (!position || geometry.hasAttribute('glassRim')) return;
  geometry.computeBoundingBox();
  const box = geometry.boundingBox!;
  mesh.updateWorldMatrix(true, false);
  const scale = mesh.getWorldScale(new THREE.Vector3());
  const center = box.getCenter(new THREE.Vector3());
  const half = box.getSize(new THREE.Vector3()).multiply(scale).multiplyScalar(0.5);
  const [, v, u] = (['x', 'y', 'z'] as const).slice().sort((a, b) => half[a] - half[b]);
  const data = new Float32Array(position.count * 4);
  const point = new THREE.Vector3();
  for (let i = 0; i < position.count; i++) {
    point.fromBufferAttribute(position, i).sub(center).multiply(scale);
    data.set([point[u], point[v], half[u], half[v]], i * 4);
  }
  geometry.setAttribute('glassRim', new THREE.BufferAttribute(data, 4));
}

function isSmokedGlassName(name: string): boolean {
  return /smoke|tint|dark/i.test(name);
}

export function configureGlass(mat: THREE.MeshPhysicalMaterial, _tier: QualityTier, opacity = 1, enabled = true) {
  const smoke = isSmokedGlassName(mat.name);
  const key = 'thin-glass-rim-' + smoke;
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
      shader.vertexShader = shader.vertexShader
        ?.replace('#include <common>', '#include <common>\nattribute vec4 glassRim;\nvarying vec4 vGlassRim;')
        .replace('#include <begin_vertex>', '#include <begin_vertex>\nvGlassRim = glassRim;');
      shader.fragmentShader = shader.fragmentShader
        .replace('#include <common>', '#include <common>\nvarying vec4 vGlassRim;')
        .replace('#include <opaque_fragment>', `
        float edge = 1.0 - clamp(dot(normal, geometryViewDir), 0.0, 1.0);
        float F = 0.04 + 0.96 * pow(edge, 5.0);
        // Grazing rays travel further through the pane, so its iron (green) or smoke tint builds up there.
        float path = edge * edge * edge;
        float transmittance = ${smoke ? '0.82 - 0.16' : '0.95 - 0.08'} * path;
        vec3 body = ${smoke ? 'vec3(0.010, 0.013, 0.016)' : 'vec3(0.008, 0.026, 0.019)'} * path;
        // Deepen the dim part of the reflection and keep softbox highlights crisp.
        float glare = max(totalSpecular.r, max(totalSpecular.g, totalSpecular.b));
        totalSpecular *= mix(0.84, 1.12, smoothstep(0.08, 0.9, glare));
        totalSpecular *= mix(vec3(1.0), ${smoke ? 'vec3(0.93, 0.98, 1.0)' : 'vec3(0.90, 1.0, 0.96)'}, edge * edge);
        // Ground edge of the pane: a thin line that picks up light along the perimeter.
        float rim = 0.0;
        if (vGlassRim.z > 0.0 && vGlassRim.w > 0.0) {
          float inset = min(vGlassRim.z - abs(vGlassRim.x), vGlassRim.w - abs(vGlassRim.y));
          rim = 1.0 - smoothstep(0.0, max(${GLASS_RIM_M}, fwidth(inset)), inset);
        }
        body += rim * (${smoke ? 'vec3(0.030, 0.036, 0.040)' : 'vec3(0.040, 0.075, 0.062)'} + 0.35 * totalSpecular);
        float coverage = 1.0 - (1.0 - F) * transmittance * (1.0 - 0.22 * rim);
        gl_FragColor = vec4(totalSpecular + body, clamp(coverage, 0.0, 1.0));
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

/** Inverse-square falloff windowed to about one chamber length, so bounce fades out without a visible edge. */
const INTERIOR_LIGHT_REACH_M = [0.42, 0.36, 0.48];
const BOUNCE_PER_UNIT = 0.011;
const BOUNCE_MAX = 0.06;
/** Lights keep this fraction of the chamber between themselves and each wall. */
const CHAMBER_INSET = 0.3;

type Drive = {
  powerOn: boolean; rgbEnabled: boolean; rtLightingEnabled: boolean; qualityTier: QualityTier;
  /** 0..1. Bounce needs walls: it weakens as the parts move apart. */
  explode?: number;
};

export class InteriorRgbLighting {
  readonly lights = INTERIOR_LIGHT_REACH_M.map(distance => new THREE.PointLight(0xffffff, 0, distance, 2));
  private targets = this.lights.map(() => ({
    position: new THREE.Vector3(), color: new THREE.Color(), weight: 0, count: 0,
  }));
  private color = new THREE.Color();
  private position = new THREE.Vector3();
  private inner = new THREE.Box3();

  constructor(private root: THREE.Object3D) {
    for (const light of this.lights) {
      light.visible = false;
      light.userData.hideInPathtrace = true;
      root.add(light);
    }
  }

  // Omit dt for an immediate sync. The interactive loop keeps drawing until fades settle.
  // `chamber` is the shell's world box: lights stay inside it, so none leaks through a vented panel.
  sync(samples: readonly InteriorRgbSample[], state: Drive, dt = Infinity, chamber?: THREE.Box3): boolean {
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
    const enclosure = 1 - 0.75 * THREE.MathUtils.clamp(state.explode ?? 0, 0, 1);
    let moving = false;
    this.lights.forEach((light, i) => {
      const t = this.targets[i];
      if (t.weight) {
        t.position.divideScalar(t.weight);
        if (chamber && !chamber.isEmpty()) {
          this.inner.copy(chamber).expandByVector(chamber.getSize(this.position).multiplyScalar(-CHAMBER_INSET));
          this.inner.clampPoint(t.position, t.position);
        }
        this.root.worldToLocal(t.position);
        t.color.multiplyScalar(1 / t.weight);
        const blend = light.intensity > 0 ? alpha : 1;
        light.position.lerp(t.position, blend);
        light.color.lerp(t.color, blend);
        if (light.position.distanceToSquared(t.position) > 1e-8 ||
            Math.max(Math.abs(light.color.r - t.color.r), Math.abs(light.color.g - t.color.g),
              Math.abs(light.color.b - t.color.b)) > 0.001) moving = true;
      }
      // Average instead of summing so subdividing an LED strip doesn't brighten the chamber.
      const intensity = t.count ? Math.min(BOUNCE_MAX, BOUNCE_PER_UNIT * t.weight / t.count) * enclosure : 0;
      light.intensity = THREE.MathUtils.lerp(light.intensity, intensity, i >= cap ? 1 : alpha);
      if (Math.abs(light.intensity - intensity) < 0.00001) light.intensity = intensity;
      else moving = true;
    });
    // Every change in the number of visible lights recompiles all lit materials: switch them as one group.
    const lit = this.lights.some((light) => light.intensity > 0);
    this.lights.forEach((light, i) => { light.visible = lit && i < cap; });
    return moving;
  }
}

export interface CavityState {
  /** Animated side-panel travel, 0..1. */
  sideOpen: number;
  /** Furthest individually detached panel, 0..1. */
  panelDetach: number;
  explode: number;
  /** X-ray shell or an isolated part: nothing encloses the hardware any more. */
  unenclosed: boolean;
  perforated: boolean;
  glazed: boolean;
}

/** Share of the studio environment that reaches hardware behind closed, solid panels. */
export const CAVITY_CLOSED_FACTOR = 0.38;

/** 1 = full studio reflections. Reached early in the motion: a panel that has left its frame hides nothing. */
export function cavityEnvironmentFactor(state: CavityState): number {
  if (state.unenclosed) return 1;
  const closed = CAVITY_CLOSED_FACTOR + (state.perforated ? 0.16 : 0) + (state.glazed ? 0.1 : 0);
  const open = Math.min(1, Math.max(state.sideOpen / 0.35, state.panelDetach / 0.35, state.explode / 0.15));
  return THREE.MathUtils.lerp(closed, 1, THREE.MathUtils.smoothstep(open, 0, 1));
}

/**
 * Darkens image-based light inside the case. three r176 ignores `envMapIntensity` for materials lit by
 * `scene.environment`, so enclosed materials reference the same map explicitly and scale it themselves. A material
 * authored with its own `envMap` keeps that map and is dimmed on top of its authored intensity.
 */
export class CavityLighting {
  private readonly authored = new WeakMap<
    THREE.MeshStandardMaterial, Pick<THREE.MeshStandardMaterial, 'envMap' | 'envMapIntensity'>
  >();
  private materials = new Set<THREE.MeshStandardMaterial>();
  private applied = { factor: 1, environment: null as THREE.Texture | null, intensity: 1 };

  /** Replaces the set of enclosed materials; the ones that left get their authored state back. */
  setMaterials(next: Iterable<THREE.Material>): void {
    const materials = new Set<THREE.MeshStandardMaterial>();
    for (const material of next) {
      if (!(material instanceof THREE.MeshStandardMaterial) || material.userData.singlePassPhysicalGlass) continue;
      materials.add(material);
    }
    for (const material of this.materials) if (!materials.has(material)) this.release(material);
    this.materials = materials;
    this.paint();
  }

  /** Returns true when any material changed. */
  update(factor: number, environment: THREE.Texture | null, intensity: number): boolean {
    const { applied } = this;
    if (applied.factor === factor && applied.environment === environment && applied.intensity === intensity) return false;
    this.applied = { factor, environment, intensity };
    this.paint();
    return this.materials.size > 0;
  }

  private paint(): void {
    const { factor, environment, intensity } = this.applied;
    for (const material of this.materials) {
      if (factor >= 1 || !environment) {
        this.release(material);
        continue;
      }
      let authored = this.authored.get(material);
      if (!authored) {
        authored = { envMap: material.envMap, envMapIntensity: material.envMapIntensity };
        this.authored.set(material, authored);
      }
      material.envMap = authored.envMap ?? environment;
      material.envMapIntensity = factor * (authored.envMap ? authored.envMapIntensity : intensity);
    }
  }

  private release(material: THREE.MeshStandardMaterial): void {
    const authored = this.authored.get(material);
    if (!authored) return;
    this.authored.delete(material);
    material.envMap = authored.envMap;
    material.envMapIntensity = authored.envMapIntensity;
  }

  dispose(): void {
    this.setMaterials([]);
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

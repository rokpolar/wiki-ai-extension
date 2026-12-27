import * as THREE from 'three';
import { disposeObject3D } from '../core/disposeThree';
import type { RgbConfig, RgbEffectId, RgbZoneId } from '../domain/types';
import { RGB_ZONE_IDS } from '../domain/types';

export const RGB_POWER_UP_SEC = 0.6;
export const RGB_POWER_DOWN_SEC = 0.85;

const ZONE_INDEX: Record<RgbZoneId, number> = {
  case_exterior: 0,
  case_interior: 1,
  ram: 2,
  cooler: 3,
  gpu: 4,
  fans: 5,
};

const INTERIOR_ZONES = new Set<RgbZoneId>(['case_interior', 'ram', 'cooler', 'gpu', 'fans']);

export interface RgbDriveState {
  powerOn: boolean;
  rgbEnabled: boolean;
  rgb: RgbConfig;
}

export interface RgbHost {
  object: THREE.Object3D;
  zone?: RgbZoneId | null;
}

export interface InteriorRgbSample {
  zone: RgbZoneId;
  position: [number, number, number];
  color: string;
  intensity: number;
}

export interface ZonePresentation {
  /** Null when the zone is disabled, the effect is off, or there is nothing to tint. */
  color: string | null;
  /** Multiplier on the material's authored emissive intensity. */
  scale: number;
}

/** GLBs author the same kind of LED anywhere from 0.06 to 3.2. */
const LED_REFERENCE = 2;
const LED_MIN = 0.9;
const LED_MAX = 2.6;

/**
 * Pulls authored emissive strengths towards one reference so strips, RAM, GPU, pump and fan LEDs read as the
 * same class of light. Ordering is preserved and the reference value (2) maps to itself.
 */
export function calibrateLedIntensity(authored: number): number {
  if (!(authored > 0)) return LED_REFERENCE;
  return THREE.MathUtils.clamp(LED_REFERENCE * Math.pow(authored / LED_REFERENCE, 0.45), LED_MIN, LED_MAX);
}

/** Unlit acrylic: white diffusers turn milky, dark lenses stay smoked. */
const MILKY_ACRYLIC = new THREE.Color('#bcc2ca');
const SMOKED_ACRYLIC = new THREE.Color('#33383f');
const FROSTED_ROUGHNESS = 0.58;

const patchedLeds = new WeakSet<THREE.Material>();

/**
 * Diffuser emission: a bright, slightly whiter core where the surface faces the viewer and a soft falloff
 * towards its silhouette, instead of one flat fill colour.
 */
export function applyLedDiffuserShader(material: THREE.MeshStandardMaterial): void {
  if (patchedLeds.has(material)) return;
  patchedLeds.add(material);
  const compile = material.onBeforeCompile;
  const cacheKey = material.customProgramCacheKey.bind(material);
  const baseKey = cacheKey();
  material.onBeforeCompile = (shader, renderer) => {
    compile.call(material, shader, renderer);
    shader.fragmentShader = shader.fragmentShader.replace('#include <emissivemap_fragment>', `
      #include <emissivemap_fragment>
      {
        float ledFacing = clamp(abs(dot(normalize(normal), normalize(vViewPosition))), 0.0, 1.0);
        float ledCore = pow(ledFacing, 3.0);
        float ledPeak = max(totalEmissiveRadiance.r, max(totalEmissiveRadiance.g, totalEmissiveRadiance.b));
        totalEmissiveRadiance = mix(totalEmissiveRadiance, vec3(ledPeak), 0.16 * ledCore) * mix(0.5, 1.25, ledCore);
      }
    `);
  };
  material.customProgramCacheKey = () => baseKey + '|led-diffuser';
  material.needsUpdate = true;
}

interface RgbBinding {
  material: THREE.MeshStandardMaterial;
  mesh: THREE.Mesh;
  zone: RgbZoneId | null;
  baseIntensity: number;
  authoredColor: string;
  authoredEmissive: string;
  isReal: boolean;
  /** Null for LEDs with their own artwork (screens, light guides, textured logos). */
  diffuser: { on: THREE.Color; off: THREE.Color; roughness: number } | null;
}

function describeDiffuser(material: THREE.MeshStandardMaterial, node: THREE.Mesh): RgbBinding['diffuser'] {
  if (material.map && material.map === material.emissiveMap && /diffuser|light.?guide/i.test(`${node.name} ${material.name}`)) {
    // A glow baked into the base colour: it tints every chosen colour and keeps shining with the power off.
    material.map = material.emissiveMap = null;
    material.needsUpdate = true;
  }
  if (material.map || material.emissiveMap) return null;
  // Rescans happen while the acrylic is repainted, so the authored surface lives on the material.
  const saved = (material.userData.ledSurface ??= {
    color: material.color.getHex(), roughness: material.roughness,
  }) as { color: number; roughness: number };
  const on = new THREE.Color(saved.color);
  const dark = 0.2126 * on.r + 0.7152 * on.g + 0.0722 * on.b < 0.06;
  return { on, off: dark ? SMOKED_ACRYLIC : MILKY_ACRYLIC, roughness: saved.roughness };
}

export function hslToHex(h: number, s: number, l: number): string {
  const hue = ((h % 1) + 1) % 1;
  const a = s * Math.min(l, 1 - l);
  const channel = (n: number) => {
    const k = (n + hue * 12) % 12;
    const c = l - a * Math.max(Math.min(k - 3, 9 - k, 1), -1);
    return Math.round(255 * Math.max(0, Math.min(1, c)))
      .toString(16)
      .padStart(2, '0');
  };
  return `#${channel(0)}${channel(8)}${channel(4)}`;
}

export function breathingScale(timeSec: number): number {
  const wave = 0.5 + 0.5 * Math.sin(timeSec * Math.PI * 1.1);
  return 0.28 + 0.72 * wave;
}

export function rainbowHex(timeSec: number, zoneIndex: number): string {
  const hue = (timeSec * 0.08 + zoneIndex * (1 / 6)) % 1;
  return hslToHex(hue, 0.82, 0.58);
}

export function zoneIndex(zone: RgbZoneId): number {
  return ZONE_INDEX[zone];
}

export function resolveZonePresentation(
  rgb: RgbConfig,
  zone: RgbZoneId,
  timeSec: number,
): ZonePresentation {
  const spec = rgb.zones[zone];
  if (!spec?.enabled || rgb.effect === 'off') return { color: null, scale: 0 };
  const brightness = Math.max(0.2, Math.min(2, rgb.brightness || 1));
  if (rgb.effect === 'breathing') {
    const color = rgb.mode === 'sync' ? rgb.syncColor : spec.color;
    return { color, scale: brightness * breathingScale(timeSec) };
  }
  if (rgb.effect === 'rainbow') {
    return { color: rainbowHex(timeSec, ZONE_INDEX[zone]), scale: brightness };
  }
  const color = rgb.mode === 'sync' ? rgb.syncColor : spec.color;
  return { color, scale: brightness };
}

export function isControllableRgbMaterial(material: THREE.Material): material is THREE.MeshStandardMaterial {
  if (!(material instanceof THREE.MeshStandardMaterial)) return false;
  if (material.userData?.isPowerLed || material.userData?.isFixedLed) return false;
  const name = material.name || '';
  if (name.startsWith('SFF_LED_Fixed_')) return false;
  if (material.userData?.isRgb) return true;
  return name === 'SFF_LED_ARGB' || name.startsWith('SFF_LED_RGB_');
}

function readZone(value: unknown): RgbZoneId | null {
  return RGB_ZONE_IDS.includes(value as RgbZoneId) ? (value as RgbZoneId) : null;
}

function stepFactor(current: number, powerOn: boolean, dt: number): number {
  const target = powerOn ? 1 : 0;
  const duration = powerOn ? RGB_POWER_UP_SEC : RGB_POWER_DOWN_SEC;
  if (duration <= 0) return target;
  const step = Math.max(0, dt) / duration;
  return current < target ? Math.min(target, current + step) : Math.max(target, current - step);
}

export class RgbController {
  private bindings: RgbBinding[] = [];
  private accents: THREE.Mesh[] = [];
  private elapsed = 0;
  powerFactor: number;

  constructor(initialPowerFactor = 1) {
    this.powerFactor = Math.max(0, Math.min(1, initialPowerFactor));
  }

  get powerFade(): number {
    return this.powerFactor;
  }

  attachCaseAccents(caseRoot: THREE.Object3D, caseBox: THREE.Box3): void {
    this.detachAccents();
    if (caseBox.isEmpty()) return;
    // Strip datums are the contact face, +Z out and +X along the diffuser.
    // Keep the mesh on its panel during exploded views. GLBs may use mm groups.
    caseRoot.updateWorldMatrix(true, true);
    for (const side of ['interior', 'exterior'] as const) {
      const marker = caseRoot.getObjectByName('rgb_strip_' + side);
      if (!marker) continue;
      const inside = side === 'interior';
      const color = inside ? '#9ad7ff' : '#7ee7ff';
      const intensity = inside ? 2.2 : 2;
      const material = new THREE.MeshStandardMaterial({
        name: inside ? 'SFF_LED_ARGB' : 'SFF_LED_RGB_Exterior',
        color, emissive: color, emissiveIntensity: intensity,
        roughness: .22, metalness: .04,
      });
      material.userData = { isRgb: true, rgbIntensity: intensity, rgbColor: color };
      const strip = new THREE.Mesh(new THREE.BoxGeometry(.05,.002,.001).translate(0,0,.0005), material);
      strip.name = inside ? 'case_interior_led_strip' : 'case_exterior_led_bar';
      strip.userData = { isRgb: true, rgbZone: 'case_' + side };
      strip.scale.divide(marker.getWorldScale(new THREE.Vector3()));
      marker.add(strip);
      this.accents.push(strip);
    }
  }

  detachAccents(): void {
    for (const strip of this.accents) {
      strip.removeFromParent();
      disposeObject3D(strip);
    }
    this.accents = [];
    this.bindings = this.bindings.filter((binding) => binding.mesh.parent);
  }

  sync(hosts: readonly RgbHost[]): void {
    const seen = new Set<THREE.Material>();
    const next: RgbBinding[] = [];
    const visit = (object: THREE.Object3D, hint?: RgbZoneId | null) => {
      object.traverse((node) => {
        if (!(node instanceof THREE.Mesh)) return;
        const zone = readZone(node.userData?.rgbZone) ?? hint ?? null;
        const materials = Array.isArray(node.material) ? node.material : [node.material];
        for (const material of materials) {
          if (!isControllableRgbMaterial(material) || seen.has(material)) continue;
          seen.add(material);
          const authoredEmissive = material.userData?.rgbEmissiveHex
            ? String(material.userData.rgbEmissiveHex)
            : `#${material.emissive.getHexString()}`;
          const authoredColor = material.userData?.rgbColor
            ? String(material.userData.rgbColor)
            : `#${material.color.getHexString()}`;
          const diffuser = describeDiffuser(material, node);
          if (diffuser) applyLedDiffuserShader(material);
          next.push({
            material,
            diffuser,
            mesh: node,
            zone: readZone(material.userData?.rgbZone) ?? zone,
            baseIntensity: calibrateLedIntensity(Number(material.userData?.rgbIntensity ?? material.emissiveIntensity)),
            authoredColor,
            authoredEmissive,
            isReal: Boolean(material.userData?.isRealGlbRgb),
          });
        }
      });
    };
    for (const host of hosts) visit(host.object, host.zone);
    for (const strip of this.accents) visit(strip, null);
    this.bindings = next;
  }

  update(dt: number, state: RgbDriveState): boolean {
    this.elapsed += Math.max(0, dt);
    this.powerFactor = stepFactor(this.powerFactor, state.powerOn, dt);
    const effect: RgbEffectId = state.rgb.effect;
    for (const binding of this.bindings) {
      const powered = state.powerOn && state.rgbEnabled && this.powerFactor > 0.001 && effect !== 'off';
      if (!powered) {
        this.darken(binding);
        continue;
      }
      if (!binding.zone) {
        const scale = (state.rgb.effect === 'breathing' ? breathingScale(this.elapsed) : 1)
          * Math.max(0.2, Math.min(2, state.rgb.brightness || 1));
        binding.material.emissive.set(binding.authoredEmissive);
        this.paintSurface(binding, binding.authoredColor);
        binding.material.emissiveIntensity = binding.baseIntensity * this.powerFactor * scale;
        continue;
      }
      const presentation = resolveZonePresentation(state.rgb, binding.zone, this.elapsed);
      if (!presentation.color || presentation.scale <= 0) {
        this.darken(binding);
        continue;
      }
      binding.material.emissive.set(presentation.color);
      this.paintSurface(binding, presentation.color);
      binding.material.emissiveIntensity = binding.baseIntensity * this.powerFactor * presentation.scale;
    }
    const target = state.powerOn ? 1 : 0;
    const fading = Math.abs(this.powerFactor - target) > 0.001;
    const animated = state.powerOn && state.rgbEnabled && effect !== 'off' && effect !== 'static'
      && this.powerFactor > 0.001 && this.bindings.length > 0;
    return fading || animated;
  }

  /** Diffuser body: frosted while dark, authored (or LED-tinted for procedural strips) once lit. */
  private paintSurface({ material, diffuser, isReal }: RgbBinding, litColor: string): void {
    if (!diffuser) {
      if (!isReal) material.color.set(litColor);
      return;
    }
    if (isReal) material.color.copy(diffuser.off).lerp(diffuser.on, this.powerFactor);
    else material.color.set(litColor).lerp(diffuser.off, 1 - this.powerFactor);
    material.roughness = THREE.MathUtils.lerp(FROSTED_ROUGHNESS, diffuser.roughness, this.powerFactor);
  }

  private darken({ material, diffuser }: RgbBinding): void {
    material.emissive.set('#000000');
    material.emissiveIntensity = 0;
    if (!diffuser) return;
    material.color.copy(diffuser.off);
    material.roughness = FROSTED_ROUGHNESS;
  }

  getActiveInteriorRgbColors(): InteriorRgbSample[] {
    const samples: InteriorRgbSample[] = [];
    for (const binding of this.bindings) {
      if (!binding.zone || !INTERIOR_ZONES.has(binding.zone)) continue;
      if (binding.material.emissiveIntensity <= 0.02) continue;
      const position = binding.mesh.getWorldPosition(new THREE.Vector3());
      samples.push({
        zone: binding.zone,
        position: [position.x, position.y, position.z],
        color: `#${binding.material.emissive.getHexString()}`,
        intensity: binding.material.emissiveIntensity,
      });
    }
    return samples;
  }
}

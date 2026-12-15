import * as THREE from 'three';
import { disposeObject3D } from './disposeThree';
import type { RgbConfig, RgbEffectId, RgbZoneId } from './types';
import { RGB_ZONE_IDS } from './types';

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

interface RgbBinding {
  material: THREE.MeshStandardMaterial;
  mesh: THREE.Mesh;
  zone: RgbZoneId | null;
  baseIntensity: number;
  authoredColor: string;
  authoredEmissive: string;
  isReal: boolean;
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
  private accentRoot: THREE.Group | null = null;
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
    const size = caseBox.getSize(new THREE.Vector3());
    const center = caseBox.getCenter(new THREE.Vector3());
    const group = new THREE.Group();
    group.name = 'case_rgb_accents';

    const interiorMat = new THREE.MeshStandardMaterial({
      name: 'SFF_LED_ARGB',
      color: '#9ad7ff',
      emissive: '#9ad7ff',
      emissiveIntensity: 2.2,
      roughness: 0.22,
      metalness: 0.04,
      toneMapped: false,
    });
    interiorMat.userData.isRgb = true;
    interiorMat.userData.rgbIntensity = 2.2;
    interiorMat.userData.rgbColor = '#9ad7ff';
    const alongX = size.x >= size.z;
    const length = Math.max(0.04, (alongX ? size.x : size.z) * 0.62);
    const interior = new THREE.Mesh(
      new THREE.BoxGeometry(alongX ? length : 0.004, 0.004, alongX ? 0.004 : length),
      interiorMat,
    );
    interior.name = 'case_interior_led_strip';
    interior.userData.rgbZone = 'case_interior';
    interior.userData.isRgb = true;
    interior.position.set(center.x, caseBox.max.y - Math.min(0.016, Math.max(0.008, size.y * 0.08)), center.z);
    group.add(interior);

    const exteriorMat = new THREE.MeshStandardMaterial({
      name: 'SFF_LED_RGB_Exterior',
      color: '#7ee7ff',
      emissive: '#7ee7ff',
      emissiveIntensity: 2.0,
      roughness: 0.2,
      metalness: 0.05,
      toneMapped: false,
    });
    exteriorMat.userData.isRgb = true;
    exteriorMat.userData.rgbIntensity = 2.0;
    exteriorMat.userData.rgbColor = '#7ee7ff';
    const bar = Math.max(0.03, Math.min(size.x * 0.42, 0.1));
    const exterior = new THREE.Mesh(new THREE.BoxGeometry(bar, 0.004, 0.003), exteriorMat);
    exterior.name = 'case_exterior_led_bar';
    exterior.userData.rgbZone = 'case_exterior';
    exterior.userData.isRgb = true;
    exterior.position.set(
      center.x,
      caseBox.max.y - Math.min(0.022, Math.max(0.01, size.y * 0.12)),
      caseBox.max.z - 0.002,
    );
    group.add(exterior);

    caseRoot.add(group);
    this.accentRoot = group;
  }

  detachAccents(): void {
    if (!this.accentRoot) return;
    this.accentRoot.removeFromParent();
    disposeObject3D(this.accentRoot);
    this.accentRoot = null;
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
          next.push({
            material,
            mesh: node,
            zone: readZone(material.userData?.rgbZone) ?? zone,
            baseIntensity: Number(material.userData?.rgbIntensity ?? material.emissiveIntensity ?? 2) || 2,
            authoredColor,
            authoredEmissive,
            isReal: Boolean(material.userData?.isRealGlbRgb),
          });
        }
      });
    };
    for (const host of hosts) visit(host.object, host.zone);
    if (this.accentRoot) visit(this.accentRoot, null);
    this.bindings = next;
  }

  update(dt: number, state: RgbDriveState): boolean {
    this.elapsed += Math.max(0, dt);
    this.powerFactor = stepFactor(this.powerFactor, state.powerOn, dt);
    const effect: RgbEffectId = state.rgb.effect;
    for (const binding of this.bindings) {
      const powered = state.powerOn && state.rgbEnabled && this.powerFactor > 0.001 && effect !== 'off';
      if (!powered) {
        binding.material.emissive.set('#000000');
        binding.material.emissiveIntensity = 0;
        continue;
      }
      if (!binding.zone) {
        const scale = (state.rgb.effect === 'breathing' ? breathingScale(this.elapsed) : 1)
          * Math.max(0.2, Math.min(2, state.rgb.brightness || 1));
        binding.material.emissive.set(binding.authoredEmissive);
        if (!binding.isReal) binding.material.color.set(binding.authoredColor);
        binding.material.emissiveIntensity = binding.baseIntensity * this.powerFactor * scale;
        continue;
      }
      const presentation = resolveZonePresentation(state.rgb, binding.zone, this.elapsed);
      if (!presentation.color || presentation.scale <= 0) {
        binding.material.emissive.set('#000000');
        binding.material.emissiveIntensity = 0;
        continue;
      }
      binding.material.emissive.set(presentation.color);
      if (!binding.isReal) binding.material.color.set(presentation.color);
      binding.material.emissiveIntensity = binding.baseIntensity * this.powerFactor * presentation.scale;
    }
    const target = state.powerOn ? 1 : 0;
    const fading = Math.abs(this.powerFactor - target) > 0.001;
    const animated = state.powerOn && state.rgbEnabled && effect !== 'off' && effect !== 'static'
      && this.powerFactor > 0.001 && this.bindings.length > 0;
    return fading || animated;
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

import * as THREE from 'three';
import type { FanSpinAxis } from './fanAnimator';

/** Blades stay sharp below the first factor and are fully replaced by the disc above the second. */
export const BLUR_FADE_START = 0.35;
export const BLUR_FADE_END = 0.85;

const PROFILE_RINGS = 20;
const ANGLE_BINS = 180;
const DISC_SEGMENTS = 72;
/** Even a dense impeller lets some light through while it spins. */
const MAX_COVERAGE = 0.8;

/** Share of the blades that is shown as motion blur, 0..1. */
export function blurAmount(rpmFactor: number): number {
  return THREE.MathUtils.smoothstep(rpmFactor, BLUR_FADE_START, BLUR_FADE_END);
}

export interface RotorProfile {
  hubRadius: number;
  outerRadius: number;
  /** Centre and half depth of the blades along the spin axis, in rotor space. */
  planeOffset: number;
  halfDepth: number;
  /** Share of a revolution covered by blades, from hub (first) to tip (last). */
  coverage: number[];
  color: THREE.Color;
}

interface RotorMesh {
  mesh: THREE.Mesh<THREE.BufferGeometry, THREE.Material | THREE.Material[]>;
  toRotor: THREE.Matrix4;
}

const AXIS_INDEX: Record<FanSpinAxis, 0 | 1 | 2> = { x: 0, y: 1, z: 2 };

const isLit = (material: THREE.Material | undefined): material is THREE.MeshStandardMaterial =>
  material instanceof THREE.MeshStandardMaterial;
const materialsOf = (mesh: THREE.Mesh): THREE.Material[] =>
  Array.isArray(mesh.material) ? mesh.material : [mesh.material];

function collectRotorMeshes(rotor: THREE.Object3D): RotorMesh[] {
  rotor.updateWorldMatrix(true, true);
  const inverse = rotor.matrixWorld.clone().invert();
  const found: RotorMesh[] = [];
  rotor.traverse((node) => {
    if (!(node instanceof THREE.Mesh) || !node.geometry.getAttribute('position')) return;
    found.push({ mesh: node, toRotor: new THREE.Matrix4().multiplyMatrices(inverse, node.matrixWorld) });
  });
  return found;
}

/**
 * Measures the rotor from its real triangles: how much of each ring the blades cover, and the hub radius, which
 * is where that coverage stops being a full circle. Returns null when there are no separable blades.
 */
export function measureRotor(rotor: THREE.Object3D, axis: FanSpinAxis, meshes = collectRotorMeshes(rotor)): RotorProfile | null {
  const w = AXIS_INDEX[axis];
  const u = (w + 1) % 3;
  const v = (w + 2) % 3;
  const triangles: Float32Array[] = [];
  const corner = new THREE.Vector3();
  let outer = 0;
  for (const { mesh, toRotor } of meshes) {
    const position = mesh.geometry.getAttribute('position');
    const { index } = mesh.geometry;
    const count = index ? index.count : position.count;
    const data = new Float32Array(count * 3);
    for (let i = 0; i < count; i++) {
      corner.fromBufferAttribute(position, index ? index.getX(i) : i).applyMatrix4(toRotor);
      data[i * 3] = corner.getComponent(u);
      data[i * 3 + 1] = corner.getComponent(v);
      data[i * 3 + 2] = corner.getComponent(w);
      outer = Math.max(outer, Math.hypot(data[i * 3], data[i * 3 + 1]));
    }
    triangles.push(data);
  }
  if (outer <= 0) return null;

  const bins = new Uint8Array(PROFILE_RINGS * ANGLE_BINS);
  const depth = Array.from({ length: PROFILE_RINGS }, () => [Infinity, -Infinity]);
  const step = outer / PROFILE_RINGS;
  for (const data of triangles) {
    for (let i = 0; i + 8 < data.length; i += 9) {
      const longest = Math.max(
        Math.hypot(data[i] - data[i + 3], data[i + 1] - data[i + 4]),
        Math.hypot(data[i + 3] - data[i + 6], data[i + 4] - data[i + 7]),
        Math.hypot(data[i + 6] - data[i], data[i + 7] - data[i + 1]),
      );
      // Barycentric samples at least half a ring apart, so large low-poly triangles leave no gaps.
      const n = Math.min(48, Math.max(1, Math.ceil((longest / step) * 2)));
      for (let a = 0; a <= n; a++) for (let b = 0; a + b <= n; b++) {
        const s = a / n;
        const t = b / n;
        const r = 1 - s - t;
        const x = data[i] * r + data[i + 3] * s + data[i + 6] * t;
        const y = data[i + 1] * r + data[i + 4] * s + data[i + 7] * t;
        const z = data[i + 2] * r + data[i + 5] * s + data[i + 8] * t;
        const ring = Math.min(PROFILE_RINGS - 1, Math.floor(Math.hypot(x, y) / step));
        const angle = Math.floor(((Math.atan2(y, x) / (Math.PI * 2) + 1) % 1) * ANGLE_BINS);
        bins[ring * ANGLE_BINS + Math.min(ANGLE_BINS - 1, angle)] = 1;
        depth[ring][0] = Math.min(depth[ring][0], z);
        depth[ring][1] = Math.max(depth[ring][1], z);
      }
    }
  }

  const covered = Array.from({ length: PROFILE_RINGS }, (_, ring) => {
    let sum = 0;
    for (let i = 0; i < ANGLE_BINS; i++) sum += bins[ring * ANGLE_BINS + i];
    return sum / ANGLE_BINS;
  });
  // The hub is the outermost full disc in the inner two thirds; a blade ring at the tip is not a hub.
  let hubRing = Math.round(PROFILE_RINGS * 0.25);
  for (let ring = Math.floor(PROFILE_RINGS * 0.66); ring > 1; ring--) {
    if (covered[ring] >= 0.97 && covered[ring - 1] >= 0.97) {
      hubRing = ring + 1;
      break;
    }
  }
  const coverage = covered.slice(hubRing);
  const zones = depth.slice(hubRing).filter(([lo, hi]) => lo <= hi);
  if (coverage.length < 3 || zones.length === 0) return null;
  // Solid all the way out: a merged disc or shroud, nothing to blur.
  if (coverage.reduce((sum, c) => sum + c, 0) / coverage.length > 0.985) return null;
  const lo = Math.min(...zones.map(([min]) => min));
  const hi = Math.max(...zones.map(([, max]) => max));
  return {
    hubRadius: hubRing * step, outerRadius: outer, planeOffset: (lo + hi) / 2, halfDepth: (hi - lo) / 2,
    coverage, color: dominantBladeColor(meshes),
  };
}

/** Base colour of the material with the most triangles; LEDs and near-invisible parts do not count. */
function dominantBladeColor(meshes: readonly RotorMesh[]): THREE.Color {
  const votes = new Map<THREE.MeshStandardMaterial, number>();
  for (const { mesh } of meshes) {
    const { geometry } = mesh;
    const materials = materialsOf(mesh);
    const total = geometry.index?.count ?? geometry.getAttribute('position').count;
    const groups = Array.isArray(mesh.material) && geometry.groups.length > 0
      ? geometry.groups : [{ count: total, materialIndex: 0 }];
    for (const { count, materialIndex = 0 } of groups) {
      const material = materials[materialIndex];
      if (!isLit(material) || material.userData.isRgb) continue;
      votes.set(material, (votes.get(material) ?? 0) + count);
    }
  }
  const best = [...votes].sort((a, b) => b[1] - a[1])[0]?.[0];
  return best ? best.color.clone() : new THREE.Color('#1c1f24');
}

/** Annulus in the rotor plane; vertex alpha follows the measured blade coverage, softened at both rims. */
export function createBlurDiscGeometry(profile: RotorProfile, axis: FanSpinAxis): THREE.BufferGeometry {
  const rings = profile.coverage.length;
  const geometry = new THREE.RingGeometry(profile.hubRadius, profile.outerRadius, DISC_SEGMENTS, rings);
  const position = geometry.getAttribute('position');
  const colors = new Float32Array(position.count * 4);
  const span = profile.outerRadius - profile.hubRadius;
  for (let i = 0; i < position.count; i++) {
    const t = THREE.MathUtils.clamp((Math.hypot(position.getX(i), position.getY(i)) - profile.hubRadius) / span, 0, 1);
    const at = t * rings - 0.5;
    const low = THREE.MathUtils.clamp(Math.floor(at), 0, rings - 1);
    const high = Math.min(rings - 1, low + 1);
    const mixed = THREE.MathUtils.lerp(profile.coverage[low], profile.coverage[high], THREE.MathUtils.clamp(at - low, 0, 1));
    const rim = THREE.MathUtils.smoothstep(1 - t, 0, 0.06);
    colors.set([1, 1, 1, Math.min(MAX_COVERAGE, mixed) * rim], i * 4);
  }
  geometry.setAttribute('color', new THREE.BufferAttribute(colors, 4));
  if (axis === 'x') geometry.rotateY(Math.PI / 2);
  else if (axis === 'y') geometry.rotateX(-Math.PI / 2);
  const offset = new THREE.Vector3().setComponent(AXIS_INDEX[axis], profile.planeOffset);
  return geometry.translate(offset.x, offset.y, offset.z);
}

/** Fades a blade material out beyond the hub radius. Hub cap, bearing and logo stay sharp. */
function createFadingMaterial(
  source: THREE.MeshStandardMaterial, toRotor: THREE.Matrix4, axis: FanSpinAxis, hubRadius: number,
  fade: { value: number },
): THREE.MeshStandardMaterial {
  const material = source.clone();
  const compile = source.onBeforeCompile;
  const baseKey = source.customProgramCacheKey();
  material.transparent = true;
  material.depthWrite = true;
  const [u, v] = [(AXIS_INDEX[axis] + 1) % 3, (AXIS_INDEX[axis] + 2) % 3].map((i) => 'xyz'[i]);
  material.onBeforeCompile = (shader, renderer) => {
    compile.call(source, shader, renderer);
    Object.assign(shader.uniforms, {
      fanFade: fade, fanHub: { value: hubRadius }, fanToRotor: { value: toRotor },
    });
    shader.vertexShader = shader.vertexShader
      .replace('#include <common>', '#include <common>\nuniform mat4 fanToRotor;\nvarying vec3 vFanPosition;')
      .replace('#include <begin_vertex>', '#include <begin_vertex>\nvFanPosition = (fanToRotor * vec4(position, 1.0)).xyz;');
    shader.fragmentShader = shader.fragmentShader
      .replace('#include <common>', '#include <common>\nuniform float fanFade;\nuniform float fanHub;\nvarying vec3 vFanPosition;')
      .replace('#include <opaque_fragment>', `
        #include <opaque_fragment>
        float fanBlade = smoothstep(fanHub * 0.985, fanHub * 1.03, length(vec2(vFanPosition.${u}, vFanPosition.${v})));
        gl_FragColor.a *= 1.0 - fanFade * fanBlade;
        if (gl_FragColor.a < 0.004) discard;
      `);
  };
  material.customProgramCacheKey = () => `${baseKey}|fan-fade-${axis}`;
  return material;
}

/** Live appearance (LED colour, cavity lighting, finish) keeps flowing from the source to its fading copy. */
function syncAppearance(copy: THREE.MeshStandardMaterial, source: THREE.MeshStandardMaterial): void {
  copy.color.copy(source.color);
  copy.roughness = source.roughness;
  copy.metalness = source.metalness;
  copy.emissive.copy(source.emissive);
  copy.emissiveIntensity = source.emissiveIntensity;
  copy.envMap = source.envMap;
  copy.envMapIntensity = source.envMapIntensity;
}

/** Temporary fading copy -> the part's real material, for code that inspects hardware while fans spin. */
const fadeSources = new WeakMap<THREE.Material, THREE.Material>();
export const blurSourceMaterial = (material: THREE.Material): THREE.Material => fadeSources.get(material) ?? material;

const noRaycast = () => undefined;

class RotorBlur {
  readonly disc: THREE.Mesh<THREE.BufferGeometry, THREE.MeshStandardMaterial>;
  private readonly fade = { value: 0 };
  private readonly swaps: {
    mesh: THREE.Mesh; original: THREE.Material | THREE.Material[]; faded: THREE.Material | THREE.Material[];
    castShadow: boolean; renderOrder: number;
  }[] = [];
  private readonly copies = new Map<THREE.MeshStandardMaterial, THREE.MeshStandardMaterial>();
  private readonly led: THREE.MeshStandardMaterial | null;
  private active = false;
  /** Set when a blade started or stopped casting shadows; cleared by the owner. */
  shadowChanged = false;

  constructor(readonly rotor: THREE.Object3D, axis: FanSpinAxis, profile: RotorProfile, meshes: readonly RotorMesh[]) {
    let led: THREE.MeshStandardMaterial | null = null;
    for (const { mesh, toRotor } of meshes) {
      const fadeCopy = (source: THREE.Material): THREE.Material => {
        if (!isLit(source)) return source;
        if (source.userData.isRgb && !source.userData.isFixedLed) led ??= source;
        const copy = createFadingMaterial(source, toRotor, axis, profile.hubRadius, this.fade);
        this.copies.set(copy, source);
        fadeSources.set(copy, source);
        return copy;
      };
      const original = mesh.material;
      this.swaps.push({
        mesh, original, castShadow: mesh.castShadow, renderOrder: mesh.renderOrder,
        faded: Array.isArray(original) ? original.map(fadeCopy) : fadeCopy(original),
      });
    }
    this.led = led;

    const material = new THREE.MeshStandardMaterial({
      name: 'fan_motion_blur', color: profile.color, vertexColors: true, transparent: true, opacity: 0,
      depthWrite: false, side: THREE.DoubleSide, roughness: 0.62, metalness: 0.05, fog: false, forceSinglePass: true,
    });
    this.disc = new THREE.Mesh(createBlurDiscGeometry(profile, axis), material);
    this.disc.name = 'fan_motion_blur';
    this.disc.userData = { isFanBlur: true, hideInPathtrace: true, excludeFromAO: true };
    this.disc.raycast = noRaycast;
    this.disc.visible = false;
  }

  /** Returns true when the blur was swapped in or out. */
  update(rpmFactor: number): boolean {
    const amount = blurAmount(rpmFactor);
    // Swapped in from the first turn, still fully sharp: shaders then compile at power-on, not mid spin-up.
    const swapped = this.active !== rpmFactor > 0;
    if (rpmFactor <= 0) {
      this.restore();
      return swapped;
    }
    if (swapped) {
      this.active = true;
      // A sibling of the rotor: it shares the hub position but never spins itself.
      this.rotor.parent?.add(this.disc);
      this.disc.position.copy(this.rotor.position);
      this.disc.quaternion.copy(this.rotor.quaternion);
      this.disc.scale.copy(this.rotor.scale);
      this.disc.visible = true;
      this.disc.updateWorldMatrix(true, false);
      for (const { mesh, faded, renderOrder } of this.swaps) {
        mesh.material = faded;
        // Fading blades write depth: drawn first, they would hide the disc (0). Tempered glass stays on top (2).
        mesh.renderOrder = Math.max(1, renderOrder);
      }
    }
    for (const { mesh, castShadow } of this.swaps) this.setShadow(mesh, castShadow && amount < BLUR_FADE_END);
    this.fade.value = amount;
    for (const [copy, source] of this.copies) syncAppearance(copy, source);
    const { material } = this.disc;
    material.opacity = amount;
    const source = this.copies.values().next().value;
    if (source) {
      material.envMap = source.envMap;
      material.envMapIntensity = source.envMapIntensity;
    }
    if (this.led) {
      // The same light spread over a whole revolution.
      material.emissive.copy(this.led.emissive);
      material.emissiveIntensity = this.led.emissiveIntensity * 0.35;
    }
    return swapped;
  }

  private setShadow(mesh: THREE.Mesh, castShadow: boolean): void {
    if (mesh.castShadow === castShadow) return;
    mesh.castShadow = castShadow;
    this.shadowChanged = true;
  }

  /** Original blades back in place, disc detached. */
  restore(): void {
    if (!this.active) return;
    this.active = false;
    this.disc.removeFromParent();
    this.disc.visible = false;
    for (const { mesh, original, faded, castShadow, renderOrder } of this.swaps) {
      if (mesh.material === faded) mesh.material = original;
      mesh.renderOrder = renderOrder;
      this.setShadow(mesh, castShadow);
    }
  }

  dispose(): void {
    this.restore();
    this.disc.geometry.dispose();
    this.disc.material.dispose();
    // Textures belong to the source materials.
    for (const copy of this.copies.keys()) copy.dispose();
  }
}

export interface BlurRotor {
  node: THREE.Object3D;
  axis: FanSpinAxis;
  /** Current speed of this fan, 0..1 of its nominal RPM. */
  speed: number;
}

/**
 * Procedural motion blur for every spinning rotor. Discs exist only while a fan turns, so the authored assembly
 * is untouched at rest and during still captures (`suspend`).
 */
export class FanBlurSystem {
  private readonly blurs = new Map<THREE.Object3D, RotorBlur | null>();
  private suspended = false;

  /** Drops everything built for rotors that are gone or whose materials changed. Call before each rescan. */
  release(): void {
    for (const blur of this.blurs.values()) blur?.dispose();
    this.blurs.clear();
  }

  /** Returns true when any rotor swapped between authored and blurred blades, which changes what casts AO. */
  update(rotors: readonly BlurRotor[]): boolean {
    let swapped = false;
    if (this.suspended) return swapped;
    for (const { node, axis, speed } of rotors) {
      let blur = this.blurs.get(node);
      if (blur === undefined) {
        // Measuring is deferred to the first spin that needs it, so idle builds pay nothing.
        if (speed <= 0 || !node.parent) continue;
        const meshes = collectRotorMeshes(node);
        const profile = measureRotor(node, axis, meshes);
        blur = profile ? new RotorBlur(node, axis, profile, meshes) : null;
        this.blurs.set(node, blur);
      }
      if (blur?.update(speed)) swapped = true;
    }
    return swapped;
  }

  /** Whether any blade started or stopped casting shadows since the last call. */
  takeShadowChange(): boolean {
    let changed = false;
    for (const blur of this.blurs.values()) {
      if (!blur?.shadowChanged) continue;
      blur.shadowChanged = false;
      changed = true;
    }
    return changed;
  }

  /** Snapshots and path tracing freeze the blades sharp; the next update after resuming restores the blur. */
  suspend(suspended: boolean): void {
    this.suspended = suspended;
    if (suspended) for (const blur of this.blurs.values()) blur?.restore();
  }

  dispose(): void {
    this.release();
  }
}

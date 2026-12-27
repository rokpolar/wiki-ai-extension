import * as THREE from 'three';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { RenderLoopController, type RenderLoopHost } from '../../src/engine/core/renderLoopController';
import { cloneRgbConfig } from '../../src/engine/domain/presets';
import {
  FAN_BASE_RPM, FAN_INERTIA, FAN_STOP_SPEED, FAN_VISUAL_RPM_SCALE, FanAnimator, stepRpmFactor, type FanHostKind,
} from '../../src/engine/simulation/fanAnimator';
import {
  BLUR_FADE_END, BLUR_FADE_START, blurAmount, blurSourceMaterial, createBlurDiscGeometry, FanBlurSystem, measureRotor,
} from '../../src/engine/simulation/fanBlurDisc';
import { loadModel } from './datum-scene';
import { createHeadlessStudioEngine } from './studioEngineFixture';

const HUB = 0.018;
const TIP = 0.055;

/** Seven flat blades on a cylindrical hub, spinning about Z. */
function makeFan(ledBlades = false) {
  const housing = new THREE.Group();
  const rotor = new THREE.Group();
  rotor.name = 'fan_rotor';
  rotor.position.set(0.01, 0.02, 0.03);
  const plastic = new THREE.MeshStandardMaterial({ color: '#c4a484', roughness: 0.6 });
  const hub = new THREE.Mesh(
    new THREE.CylinderGeometry(HUB, HUB, 0.012, 48).rotateX(Math.PI / 2),
    new THREE.MeshStandardMaterial({ color: '#202020' }),
  );
  rotor.add(hub);
  const blades: THREE.Mesh[] = [];
  const bladeMaterial = ledBlades
    ? new THREE.MeshStandardMaterial({ name: 'SFF_LED_ARGB', emissive: '#00ff00', emissiveIntensity: 2 }) : plastic;
  if (ledBlades) bladeMaterial.userData.isRgb = true;
  for (let i = 0; i < 7; i++) {
    const blade = new THREE.Mesh(
      new THREE.BoxGeometry(TIP - HUB, 0.012, 0.003, 8, 4).translate((TIP + HUB) / 2, 0, 0), bladeMaterial,
    );
    blade.rotation.z = (i / 7) * Math.PI * 2;
    blades.push(blade);
    rotor.add(blade);
  }
  housing.add(rotor);
  return { housing, rotor, hub, blades, plastic };
}
const compile = (material: THREE.Material) => {
  const shader = {
    vertexShader: '#include <common>\n#include <begin_vertex>', fragmentShader: '#include <common>\n#include <opaque_fragment>',
    uniforms: {} as Record<string, THREE.IUniform>,
  };
  material.onBeforeCompile(shader as unknown as THREE.WebGLProgramParametersWithUniforms, {} as THREE.WebGLRenderer);
  return shader;
};
const discsIn = (root: THREE.Object3D) => {
  const found: THREE.Mesh<THREE.BufferGeometry, THREE.MeshStandardMaterial>[] = [];
  root.traverse((o) => { if (o.userData.isFanBlur) found.push(o as never); });
  return found;
};

describe('blurAmount', () => {
  it('crossfades between 0.35 and 0.85 only', () => {
    expect([BLUR_FADE_START, BLUR_FADE_END]).toEqual([0.35, 0.85]);
    expect([0, 0.35, 0.85, 1].map(blurAmount)).toEqual([0, 0, 1, 1]);
    expect(blurAmount(0.6)).toBeCloseTo(0.5);
    for (let r = 0.36; r < 0.85; r += 0.01) expect(blurAmount(r + 0.01)).toBeGreaterThan(blurAmount(r));
  });
});

describe('measureRotor', () => {
  it('finds hub, tip, blade plane, coverage and blade colour', () => {
    const { rotor, plastic } = makeFan();
    const profile = measureRotor(rotor, 'z')!;
    expect(Math.abs(profile.hubRadius - HUB)).toBeLessThan(TIP / 20 + 1e-6);
    expect(profile.outerRadius).toBeCloseTo(Math.hypot(TIP, 0.006), 4);
    expect(profile.planeOffset).toBeCloseTo(0, 3);
    expect(profile.color.getHex()).toBe(plastic.color.getHex());
    const mid = profile.coverage[Math.floor(profile.coverage.length / 2)];
    expect(mid).toBeGreaterThan(0.2);
    expect(mid).toBeLessThan(0.6);
  });

  it('rejects rotors without separable blades', () => {
    const disc = new THREE.Group();
    disc.add(new THREE.Mesh(new THREE.CylinderGeometry(0.05, 0.05, 0.004, 48).rotateX(Math.PI / 2)));
    expect(measureRotor(disc, 'z')).toBeNull();
    expect(measureRotor(new THREE.Group(), 'z')).toBeNull();
  });

  it.each([['NF-A12x25', 1], ['PA120', 1], ['RTX5090FE', 2]] as const)('handles the scanned rotor of %s', async (stem, count) => {
    const animator = new FanAnimator();
    animator.rescan([{ object: await loadModel(`/models/${stem}.glb`), kind: 'gpu', socketId: 'socket_gpu_pcie' }]);
    expect(animator.handles).toHaveLength(count);
    for (const { node, axis } of animator.handles) {
      const profile = measureRotor(node, axis)!;
      expect(profile, stem).not.toBeNull();
      const share = profile.hubRadius / profile.outerRadius;
      expect(share).toBeGreaterThan(0.15);
      expect(share).toBeLessThan(0.7);
    }
  });
});

describe('createBlurDiscGeometry', () => {
  it.each(['x', 'y', 'z'] as const)('lies in the rotor plane for axis %s, from hub to tip', (axis) => {
    const profile = { hubRadius: 0.02, outerRadius: 0.06, planeOffset: 0.004, halfDepth: 0.005, coverage: [0.5, 0.4, 0.3, 0.2], color: new THREE.Color() };
    const geometry = createBlurDiscGeometry(profile, axis);
    const position = geometry.getAttribute('position');
    const alpha = geometry.getAttribute('color');
    expect(alpha.itemSize).toBe(4);
    const p = new THREE.Vector3();
    for (let i = 0; i < position.count; i++) {
      p.fromBufferAttribute(position, i);
      expect(p[axis]).toBeCloseTo(0.004, 6);
      p[axis] = 0;
      expect(p.length()).toBeGreaterThan(0.0199);
      expect(p.length()).toBeLessThan(0.0601);
      expect(alpha.getW(i)).toBeLessThanOrEqual(0.8);
      if (p.length() > 0.0599) expect(alpha.getW(i)).toBeCloseTo(0);
    }
  });
});

describe('FanBlurSystem', () => {
  it('adds nothing at rest, crossfades at speed, and restores the exact originals', () => {
    const { housing, rotor, blades, plastic } = makeFan();
    const blur = new FanBlurSystem();
    const at = (speed: number) => blur.update([{ node: rotor, axis: 'z', speed }]);
    at(0);
    expect(discsIn(housing)).toHaveLength(0);
    expect(blades[0].material).toBe(plastic);
    at(0.3);
    expect(discsIn(housing)[0].material.opacity).toBe(0);
    expect(compile(blades[0].material as THREE.Material).uniforms.fanFade.value).toBe(0);

    at(0.6);
    const [disc] = discsIn(housing);
    expect(disc.parent).toBe(housing);
    expect(disc.position.equals(rotor.position)).toBe(true);
    expect(disc.material.opacity).toBeCloseTo(0.5);
    expect(disc.material.depthWrite).toBe(false);
    expect(disc.castShadow).toBe(false);
    expect(disc.userData).toMatchObject({ hideInPathtrace: true, excludeFromAO: true });
    const hits: THREE.Intersection[] = [];
    disc.raycast(new THREE.Raycaster(), hits);
    expect(hits).toHaveLength(0);
    const faded = blades[0].material as THREE.Material;
    expect(faded).not.toBe(plastic);
    expect(blurSourceMaterial(faded)).toBe(plastic);

    at(1);
    expect(disc.material.opacity).toBe(1);
    expect(compile(faded).uniforms.fanFade.value).toBe(1);
    at(0);
    expect(discsIn(housing)).toHaveLength(0);
    expect(blades.every((b) => b.material === plastic)).toBe(true);
  });

  it('fades blades only outside the hub radius, in rotor space', () => {
    const { rotor, blades } = makeFan();
    const blur = new FanBlurSystem();
    blur.update([{ node: rotor, axis: 'z', speed: 1 }]);
    const { fragmentShader, uniforms } = compile(blades[2].material as THREE.Material);
    expect(uniforms.fanHub.value).toBeCloseTo(measureRotor(rotor, 'z')!.hubRadius);
    expect(fragmentShader).toContain('length(vec2(vFanPosition.x, vFanPosition.y))');
    const toRotor = uniforms.fanToRotor.value as THREE.Matrix4;
    const tip = new THREE.Vector3(TIP, 0, 0).applyMatrix4(toRotor);
    expect(Math.atan2(tip.y, tip.x)).toBeCloseTo((2 / 7) * Math.PI * 2 );
    blur.dispose();
  });

  it('follows LED colour and cavity lighting live', () => {
    const { housing, rotor, blades } = makeFan(true);
    const source = blades[0].material as THREE.MeshStandardMaterial;
    const blur = new FanBlurSystem();
    const run = () => blur.update([{ node: rotor, axis: 'z', speed: 1 }]);
    run();
    source.emissive.set('#ff0000');
    source.emissiveIntensity = 3;
    source.envMapIntensity = 0.4;
    run();
    const [disc] = discsIn(housing);
    expect(disc.material.emissive.getHexString()).toBe('ff0000');
    expect(disc.material.emissiveIntensity).toBeGreaterThan(0.5);
    const copy = blades[0].material as THREE.MeshStandardMaterial;
    expect(copy).not.toBe(source);
    expect([copy.emissiveIntensity, copy.envMapIntensity]).toEqual([3, 0.4]);
  });

  it('shows sharp blades during captures and resumes afterwards', () => {
    const { housing, rotor, blades, plastic } = makeFan();
    const blur = new FanBlurSystem();
    const run = () => blur.update([{ node: rotor, axis: 'z', speed: 1 }]);
    run();
    blur.suspend(true);
    run();
    expect(discsIn(housing)).toHaveLength(0);
    expect(blades[0].material).toBe(plastic);
    blur.suspend(false);
    run();
    expect(discsIn(housing)).toHaveLength(1);
  });

  it('disposes its own geometry and materials but not the part textures', () => {
    const { housing, rotor, blades, plastic } = makeFan();
    plastic.map = new THREE.Texture();
    const blur = new FanBlurSystem();
    blur.update([{ node: rotor, axis: 'z', speed: 1 }]);
    const [disc] = discsIn(housing);
    const gone = vi.fn();
    const kept = vi.fn();
    for (const item of [disc.geometry, disc.material, blades[0].material as THREE.Material]) {
      (item as THREE.Material).addEventListener('dispose', gone);
    }
    plastic.map.addEventListener('dispose', kept);
    plastic.addEventListener('dispose', kept);
    blur.release();
    expect(gone).toHaveBeenCalledTimes(3);
    expect(kept).not.toHaveBeenCalled();
    expect(blades[0].material).toBe(plastic);
  });

  it('is released before a rescan, so pooled parts never carry a disc into a clone', () => {
    const { housing, blades, plastic } = makeFan();
    const { motion } = createHeadlessStudioEngine({
      mountedHardware: new Map([['socket_fan_top_1', { group: housing }]]),
      config: { systemPowerOn: true, rgbEnabled: false, rgbConfig: cloneRgbConfig() },
    });
    motion.refreshMotionAndLights();
    for (let i = 0; i < 60; i++) motion.animate(1 / 30);
    expect(discsIn(housing)).toHaveLength(1);
    expect(motion.hasLayoutMotion).toBe(false);
    motion.refreshMotionAndLights();
    expect(discsIn(housing)).toHaveLength(0);
    expect(blades[0].material).toBe(plastic);
    motion.animate(1 / 30);
    expect(discsIn(housing)).toHaveLength(1);
    motion.setCaptureMode(true);
    expect(discsIn(housing)).toHaveLength(0);
    motion.dispose();
    expect(blades[0].material).toBe(plastic);
  });
});

describe('fan inertia', () => {
  const kinds = Object.keys(FAN_INERTIA) as FanHostKind[];
  const run = (kind: FanHostKind, on: boolean, seconds: number, steps: number, from = on ? 0 : 1) => {
    const values = [from];
    for (let i = 0; i < steps; i++) values.push(stepRpmFactor(values[i], on, seconds / steps, kind));
    return values;
  };

  it('reaches full speed and standstill in the per-fan time, without jumps', () => {
    for (const kind of kinds) {
      const { up, down } = FAN_INERTIA[kind];
      const rise = run(kind, true, up, 120);
      const fall = run(kind, false, down, 120);
      expect(rise.at(-1), kind).toBeCloseTo(1, 4);
      expect(fall.at(-1), kind).toBeCloseTo(0, 4);
      expect(rise[60]).toBeLessThan(1);
      expect(fall[60]).toBeGreaterThan(0);
      for (const v of [rise, fall]) for (let i = 1; i < v.length; i++) expect(Math.abs(v[i] - v[i - 1])).toBeLessThan(0.04);
    }
  });

  it('is non-linear: quick first, then easing out', () => {
    const rise = run('gpu', true, FAN_INERTIA.gpu.up, 100);
    const fall = run('gpu', false, FAN_INERTIA.gpu.down, 100);
    expect(rise[50]).toBeGreaterThan(0.75);
    expect(fall[50]).toBeLessThan(0.45);
    expect(rise[10] - rise[0]).toBeGreaterThan((rise[100] - rise[90]) * 5);
  });

  it('does not depend on the frame rate', () => {
    for (const on of [true, false]) {
      expect(run('psu', on, 0.6, 9).at(-1)).toBeCloseTo(run('psu', on, 0.6, 72).at(-1)!, 6);
    }
  });

  it('runs each fan at its own pace and keeps speeds across rescans', () => {
    const cooler = makeFan();
    const psu = makeFan();
    const hosts = [
      { object: cooler.housing, kind: 'cooler' as const, socketId: 'socket_cooler' },
      { object: psu.housing, kind: 'psu' as const, socketId: 'socket_psu' },
    ];
    const mount = { fanTopDirection: 'exhaust', fanRearDirection: 'exhaust' } as const;
    const animator = new FanAnimator();
    animator.rescan(hosts);
    for (let i = 0; i < 20; i++) animator.update(1 / 60, true, mount);
    const speeds = animator.handles.map((h) => h.speed);
    expect(speeds[0]).toBeGreaterThan(speeds[1]);
    expect(animator.rpmFactor).toBe(speeds[0]);
    animator.rescan(hosts);
    expect(animator.handles.map((h) => h.speed)).toEqual(speeds);
    expect(FAN_BASE_RPM).toMatchObject({ psu: 900, fan_top: 1200, gpu: 1350, cooler: 1500, radiator: 1500 });
  });

  it('snaps to exactly zero below the stop threshold and never hovers above it', () => {
    for (const kind of Object.keys(FAN_INERTIA) as FanHostKind[]) for (const dt of [0.001, 0.0071, 0.01664, 0.05]) {
      let speed = 1;
      for (let i = 0; i < 10_000 && speed > 0; i++) {
        speed = stepRpmFactor(speed, false, dt, kind);
        expect(speed === 0 || speed >= FAN_STOP_SPEED, `${kind} ${speed}`).toBe(true);
      }
      expect(speed).toBe(0);
    }
  });

  it('never turns a visible blade more than half a pitch per 60 Hz frame', () => {
    const perFrame = (1500 * FAN_VISUAL_RPM_SCALE * 360) / 60 / 60;
    expect(perFrame * BLUR_FADE_END).toBeLessThan(360 / 11 / 2);
  });
});

describe('rotor-only frames', () => {
  let queue: FrameRequestCallback[] = [];
  const flush = (now: number) => { for (const cb of queue.splice(0)) cb(now); };
  beforeEach(() => {
    vi.stubGlobal('requestAnimationFrame', (cb: FrameRequestCallback) => queue.push(cb));
    vi.stubGlobal('cancelAnimationFrame', vi.fn());
    vi.spyOn(performance, 'now').mockReturnValue(0);
  });
  afterEach(() => {
    queue = [];
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  function setup(rotorOnly = true) {
    const scene = new THREE.Scene();
    const autoUpdate: boolean[] = [];
    const post = { render: vi.fn(() => { autoUpdate.push(scene.matrixWorldAutoUpdate); }) };
    const renderer: Record<string, any> = { render: vi.fn(), shadowMap: { needsUpdate: false } };
    const host = {
      renderer, scene, camera: new THREE.PerspectiveCamera(),
      controls: { update: () => false, target: new THREE.Vector3() },
      isDisposed: () => false, isCapturing: () => false, isVisibleInViewport: () => true,
      getAirflowMaxFps: () => 30, getAirflowParticleSystem: () => null, isAirflowParticlesEnabled: () => false,
      getAirflowFanRpm: () => 1200, getCurrentExplode: () => 0, getDimmContacts: () => [], getBatchUnits: () => [],
      animateBuilds: () => true, isRotorOnlyMotion: vi.fn(() => rotorOnly), updateRotorMatrices: vi.fn(),
      updateActiveRoom: vi.fn(), fitShadowCamera: vi.fn(), updateSocketBillboards: vi.fn(), onFpsSample: vi.fn(),
      getPostProcess: () => post,
    };
    const loop = new RenderLoopController(host as unknown as RenderLoopHost);
    loop.invalidate();
    flush(16);
    vi.clearAllMocks();
    autoUpdate.length = 0;
    return { host, loop, post, renderer, scene, autoUpdate };
  }

  it('skips room, billboards, shadow fit and scene matrices, and reuses AO', () => {
    const { host, post, scene, autoUpdate } = setup();
    flush(32);
    expect(post.render).toHaveBeenCalledWith(host.camera, expect.objectContaining({ reuseAO: true }));
    expect(host.updateRotorMatrices).toHaveBeenCalledTimes(1);
    for (const skipped of [host.updateActiveRoom, host.updateSocketBillboards, host.fitShadowCamera]) {
      expect(skipped).not.toHaveBeenCalled();
    }
    expect(autoUpdate).toEqual([false]);
    expect(scene.matrixWorldAutoUpdate).toBe(true);
  });

  it.each([
    ['an invalidation', (s: ReturnType<typeof setup>) => s.loop.invalidate()],
    ['a camera change', (s: ReturnType<typeof setup>) => s.loop.markViewChanged()],
    ['a dirty shadow map', (s: ReturnType<typeof setup>) => { s.renderer.shadowMap.needsUpdate = true; }],
  ])('takes the full path after %s', (_label, change) => {
    const s = setup();
    change(s);
    flush(32);
    expect(s.post.render).toHaveBeenCalledWith(s.host.camera, expect.objectContaining({ reuseAO: false }));
    expect(s.host.updateActiveRoom).toHaveBeenCalled();
    expect(s.autoUpdate).toEqual([true]);
  });

  it('bakes the airflow cache into a single-sample target when the image is already antialiased', () => {
    const targets: THREE.WebGLRenderTarget[] = [];
    const particles = { group: new THREE.Group(), update: vi.fn(), setSceneDepth: vi.fn() };
    const s = setup();
    Object.assign(s.renderer, {
      getContext: () => ({ SAMPLES: 1, getParameter: () => 4 }), domElement: { width: 64, height: 32 }, setRenderTarget: vi.fn(),
    });
    Object.assign(s.host, {
      animateBuilds: () => false, isAirflowParticlesEnabled: () => true, getAirflowParticleSystem: () => particles,
      getPostProcess: () => ({ render: (_c: THREE.Camera, o: { target: THREE.WebGLRenderTarget }) => targets.push(o.target) }),
    });
    s.loop.invalidate();
    flush(100);
    expect(targets).toHaveLength(1);
    expect(targets[0].samples).toBe(0);
    flush(200);
    expect(targets).toHaveLength(1);

    // Switching to the direct path needs a multisampled cache again.
    const direct: number[] = [];
    s.renderer.setRenderTarget = vi.fn((t: THREE.WebGLRenderTarget | null) => { if (t) direct.push(t.samples); });
    Object.assign(s.host, { getPostProcess: () => null });
    s.loop.invalidate();
    flush(300);
    expect(direct).toEqual([4]);
    s.loop.dispose();
  });

  it('takes the full path while panels or other parts move', () => {
    const { host, post } = setup(false);
    flush(32);
    expect(post.render).toHaveBeenCalledWith(host.camera, expect.objectContaining({ reuseAO: false }));
    expect(host.updateRotorMatrices).not.toHaveBeenCalled();
  });
});

describe('coast-down', () => {
  /** The real fan on a real motion controller, spun up and then switched off. */
  async function spinning() {
    const fans = [await loadModel('/models/NF-A12x25.glb'), await loadModel('/models/NF-A12x25.glb')];
    const authored = new Map<THREE.Mesh, THREE.Material | THREE.Material[]>();
    const scene = new THREE.Scene();
    // Two inertias, so the fans stop in different frames.
    const mountedHardware = new Map(['socket_fan_top', 'socket_psu_atx'].map((id, i) => {
      const group = new THREE.Group();
      group.add(fans[i]);
      scene.add(group);
      return [id, { group, pooled: true }] as const;
    }));
    const fanAnimator = new FanAnimator();
    const { engine, motion } = createHeadlessStudioEngine(
      { scene, mountedHardware, config: { systemPowerOn: true, rgbEnabled: false } }, { fanAnimator },
    );
    motion.refreshMotionAndLights();
    scene.traverse((o) => { if (o instanceof THREE.Mesh) authored.set(o, o.material); });
    expect(fanAnimator.handles.length).toBe(2);
    for (let i = 0; i < 300; i++) motion.animate(1 / 60);
    expect(discsIn(scene)).toHaveLength(2);
    (engine as unknown as { config: { systemPowerOn: boolean } }).config.systemPowerOn = false;
    const restored = () => discsIn(scene).length === 0 && [...authored].every(([mesh, material]) => mesh.material === material);
    return { motion, fanAnimator, restored, scene };
  }

  const steps: [string, (i: number) => number][] = [
    ['0.01664', () => 0.01664],
    ['1/60', () => 1 / 60],
    ['1/144', () => 1 / 144],
    ['0.05', () => 0.05],
    ['irregular', (i) => [0.0083, 0.01664, 0.031, 0.0049, 0.05, 0.0127, 0.0221][i % 7]],
  ];
  it.each(steps)('keeps rendering until every NF-A12x25 rotor is at 0 with its own blades (dt %s)', async (_label, dt) => {
    const { motion, fanAnimator, restored, scene } = await spinning();
    let frames = 0;
    let restoredInLastFrame = false;
    let swaps = 0;
    for (;;) {
      const discs = discsIn(scene).length;
      // The render loop draws a frame exactly when `animate` returns true, and stops when it returns false.
      const awake = motion.animate(dt(frames));
      if (!awake) break;
      restoredInLastFrame = restored();
      if (discsIn(scene).length !== discs) {
        swaps++;
        // Restored blades cast AO again: that frame may not reuse the old map.
        expect(motion.hasLayoutMotion).toBe(true);
      }
      expect(++frames).toBeLessThan(5000);
    }
    expect(swaps).toBe(2);
    expect(restoredInLastFrame).toBe(true);
    expect(fanAnimator.handles.map((fan) => fan.speed)).toEqual([0, 0]);
    expect(fanAnimator.rpmFactor).toBe(0);
    expect(motion.animate(dt(0))).toBe(false);
  });
});

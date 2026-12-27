import * as THREE from 'three';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { resolvePostProcessMode, type GpuOsProfile } from '../../src/engine/core/gpuProfile';
import {
  AO_SETTINGS, BLOOM_SETTINGS, bloomWeight, PostProcessPipeline, StudioAOPass,
} from '../../src/engine/rendering/postProcessPipeline';

type Gpu = Pick<GpuOsProfile, 'isSoftwareRenderer' | 'gpuTier' | 'gpuVendor'>;
const apple: Gpu = { isSoftwareRenderer: false, gpuTier: 'apple-silicon', gpuVendor: 'apple' };

describe('resolvePostProcessMode', () => {
  it('gates the chain by tier', () => {
    expect(resolvePostProcessMode('high', apple)).toBe('full');
    expect(resolvePostProcessMode('high', { ...apple, gpuTier: 'discrete', gpuVendor: 'nvidia' })).toBe('full');
    expect(resolvePostProcessMode('standard', apple)).toBe('bloom');
    expect(resolvePostProcessMode('mobile', apple)).toBe('off');
  });

  it('keeps software renderers on the direct path at every tier and skips GTAO on Intel iGPUs', () => {
    const software: Gpu = { isSoftwareRenderer: true, gpuTier: 'software', gpuVendor: 'software' };
    for (const tier of ['high', 'standard', 'mobile'] as const) {
      expect(resolvePostProcessMode(tier, software)).toBe('off');
    }
    expect(resolvePostProcessMode('high', { ...apple, gpuTier: 'integrated', gpuVendor: 'intel' })).toBe('bloom');
  });
});

describe('bloomWeight', () => {
  it('never picks up anything a display can already show', () => {
    expect(BLOOM_SETTINGS.threshold).toBeGreaterThan(1);
    for (const c of [[1, 1, 1], [0.95, 0.96, 1], [1, 0, 0], [0, 0, 0]]) {
      expect(bloomWeight(c[0], c[1], c[2])).toBe(0);
    }
  });

  it('ignores over-exposed white surfaces but keeps saturated and bright white LEDs', () => {
    expect(bloomWeight(2, 2, 2)).toBe(0);
    expect(bloomWeight(2.4, 2.3, 2.2)).toBeLessThan(0.05);
    expect(bloomWeight(2, 0, 0)).toBeGreaterThan(0.9);
    expect(bloomWeight(0, 0, 2)).toBeGreaterThan(0.9);
    expect(bloomWeight(4, 4, 4)).toBeGreaterThan(0.9);
  });
});

function fakeRenderer(pixelRatio = 1) {
  let target: THREE.WebGLRenderTarget | null = null;
  const size = new THREE.Vector2(800, 600);
  const calls: { object: THREE.Object3D; target: THREE.WebGLRenderTarget | null; visible: THREE.Object3D[] }[] = [];
  const info = { autoReset: true, reset: vi.fn() };
  const renderer = {
    autoClear: true, info, shadowMap: { needsUpdate: false }, toneMapping: THREE.AgXToneMapping,
    toneMappingExposure: 1, outputColorSpace: THREE.SRGBColorSpace, capabilities: { maxSamples: 8 },
    state: { buffers: { stencil: { setTest: vi.fn() } } },
    getPixelRatio: () => pixelRatio,
    getSize: (v: THREE.Vector2) => v.copy(size),
    getDrawingBufferSize: vi.fn((v: THREE.Vector2) => v.copy(size)),
    getRenderTarget: () => target,
    setRenderTarget: (t: THREE.WebGLRenderTarget | null) => { target = t; },
    getClearColor: (c: THREE.Color) => c, setClearColor: vi.fn(), getClearAlpha: () => 0, setClearAlpha: vi.fn(),
    clear: vi.fn(), clearDepth: vi.fn(),
    render: vi.fn((object: THREE.Object3D) => {
      const visible: THREE.Object3D[] = [];
      object.traverseVisible((o) => { if (o.layers.mask !== 0) visible.push(o); });
      calls.push({ object, target, visible });
    }),
  };
  return { renderer: renderer as unknown as THREE.WebGLRenderer, calls, size, info };
}

const box = (material: THREE.Material, name = '') => {
  const mesh = new THREE.Mesh(new THREE.BoxGeometry(), material);
  mesh.name = name;
  return mesh;
};

describe('PostProcessPipeline', () => {
  const live: PostProcessPipeline[] = [];
  const setup = (mode: 'full' | 'bloom', pixelRatio = 1) => {
    const fake = fakeRenderer(pixelRatio);
    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera();
    const pipeline = new PostProcessPipeline(fake.renderer, scene, camera, mode);
    live.push(pipeline);
    const beauty = () => fake.calls.filter((c) => c.object === scene);
    return { ...fake, scene, camera, pipeline, beauty };
  };
  afterEach(() => { for (const p of live.splice(0)) p.dispose(); });

  it('runs GTAO only in full mode and orders the output pass last', () => {
    const names = (p: PostProcessPipeline) => p.composer.passes.map((pass) => pass.constructor.name);
    expect(names(setup('full').pipeline)).toEqual(['EncodedScenePass', 'StudioAOPass', 'UnrealBloomPass', 'OutputPass']);
    const bloom = setup('bloom').pipeline;
    expect(names(bloom)).toEqual(['EncodedScenePass', 'ShaderPass', 'UnrealBloomPass', 'OutputPass']);
    expect(bloom.aoPass).toBeNull();
  });

  it('renders the scene into a 10-bit MSAA target every frame and finishes on the canvas', () => {
    for (const mode of ['full', 'bloom'] as const) {
      const { pipeline, camera, beauty, calls } = setup(mode);
      for (let i = 0; i < 3; i++) {
        const from = calls.length;
        pipeline.render(camera);
        const first = calls[from].target!;
        expect(first.samples).toBe(4);
        expect(first.texture.internalFormat).toBe('RGB10_A2');
        expect(pipeline.composer.renderTarget1.texture.type).toBe(THREE.HalfFloatType);
        expect(first.depthTexture).toBeTruthy();
        expect(calls.at(-1)!.target).toBeNull();
        // Full-screen passes never dirty (and re-resolve) the MSAA buffer.
        expect(calls.slice(from).filter((c) => c.target === first)).toHaveLength(1);
      }
      expect(beauty()).toHaveLength(mode === 'full' ? 6 : 3);
    }
  });

  it('tracks canvas size and halves AO resolution on dense displays', () => {
    const { pipeline, camera, size } = setup('full', 2);
    pipeline.render(camera);
    expect([pipeline.composer.readBuffer.width, pipeline.composer.readBuffer.height]).toEqual([800, 600]);
    expect(pipeline.aoPass!.pdRenderTarget.width).toBe(400);
    size.set(1000, 500);
    pipeline.render(camera);
    expect(pipeline.composer.renderTarget1.width).toBe(1000);
    expect(pipeline.composer.renderTarget2.height).toBe(500);
    expect(pipeline.aoPass!.pdRenderTarget.width).toBe(500);
  });

  it('keeps glass and overlays out of the AO buffer and restores their layers', () => {
    const { pipeline, camera, scene, beauty } = setup('full');
    const solid = box(new THREE.MeshStandardMaterial());
    const glass = box(new THREE.MeshPhysicalMaterial({ transmission: 0.9 }));
    const tinted = box(new THREE.MeshStandardMaterial({ transparent: true }));
    const childOfGlass = box(new THREE.MeshStandardMaterial());
    const flagged = box(new THREE.MeshStandardMaterial());
    flagged.userData.excludeFromAO = true;
    glass.layers.enable(3);
    glass.add(childOfGlass);
    scene.add(solid, glass, tinted, flagged);
    pipeline.render(camera);
    const gBuffer = beauty()[1];
    expect(gBuffer.visible).toContain(solid);
    expect(gBuffer.visible).toContain(childOfGlass);
    for (const mesh of [glass, tinted, flagged]) expect(gBuffer.visible).not.toContain(mesh);
    expect(glass.layers.mask).toBe(1 | (1 << 3));
    expect(tinted.layers.mask).toBe(1);
  });

  it('reuses the AO map only once one exists, and rebuilds it after a resize', () => {
    const { pipeline, camera, beauty, size } = setup('full');
    pipeline.render(camera, { reuseAO: true });
    expect(beauty()).toHaveLength(2);
    pipeline.render(camera, { reuseAO: true });
    expect(beauty()).toHaveLength(3);
    pipeline.render(camera);
    expect(beauty()).toHaveLength(5);
    size.set(640, 480);
    pipeline.render(camera, { reuseAO: true });
    expect(beauty()).toHaveLength(7);
  });

  it('draws overlays after tone mapping, with scene depth, and leaves hidden ones alone', () => {
    const { pipeline, camera, scene, calls, beauty, renderer, info } = setup('bloom');
    const overlay = new THREE.Group();
    const hidden = new THREE.Group();
    hidden.visible = false;
    scene.add(overlay, hidden);
    pipeline.render(camera, { overlays: [overlay, hidden] });
    expect(beauty()[0].visible).not.toContain(overlay);
    expect(calls.at(-1)).toMatchObject({ object: overlay, target: null });
    const depthCopy = (calls.at(-2)!.object as THREE.Mesh).material as THREE.ShaderMaterial;
    expect(depthCopy.uniforms.depthBuffer.value).toBe(pipeline.composer.renderTarget2.depthTexture);
    expect([overlay.visible, hidden.visible]).toEqual([true, false]);
    expect(renderer.autoClear).toBe(true);
    expect(info.autoReset).toBe(true);
  });

  it('can finish in a display-space target for the airflow cache', () => {
    const { pipeline, camera, calls } = setup('full');
    const target = new THREE.WebGLRenderTarget(800, 600);
    // Also right after a canvas frame, which leaves the output pass flagged as "to screen".
    for (let i = 0; i < 2; i++) {
      const from = calls.length;
      pipeline.render(camera, { target });
      expect(calls.at(-1)!.target).toBe(target);
      expect(calls.slice(from).some((c) => c.target === null)).toBe(false);
      pipeline.render(camera);
    }
    pipeline.render(camera);
    expect(calls.at(-1)!.target).toBeNull();
  });

  it('restores visibility and renderer state when a pass throws', () => {
    const { pipeline, camera, scene, renderer, info } = setup('full');
    const overlay = new THREE.Group();
    scene.add(overlay);
    vi.mocked(renderer.render).mockImplementationOnce(() => { throw new Error('lost'); });
    expect(() => pipeline.render(camera, { overlays: [overlay] })).toThrow('lost');
    expect(overlay.visible).toBe(true);
    expect(info.autoReset).toBe(true);
    expect(renderer.getRenderTarget()).toBeNull();
  });

  it('encodes HDR for the MSAA resolve only while the scene is drawn', () => {
    const { pipeline, camera, scene, renderer } = setup('bloom');
    const modes: [boolean, THREE.ToneMapping][] = [];
    vi.mocked(renderer.render).mockImplementation((object) => { modes.push([object === scene, renderer.toneMapping]); });
    pipeline.render(camera);
    for (const [isScene, mode] of modes) expect(mode).toBe(isScene ? THREE.CustomToneMapping : THREE.AgXToneMapping);
    expect(THREE.ShaderChunk.tonemapping_pars_fragment).toContain('vec3 CustomToneMapping( vec3 color ) {\n    return color / (');
  });

  it('disposes every render target and depth texture', () => {
    const { pipeline, camera } = setup('full');
    pipeline.render(camera);
    const { composer, bloomPass, aoPass } = pipeline;
    const owned = [
      composer.renderTarget1, composer.renderTarget2, composer.renderTarget2.depthTexture!,
      aoPass!.gtaoRenderTarget, aoPass!.pdRenderTarget, aoPass!.gtaoMaterial, aoPass!.blendMaterial,
      ...bloomPass.renderTargetsHorizontal, ...bloomPass.renderTargetsVertical, bloomPass.renderTargetBright,
    ];
    const disposed = new Set<unknown>();
    for (const item of owned) {
      (item as THREE.WebGLRenderTarget).addEventListener('dispose', () => disposed.add(item));
    }
    pipeline.dispose();
    expect(owned.filter((item) => !disposed.has(item))).toEqual([]);
  });

  it('keeps AO local and never crushes to black', () => {
    expect(AO_SETTINGS.radius).toBeLessThanOrEqual(0.02);
    expect(AO_SETTINGS.intensity).toBeLessThan(0.75);
    const pass = new StudioAOPass(new THREE.Scene(), new THREE.PerspectiveCamera());
    expect(pass.blendIntensity).toBe(AO_SETTINGS.intensity);
    pass.dispose();
  });
});

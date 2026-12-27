import * as THREE from 'three';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  normalizeQualityTier, QUALITY_SETTINGS, resolvePostProcessMode, type GpuOsProfile,
} from '../../src/engine/core/gpuProfile';
import type { RenderLoopController } from '../../src/engine/core/renderLoopController';
import type { QualityTier } from '../../src/engine/domain/types';
import {
  AO_SETTINGS, BLOOM_SETTINGS, bloomWeight, PostProcessPipeline, StudioAOPass, supportsHdrPostProcess,
} from '../../src/engine/rendering/postProcessPipeline';
import { parseInitialStateFromUrl, sanitizeRestoredStudioConfig } from '../../src/utils/studioConfig';
import { createHeadlessStudioEngine } from './studioEngineFixture';

type Gpu = Pick<GpuOsProfile, 'isSoftwareRenderer' | 'gpuTier' | 'gpuVendor' | 'isMobileOrTablet'>;
const apple: Gpu = { isSoftwareRenderer: false, gpuTier: 'apple-silicon', gpuVendor: 'apple', isMobileOrTablet: false };

describe('resolvePostProcessMode', () => {
  it('gates the chain by tier', () => {
    expect(resolvePostProcessMode('high', apple)).toBe('full');
    expect(resolvePostProcessMode('high', { ...apple, gpuTier: 'discrete', gpuVendor: 'nvidia' })).toBe('full');
    expect(resolvePostProcessMode('standard', apple)).toBe('bloom');
    expect(resolvePostProcessMode('mobile', apple)).toBe('off');
  });

  it('keeps software renderers on the direct path at every tier and skips GTAO on Intel iGPUs', () => {
    const software: Gpu = { ...apple, isSoftwareRenderer: true, gpuTier: 'software', gpuVendor: 'software' };
    for (const tier of ['high', 'standard', 'mobile'] as const) {
      expect(resolvePostProcessMode(tier, software)).toBe('off');
    }
    expect(resolvePostProcessMode('high', { ...apple, gpuTier: 'integrated', gpuVendor: 'intel' })).toBe('bloom');
  });

  it('never runs GTAO on phones and tablets, whatever quality was requested', () => {
    const tablet: Gpu = { ...apple, isMobileOrTablet: true };
    for (const gpu of [tablet, { ...apple, gpuTier: 'mobile' } as Gpu]) {
      expect(resolvePostProcessMode('high', gpu)).toBe('bloom');
      expect(resolvePostProcessMode('standard', gpu)).toBe('bloom');
      expect(resolvePostProcessMode('mobile', gpu)).toBe('off');
    }
  });

  it('draws directly for tiers it does not know', () => {
    for (const tier of ['low', 'ultra', '', undefined, null]) {
      expect(resolvePostProcessMode(tier as QualityTier, apple), String(tier)).toBe('off');
      expect(normalizeQualityTier(tier), String(tier)).toBe('mobile');
    }
    for (const tier of Object.keys(QUALITY_SETTINGS)) expect(normalizeQualityTier(tier)).toBe(tier);
  });

  it('resolves unknown tiers from links and saved builds to the cheapest tier instead of high', () => {
    const parse = (search: string) => {
      const { config, hasExplicitTier } = parseInitialStateFromUrl(search, () => false);
      return [config.qualityTier, hasExplicitTier];
    };
    for (const tier of ['low', 'nonsense', 'HIGH']) {
      // Explicit, so boot does not replace it with the hardware recommendation.
      expect(parse(`?tier=${tier}`), tier).toEqual(['mobile', true]);
    }
    expect(resolvePostProcessMode(parse('?tier=nonsense')[0] as QualityTier, apple)).toBe('off');
    for (const tier of ['high', 'standard', 'mobile']) expect(parse(`?tier=${tier}`)).toEqual([tier, true]);
    // Nothing requested: boot applies the hardware recommendation.
    for (const search of ['', '?tier=', '?tier=%20']) expect(parse(search)[1], search).toBe(false);
    expect(sanitizeRestoredStudioConfig({ qualityTier: 'low' }, 'lp-p8').qualityTier).toBe('mobile');
    expect(sanitizeRestoredStudioConfig({ qualityTier: 'standard' }, 'lp-p8').qualityTier).toBe('standard');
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
  const clearColor = new THREE.Color('#123456');
  let clearAlpha = 0.25;
  const status = { complete: true, extensions: ['EXT_color_buffer_float'], probed: [] as THREE.WebGLRenderTarget[] };
  const renderer = {
    autoClear: true, info, shadowMap: { enabled: true, autoUpdate: false, needsUpdate: false }, toneMapping: THREE.AgXToneMapping,
    toneMappingExposure: 1, outputColorSpace: THREE.SRGBColorSpace, capabilities: { maxSamples: 8 },
    state: { buffers: { stencil: { setTest: vi.fn() } } },
    getPixelRatio: () => pixelRatio,
    getSize: (v: THREE.Vector2) => v.copy(size),
    getDrawingBufferSize: vi.fn((v: THREE.Vector2) => v.copy(size)),
    getRenderTarget: () => target,
    setRenderTarget: (t: THREE.WebGLRenderTarget | null) => { target = t; },
    getClearColor: (c: THREE.Color) => c.copy(clearColor), getClearAlpha: () => clearAlpha,
    setClearColor: (c: THREE.ColorRepresentation, alpha = 1) => { clearColor.set(c); clearAlpha = alpha; },
    setClearAlpha: (alpha: number) => { clearAlpha = alpha; },
    extensions: { has: (name: string) => status.extensions.includes(name) },
    getContext: () => ({
      FRAMEBUFFER: 1, FRAMEBUFFER_COMPLETE: 2,
      checkFramebufferStatus: () => { status.probed.push(target!); return status.complete ? 2 : 3; },
    }),
    clear: vi.fn(), clearDepth: vi.fn(),
    render: vi.fn((object: THREE.Object3D) => {
      const visible: THREE.Object3D[] = [];
      object.traverseVisible((o) => { if (o.layers.mask !== 0) visible.push(o); });
      calls.push({ object, target, visible });
    }),
  };
  return { renderer: renderer as unknown as THREE.WebGLRenderer, calls, size, info, status };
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

/** Everything a frame may change on the scene and renderer. */
const renderState = (renderer: THREE.WebGLRenderer, scene: THREE.Scene) => ({
  overrideMaterial: scene.overrideMaterial, matrixWorldAutoUpdate: scene.matrixWorldAutoUpdate,
  clearColor: renderer.getClearColor(new THREE.Color()).getHex(), clearAlpha: renderer.getClearAlpha(),
  autoClear: renderer.autoClear, target: renderer.getRenderTarget(), toneMapping: renderer.toneMapping,
  shadows: { ...renderer.shadowMap }, autoReset: renderer.info.autoReset,
});

/** Throws from inside GTAO's normal pass, after it replaced the scene and clear state. */
const failInGtao = (renderer: THREE.WebGLRenderer, scene: THREE.Scene) => {
  const draw = vi.mocked(renderer.render).getMockImplementation()!;
  const seen = { failures: 0, hiddenLayers: [] as number[] };
  vi.mocked(renderer.render).mockImplementation((object, camera) => {
    if (object === scene && scene.overrideMaterial) {
      seen.failures++;
      scene.traverse((o) => { if (o.name === 'glass') seen.hiddenLayers.push(o.layers.mask); });
      throw new Error('GTAO draw failed');
    }
    draw(object, camera);
  });
  return seen;
};

describe('post-processing failures', () => {
  let queue: FrameRequestCallback[] = [];
  const flush = (now: number) => { for (const cb of queue.splice(0)) cb(now); };
  beforeEach(() => {
    vi.stubGlobal('requestAnimationFrame', (cb: FrameRequestCallback) => queue.push(cb));
    vi.stubGlobal('cancelAnimationFrame', vi.fn());
    vi.spyOn(console, 'warn').mockImplementation(() => {});
  });
  afterEach(() => {
    queue = [];
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });

  function setupEngine() {
    const fake = fakeRenderer();
    const scene = new THREE.Scene();
    const glass = box(new THREE.MeshPhysicalMaterial({ transmission: 0.9 }), 'glass');
    glass.layers.enable(3);
    // One batched case panel: its authored source is hidden only while a frame is drawn.
    const source = box(new THREE.MeshStandardMaterial(), 'source');
    const caseRoot = new THREE.Group();
    const panel = new THREE.Group();
    panel.add(source);
    caseRoot.add(panel);
    scene.add(glass, caseRoot);
    const batch = box(new THREE.MeshStandardMaterial(), 'batch');
    const anchor = { object: panel, basePosition: new THREE.Vector3() };
    const { engine } = createHeadlessStudioEngine({
      config: { qualityTier: 'high' }, renderer: fake.renderer, scene, caseRoot, gpuProfile: { ...apple, airflowMaxFps: 30 },
      controls: { update: () => false, target: new THREE.Vector3() }, isVisibleInViewport: true, isCapturing: false,
      isolatedUuid: null, isCurrentlyXray: false, caseBatches: [{ batch, sources: [source], anchor }], postProcess: null,
      postProcessDisabled: false, animateBuild: () => false, disposed: false, fitShadowCamera: vi.fn(),
    });
    const internals = engine as unknown as {
      postProcess: PostProcessPipeline | null; postProcessDisabled: boolean; config: { qualityTier: QualityTier };
      createRenderLoop(): RenderLoopController; getPostProcess(): PostProcessPipeline | null;
      restoreContext(): void; applyQualityTier(tier: QualityTier): void;
    };
    const loop = internals.createRenderLoop();
    const direct = () => fake.calls.filter((c) => c.object === scene && c.target === null);
    return { ...fake, scene, glass, source, batch, internals, loop, direct };
  }

  it('restores all scene and renderer state when the GTAO override render throws', () => {
    const { renderer } = fakeRenderer();
    const scene = new THREE.Scene();
    const camera = new THREE.PerspectiveCamera();
    const glass = box(new THREE.MeshPhysicalMaterial({ transmission: 0.9 }), 'glass');
    glass.layers.enable(3);
    const overlay = new THREE.Group();
    scene.add(glass, overlay);
    const pipeline = new PostProcessPipeline(renderer, scene, camera, 'full');
    const before = renderState(renderer, scene);
    const seen = failInGtao(renderer, scene);
    expect(() => pipeline.render(camera, { overlays: [overlay] })).toThrow('GTAO draw failed');
    expect(seen.hiddenLayers).toEqual([0]);
    expect(renderState(renderer, scene)).toEqual(before);
    expect(glass.layers.mask).toBe(1 | (1 << 3));
    expect(overlay.visible).toBe(true);
    pipeline.dispose();
  });

  it('finishes the failing frame directly, stays on the direct path and keeps producing frames', () => {
    const { renderer, scene, glass, source, batch, internals, loop, direct } = setupEngine();
    const before = renderState(renderer, scene);
    const seen = failInGtao(renderer, scene);
    loop.invalidate();
    flush(16);
    expect(seen.failures).toBe(1);
    expect(direct()).toHaveLength(1);
    // The fallback still draws the batched case, and the authored nodes come back afterwards.
    expect(direct()[0].visible).toContain(batch);
    expect(direct()[0].visible).not.toContain(source);
    expect([source.visible, source.layers.mask !== 0, batch.parent]).toEqual([true, true, null]);
    expect(glass.layers.mask).toBe(1 | (1 << 3));
    expect(renderState(renderer, scene)).toEqual(before);
    expect([internals.postProcess, internals.postProcessDisabled]).toEqual([null, true]);

    loop.invalidate();
    expect(loop.isRunning()).toBe(true);
    flush(32);
    expect(direct()).toHaveLength(2);
    expect(seen.failures).toBe(1);
  });

  it('retries only after the quality or the context changes', () => {
    const { renderer, scene, internals, loop, status } = setupEngine();
    failInGtao(renderer, scene);
    loop.invalidate();
    flush(16);
    expect(internals.getPostProcess()).toBeNull();
    Object.assign(internals, { envController: { clearEnvMapCache: vi.fn(), applyPreset: vi.fn(), updateForCamera: vi.fn() } });
    internals.restoreContext();
    expect(internals.getPostProcess()).toBeInstanceOf(PostProcessPipeline);

    status.probed.length = 0;
    status.complete = false;
    internals.config.qualityTier = 'standard';
    for (let i = 0; i < 3; i++) expect(internals.getPostProcess()).toBeNull();
    // The unsupported result is remembered instead of probing on every frame.
    expect(status.probed).toHaveLength(1);
    status.complete = true;
    Object.assign(internals, { keyLight: new THREE.DirectionalLight(), applyCaseOpacity: vi.fn(), syncEffectivePixelRatio: vi.fn() });
    internals.applyQualityTier('standard');
    expect(internals.getPostProcess()?.mode).toBe('bloom');
  });

  it('never stalls the loop when the direct render itself throws, and puts the case back', () => {
    const { renderer, source, batch, internals, loop, direct } = setupEngine();
    internals.postProcessDisabled = true;
    vi.mocked(renderer.render).mockImplementationOnce(() => { throw new Error('lost'); });
    loop.invalidate();
    expect(() => flush(16)).toThrow('lost');
    expect([source.visible, batch.parent]).toEqual([true, null]);
    expect(loop.isRunning()).toBe(false);
    loop.invalidate();
    flush(32);
    expect(direct()).toHaveLength(1);
  });

  it('puts the case back when creating the chain throws', () => {
    const { source, batch, internals, loop, direct } = setupEngine();
    (internals as { getPostProcess(): unknown }).getPostProcess = () => { throw new Error('no memory'); };
    loop.invalidate();
    expect(() => flush(16)).toThrow('no memory');
    expect([source.visible, batch.parent]).toEqual([true, null]);
    delete (internals as Partial<typeof internals>).getPostProcess;
    internals.postProcessDisabled = true;
    loop.invalidate();
    flush(32);
    expect(direct()).toHaveLength(1);
  });

  it('draws directly when half-float buffers are not renderable', () => {
    for (const change of [{ extensions: [] as string[] }, { complete: false }]) {
      const { internals, loop, direct, status, calls } = setupEngine();
      Object.assign(status, change);
      loop.invalidate();
      flush(16);
      expect(internals.postProcess).toBeNull();
      expect(direct()).toHaveLength(1);
      expect(calls).toHaveLength(1);
    }
  });
});

describe('supportsHdrPostProcess', () => {
  it('needs a half-float extension', () => {
    const { renderer, status } = fakeRenderer();
    status.extensions = [];
    expect(supportsHdrPostProcess(renderer)).toBe(false);
    expect(status.probed).toHaveLength(0);
    for (const name of ['EXT_color_buffer_float', 'EXT_color_buffer_half_float']) {
      status.extensions = [name];
      expect(supportsHdrPostProcess(renderer), name).toBe(true);
    }
  });

  it('probes the exact buffers the chain uses, frees them and keeps the bound target', () => {
    const { renderer, status } = fakeRenderer();
    const bound = new THREE.WebGLRenderTarget(4, 4);
    renderer.setRenderTarget(bound);
    const freed = vi.spyOn(THREE.WebGLRenderTarget.prototype, 'dispose');
    expect(supportsHdrPostProcess(renderer)).toBe(true);
    expect(freed).toHaveBeenCalledTimes(2);
    freed.mockRestore();
    const [work, beauty] = status.probed;
    const pipeline = new PostProcessPipeline(renderer, new THREE.Scene(), new THREE.PerspectiveCamera(), 'full');
    const describeTarget = (t: THREE.WebGLRenderTarget) =>
      [t.texture.type, t.texture.internalFormat, t.samples, !!t.depthTexture, t.depthBuffer];
    expect(describeTarget(work)).toEqual(describeTarget(pipeline.composer.renderTarget1));
    expect(describeTarget(beauty)).toEqual(describeTarget(pipeline.composer.renderTarget2));
    expect(renderer.getRenderTarget()).toBe(bound);
    status.complete = false;
    expect(supportsHdrPostProcess(renderer)).toBe(false);
    expect(renderer.getRenderTarget()).toBe(bound);
    pipeline.dispose();
  });
});

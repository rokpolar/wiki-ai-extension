import * as THREE from 'three';
import { EffectComposer } from 'three/addons/postprocessing/EffectComposer.js';
import { GTAOPass } from 'three/addons/postprocessing/GTAOPass.js';
import { OutputPass } from 'three/addons/postprocessing/OutputPass.js';
import { FullScreenQuad } from 'three/addons/postprocessing/Pass.js';
import { RenderPass } from 'three/addons/postprocessing/RenderPass.js';
import { ShaderPass } from 'three/addons/postprocessing/ShaderPass.js';
import { UnrealBloomPass } from 'three/addons/postprocessing/UnrealBloomPass.js';
import type { PostProcessMode } from '../core/gpuProfile';

/** Scene units are metres: AO is limited to seams, slots and component contacts. */
export const AO_SETTINGS = {
  radius: 0.014,
  thickness: 0.012,
  distanceExponent: 1.4,
  distanceFallOff: 1,
  scale: 1,
  samples: 12,
  /** Below 1 so fully occluded pixels keep `1 - intensity` of their light. */
  intensity: 0.46,
} as const;

export const BLOOM_SETTINGS = {
  /** Scene-linear. Anything a display can already show (<= 1) never blooms. */
  threshold: 1.15,
  softKnee: 0.9,
  /** Extra threshold for colourless light, so white rooms, cases and softboxes stay crisp. */
  neutralMargin: 1.6,
  /** Specular fireflies are clamped before the blur. */
  maxInput: 6,
  strength: 0.2,
  radius: 0.55,
} as const;

const MSAA_SAMPLES = 4;

/** Encoded beauty image: MSAA colour plus the depth that AO and overlays read. */
function createSceneTarget(renderer: THREE.WebGLRenderer): THREE.WebGLRenderTarget {
  const target = new THREE.WebGLRenderTarget(1, 1, {
    // r176 has no constant for this type; unknown names are looked up on the WebGL context.
    type: 'UNSIGNED_INT_2_10_10_10_REV' as unknown as THREE.TextureDataType,
    internalFormat: 'RGB10_A2',
    samples: Math.min(MSAA_SAMPLES, renderer.capabilities.maxSamples),
    depthTexture: new THREE.DepthTexture(1, 1, THREE.UnsignedIntType),
    colorSpace: THREE.SRGBColorSpace,
  });
  // Three r176 only applies in-material tone mapping and output encoding to targets with this flag.
  return Object.assign(target, { isXRRenderTarget: true });
}

/** Scene-linear ping-pong buffer. Only the scene needs MSAA and depth. */
const createWorkTarget = () =>
  new THREE.WebGLRenderTarget(1, 1, { type: THREE.HalfFloatType, depthBuffer: false });

function disposeTarget(target: THREE.WebGLRenderTarget): void {
  target.depthTexture?.dispose();
  target.dispose();
}

/**
 * Whether this context can render to the pipeline's buffers. WebGL2 only makes half-float colour renderable
 * through an extension, and some drivers advertise it yet reject the framebuffer, so 1x1 targets are probed too.
 */
export function supportsHdrPostProcess(renderer: THREE.WebGLRenderer): boolean {
  const { extensions } = renderer;
  if (!extensions.has('EXT_color_buffer_float') && !extensions.has('EXT_color_buffer_half_float')) return false;
  const gl = renderer.getContext();
  const previous = renderer.getRenderTarget();
  const targets = [createWorkTarget(), createSceneTarget(renderer)];
  try {
    return targets.every((target) => {
      renderer.setRenderTarget(target);
      return gl.checkFramebufferStatus(gl.FRAMEBUFFER) === gl.FRAMEBUFFER_COMPLETE;
    });
  } catch {
    return false;
  } finally {
    renderer.setRenderTarget(previous);
    targets.forEach(disposeTarget);
  }
}

/**
 * The MSAA buffer holds `sRGB(c / (1 + peak))`, not linear light. Resolving and blending linear HDR
 * would turn dark-on-bright edges jagged and thin out every contact shadow compared with the direct canvas
 * path. The curve is invertible, so the first post pass recovers scene-linear values for AO and bloom. It also
 * maps every HDR value into 0..1, which lets the 4x buffer use 10-bit colour at half the bandwidth of half-float.
 */
THREE.ShaderChunk.tonemapping_pars_fragment = THREE.ShaderChunk.tonemapping_pars_fragment.replace(
  'vec3 CustomToneMapping( vec3 color ) { return color; }',
  `vec3 CustomToneMapping( vec3 color ) {
    return color / ( 1.0 + max( color.r, max( color.g, color.b ) ) );
  }`,
);

const FULLSCREEN_VERTEX = 'varying vec2 vUv; void main() { vUv = uv; gl_Position = vec4(position.xy, 0., 1.); }';

const createHdrDecodeMaterial = () => new THREE.ShaderMaterial({
  name: 'StudioHdrDecode',
  uniforms: { tDiffuse: { value: null } },
  depthTest: false,
  depthWrite: false,
  blending: THREE.NoBlending,
  vertexShader: FULLSCREEN_VERTEX,
  fragmentShader: /* glsl */ `
    uniform sampler2D tDiffuse;
    varying vec2 vUv;
    void main() {
      vec4 texel = texture2D(tDiffuse, vUv);
      vec3 c = max(texel.rgb, 0.0);
      c = mix(pow(c * 0.9478672986 + 0.0521327014, vec3(2.4)), c * 0.0773993808, vec3(lessThanEqual(c, vec3(0.04045))));
      float peak = max(c.r, max(c.g, c.b));
      gl_FragColor = vec4(c / max(1.0 - peak, 0.02), 1.0);
    }`,
});

/** Beauty pass that writes the encoded HDR image described above. */
class EncodedScenePass extends RenderPass {
  override render(renderer: THREE.WebGLRenderer, ...rest: unknown[]): void {
    const { toneMapping } = renderer;
    renderer.toneMapping = THREE.CustomToneMapping;
    try {
      (super.render as (...args: unknown[]) => void)(renderer, ...rest);
    } finally {
      renderer.toneMapping = toneMapping;
    }
  }
}

/** Strength (0..1) of a scene-linear colour in the bloom buffer. Mirrors the high-pass shader. */
export function bloomWeight(r: number, g: number, b: number): number {
  const max = Math.max(r, g, b);
  if (max <= 0) return 0;
  const neutral = Math.min(r, g, b) / max;
  return THREE.MathUtils.smoothstep(
    max - BLOOM_SETTINGS.neutralMargin * neutral,
    BLOOM_SETTINGS.threshold,
    BLOOM_SETTINGS.threshold + BLOOM_SETTINGS.softKnee,
  );
}

/** Peak-channel key: a pure red or blue LED has almost no luminance, but it does glow. */
const HIGH_PASS_FRAGMENT = /* glsl */ `
  uniform sampler2D tDiffuse;
  uniform float luminosityThreshold;
  uniform float smoothWidth;
  varying vec2 vUv;
  void main() {
    vec3 c = min(max(texture2D(tDiffuse, vUv).rgb, 0.0), vec3(${BLOOM_SETTINGS.maxInput.toFixed(1)}));
    float peak = max(c.r, max(c.g, c.b));
    float neutral = min(c.r, min(c.g, c.b)) / max(peak, 1e-4);
    float key = peak - ${BLOOM_SETTINGS.neutralMargin.toFixed(3)} * neutral;
    gl_FragColor = vec4(c * smoothstep(luminosityThreshold, luminosityThreshold + smoothWidth, key), 0.0);
  }`;

const isAoCaster = (mesh: THREE.Mesh): boolean => {
  if (mesh.userData.excludeFromAO) return false;
  const material = Array.isArray(mesh.material) ? mesh.material[0] : mesh.material;
  if (!material) return false;
  return !material.transparent && material.depthWrite
    && !((material as THREE.MeshPhysicalMaterial).transmission > 0);
};

type PassInternals = {
  _renderPass(renderer: THREE.WebGLRenderer, material: THREE.Material, ...rest: unknown[]): void;
  _renderOverride(...args: unknown[]): void;
};
const gtaoInternals = GTAOPass.prototype as unknown as PassInternals;

/**
 * Built-in GTAO with two project needs: glass, overlays and motion blur do not occlude,
 * and a frame in which only fan rotors moved can keep the previous AO map.
 */
export class StudioAOPass extends GTAOPass {
  /** Skip the G-buffer, AO and denoise passes and only composite the last AO map. */
  reuse = false;
  private hasMap = false;
  private readonly hiddenLayers: [THREE.Object3D, number][] = [];

  constructor(scene: THREE.Scene, camera: THREE.Camera, private readonly resolutionScale = 1) {
    super(scene, camera, 1, 1);
    this.blendIntensity = AO_SETTINGS.intensity;
    this.updateGtaoMaterial(AO_SETTINGS);
    // Its first composite step copies the scene buffer: decode there and save a full-screen pass.
    this.copyMaterial.dispose();
    this.copyMaterial = createHdrDecodeMaterial();
    this.updatePdMaterial({ lumaPhi: 10, depthPhi: 2, normalPhi: 3, radius: 5, rings: 2, samples: 12 });
  }

  override setSize(width: number, height: number): void {
    this.hasMap = false;
    super.setSize(
      Math.max(1, Math.round(width * this.resolutionScale)),
      Math.max(1, Math.round(height * this.resolutionScale)),
    );
  }

  private get skipping(): boolean {
    return this.reuse && this.hasMap;
  }

  override render(...args: Parameters<GTAOPass['render']>): void {
    try {
      super.render(...args);
      this.hasMap = true;
    } finally {
      // No-op after a normal frame; puts the hidden layers back when the G-buffer pass threw.
      this._restoreVisibility();
    }
  }

  /** Layer masks rather than `visible`, so opaque children of a glass or overlay node still count. */
  protected _overrideVisibility(): void {
    if (this.skipping) return;
    this.scene.traverseVisible((object) => {
      const isMesh = (object as THREE.Mesh).isMesh;
      const isLineOrPoints = (object as THREE.Line).isLine || (object as THREE.Points).isPoints
        || (object as THREE.Sprite).isSprite;
      if (!isLineOrPoints && (!isMesh || isAoCaster(object as THREE.Mesh))) return;
      this.hiddenLayers.push([object, object.layers.mask]);
      object.layers.mask = 0;
    });
  }

  protected _restoreVisibility(): void {
    for (const [object, mask] of this.hiddenLayers) object.layers.mask = mask;
    this.hiddenLayers.length = 0;
  }

  protected _renderOverride(renderer: THREE.WebGLRenderer, ...rest: unknown[]): void {
    if (this.skipping) return;
    // The beauty pass has just updated every world matrix.
    const { matrixWorldAutoUpdate, overrideMaterial } = this.scene;
    this.scene.matrixWorldAutoUpdate = false;
    try {
      gtaoInternals._renderOverride.call(this, renderer, ...rest);
    } finally {
      this.scene.overrideMaterial = overrideMaterial;
      this.scene.matrixWorldAutoUpdate = matrixWorldAutoUpdate;
    }
  }

  protected _renderPass(renderer: THREE.WebGLRenderer, material: THREE.Material, ...rest: unknown[]): void {
    if (this.skipping && (material === this.gtaoMaterial || material === this.pdMaterial)) return;
    gtaoInternals._renderPass.call(this, renderer, material, ...rest);
  }

  override dispose(): void {
    super.dispose();
    // Not covered by the r176 implementation.
    this.depthTexture.dispose();
    this.gtaoMaterial.dispose();
    this.blendMaterial.dispose();
  }
}

export interface PostProcessFrameOptions {
  /** Display-referred roots (`toneMapped: false`): drawn on top of the graded image. */
  overlays?: readonly THREE.Object3D[];
  /** Destination; the canvas when omitted. Must be a display-space (sRGB) target. */
  target?: THREE.WebGLRenderTarget | null;
  /** Only fan rotors moved since the last frame. */
  reuseAO?: boolean;
}

/**
 * HDR viewport chain: encoded MSAA scene -> decode + GTAO (`full`) or decode -> selective bloom -> AgX + sRGB.
 * Snapshots, thumbnails and the path tracer call `renderer.render` themselves and never enter it.
 */
export class PostProcessPipeline {
  readonly composer: EffectComposer;
  readonly aoPass: StudioAOPass | null;
  readonly bloomPass: UnrealBloomPass;
  private readonly outputPass = new OutputPass();
  private readonly sceneTarget: THREE.WebGLRenderTarget;
  private readonly workTarget: THREE.WebGLRenderTarget;
  private readonly depthCopy: FullScreenQuad;
  private readonly size = new THREE.Vector2();
  private readonly savedClearColor = new THREE.Color();
  private width = 0;
  private height = 0;

  constructor(
    private readonly renderer: THREE.WebGLRenderer,
    private readonly scene: THREE.Scene,
    camera: THREE.Camera,
    readonly mode: Exclude<PostProcessMode, 'off'>,
  ) {
    this.workTarget = createWorkTarget();
    this.sceneTarget = createSceneTarget(renderer);

    this.composer = new EffectComposer(renderer, this.workTarget);
    this.composer.renderTarget2.dispose();
    this.composer.renderTarget2 = this.sceneTarget;
    this.composer.setPixelRatio(1);

    this.composer.addPass(new EncodedScenePass(scene as THREE.Scene, camera));
    this.aoPass = mode === 'full'
      ? new StudioAOPass(scene as THREE.Scene, camera, renderer.getPixelRatio() >= 1.5 ? 0.5 : 1)
      : null;
    this.composer.addPass(this.aoPass ?? new ShaderPass(createHdrDecodeMaterial()));

    this.bloomPass = new UnrealBloomPass(
      new THREE.Vector2(1, 1), BLOOM_SETTINGS.strength, BLOOM_SETTINGS.radius, BLOOM_SETTINGS.threshold,
    );
    this.bloomPass.materialHighPassFilter.fragmentShader = HIGH_PASS_FRAGMENT;
    this.bloomPass.materialHighPassFilter.uniforms.smoothWidth.value = BLOOM_SETTINGS.softKnee;
    // A half-size blur chain is indistinguishable on dense displays and in the lighter tier.
    if (mode === 'bloom' || renderer.getPixelRatio() >= 1.5) {
      const { bloomPass } = this;
      bloomPass.setSize = (w, h) =>
        UnrealBloomPass.prototype.setSize.call(bloomPass, Math.max(32, w / 2), Math.max(32, h / 2));
    }
    this.composer.addPass(this.bloomPass);
    this.composer.addPass(this.outputPass);

    this.depthCopy = new FullScreenQuad(new THREE.ShaderMaterial({
      uniforms: { depthBuffer: { value: this.sceneTarget.depthTexture } },
      colorWrite: false,
      depthFunc: THREE.AlwaysDepth,
      toneMapped: false,
      vertexShader: 'void main() { gl_Position = vec4(position.xy, 0., 1.); }',
      fragmentShader: `
        uniform highp sampler2D depthBuffer;
        void main() {
          gl_FragColor = vec4(0.);
          gl_FragDepth = texelFetch(depthBuffer, ivec2(gl_FragCoord.xy), 0).r;
        }`,
    }));
  }

  /** Follows canvas size and DPR on its own, so no resize hook can be missed. */
  private syncSize(): void {
    const { x, y } = this.renderer.getDrawingBufferSize(this.size);
    if (x === this.width && y === this.height) return;
    this.width = x;
    this.height = y;
    this.composer.setSize(x, y);
  }

  render(camera: THREE.Camera, { overlays = [], target = null, reuseAO = false }: PostProcessFrameOptions = {}): void {
    const { renderer, composer } = this;
    this.syncSize();
    // Exactly one pass swaps before the output: the MSAA target is drawn and resolved once per frame.
    composer.readBuffer = this.sceneTarget;
    composer.writeBuffer = this.workTarget;
    if (this.aoPass) this.aoPass.reuse = reuseAO;

    const shown = overlays.filter((root) => root.visible);
    const { autoReset } = renderer.info;
    const { autoClear, toneMapping, shadowMap } = renderer;
    const { enabled: shadowEnabled, autoUpdate: shadowAutoUpdate } = shadowMap;
    const { overrideMaterial } = this.scene;
    const clearColor = renderer.getClearColor(this.savedClearColor);
    const clearAlpha = renderer.getClearAlpha();
    const renderTarget = renderer.getRenderTarget();
    renderer.info.autoReset = false;
    renderer.info.reset();
    for (const root of shown) root.visible = false;
    try {
      composer.renderToScreen = !target;
      this.outputPass.enabled = !target;
      composer.render(0);
      if (target) {
        // The composer only updates this flag on enabled passes, so it still says "canvas" after a normal frame.
        this.outputPass.renderToScreen = false;
        this.outputPass.render(renderer, target, composer.readBuffer, 0, false);
      }
      for (const root of shown) root.visible = true;
      // A target with a depth texture (the airflow cache) needs the scene depth even without overlays.
      if (shown.length > 0 || target?.depthTexture) {
        renderer.setRenderTarget(target);
        renderer.autoClear = false;
        this.depthCopy.render(renderer);
        for (const root of shown) renderer.render(root as THREE.Scene, camera);
      }
    } finally {
      for (const root of shown) root.visible = true;
      // three restores its own state only on success: after an exception the direct path must start clean.
      this.scene.overrideMaterial = overrideMaterial;
      renderer.autoClear = autoClear;
      renderer.toneMapping = toneMapping;
      shadowMap.enabled = shadowEnabled;
      shadowMap.autoUpdate = shadowAutoUpdate;
      renderer.setClearColor(clearColor, clearAlpha);
      renderer.info.autoReset = autoReset;
      renderer.setRenderTarget(renderTarget);
    }
  }

  dispose(): void {
    for (const pass of this.composer.passes) pass.dispose();
    // Not covered by the r176 implementation.
    this.bloomPass.materialHighPassFilter.dispose();
    this.composer.dispose();
    disposeTarget(this.sceneTarget);
    disposeTarget(this.workTarget);
    this.depthCopy.material.dispose();
    this.depthCopy.dispose();
  }
}

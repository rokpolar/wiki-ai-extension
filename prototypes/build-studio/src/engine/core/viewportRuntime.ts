import * as THREE from 'three';
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';
import { KTX2Loader } from 'three/examples/jsm/loaders/KTX2Loader.js';
import { MeshoptDecoder } from 'three/examples/jsm/libs/meshopt_decoder.module.js';
import { assetUrl } from './assetUrl';
import {
  createAnodizedAluminumGrain,
  createPerforatedMeshTextures,
  type AluminumGrainSet,
  type PerforatedMeshTextureSet,
  type PerforatedVariant,
} from '../rendering/pbrTextures';

export interface ViewportRuntimeOptions {
  container: HTMLElement;
  alpha: boolean;
  exposure: number;
  shadowMapEnabled: boolean;
  shadowMapType: THREE.ShadowMapType;
  /** When false, shadows render only on demand (`shadowMap.needsUpdate`). Defaults to three's default (true). */
  shadowAutoUpdate?: boolean;
  /** Caps `devicePixelRatio`; when omitted the renderer keeps its default pixel ratio. */
  pixelRatioCap?: number;
  minWidth?: number;
  minHeight?: number;
  maxAnisotropyCap: number;
  compileEquirectangularShader?: boolean;
}

/**
 * Shared Three.js core for StudioEngine and EmbedEngine: AgX/sRGB WebGL renderer, scene, PMREM generator,
 * KTX2 + Meshopt GLTF loaders and the procedural PBR texture sets those engines share across materials.
 */
export class ViewportRuntime {
  readonly renderer: THREE.WebGLRenderer;
  readonly scene: THREE.Scene;
  readonly pmremGenerator: THREE.PMREMGenerator;
  readonly ktx2Loader: KTX2Loader;
  readonly gltfLoader: GLTFLoader;
  readonly aluGrain: AluminumGrainSet;
  readonly sharedTextures: Set<THREE.Texture>;
  private readonly container: HTMLElement;
  private readonly maxAnisotropyCap: number;
  private readonly perfTextureCache = new Map<PerforatedVariant, PerforatedMeshTextureSet>();

  constructor(options: ViewportRuntimeOptions) {
    this.container = options.container;
    this.maxAnisotropyCap = options.maxAnisotropyCap;

    const renderer = new THREE.WebGLRenderer({
      antialias: true,
      alpha: options.alpha,
      powerPreference: 'high-performance',
    });
    if (options.pixelRatioCap !== undefined) {
      renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, options.pixelRatioCap));
    }
    renderer.setSize(
      Math.max(this.container.clientWidth, options.minWidth ?? 1),
      Math.max(this.container.clientHeight, options.minHeight ?? 1),
      false,
    );
    renderer.outputColorSpace = THREE.SRGBColorSpace;
    renderer.toneMapping = THREE.AgXToneMapping;
    renderer.toneMappingExposure = options.exposure;
    renderer.shadowMap.enabled = options.shadowMapEnabled;
    renderer.shadowMap.type = options.shadowMapType;
    if (options.shadowAutoUpdate !== undefined) {
      renderer.shadowMap.autoUpdate = options.shadowAutoUpdate;
      renderer.shadowMap.needsUpdate = true;
    }
    renderer.domElement.style.display = 'block';
    renderer.domElement.style.width = '100%';
    renderer.domElement.style.height = '100%';
    this.container.appendChild(renderer.domElement);
    this.renderer = renderer;

    this.scene = new THREE.Scene();

    this.pmremGenerator = new THREE.PMREMGenerator(renderer);
    if (options.compileEquirectangularShader) this.pmremGenerator.compileEquirectangularShader();

    this.aluGrain = createAnodizedAluminumGrain(this.maxAnisotropy());
    this.sharedTextures = new Set<THREE.Texture>([this.aluGrain.roughnessMap, this.aluGrain.bumpMap]);

    this.ktx2Loader = new KTX2Loader();
    this.ktx2Loader.setTranscoderPath(assetUrl('/basis/'));
    this.ktx2Loader.detectSupport(renderer);

    this.gltfLoader = new GLTFLoader();
    this.gltfLoader.setMeshoptDecoder(MeshoptDecoder);
    this.gltfLoader.setKTX2Loader(this.ktx2Loader);
  }

  private maxAnisotropy(): number {
    return Math.min(this.renderer.capabilities.getMaxAnisotropy(), this.maxAnisotropyCap);
  }

  /** Cached perforated-mesh texture set; its textures are registered in `sharedTextures`. */
  getPerforatedTextures(variant: PerforatedVariant, maxAniso = this.maxAnisotropy()): PerforatedMeshTextureSet {
    let set = this.perfTextureCache.get(variant);
    if (!set) {
      set = createPerforatedMeshTextures(variant, maxAniso);
      this.perfTextureCache.set(variant, set);
      this.sharedTextures.add(set.alphaMap);
      this.sharedTextures.add(set.normalMap);
      this.sharedTextures.add(set.roughnessMap);
    }
    return set;
  }

  resize(width: number, height: number): void {
    this.renderer.setSize(width, height, false);
  }

  disposeCoreResources(options: { removeCanvas?: boolean } = {}): void {
    this.pmremGenerator.dispose();
    this.ktx2Loader.dispose();
    this.aluGrain.roughnessMap.dispose();
    this.aluGrain.bumpMap.dispose();
    for (const set of this.perfTextureCache.values()) set.dispose();
    this.perfTextureCache.clear();
    this.sharedTextures.clear();
    this.renderer.dispose();
    this.renderer.forceContextLoss();
    if (options.removeCanvas && this.renderer.domElement.parentElement === this.container) {
      this.container.removeChild(this.renderer.domElement);
    }
  }
}

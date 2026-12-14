import * as THREE from 'three';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';
import { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';
import { KTX2Loader } from 'three/examples/jsm/loaders/KTX2Loader.js';
import { MeshoptDecoder } from 'three/examples/jsm/libs/meshopt_decoder.module.js';
import { assetUrl } from './assetUrl';
import { disposeMaterialTextures, disposeObject3D } from './disposeThree';
import {
  createAnodizedAluminumGrain,
  createPerforatedMeshTextures,
  type AluminumGrainSet,
  type PerforatedMeshTextureSet,
} from './pbrTextures';
import { STUDIO_PRESETS } from './presets';
import { buildStudioEnvMap, createContactShadowTexture } from './studioEnvironment';
import type { CaseFinishSpec, CaseFixedPartSpec } from './types';

export type EmbedTheme = 'dark' | 'light';

export interface EmbedLoadSpec {
  kind: 'case' | 'part';
  id: string;
  glbUrl: string;
  radiatorGlbUrl?: string | null;
  finishes?: CaseFinishSpec[];
  fixedParts?: CaseFixedPartSpec[];
  initialFinishId?: string | null;
}

export interface EmbedEngineCallbacks {
  onProgress?: (ratio: number) => void;
  onAutoRotateChange?: (enabled: boolean) => void;
}

type CaseMatRole = 'alu' | 'carbon' | 'rail' | 'frost' | 'glass' | 'fixed' | 'other';

interface CaseMatEntry {
  material: THREE.MeshStandardMaterial | THREE.MeshPhysicalMaterial;
  role: CaseMatRole;
  perf: boolean;
}

function isNearBlack(color: THREE.Color): boolean {
  return color.r < 0.008 && color.g < 0.009 && color.b < 0.011;
}

/**
 * Lightweight 3D turntable engine for SFFWiki article embeds.
 * Shares AgX tone mapping, softbox PMREM lighting, Material Normalizer,
 * and case finish / fixed-part rules with StudioEngine without pulling in
 * the full build studio, airflow, or path-tracer bundles.
 */
export class EmbedEngine {
  private readonly container: HTMLElement;
  private readonly renderer: THREE.WebGLRenderer;
  private readonly scene: THREE.Scene;
  private readonly camera: THREE.PerspectiveCamera;
  private readonly controls: OrbitControls;
  private readonly pmrem: THREE.PMREMGenerator;
  private readonly ktx2Loader: KTX2Loader;
  private readonly gltfLoader: GLTFLoader;
  private readonly aluGrain: AluminumGrainSet;
  private readonly perfTex: PerforatedMeshTextureSet;
  private readonly sharedTextures = new Set<THREE.Texture>();
  private readonly contactShadow: THREE.Mesh;
  private readonly rootGroup: THREE.Group;
  private readonly resizeObserver: ResizeObserver;
  private readonly callbacks: EmbedEngineCallbacks;

  private envTarget: THREE.WebGLRenderTarget | null = null;
  private keyLight: THREE.DirectionalLight;
  private rimLight: THREE.DirectionalLight;
  private hemiLight: THREE.HemisphereLight;
  private caseMaterials: CaseMatEntry[] = [];
  private defaultCameraPos = new THREE.Vector3(0.42, 0.28, 0.48);
  private defaultTarget = new THREE.Vector3(0, 0.14, 0);

  private rafId: number | null = null;
  private paused = false;
  private disposed = false;
  private autoRotate = true;
  private lastTickMs = 0;
  private assetLoadVersion = 0;

  constructor(
    container: HTMLElement,
    options: { theme?: EmbedTheme; autoRotate?: boolean } = {},
    callbacks: EmbedEngineCallbacks = {}
  ) {
    this.container = container;
    this.callbacks = callbacks;
    this.autoRotate = options.autoRotate ?? true;

    const width = Math.max(container.clientWidth, 300);
    const height = Math.max(container.clientHeight, 240);

    this.renderer = new THREE.WebGLRenderer({
      antialias: true,
      alpha: false,
      powerPreference: 'high-performance',
    });
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    this.renderer.setSize(width, height, false);
    this.renderer.outputColorSpace = THREE.SRGBColorSpace;
    this.renderer.toneMapping = THREE.AgXToneMapping;
    this.renderer.toneMappingExposure = 1.05;
    this.renderer.shadowMap.enabled = true;
    this.renderer.shadowMap.type = THREE.PCFSoftShadowMap;
    this.renderer.domElement.style.width = '100%';
    this.renderer.domElement.style.height = '100%';
    this.renderer.domElement.style.display = 'block';
    container.appendChild(this.renderer.domElement);

    this.scene = new THREE.Scene();

    this.camera = new THREE.PerspectiveCamera(34, width / height, 0.01, 20);
    this.camera.position.copy(this.defaultCameraPos);

    this.controls = new OrbitControls(this.camera, this.renderer.domElement);
    this.controls.enableDamping = true;
    this.controls.dampingFactor = 0.07;
    this.controls.enablePan = false;
    this.controls.minDistance = 0.16;
    this.controls.maxDistance = 1.8;
    this.controls.maxPolarAngle = Math.PI * 0.495;
    this.controls.autoRotate = this.autoRotate;
    this.controls.autoRotateSpeed = 1.45;
    this.controls.target.copy(this.defaultTarget);
    this.controls.addEventListener('start', () => {
      if (this.autoRotate) {
        this.setAutoRotate(false);
      }
    });

    this.pmrem = new THREE.PMREMGenerator(this.renderer);
    this.pmrem.compileEquirectangularShader();

    this.hemiLight = new THREE.HemisphereLight('#ffffff', '#1b202b', 0.45);
    this.scene.add(this.hemiLight);

    this.keyLight = new THREE.DirectionalLight('#fff8ee', 2.2);
    this.keyLight.position.set(1.2, 1.8, 1.3);
    this.keyLight.castShadow = true;
    this.keyLight.shadow.mapSize.set(1024, 1024);
    this.keyLight.shadow.camera.near = 0.2;
    this.keyLight.shadow.camera.far = 6;
    this.keyLight.shadow.camera.left = -0.5;
    this.keyLight.shadow.camera.right = 0.5;
    this.keyLight.shadow.camera.top = 0.5;
    this.keyLight.shadow.camera.bottom = -0.5;
    this.keyLight.shadow.bias = -0.0004;
    this.scene.add(this.keyLight);

    this.rimLight = new THREE.DirectionalLight('#c8dcff', 0.9);
    this.rimLight.position.set(-1.3, 1.1, -1.2);
    this.scene.add(this.rimLight);

    const shadowTex = createContactShadowTexture();
    const shadowGeo = new THREE.PlaneGeometry(0.65, 0.65);
    const shadowMat = new THREE.MeshBasicMaterial({
      map: shadowTex,
      transparent: true,
      depthWrite: false,
      opacity: 0.72,
    });
    this.contactShadow = new THREE.Mesh(shadowGeo, shadowMat);
    this.contactShadow.rotation.x = -Math.PI / 2;
    this.contactShadow.position.y = 0.0005;
    this.scene.add(this.contactShadow);

    this.rootGroup = new THREE.Group();
    this.scene.add(this.rootGroup);

    const maxAniso = Math.min(this.renderer.capabilities.getMaxAnisotropy(), 8);
    this.aluGrain = createAnodizedAluminumGrain(maxAniso);
    this.perfTex = createPerforatedMeshTextures('fine-hex', maxAniso);
    this.sharedTextures.add(this.aluGrain.roughnessMap);
    this.sharedTextures.add(this.aluGrain.bumpMap);
    this.sharedTextures.add(this.perfTex.alphaMap);
    this.sharedTextures.add(this.perfTex.normalMap);
    this.sharedTextures.add(this.perfTex.roughnessMap);

    this.ktx2Loader = new KTX2Loader();
    this.ktx2Loader.setTranscoderPath(assetUrl('/basis/'));
    this.ktx2Loader.detectSupport(this.renderer);

    this.gltfLoader = new GLTFLoader();
    this.gltfLoader.setMeshoptDecoder(MeshoptDecoder);
    this.gltfLoader.setKTX2Loader(this.ktx2Loader);

    this.setTheme(options.theme ?? 'dark');

    this.resizeObserver = new ResizeObserver(() => this.handleResize());
    this.resizeObserver.observe(container);

    this.startLoop();
  }

  public setTheme(theme: EmbedTheme): void {
    const preset =
      theme === 'light' ? STUDIO_PRESETS['white-studio'] : STUDIO_PRESETS['black-studio'];
    this.scene.background = new THREE.Color(theme === 'light' ? '#eef1f6' : '#0f131a');
    this.hemiLight.color.set(preset.hemiSky);
    this.hemiLight.groundColor.set(preset.hemiGround);
    this.hemiLight.intensity = theme === 'light' ? 0.65 : 0.42;
    this.keyLight.intensity = theme === 'light' ? 2.1 : 2.35;
    this.rimLight.intensity = theme === 'light' ? 0.7 : 0.95;
    (this.contactShadow.material as THREE.MeshBasicMaterial).opacity =
      theme === 'light' ? 0.42 : 0.75;

    const prev = this.envTarget;
    this.envTarget = buildStudioEnvMap(this.pmrem, preset, theme === 'light' ? 5600 : 5400);
    this.scene.environment = this.envTarget.texture;
    if (prev) prev.dispose();
  }

  public setAutoRotate(enabled: boolean): void {
    this.autoRotate = enabled;
    this.controls.autoRotate = enabled;
    this.callbacks.onAutoRotateChange?.(enabled);
  }

  public setPaused(paused: boolean): void {
    if (this.paused === paused) return;
    this.paused = paused;
    if (paused) {
      if (this.rafId !== null) {
        cancelAnimationFrame(this.rafId);
        this.rafId = null;
      }
    } else if (!this.disposed) {
      this.lastTickMs = performance.now();
      this.startLoop();
    }
  }

  public resetCamera(): void {
    this.camera.position.copy(this.defaultCameraPos);
    this.controls.target.copy(this.defaultTarget);
    this.controls.update();
    if (!this.paused) {
      this.renderer.render(this.scene, this.camera);
    }
  }

  public async loadAsset(spec: EmbedLoadSpec): Promise<void> {
    const loadVersion = ++this.assetLoadVersion;
    this.clearCurrentModel();

    const mainScene = await this.loadGlb(spec.glbUrl, (p) => {
      if (loadVersion === this.assetLoadVersion) {
        this.callbacks.onProgress?.(spec.radiatorGlbUrl ? p * 0.65 : p);
      }
    });
    if (this.disposed || loadVersion !== this.assetLoadVersion) {
      disposeObject3D(mainScene, this.sharedTextures);
      return;
    }

    const containerGroup = new THREE.Group();
    containerGroup.add(mainScene);

    if (spec.radiatorGlbUrl) {
      const radScene = await this.loadGlb(spec.radiatorGlbUrl, (p) => {
        if (loadVersion === this.assetLoadVersion) {
          this.callbacks.onProgress?.(0.65 + p * 0.35);
        }
      });
      if (this.disposed || loadVersion !== this.assetLoadVersion) {
        disposeObject3D(mainScene, this.sharedTextures);
        disposeObject3D(radScene, this.sharedTextures);
        return;
      }
      // Place radiator cleanly beside the waterblock for full AIO inspection
      const mainBox = new THREE.Box3().setFromObject(mainScene);
      const radBox = new THREE.Box3().setFromObject(radScene);
      const mainSize = mainBox.getSize(new THREE.Vector3());
      const radSize = radBox.getSize(new THREE.Vector3());
      const mainCenter = mainBox.getCenter(new THREE.Vector3());
      const radCenter = radBox.getCenter(new THREE.Vector3());
      mainScene.position.set(-mainCenter.x - radSize.x * 0.55 - 0.02, -mainBox.min.y, -mainCenter.z);
      radScene.position.set(-radCenter.x + mainSize.x * 0.55 + 0.02, -radBox.min.y, -radCenter.z);
      containerGroup.add(radScene);
    }

    if (spec.kind === 'case') {
      this.prepareCaseMaterials(containerGroup, spec.id, spec.fixedParts ?? []);
      const initialFinish =
        spec.finishes?.find((f) => f.id === spec.initialFinishId) ?? spec.finishes?.[0] ?? null;
      if (initialFinish) {
        this.applyCaseFinish(initialFinish);
      }
    } else {
      this.preparePartMaterials(containerGroup);
    }

    // Normalize scale & anchor to Y = 0 so every part/case frames consistently
    containerGroup.updateMatrixWorld(true);
    const rawBox = new THREE.Box3().setFromObject(containerGroup);
    const rawSize = rawBox.getSize(new THREE.Vector3());
    const maxDim = Math.max(rawSize.x, rawSize.y, rawSize.z, 0.001);
    const targetSpan = spec.kind === 'case' ? 0.36 : 0.3;
    const scale = targetSpan / maxDim;

    containerGroup.scale.setScalar(scale);
    containerGroup.updateMatrixWorld(true);

    const scaledBox = new THREE.Box3().setFromObject(containerGroup);
    const scaledCenter = scaledBox.getCenter(new THREE.Vector3());
    containerGroup.position.x -= scaledCenter.x;
    containerGroup.position.z -= scaledCenter.z;
    containerGroup.position.y -= scaledBox.min.y;

    this.rootGroup.add(containerGroup);

    const finalBox = new THREE.Box3().setFromObject(this.rootGroup);
    const finalSize = finalBox.getSize(new THREE.Vector3());
    const finalCenter = finalBox.getCenter(new THREE.Vector3());

    // Fit contact shadow to footprint
    const footprint = Math.max(finalSize.x, finalSize.z, 0.14) * 1.9;
    this.contactShadow.scale.set(footprint / 0.65, footprint / 0.65, 1);

    // Frame camera cleanly at 3/4 hero angle
    const sphere = new THREE.Sphere();
    finalBox.getBoundingSphere(sphere);
    const fovRad = THREE.MathUtils.degToRad(this.camera.fov);
    const dist = Math.max(0.32, (sphere.radius / Math.sin(fovRad / 2)) * 1.18);

    this.defaultTarget.copy(finalCenter);
    this.defaultCameraPos.set(
      finalCenter.x + dist * 0.68,
      finalCenter.y + dist * 0.34,
      finalCenter.z + dist * 0.72
    );
    this.controls.minDistance = Math.max(0.14, sphere.radius * 1.25);
    this.controls.maxDistance = Math.max(1.2, dist * 2.8);
    this.resetCamera();
    this.callbacks.onProgress?.(1);
  }

  public applyCaseFinish(finish: CaseFinishSpec): void {
    for (const entry of this.caseMaterials) {
      if (entry.role === 'fixed' || entry.role === 'glass') continue;
      if (entry.role === 'alu' || entry.role === 'frost') {
        entry.material.color.set(finish.albedoHex);
        entry.material.metalness = finish.metalness;
        entry.material.roughness = finish.roughness;
      } else if (entry.role === 'carbon') {
        entry.material.color.set(finish.secondaryHex);
        entry.material.metalness = entry.perf
          ? Math.min(finish.metalness, 0.7)
          : finish.metalness;
        entry.material.roughness = finish.roughness;
      } else if (entry.role === 'rail') {
        entry.material.color.set(finish.railHex);
      }
      entry.material.needsUpdate = true;
    }
    if (!this.paused) {
      this.renderer.render(this.scene, this.camera);
    }
  }

  private loadGlb(url: string, onProgress?: (ratio: number) => void): Promise<THREE.Group> {
    const resolved = assetUrl(url);
    return new Promise((resolve, reject) => {
      this.gltfLoader.load(
        resolved,
        (gltf) => resolve(gltf.scene),
        (evt) => {
          if (evt.lengthComputable && evt.total > 0) {
            onProgress?.(Math.min(1, evt.loaded / evt.total));
          }
        },
        (err) => reject(err)
      );
    });
  }

  private prepareCaseMaterials(
    root: THREE.Object3D,
    caseId: string,
    fixedParts: CaseFixedPartSpec[]
  ): void {
    this.caseMaterials = [];
    const isT1 = caseId === 'formd-t1';
    const matchFixedPart = (matName: string) => {
      if (matName.startsWith('SFF_Case_Fixed_')) {
        return { hex: null as string | null };
      }
      for (const fp of fixedParts) {
        if (fp.materialMatch?.some((m) => matName === m || matName.startsWith(m))) {
          return { hex: fp.hex };
        }
      }
      return null;
    };

    const replacedOriginals = new Map<THREE.Material, boolean>();
    root.traverse((obj) => {
      if (!(obj instanceof THREE.Mesh)) return;
      obj.castShadow = true;
      obj.receiveShadow = true;

      const mats = Array.isArray(obj.material) ? obj.material : [obj.material];
      const nextMats = mats.map((src) => {
        if (!(src instanceof THREE.Material)) return src;
        const name = src.name || '';
        const lower = name.toLowerCase();
        const isPerf =
          name.startsWith('T1 Perf') ||
          name === 'SFF_Perf_Mesh' ||
          name.startsWith('SFF_Case_Fixed_Mesh');
        const fixedMatch = matchFixedPart(name);
        const role: CaseMatRole =
          lower.includes('glass') || name === 'SFF_Glass_Smoke'
            ? 'glass'
            : fixedMatch
              ? 'fixed'
              : name === 'SFF_Case_Primary'
                ? 'alu'
                : name === 'SFF_Case_Secondary'
                  ? 'carbon'
                  : isPerf
                    ? name.includes('Top')
                      ? 'frost'
                      : 'carbon'
                    : name.includes('6061')
                      ? 'alu'
                      : name.includes('Satin graphite')
                        ? 'rail'
                        : name.startsWith('Frost')
                          ? 'frost'
                          : isT1 && name === 'Carbon'
                            ? 'carbon'
                            : 'other';

        if (role === 'glass') {
          const glass = new THREE.MeshPhysicalMaterial({
            name,
            color: new THREE.Color('#8da2b3'),
            metalness: 0,
            roughness: 0.05,
            ior: 1.5,
            transparent: true,
            opacity: 0.16,
            envMapIntensity: 1.3,
            depthWrite: false,
          });
          this.caseMaterials.push({ material: glass, role, perf: false });
          if (!replacedOriginals.has(src)) replacedOriginals.set(src, true);
          return glass;
        }

        const std =
          src instanceof THREE.MeshStandardMaterial
            ? src.clone()
            : new THREE.MeshStandardMaterial({ name, color: '#2a2f38', roughness: 0.35 });
        // Cloned material shares source textures; non-standard replacement discards source textures
        replacedOriginals.set(src, !(src instanceof THREE.MeshStandardMaterial));
        std.fog = false;
        std.envMapIntensity = 1.18;

        if (isPerf) {
          std.alphaMap = this.perfTex.alphaMap;
          std.normalMap = this.perfTex.normalMap;
          std.normalScale = new THREE.Vector2(0.55, 0.55);
          std.alphaTest = 0.45;
          std.side = THREE.DoubleSide;
        } else if (role === 'alu' || role === 'frost' || role === 'carbon') {
          if (!std.roughnessMap && !std.bumpMap) {
            std.roughnessMap = this.aluGrain.roughnessMap;
            std.bumpMap = this.aluGrain.bumpMap;
            std.bumpScale = 0.00024;
          }
        }

        if (role === 'fixed') {
          if (fixedMatch?.hex) {
            std.color.set(fixedMatch.hex);
          } else if (isNearBlack(std.color)) {
            std.color.set('#181b20');
          }
          std.metalness = Math.min(std.metalness || 0.65, 0.72);
          std.roughness = THREE.MathUtils.clamp(std.roughness || 0.36, 0.28, 0.48);
        } else if (!std.map && isNearBlack(std.color)) {
          std.color.set('#16181d');
        }

        this.caseMaterials.push({ material: std, role, perf: isPerf });
        return std;
      });
      obj.material = Array.isArray(obj.material) ? nextMats : nextMats[0];
    });
    for (const [origMat, disposeTex] of replacedOriginals) {
      if (disposeTex) {
        disposeMaterialTextures(origMat, this.sharedTextures);
      }
      origMat.dispose();
    }
  }

  private preparePartMaterials(root: THREE.Object3D): void {
    root.traverse((obj) => {
      if (!(obj instanceof THREE.Mesh)) return;
      obj.castShadow = true;
      obj.receiveShadow = true;

      const mats = Array.isArray(obj.material) ? obj.material : [obj.material];
      for (const m of mats) {
        if (!(m instanceof THREE.MeshStandardMaterial)) continue;
        m.fog = false;
        m.envMapIntensity = 1.18;

        const matName = m.name || '';
        const emissiveLit = !isNearBlack(m.emissive) && m.emissiveIntensity > 0;
        if (!emissiveLit && !m.map && isNearBlack(m.color)) {
          m.color.set('#16181d');
        }
        if (
          (matName.startsWith('SFF_Alu_Anodized_') || matName.startsWith('SFF_Heatsink_Fin_')) &&
          !m.roughnessMap &&
          !m.bumpMap
        ) {
          m.roughnessMap = this.aluGrain.roughnessMap;
          m.bumpMap = this.aluGrain.bumpMap;
          m.bumpScale = 0.00024;
          m.roughness = THREE.MathUtils.clamp(m.roughness, 0.2, 0.42);
        } else if (matName.startsWith('SFF_Plastic_Matte_')) {
          m.metalness = Math.min(m.metalness, 0.08);
          m.roughness = THREE.MathUtils.clamp(m.roughness, 0.45, 0.72);
        }
      }
    });
  }

  private clearCurrentModel(): void {
    this.caseMaterials = [];
    while (this.rootGroup.children.length > 0) {
      const child = this.rootGroup.children[0];
      this.rootGroup.remove(child);
      disposeObject3D(child, this.sharedTextures);
    }
  }

  private handleResize(): void {
    if (this.disposed) return;
    const width = Math.max(this.container.clientWidth, 1);
    const height = Math.max(this.container.clientHeight, 1);
    this.camera.aspect = width / height;
    this.camera.updateProjectionMatrix();
    this.renderer.setSize(width, height, false);
    if (!this.paused) {
      this.renderer.render(this.scene, this.camera);
    }
  }

  private startLoop(): void {
    if (this.rafId !== null || this.paused || this.disposed) return;
    this.lastTickMs = performance.now();
    const tick = (now: number) => {
      if (this.paused || this.disposed) {
        this.rafId = null;
        return;
      }
      this.rafId = requestAnimationFrame(tick);
      // Cap frame rate subtly on idle spins while staying silky smooth at 60fps
      if (now - this.lastTickMs < 14) return;
      this.lastTickMs = now;
      this.controls.update();
      this.renderer.render(this.scene, this.camera);
    };
    this.rafId = requestAnimationFrame(tick);
  }

  public dispose(): void {
    this.disposed = true;
    this.assetLoadVersion++;
    this.setPaused(true);
    this.resizeObserver.disconnect();
    this.clearCurrentModel();
    this.controls.dispose();
    this.envTarget?.dispose();
    this.pmrem.dispose();
    this.ktx2Loader.dispose();
    this.aluGrain.roughnessMap.dispose();
    this.aluGrain.bumpMap.dispose();
    this.perfTex.alphaMap.dispose();
    this.perfTex.normalMap.dispose();
    this.perfTex.roughnessMap.dispose();
    this.sharedTextures.clear();
    this.contactShadow.geometry.dispose();
    (this.contactShadow.material as THREE.MeshBasicMaterial).map?.dispose();
    (this.contactShadow.material as THREE.MeshBasicMaterial).dispose();
    this.keyLight.shadow.dispose();
    this.renderer.dispose();
    this.renderer.forceContextLoss();
    if (this.renderer.domElement.parentElement === this.container) {
      this.container.removeChild(this.renderer.domElement);
    }
  }
}

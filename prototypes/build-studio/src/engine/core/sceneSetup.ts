import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import type { GLTFLoader } from 'three/examples/jsm/loaders/GLTFLoader.js';
import type { KTX2Loader } from 'three/examples/jsm/loaders/KTX2Loader.js';
import { detectGpuOsProfile, type GpuOsProfile } from './gpuProfile';
import type { AluminumGrainSet } from '../rendering/pbrTextures';
import { focalLengthToVerticalFovDeg } from '../domain/presets';
import { createContactShadowTexture } from '../rendering/studioEnvironment';
import type { StudioConfig } from '../domain/types';
import { ViewportRuntime } from './viewportRuntime';

/** GPU / scene resources owned by the primary engine and shared with its compare peers. */
export interface StudioSceneResources {
  renderer: THREE.WebGLRenderer;
  gpuProfile: GpuOsProfile;
  aluGrain: AluminumGrainSet;
  sharedEngineTextures: Set<THREE.Texture>;
  ktx2Loader: KTX2Loader;
  gltfLoader: GLTFLoader;
  pmremGenerator: THREE.PMREMGenerator;
  scene: THREE.Scene;
  backdropMat: THREE.MeshBasicMaterial;
  backdropDome: THREE.Mesh;
  camera: THREE.PerspectiveCamera;
  controls: OrbitControls;
  hemiLight: THREE.HemisphereLight;
  keyLight: THREE.DirectionalLight;
  fillLight: THREE.DirectionalLight;
  rimLight: THREE.DirectionalLight;
  runtime?: ViewportRuntime;
}

/**
 * Creates the renderer (appended to `container`), loaders, scene, backdrop dome, camera, orbit controls and the
 * studio light rig. When `autoQualityTier` is set, `config.qualityTier` is replaced by the GPU recommendation.
 */
export function createStudioScene(
  container: HTMLElement,
  config: StudioConfig,
  autoQualityTier: boolean,
): StudioSceneResources {
  // Shared WebGL/KTX2/Meshopt/PMREM core (PCFShadowMap enables shadow.radius softness; AgX matches Blender)
  const runtime = new ViewportRuntime({
    container,
    alpha: true,
    exposure: config.exposure,
    shadowMapEnabled: config.qualityTier !== 'mobile',
    shadowMapType: THREE.PCFShadowMap,
    shadowAutoUpdate: false,
    maxAnisotropyCap: 16,
  });
  const { renderer, scene, pmremGenerator, ktx2Loader, gltfLoader, aluGrain } = runtime;
  const sharedEngineTextures = runtime.sharedTextures;

  const gpuProfile = detectGpuOsProfile(renderer.getContext());
  if (autoQualityTier) {
    config.qualityTier = gpuProfile.recommendedQualityTier;
  }

  // Tone-mapped seamless cyclorama backdrop dome
  const backdropMat = new THREE.MeshBasicMaterial({
    side: THREE.BackSide,
    depthWrite: false,
    fog: false,
    toneMapped: true,
  });
  const backdropDome = new THREE.Mesh(new THREE.SphereGeometry(9, 32, 24), backdropMat);
  backdropDome.renderOrder = -10;
  scene.add(backdropDome);

  // Camera
  const width = Math.max(1, container.clientWidth);
  const height = Math.max(1, container.clientHeight);
  const fov = focalLengthToVerticalFovDeg(config.focalLengthMm);
  const camera = new THREE.PerspectiveCamera(fov, width / height, 0.01, 25);

  // Controls
  const controls = new OrbitControls(camera, renderer.domElement);
  controls.enableDamping = true;
  const touch = navigator.maxTouchPoints > 0;
  controls.dampingFactor = touch ? 0.12 : 0.08;
  controls.touches.ONE = THREE.TOUCH.ROTATE;
  controls.touches.TWO = THREE.TOUCH.DOLLY_PAN;
  if (touch) {
    controls.rotateSpeed = 0.72;
    controls.zoomSpeed = 0.85;
  }
  controls.maxPolarAngle = Math.PI * 0.495;

  // Lights
  const hemiLight = new THREE.HemisphereLight('#ffffff', '#8892a0', 0.25);
  scene.add(hemiLight);

  const keyLight = new THREE.DirectionalLight('#ffffff', 2.5);
  keyLight.castShadow = true;
  keyLight.shadow.camera.near = 0.1;
  keyLight.shadow.camera.far = 3.5;
  const shadowBound = 0.78;
  keyLight.shadow.camera.left = -shadowBound;
  keyLight.shadow.camera.right = shadowBound;
  keyLight.shadow.camera.top = shadowBound;
  keyLight.shadow.camera.bottom = -shadowBound;
  keyLight.shadow.bias = -0.0002;
  keyLight.shadow.normalBias = 0.0012;
  keyLight.shadow.radius = 2.8;
  scene.add(keyLight);

  const fillLight = new THREE.DirectionalLight('#e6efff', 0.75);
  scene.add(fillLight);

  const rimLight = new THREE.DirectionalLight('#fff7ea', 1.9);
  scene.add(rimLight);

  return {
    renderer, gpuProfile, aluGrain, sharedEngineTextures, ktx2Loader, gltfLoader, pmremGenerator,
    scene, backdropMat, backdropDome, camera, controls, hemiLight, keyLight, fillLight, rimLight, runtime,
  };
}

/** 3D physical studio room root (tabletop / cyclorama floor sits at local y = 0). */
export function createRoomRoot(feetBottomY: number): THREE.Group {
  const roomRoot = new THREE.Group();
  roomRoot.name = 'studio_room_root';
  roomRoot.position.y = feetBottomY;
  return roomRoot;
}

/** Soft outer + tight core contact-shadow planes that ground the case on the floor. */
export function createContactShadow(feetBottomY: number): {
  contactTex: THREE.CanvasTexture;
  contactShadowMesh: THREE.Mesh;
  contactCore: THREE.Mesh<THREE.PlaneGeometry, THREE.MeshBasicMaterial>;
} {
  const contactTex = createContactShadowTexture();
  const contactMat = new THREE.MeshBasicMaterial({
    map: contactTex,
    transparent: true,
    opacity: 0.56,
    depthWrite: false,
    fog: false,
  });
  const contactShadowMesh = new THREE.Mesh(new THREE.PlaneGeometry(1, 1), contactMat);
  const coreMat = contactMat.clone();
  coreMat.map = createContactShadowTexture(true);
  const contactCore = new THREE.Mesh(contactShadowMesh.geometry as THREE.PlaneGeometry, coreMat);
  contactCore.position.z = .0001;
  contactShadowMesh.add(contactCore);
  contactShadowMesh.rotation.x = -Math.PI / 2;
  contactShadowMesh.position.set(0, feetBottomY + 0.0006, 0);
  return { contactTex, contactShadowMesh, contactCore };
}

/** Named child group of `parent`. */
export function addGroup(parent: THREE.Object3D, name: string): THREE.Group {
  const group = new THREE.Group();
  group.name = name;
  parent.add(group);
  return group;
}

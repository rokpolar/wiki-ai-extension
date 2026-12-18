import * as THREE from 'three';
import { PhysicalCamera, ProceduralEquirectTexture, ShapedAreaLight } from 'three-gpu-pathtracer';
import { STUDIO_PRESETS, kelvinToTintRgb } from '../../domain/presets';
import { fillStudioHdrEquirect } from '../pathtracerShaders';
import type { StudioConfig } from '../../domain/types';

/** Builds physical studio area lights for the path tracer (not yet added to the scene). */
export function buildStudioAreaLights(
  config: StudioConfig,
  target: THREE.Vector3,
  isDarkPreset: boolean,
  group: THREE.Group
): void {
  const preset = STUDIO_PRESETS[config.preset];
  const [tr, tg, tb] = kelvinToTintRgb(config.colorTempK);
  const tint = new THREE.Color(tr, tg, tb);
  group.name = 'pathtrace_studio_lights';

  const keyColor = new THREE.Color(preset.keyLight.color).multiply(tint);
  const keyArea = new ShapedAreaLight(
    keyColor,
    isDarkPreset ? preset.keyLight.intensity * 3.8 : preset.keyLight.intensity * 2.15,
    1.45,
    1.15
  );
  keyArea.position.set(...preset.keyLight.position);
  keyArea.lookAt(target);
  group.add(keyArea);

  const overheadArea = new ShapedAreaLight(
    new THREE.Color('#ffffff').multiply(tint),
    isDarkPreset ? 2.6 : 1.9,
    2.3,
    1.9
  );
  overheadArea.position.set(0.0, 1.48, 0.14);
  overheadArea.lookAt(target);
  group.add(overheadArea);

  if (config.preset === 'white-studio') {
    // A narrow rear strip defines the lip of the machined panels. Keep the
    // ceiling diffusion weaker than the key so adjacent faces stay distinct.
    const strip = new ShapedAreaLight(new THREE.Color('#fff6e9').multiply(tint), 8, 0.18, 0.84);
    strip.position.set(0.48, 0.46, -0.31);
    strip.lookAt(target);
    group.add(strip);
    keyArea.width = 0.92;
    keyArea.height = 1.18;
    keyArea.intensity = 6.4;
    overheadArea.intensity = 0.85;
  }
}

/** Creates the 512x256 MIS studio HDR and assigns it as scene environment/background. */
export function applyStudioEnvironment(
  scene: THREE.Scene,
  config: StudioConfig,
  transparent: boolean
): ProceduralEquirectTexture {
  const preset = STUDIO_PRESETS[config.preset];
  const studioHdr = new ProceduralEquirectTexture(512, 256);
  fillStudioHdrEquirect(studioHdr, config.preset, config.colorTempK);
  scene.environment = studioHdr;
  scene.environmentIntensity = preset.envIntensity * (config.preset === 'white-studio' ? 0.72 : 1.16);
  scene.background = transparent ? null : studioHdr;
  return studioHdr;
}

export interface SceneEnvState {
  environment: THREE.Scene['environment'];
  background: THREE.Scene['background'];
  environmentIntensity: number;
}

export function saveSceneEnv(scene: THREE.Scene): SceneEnvState {
  return {
    environment: scene.environment,
    background: scene.background,
    environmentIntensity: scene.environmentIntensity,
  };
}

export function restoreSceneEnv(scene: THREE.Scene, state: SceneEnvState): void {
  scene.environment = state.environment;
  scene.background = state.background;
  scene.environmentIntensity = state.environmentIntensity;
}

/** Path-tracing camera matching the viewport camera, pushed back for narrower output aspects. */
export function createPathtraceCamera(
  camera: THREE.PerspectiveCamera,
  target: THREE.Vector3,
  width: number,
  height: number,
  enableDof: boolean | undefined,
  focalLengthMm: number
): THREE.PerspectiveCamera {
  const ptCam = enableDof
    ? new PhysicalCamera(camera.fov, width / height, camera.near, camera.far)
    : new THREE.PerspectiveCamera(camera.fov, width / height, camera.near, camera.far);
  ptCam.position.copy(camera.position);
  const targetAspect = width / height;
  if (targetAspect < camera.aspect * 0.96) {
    const pushFactor = Math.min(1.45, camera.aspect / targetAspect);
    const offset = ptCam.position.clone().sub(target).multiplyScalar(pushFactor);
    ptCam.position.copy(target).add(offset);
  }
  ptCam.lookAt(target);
  ptCam.updateMatrixWorld(true);
  ptCam.updateProjectionMatrix();

  if (ptCam instanceof PhysicalCamera) {
    ptCam.focusDistance = ptCam.position.distanceTo(target);
    ptCam.bokehSize = focalLengthMm / 8.0;
    ptCam.apertureBlades = 7;
  }
  return ptCam;
}

/** Snapshot of renderer state restored after capture. */
export function saveRendererState(renderer: THREE.WebGLRenderer) {
  const size = new THREE.Vector2();
  renderer.getSize(size);
  const clearColor = new THREE.Color();
  renderer.getClearColor(clearColor);
  return {
    size,
    pixelRatio: renderer.getPixelRatio(),
    scissorTest: renderer.getScissorTest(),
    viewport: renderer.getViewport(new THREE.Vector4()),
    scissor: renderer.getScissor(new THREE.Vector4()),
    renderTarget: renderer.getRenderTarget(),
    cubeFace: renderer.getActiveCubeFace(),
    mipmapLevel: renderer.getActiveMipmapLevel(),
    autoClear: renderer.autoClear,
    clearColor,
    clearAlpha: renderer.getClearAlpha(),
  };
}

export type RendererState = ReturnType<typeof saveRendererState>;

export function restoreRendererState(renderer: THREE.WebGLRenderer, s: RendererState): void {
  renderer.setRenderTarget(null);
  renderer.setScissorTest(s.scissorTest);
  renderer.autoClear = s.autoClear;
  renderer.setClearColor(s.clearColor, s.clearAlpha);
  renderer.setPixelRatio(s.pixelRatio);
  renderer.setSize(s.size.x, s.size.y, false);
  renderer.setViewport(s.viewport);
  renderer.setScissor(s.scissor);
  renderer.setRenderTarget(s.renderTarget, s.cubeFace, s.mipmapLevel);
}

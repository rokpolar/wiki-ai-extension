import { preparePathtraceLighting } from './interiorLighting';
import * as THREE from 'three';
import type { ProceduralEquirectTexture } from 'three-gpu-pathtracer';
import { detectGpuOsProfile, type GpuOsProfile } from '../core/gpuProfile';
import { applyPhotographicFinish } from './snapshotPostProcess';
import type { SnapshotOptions, SnapshotProgress, StudioConfig } from '../domain/types';
import { createAbortError, createCaptureGuard, nextFrame } from './pathtracer/captureControl';
import { dequantizeVisibleGeometries, restoreDequantizedAttrs, type SavedAttrEntry } from './pathtracer/scenePrep';
import { configurePathTracer, getOrCreatePathTracer } from './pathtracer/tracerLifecycle';
import {
  applyStudioEnvironment,
  buildStudioAreaLights,
  createPathtraceCamera,
  restoreRendererState,
  restoreSceneEnv,
  saveRendererState,
  saveSceneEnv,
} from './pathtracer/envAndLights';
import { accumulateView, initialTileState } from './pathtracer/progressiveLoop';
import { denoiseToCanvas } from './pathtracer/denoise';
import { joinView } from './pathtracer/canvasJoin';

export { PathTraceContextLostError } from './pathtracer/captureControl';
export { disposeCachedPathTracer } from './pathtracer/tracerLifecycle';

export interface PathtraceSnapshotContext {
  renderer: THREE.WebGLRenderer;
  scene: THREE.Scene;
  camera: THREE.PerspectiveCamera;
  target: THREE.Vector3;
  config: StudioConfig;
  gpuProfile?: GpuOsProfile;
  /** Scene objects to hide during path tracing (non-physical overlays/domes/fake contact shadows) */
  hideObjects: THREE.Object3D[];
  /** Existing raster lights to pause while physical ShapedAreaLights drive path tracing */
  rasterLights: THREE.Light[];
  /** Room root (hidden when exporting transparent PNG) */
  roomRoot: THREE.Object3D;
}

/**
 * Captures a physically path-traced studio snapshot on the visitor's GPU using WebGLPathTracer,
 * with hardware/OS adaptive GPU pacing and a 3-pass alpha-aware G-Buffer A-Trous wavelet denoiser.
 * Lazy-loaded only when the user selects the 'pathtrace' snapshot quality mode.
 */
export async function capturePathtracedSnapshot(
  ctx: PathtraceSnapshotContext,
  width: number,
  height: number,
  options: SnapshotOptions,
  onProgress?: (progress: SnapshotProgress) => void,
  signal?: AbortSignal
): Promise<HTMLCanvasElement> {
  const { renderer, scene, camera, target, config, hideObjects, rasterLights, roomRoot } = ctx;
  const gl = renderer.getContext() as WebGL2RenderingContext;
  const gpuProfile: GpuOsProfile = ctx.gpuProfile ?? detectGpuOsProfile(gl);
  const gpuMode = options.pathtraceGpuMode ?? 'balanced';

  const isMobile = config.qualityTier === 'mobile' || gpuProfile.isMobileOrTablet;
  const isDarkPreset =
    config.preset === 'black-studio' ||
    config.preset === 'dark-gaming' ||
    config.preset === 'product-rim';
  const effectiveTransparent = options.includeBuildCard ? false : options.transparentBg;

  const targetSamples = options.pathtraceSamples ?? (isMobile ? 24 : 48);

  const maxLongEdge = isMobile ? 960 : gpuProfile.recommendedPtMaxLongEdge;
  // The wavelet kernel reaches 2*(1+2+4+8) pixels plus the outlier filter.
  // Render overlapping off-axis views at output pixel pitch, sharing one BVH.
  const feather = 32;
  const border = 32 + feather;
  const cols = Math.ceil(width / (maxLongEdge - 2 * border));
  const rows = Math.ceil(height / (maxLongEdge - 2 * border));
  const padX = cols > 1 ? border : 0;
  const padY = rows > 1 ? border : 0;
  const coreW = Math.ceil(width / cols);
  const coreH = Math.ceil(height / rows);
  const ptW = coreW + 2 * padX;
  const ptH = coreH + 2 * padY;
  const viewCount = cols * rows;
  const whiteSweep = config.preset === 'white-studio' && !effectiveTransparent;

  // Save renderer & scene state to restore 100% cleanly in finally
  const prevRenderer = saveRendererState(renderer);
  const prevSceneEnv = saveSceneEnv(scene);

  const savedVis = new Map<THREE.Object3D, boolean>();
  const hideObj = (obj: THREE.Object3D) => {
    if (!savedVis.has(obj)) savedVis.set(obj, obj.visible);
    obj.visible = false;
  };

  const ptLightGroup = new THREE.Group();
  let studioHdr: ProceduralEquirectTexture | undefined;
  const dequantizedAttrs: SavedAttrEntry[] = [];

  const out = document.createElement('canvas');
  out.width = width;
  out.height = height;

  try {
    if (signal?.aborted) throw createAbortError();

    for (const obj of hideObjects) hideObj(obj);
    for (const light of rasterLights) hideObj(light);
    if (effectiveTransparent) hideObj(roomRoot);

    scene.traverse((obj) => {
      if (obj.userData?.hideInPathtrace) {
        hideObj(obj);
      }
    });

    // Build physical studio area lights + 512x256 MIS HDR environment
    buildStudioAreaLights(config, target, isDarkPreset, ptLightGroup);
    scene.add(ptLightGroup);
    studioHdr = applyStudioEnvironment(scene, config, effectiveTransparent);

    const ptCam = createPathtraceCamera(camera, target, width, height, options.enableDof, config.focalLengthMm);

    onProgress?.({
      phase: 'preparing',
      percent: 4,
      detail: `GPU 패스트레이싱 초기화 중 (${gpuProfile.label})…`,
    });
    await nextFrame();

    renderer.setPixelRatio(1);
    renderer.setSize(ptW, ptH, false);
    if (effectiveTransparent) {
      renderer.setClearColor(0x000000, 0);
    }

    const tracer = getOrCreatePathTracer(renderer);
    const tiles = initialTileState(gpuProfile.initialPtTiles);
    configurePathTracer(tracer, isMobile, tiles.cols, tiles.rows);

    onProgress?.({
      phase: 'preparing',
      percent: 10,
      detail: `Meshopt 정점 디코딩 및 BVH 가속 구조 생성 중 (${ptW}×${ptH})…`,
    });
    await nextFrame();

    dequantizeVisibleGeometries(scene, dequantizedAttrs);
    const { glassMeshes, restore } = preparePathtraceLighting(scene, config);
    try {
      tracer.setScene(scene, ptCam);
    } finally {
      restore();
    }
    // Restore original compressed Meshopt BufferAttributes immediately after BVH CPU build
    // so the subsequent G-Buffer raster pass never uploads temporary Float32 VBOs to VRAM (audit M4).
    restoreDequantizedAttrs(dequantizedAttrs);

    onProgress?.({
      phase: 'rendering',
      percent: 22,
      detail: 'GPU 패스트레이싱 셰이더 준비 중…',
    });
    await nextFrame();

    if (signal?.aborted) throw createAbortError();

    const outCtx = out.getContext('2d', { willReadFrequently: true });
    if (!outCtx) throw new Error('Could not create 2D output canvas');
    const row = document.createElement('canvas');
    row.width = width;
    row.height = coreH + (padY ? 2 * feather : 0);
    const rowCtx = row.getContext('2d', { willReadFrequently: true });
    if (!rowCtx) throw new Error('Could not create snapshot row');
    const guard = createCaptureGuard(gl, signal);
    const checkCapture = guard.check;

    for (let view = 0; view < viewCount; view++) {
      const x = (view % cols) * coreW;
      const y = Math.floor(view / cols) * coreH;
      ptCam.setViewOffset(width, height, x - padX, y - padY, ptW, ptH);
      tracer.updateCamera();

      await accumulateView({
        tracer, gl, guard, tiles, targetSamples, gpuMode, view, viewCount, ptW, ptH, onProgress,
      });

      onProgress?.({
        phase: 'finishing',
        percent: Math.round(24 + ((view + 1) / viewCount) * 66),
        detail: 'G-Buffer 기반 A-Trous 노이즈 제거 및 AgX 톤매핑 중…',
      });
      await nextFrame();

      denoiseToCanvas({
        renderer, scene, ptCam, tracer, roomRoot, glassMeshes,
        ptW, ptH, targetSamples, whiteSweep, effectiveTransparent,
      });

      if (x === 0) rowCtx.clearRect(0, 0, row.width, row.height);
      const left = x ? feather : 0;
      const top = y ? feather : 0;
      // Crop the outer filter radius before blending. Copy WebGL synchronously.
      const tile = document.createElement('canvas');
      tile.width = coreW + left + (padX ? feather : 0);
      tile.height = coreH + top + (padY ? feather : 0);
      const tileCtx = tile.getContext('2d', { willReadFrequently: true });
      if (!tileCtx) throw new Error('Could not create snapshot tile');
      tileCtx.drawImage(renderer.domElement, left - padX, top - padY);
      joinView(rowCtx, tile, x - left, 0, left * 2, false);
      tile.width = tile.height = 0;
      if ((view + 1) % cols === 0) {
        joinView(outCtx, row, 0, y - top, top * 2, true);
      }
      checkCapture();
    }

    onProgress?.({
      phase: 'finishing',
      percent: 96,
      detail: '패스트레이싱 결과 광학 마감 처리 중…',
    });
    await nextFrame();

    checkCapture();
    applyPhotographicFinish(out, {
      enableBloom: options.enableOpticalBloom,
      transparentBg: effectiveTransparent,
      isDarkPreset,
    });

    onProgress?.({
      phase: 'finishing',
      percent: 100,
      detail: `패스트레이싱 촬영 완료 (${targetSamples} 샘플 · ${width}×${height})`,
    });

    checkCapture();
    return out;
  } catch (err) {
    out.width = 0;
    out.height = 0;
    throw err;
  } finally {
    // Idempotent safety net if an error occurred before restoreDequantizedAttrs() ran
    restoreDequantizedAttrs(dequantizedAttrs);

    scene.remove(ptLightGroup);
    restoreSceneEnv(scene, prevSceneEnv);

    for (const [obj, vis] of savedVis.entries()) {
      obj.visible = vis;
    }
    studioHdr?.dispose();

    restoreRendererState(renderer, prevRenderer);
  }
}

import * as THREE from 'three';
import type { OrbitControls } from 'three/addons/controls/OrbitControls.js';
import type { GpuOsProfile } from '../core/gpuProfile';
import { STUDIO_PRESETS } from '../domain/presets';
import { applyPhotographicFinish } from './snapshotPostProcess';
import type { StudioRoomHandle } from './studioRooms';
import type { SnapshotOptions, SnapshotProgress, StudioConfig } from '../domain/types';

type PathtracerModule = typeof import('./pathtracerSnapshot');

/** Everything a snapshot / thumbnail capture reads or temporarily mutates (always restored afterwards). */
export interface SnapshotCaptureContext {
  readonly renderer: THREE.WebGLRenderer;
  readonly scene: THREE.Scene;
  readonly camera: THREE.PerspectiveCamera;
  readonly controls: OrbitControls;
  readonly hemiLight: THREE.HemisphereLight;
  readonly keyLight: THREE.DirectionalLight;
  readonly fillLight: THREE.DirectionalLight;
  readonly rimLight: THREE.DirectionalLight;
  readonly backdropDome: THREE.Mesh;
  readonly roomRoot: THREE.Group;
  readonly contactShadowMesh: THREE.Mesh;
  readonly airflowRoot: THREE.Group;
  readonly activeRoom: StudioRoomHandle | null;
  readonly config: StudioConfig;
  readonly gpuProfile: GpuOsProfile;
  /** Lazily imports (and caches) the GPU path tracer module. */
  loadPathtracer(): Promise<PathtracerModule>;
}

export type ThumbnailCaptureContext = Pick<
  SnapshotCaptureContext,
  'renderer' | 'scene' | 'camera' | 'controls' | 'activeRoom'
> & {
  /** Interactive overlay hidden for the duration of the capture. */
  readonly overlayRoot: THREE.Object3D | null;
};

/** Halton low-discrepancy sequence for jittered sub-pixel AA & softbox area-light sampling */
function halton(index: number, base: number): number {
  let result = 0;
  let f = 1 / base;
  let i = index;
  while (i > 0) {
    result += f * (i % base);
    i = Math.floor(i / base);
    f /= base;
  }
  return result;
}

/** Uniform disk sample (Vogel/concentric) from [0,1)^2 */
function sampleDisk(u1: number, u2: number): [number, number] {
  const r = Math.sqrt(u1);
  const theta = 2 * Math.PI * u2;
  return [r * Math.cos(theta), r * Math.sin(theta)];
}

function nextAnimationFrame(): Promise<void> {
  return new Promise((resolve) => requestAnimationFrame(() => resolve()));
}

/** 256-entry sRGB -> linear LUT for physically accurate linear-light sample accumulation */
const SRGB_TO_LINEAR = new Float32Array(256);
for (let i = 0; i < 256; i++) {
  const c = i / 255;
  SRGB_TO_LINEAR[i] = c <= 0.04045 ? c / 12.92 : Math.pow((c + 0.055) / 1.055, 2.4);
}

function linearToSrgbByte(linear: number): number {
  const clamped = Math.max(0, Math.min(1, linear));
  const srgb =
    clamped <= 0.0031308
      ? clamped * 12.92
      : 1.055 * Math.pow(clamped, 1 / 2.4) - 0.055;
  return Math.round(srgb * 255);
}

/**
 * Synchronously renders the current viewpoint and encodes a center-cropped 16:9 thumbnail
 * data URL (WebP, JPEG fallback). Returns null when encoding fails or exceeds the size budget.
 */
export function captureThumbnail(view: ThumbnailCaptureContext, width: number, height: number): string | null {

  const pinsWereVisible = view.overlayRoot?.visible ?? false;
  if (view.overlayRoot) view.overlayRoot.visible = false;
  try {
    view.activeRoom?.updateForCamera(view.camera.position);
    view.controls.update();
    view.renderer.render(view.scene, view.camera);

    const src = view.renderer.domElement;
    if (src.width === 0 || src.height === 0) return null;

    const out = document.createElement('canvas');
    out.width = width;
    out.height = height;
    const ctx = out.getContext('2d');
    if (!ctx) return null;

    // Center-crop source to target aspect ratio so thumbnails never stretch
    const srcAspect = src.width / src.height;
    const dstAspect = width / height;
    let sx = 0;
    let sy = 0;
    let sw = src.width;
    let sh = src.height;
    if (srcAspect > dstAspect) {
      sw = Math.round(src.height * dstAspect);
      sx = Math.round((src.width - sw) / 2);
    } else {
      sh = Math.round(src.width / dstAspect);
      sy = Math.round((src.height - sh) / 2);
    }

    ctx.imageSmoothingEnabled = true;
    ctx.imageSmoothingQuality = 'high';
    ctx.drawImage(src, sx, sy, sw, sh, 0, 0, width, height);

    // Prefer WebP when supported; fall back to JPEG for older browsers
    let dataUrl = out.toDataURL('image/webp', 0.74);
    if (!dataUrl.startsWith('data:image/webp;base64,')) {
      dataUrl = out.toDataURL('image/jpeg', 0.76);
    }
    if (dataUrl.length > 35000) {
      dataUrl = out.toDataURL('image/jpeg', 0.58);
    }
    if (
      dataUrl.length <= 35000 &&
      (dataUrl.startsWith('data:image/webp;base64,') ||
        dataUrl.startsWith('data:image/jpeg;base64,'))
    ) {
      return dataUrl;
    }
    return null;
  } catch {
    return null;
  } finally {
    if (view.overlayRoot) view.overlayRoot.visible = pinsWereVisible;
  }
  }

  /**
   * Frozen-Viewpoint Multi-Sample Studio Snapshot Renderer.
   *
   * 1. Freezes OrbitControls, active camera lerps, and interactive rAF loop.
   * 2. Temporarily upgrades shadow map resolution (up to 4096x4096) & shadow softness.
   * 3. Renders in memory-safe tiles with SSAA supersampling + Halton sub-pixel AA +
   *    physical area-light softbox jittered penumbra shadow accumulation + optional DoF.
}

/**
 * Renders a frozen-viewpoint snapshot: GPU path tracing when requested and supported (lazy-loaded),
 * otherwise (or on non-fatal path tracer failure) the tiled SSAA raster renderer.
 */
export async function captureSnapshotCanvas(
  ctx: SnapshotCaptureContext,
  width: number,
  height: number,
  options: SnapshotOptions,
  onProgress?: (progress: SnapshotProgress) => void,
  signal?: AbortSignal
): Promise<HTMLCanvasElement> {
    if (options.qualityMode === 'pathtrace' && !ctx.gpuProfile.pathtraceSupported) {
      onProgress?.({
        phase: 'preparing',
        percent: 5,
        detail: `${ctx.gpuProfile.label} 감지 - 스튜디오 SSAA 모드로 자동 촬영합니다…`,
      });
    }
    if (
      options.qualityMode === 'pathtrace' &&
      ctx.config.qualityTier !== 'mobile' &&
      ctx.gpuProfile.pathtraceSupported
    ) {
      try {
        ctx.activeRoom?.updateForCamera(ctx.camera.position);
        const mod = await ctx.loadPathtracer();
        const canvas = await mod.capturePathtracedSnapshot(
          {
            renderer: ctx.renderer,
            scene: ctx.scene,
            camera: ctx.camera,
            target: ctx.controls.target,
            config: ctx.config,
            gpuProfile: ctx.gpuProfile,
            hideObjects: [
              ctx.backdropDome,
              ctx.contactShadowMesh,
              ctx.airflowRoot,
            ],
            rasterLights: [ctx.hemiLight, ctx.keyLight, ctx.fillLight, ctx.rimLight],
            roomRoot: ctx.roomRoot,
          },
          width,
          height,
          options,
          onProgress,
          signal
        );
        return canvas;
      } catch (err) {
        // Never fall back to raster SSAA on user cancel or lost WebGL context (M1)
        if (
          (err instanceof DOMException && err.name === 'AbortError') ||
          ctx.renderer.getContext().isContextLost() ||
          (err instanceof Error && err.name === 'PathTraceContextLostError')
        ) {
          throw err;
        }
        console.warn('[StudioEngine] GPU path tracer failed, falling back to Studio SSAA:', err);
        onProgress?.({
          phase: 'preparing',
          percent: 5,
          detail: 'GPU 패스트레이싱 불가 - 스튜디오 SSAA 모드로 자동 전환합니다…',
        });
      }
    }

    return await captureRasterSnapshot(ctx, width, height, options, onProgress, signal);
}

/**
 * Tiled SSAA raster snapshot with Halton sub-pixel AA, softbox area-light jitter, optional DoF and
 * photographic finishing. Every renderer / camera / light / backdrop state is restored in `finally`.
 */
export async function captureRasterSnapshot(
  ctx: SnapshotCaptureContext,
  width: number,
  height: number,
  options: SnapshotOptions,
  onProgress?: (progress: SnapshotProgress) => void,
  signal?: AbortSignal
): Promise<HTMLCanvasElement> {
  const prevSize = new THREE.Vector2();
  ctx.renderer.getSize(prevSize);
  const prevScissorTest = ctx.renderer.getScissorTest();
  const prevViewport = ctx.renderer.getViewport(new THREE.Vector4());
  const prevScissor = ctx.renderer.getScissor(new THREE.Vector4());
  const prevPixelRatio = ctx.renderer.getPixelRatio();
  const prevAspect = ctx.camera.aspect;
  const prevView = ctx.camera.view ? { ...ctx.camera.view } : null;
  const prevCapture = ctx.scene.userData.transparentCapture;
  const prevPos = ctx.camera.position.clone();
  const prevQuat = ctx.camera.quaternion.clone();
  const prevKeyPos = ctx.keyLight.position.clone();
  const prevFillPos = ctx.fillLight.position.clone();
  const prevRimPos = ctx.rimLight.position.clone();
  const prevShadowEnabled = ctx.renderer.shadowMap.enabled;
  const prevKeyCastShadow = ctx.keyLight.castShadow;
  const prevShadowW = ctx.keyLight.shadow.mapSize.x;
  const prevShadowH = ctx.keyLight.shadow.mapSize.y;
  const prevShadowRadius = ctx.keyLight.shadow.radius;
  const prevClearColor = new THREE.Color();
  ctx.renderer.getClearColor(prevClearColor);
  const prevClearAlpha = ctx.renderer.getClearAlpha();
  const prevDomeVis = ctx.backdropDome.visible;
  const prevRoomVis = ctx.roomRoot.visible;
  const prevContactVis = ctx.contactShadowMesh.visible;

  const preset = STUDIO_PRESETS[ctx.config.preset];
  const isMobile = ctx.config.qualityTier === 'mobile';
  const isDarkPreset = ctx.config.preset === 'dark-gaming';

  const sampleCount =
    options.qualityMode === 'ultra'
      ? isMobile
        ? 6
        : 12
      : options.qualityMode === 'studio' || options.qualityMode === 'pathtrace'
        ? isMobile
          ? 4
          : 6
        : 1;

  const ssaa =
    options.qualityMode === 'ultra'
      ? isMobile
        ? 1.5
        : 2
      : options.qualityMode === 'studio' || options.qualityMode === 'pathtrace'
        ? 1.5
        : 1;

  const logicalTileSize = isMobile ? 384 : 512;
  const effectiveTransparent = options.includeBuildCard ? false : options.transparentBg;

  const out = document.createElement('canvas');
  out.width = width;
  out.height = height;
  const outCtx = out.getContext('2d', { willReadFrequently: true });
  if (!outCtx) {
    throw new Error('Could not create 2D snapshot canvas');
  }
  outCtx.imageSmoothingEnabled = true;
  outCtx.imageSmoothingQuality = 'high';

  const tileReadCanvas = document.createElement('canvas');
  let tileReadCtx: CanvasRenderingContext2D | null = null;
  let accumBuf: Float32Array | null = null;

  try {
    onProgress?.({
      phase: 'preparing',
      percent: 2,
      detail: '시점 고정 - 4K 스튜디오 광원 및 고해상도 섀도우 준비 중...',
    });
    await nextAnimationFrame();

    if (signal?.aborted) {
      throw new Error('촬영이 취소되었습니다.');
    }

    // Match PCF shadow blur to sample spacing so area-light jitter forms a silky continuous penumbra (Opus audit H2)
    if (options.qualityMode !== 'fast') {
      const targetShadowRes = isMobile ? 1024 : 2048;
      ctx.renderer.shadowMap.enabled = true;
      ctx.keyLight.castShadow = true;
      if (prevShadowW !== targetShadowRes) {
        ctx.keyLight.shadow.mapSize.set(targetShadowRes, targetShadowRes);
        ctx.keyLight.shadow.map?.dispose();
        ctx.keyLight.shadow.map = null;
      }
      ctx.keyLight.shadow.radius = options.qualityMode === 'ultra' ? 4.8 : 6.0;
      ctx.renderer.shadowMap.needsUpdate = true;
    }

    // Match camera aspect to target export aspect (prevents horizontal stretch)
    const targetAspect = width / height;
    ctx.camera.aspect = targetAspect;

    const baseCamPos = prevPos.clone();
    if (targetAspect < prevAspect) {
      const aspectScale = prevAspect / targetAspect;
      const offset = prevPos
        .clone()
        .sub(ctx.controls.target)
        .multiplyScalar(Math.min(1.45, Math.sqrt(aspectScale)));
      baseCamPos.copy(ctx.controls.target).add(offset);
    }

    // Build orthonormal bases for softbox area-light disk & optional DoF lens aperture
    const keyDir = prevKeyPos.clone().sub(ctx.controls.target).normalize();
    const upRef = Math.abs(keyDir.y) > 0.9 ? new THREE.Vector3(1, 0, 0) : new THREE.Vector3(0, 1, 0);
    const keyRight = new THREE.Vector3().crossVectors(upRef, keyDir).normalize();
    const keyUp = new THREE.Vector3().crossVectors(keyDir, keyRight).normalize();

    const camViewDir = ctx.controls.target.clone().sub(baseCamPos).normalize();
    const camUpRef =
      Math.abs(camViewDir.y) > 0.98
        ? new THREE.Vector3(1, 0, 0)
        : new THREE.Vector3(0, 1, 0);
    const camRight = new THREE.Vector3().crossVectors(camViewDir, camUpRef).normalize();
    const camUp = new THREE.Vector3().crossVectors(camRight, camViewDir).normalize();
    const dofApertureRadius = options.enableDof
      ? 0.0075 * (ctx.config.focalLengthMm / 85)
      : 0;

    if (effectiveTransparent) {
      ctx.scene.userData.transparentCapture = true;
      ctx.backdropDome.visible = false;
      ctx.roomRoot.visible = false;
      ctx.contactShadowMesh.visible = false;
      ctx.renderer.setClearColor(0x000000, 0);
    } else {
      ctx.activeRoom?.updateForCamera(baseCamPos);
    }

    ctx.renderer.setScissorTest(false);
    ctx.renderer.setPixelRatio(1);

    const fullW = Math.round(width * ssaa);
    const fullH = Math.round(height * ssaa);
    const tilesX = Math.ceil(width / logicalTileSize);
    const tilesY = Math.ceil(height / logicalTileSize);
    const totalTiles = tilesX * tilesY;
    let tileIndex = 0;

    for (let ty = 0; ty < height; ty += logicalTileSize) {
      const th = Math.min(logicalTileSize, height - ty);
      const py = Math.round(ty * ssaa);
      const ph = Math.max(1, Math.round((ty + th) * ssaa) - py);

      for (let tx = 0; tx < width; tx += logicalTileSize) {
        if (signal?.aborted) {
          throw new Error('촬영이 취소되었습니다.');
        }
        if (ctx.renderer.getContext().isContextLost()) {
          throw new Error('렌더링 중 WebGL 컨텍스트가 손실되었습니다.');
        }

        tileIndex++;
        const tw = Math.min(logicalTileSize, width - tx);
        const px = Math.round(tx * ssaa);
        const pw = Math.max(1, Math.round((tx + tw) * ssaa) - px);

        if (ctx.renderer.domElement.width !== pw || ctx.renderer.domElement.height !== ph) {
          ctx.renderer.setSize(pw, ph, false);
        }

        if (sampleCount === 1) {
          ctx.camera.position.copy(baseCamPos);
          ctx.camera.lookAt(ctx.controls.target);
          ctx.camera.setViewOffset(fullW, fullH, px, py, pw, ph);
          ctx.camera.updateProjectionMatrix();
          ctx.renderer.render(ctx.scene, ctx.camera);
          outCtx.drawImage(ctx.renderer.domElement, 0, 0, pw, ph, tx, ty, tw, th);
        } else {
          if (tileReadCanvas.width !== pw || tileReadCanvas.height !== ph) {
            tileReadCanvas.width = pw;
            tileReadCanvas.height = ph;
            tileReadCtx = tileReadCanvas.getContext('2d', { willReadFrequently: true });
          }
          if (!tileReadCtx) {
            throw new Error('Could not acquire 2D tile accumulation context');
          }
          const neededLen = pw * ph * 4;
          if (!accumBuf || accumBuf.length !== neededLen) {
            accumBuf = new Float32Array(neededLen);
          } else {
            accumBuf.fill(0);
          }

          for (let s = 0; s < sampleCount; s++) {
            // Sub-pixel Halton AA jitter
            const jx = halton(s + 1, 2) - 0.5;
            const jy = halton(s + 1, 3) - 0.5;

            // Area-light softbox jitter matched to PCF blur radius for seamless penumbra (Opus audit H2)
            const [ldx, ldy] = sampleDisk(halton(s + 1, 5), halton(s + 1, 7));
            const softR = preset.keySoftboxRadiusM * 0.65;
            ctx.keyLight.position
              .copy(prevKeyPos)
              .addScaledVector(keyRight, ldx * softR)
              .addScaledVector(keyUp, ldy * softR);
            if (ctx.renderer.shadowMap.enabled) {
              ctx.renderer.shadowMap.needsUpdate = true;
            }

            // Subtle fill & rim wrap jitter
            ctx.fillLight.position
              .copy(prevFillPos)
              .addScaledVector(keyRight, -ldx * softR * 0.6);
            ctx.rimLight.position
              .copy(prevRimPos)
              .addScaledVector(keyUp, -ldy * softR * 0.5);

            // Optional optical DoF aperture jitter focused on subject center
            if (dofApertureRadius > 0) {
              const [cdx, cdy] = sampleDisk(halton(s + 1, 11), halton(s + 1, 13));
              ctx.camera.position
                .copy(baseCamPos)
                .addScaledVector(camRight, cdx * dofApertureRadius)
                .addScaledVector(camUp, cdy * dofApertureRadius);
            } else {
              ctx.camera.position.copy(baseCamPos);
            }
            ctx.camera.lookAt(ctx.controls.target);

            ctx.camera.setViewOffset(fullW, fullH, px + jx, py + jy, pw, ph);
            ctx.camera.updateProjectionMatrix();
            ctx.renderer.render(ctx.scene, ctx.camera);

            tileReadCtx.clearRect(0, 0, pw, ph);
            tileReadCtx.drawImage(ctx.renderer.domElement, 0, 0, pw, ph);
            const imgData = tileReadCtx.getImageData(0, 0, pw, ph).data;

            // Premultiplied linear-light accumulation prevents dark transparent fringes & gamma errors (Opus audit H1 + M3)
            for (let i = 0; i < neededLen; i += 4) {
              const a = imgData[i + 3] / 255;
              if (a > 0) {
                accumBuf[i] += SRGB_TO_LINEAR[imgData[i]] * a;
                accumBuf[i + 1] += SRGB_TO_LINEAR[imgData[i + 1]] * a;
                accumBuf[i + 2] += SRGB_TO_LINEAR[imgData[i + 2]] * a;
                accumBuf[i + 3] += a;
              }
            }
          }

          const outTileImg = tileReadCtx.createImageData(pw, ph);
          const dst = outTileImg.data;
          const invN = 1 / sampleCount;
          for (let i = 0; i < neededLen; i += 4) {
            const sumA = accumBuf[i + 3];
            if (sumA > 1e-6) {
              const invA = 1 / sumA;
              dst[i] = linearToSrgbByte(accumBuf[i] * invA);
              dst[i + 1] = linearToSrgbByte(accumBuf[i + 1] * invA);
              dst[i + 2] = linearToSrgbByte(accumBuf[i + 2] * invA);
              dst[i + 3] = Math.round(Math.min(1, sumA * invN) * 255);
            } else {
              dst[i] = 0;
              dst[i + 1] = 0;
              dst[i + 2] = 0;
              dst[i + 3] = 0;
            }
          }
          tileReadCtx.putImageData(outTileImg, 0, 0);
          outCtx.drawImage(tileReadCanvas, 0, 0, pw, ph, tx, ty, tw, th);
        }

        const pct = Math.round(5 + (tileIndex / totalTiles) * 85);
        onProgress?.({
          phase: 'rendering',
          percent: pct,
          detail: `시점 고정 - 타일 ${tileIndex}/${totalTiles} (${sampleCount}× 소프트박스 샘플링 / ${ssaa}× SSAA)`,
        });
        await nextAnimationFrame();
      }
    }

    // Photographic finishing pass (optical highlight bloom, lens vignette, micro grain)
    if (options.qualityMode !== 'fast' || options.enableOpticalBloom) {
      onProgress?.({
        phase: 'finishing',
        percent: 94,
        detail: '광학 블룸, 렌즈 비네팅, 미세 필름 그레인 후처리 중...',
      });
      await nextAnimationFrame();

      applyPhotographicFinish(out, {
        enableBloom: options.enableOpticalBloom,
        transparentBg: effectiveTransparent,
        isDarkPreset,
      });
    }

    onProgress?.({
      phase: 'finishing',
      percent: 100,
      detail: '스냅샷 인코딩 완료',
    });

    if (ctx.renderer.getContext().isContextLost()) {
      throw new Error('렌더링 중 WebGL 컨텍스트가 손실되었습니다.');
    }
    return out;
  } catch (err) {
    out.width = 0;
    out.height = 0;
    throw err;
  } finally {
    tileReadCanvas.width = 0;
    tileReadCanvas.height = 0;
    accumBuf = null;

    // Restore lights, shadows, camera, backdrop, and controls
    ctx.keyLight.position.copy(prevKeyPos);
    ctx.fillLight.position.copy(prevFillPos);
    ctx.rimLight.position.copy(prevRimPos);
    ctx.renderer.shadowMap.enabled = prevShadowEnabled;
    ctx.keyLight.castShadow = prevKeyCastShadow;
    ctx.keyLight.shadow.radius = prevShadowRadius;
    if (
      ctx.keyLight.shadow.mapSize.x !== prevShadowW ||
      ctx.keyLight.shadow.mapSize.y !== prevShadowH
    ) {
      ctx.keyLight.shadow.mapSize.set(prevShadowW, prevShadowH);
      ctx.keyLight.shadow.map?.dispose();
      ctx.keyLight.shadow.map = null;
    }
    ctx.renderer.shadowMap.needsUpdate = true;

    ctx.camera.view = prevView;
    ctx.camera.aspect = prevAspect;
    ctx.camera.position.copy(prevPos);
    ctx.camera.quaternion.copy(prevQuat);
    ctx.camera.updateProjectionMatrix();

    if (prevCapture === undefined) delete ctx.scene.userData.transparentCapture;
    else ctx.scene.userData.transparentCapture = prevCapture;
    ctx.backdropDome.visible = prevDomeVis;
    ctx.roomRoot.visible = prevRoomVis;
    ctx.contactShadowMesh.visible = prevContactVis;
    ctx.renderer.setClearColor(prevClearColor, prevClearAlpha);
    ctx.renderer.setPixelRatio(prevPixelRatio);
    ctx.renderer.setScissorTest(prevScissorTest);
    ctx.renderer.setSize(prevSize.x, prevSize.y, false);
    ctx.renderer.setViewport(prevViewport);
    ctx.renderer.setScissor(prevScissor);
  }
}

import * as THREE from 'three';
import { CENTER } from 'three-mesh-bvh';
import { FullScreenQuad } from 'three/examples/jsm/postprocessing/Pass.js';
import {
  PhysicalCamera,
  ProceduralEquirectTexture,
  ShapedAreaLight,
  WebGLPathTracer,
} from 'three-gpu-pathtracer';
import { detectGpuOsProfile, type GpuOsProfile } from './gpuProfile';
import { STUDIO_PRESETS, kelvinToTintRgb } from './presets';
import { applyPhotographicFinish } from './snapshotPostProcess';
import type { SnapshotOptions, SnapshotProgress, StudioConfig } from './types';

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

/** Dedicated error so StudioEngine never falls back to raster SSAA on a lost WebGL context (M1) */
export class PathTraceContextLostError extends Error {
  constructor(message = '패스트레이싱 중 WebGL 컨텍스트가 손실되었습니다.') {
    super(message);
    this.name = 'PathTraceContextLostError';
  }
}

/**
 * Per-renderer singleton cache (H1):
 * Reusing one WebGLPathTracer instance per WebGLRenderer avoids ~100MB+ GPU texture leaks per
 * capture and eliminates multi-second shader recompilation on subsequent snapshots.
 */
const tracerCache = new WeakMap<THREE.WebGLRenderer, WebGLPathTracer>();

/**
 * Yields to paint when visible, with a 60ms timeout fallback so switching to a background tab
 * never hangs capture preparation indefinitely (audit M6).
 */
function nextFrame(): Promise<void> {
  return new Promise((resolve) => {
    let settled = false;
    const done = () => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      resolve();
    };
    const timer = setTimeout(done, 60);
    requestAnimationFrame(done);
  });
}

/**
 * Generates a high-contrast 512x256 HDR equirectangular studio softbox environment map tailored
 * to the active preset and color temperature with a zenith pole guard to prevent MIS NaN dropouts.
 */
function createStudioHdrEquirect(
  presetId: StudioConfig['preset'],
  colorTempK: number
): ProceduralEquirectTexture {
  const preset = STUDIO_PRESETS[presetId];
  const [tr, tg, tb] = kelvinToTintRgb(colorTempK);
  const isDark =
    presetId === 'black-studio' || presetId === 'dark-gaming' || presetId === 'product-rim';
  const isWarm = presetId === 'warm-desk';

  const baseTop = new THREE.Color(preset.backdropTopHex);
  const baseBot = new THREE.Color(preset.backdropBottomHex);
  const tintColor = new THREE.Color(tr, tg, tb);
  const keyTint = new THREE.Color(preset.keyLight.color).multiply(tintColor);
  const fillTint = new THREE.Color(preset.fillLight.color).multiply(tintColor);
  const rimTint = new THREE.Color(preset.rimLight.color).multiply(tintColor);

  const keyAzimuth = Math.atan2(preset.keyLight.position[2], preset.keyLight.position[0]);

  const tex = new ProceduralEquirectTexture(512, 256);
  tex.generationCallback = (polar, _uv, _coord, color) => {
    const up = Math.cos(polar.phi);
    const t = Math.max(0, Math.min(1, up * 0.5 + 0.5));
    color.copy(baseBot).lerp(baseTop, t);

    const ambientGain = isDark ? 0.25 : isWarm ? 0.54 : 0.64;
    color.multiplyScalar(ambientGain);

    // Avoid equirectangular pole singularity (sin(phi) -> 0 causes envPdf -> Inf -> MIS NaN)
    const poleGuard = Math.min(1, Math.max(0, (polar.phi - 0.08) / 0.14));

    // 1. Crisp overhead commercial studio softbox bank (ring just off zenith pole)
    if (polar.phi > 0.08 && polar.phi < 0.58) {
      const falloff = Math.pow(1 - (polar.phi - 0.08) / 0.5, 1.15) * poleGuard;
      const gain = (isDark ? 3.2 : 3.6) * falloff;
      color.r += keyTint.r * gain;
      color.g += keyTint.g * gain;
      color.b += keyTint.b * gain;
    }

    // 2. Primary key softbox aligned with preset keyLight azimuth
    const dPhiKey = Math.abs(polar.phi - 0.98);
    const dThetaKey = Math.abs(
      Math.atan2(Math.sin(polar.theta - keyAzimuth), Math.cos(polar.theta - keyAzimuth))
    );
    if (dPhiKey < 0.28 && dThetaKey < 0.42) {
      const edge =
        Math.min(1, (1 - dPhiKey / 0.28) * 2.2) * Math.min(1, (1 - dThetaKey / 0.42) * 2.2);
      const gain = (isDark ? 6.2 : 5.4) * Math.pow(edge, 0.55);
      color.r += keyTint.r * gain;
      color.g += keyTint.g * gain;
      color.b += keyTint.b * gain;
    }

    // 3. Opposite soft vertical bounce fill panel (helps illuminate dark interior hardware)
    const dPhiFill = Math.abs(polar.phi - 1.12);
    const dThetaFill = Math.abs(
      Math.atan2(
        Math.sin(polar.theta - (keyAzimuth + Math.PI * 0.72)),
        Math.cos(polar.theta - (keyAzimuth + Math.PI * 0.72))
      )
    );
    if (dPhiFill < 0.36 && dThetaFill < 0.5) {
      const soft = (1 - dPhiFill / 0.36) * (1 - dThetaFill / 0.5);
      const gain = (isDark ? 2.0 : 3.0) * Math.pow(soft, 0.7);
      color.r += fillTint.r * gain;
      color.g += fillTint.g * gain;
      color.b += fillTint.b * gain;
    }

    // 4. Rear-right crisp edge rim strip light
    const dPhiRim = Math.abs(polar.phi - 0.88);
    const dThetaRim = Math.abs(
      Math.atan2(
        Math.sin(polar.theta - (keyAzimuth + Math.PI)),
        Math.cos(polar.theta - (keyAzimuth + Math.PI))
      )
    );
    if (dPhiRim < 0.24 && dThetaRim < 0.2) {
      const edge =
        Math.min(1, (1 - dPhiRim / 0.24) * 2.4) * Math.min(1, (1 - dThetaRim / 0.2) * 2.4);
      const gain = (presetId === 'product-rim' ? 8.2 : isDark ? 5.6 : 3.8) * Math.pow(edge, 0.55);
      color.r += rimTint.r * gain;
      color.g += rimTint.g * gain;
      color.b += rimTint.b * gain;
    }
  };
  tex.update();
  tex.mapping = THREE.EquirectangularReflectionMapping;
  tex.needsUpdate = true;
  return tex;
}

type SavedAttrEntry = {
  geom: THREE.BufferGeometry;
  name: string;
  orig: THREE.BufferAttribute | THREE.InterleavedBufferAttribute;
};

type SavedGlassMatEntry = {
  mat: THREE.MeshPhysicalMaterial;
  color: THREE.Color;
  metalness: number;
  roughness: number;
  opacity: number;
  transparent: boolean;
  transmission: number;
  ior: number;
  clearcoat: number;
  clearcoatRoughness: number;
  envMapIntensity: number;
};

/**
 * Temporarily converts ONLY tempered glass case panels (`userData._isGlass` or explicit glass
 * material name) to Architectural Dark-Tinted Thin Glass during path tracing (audit M9).
 * Avoids touching translucent ARGB diffusers or acrylic fan blades.
 */
function overrideGlassMaterialsForPathtrace(
  scene: THREE.Scene,
  savedGlass: SavedGlassMatEntry[],
  glassMeshes: THREE.Mesh[]
): void {
  const seenMats = new Set<THREE.Material>();

  scene.traverseVisible((obj) => {
    if (!(obj instanceof THREE.Mesh)) return;
    const matList = Array.isArray(obj.material) ? obj.material : [obj.material];
    let meshIsGlass = Boolean(obj.userData?._isGlass);

    for (const mat of matList) {
      if (!(mat instanceof THREE.MeshPhysicalMaterial)) continue;
      const lowerName = (mat.name || '').toLowerCase();
      const isGlassMat = meshIsGlass || lowerName.includes('glass');
      if (!isGlassMat) continue;
      meshIsGlass = true;

      if (seenMats.has(mat)) continue;
      seenMats.add(mat);

      savedGlass.push({
        mat,
        color: mat.color.clone(),
        metalness: mat.metalness,
        roughness: mat.roughness,
        opacity: mat.opacity,
        transparent: mat.transparent,
        transmission: mat.transmission,
        ior: mat.ior,
        clearcoat: mat.clearcoat,
        clearcoatRoughness: mat.clearcoatRoughness,
        envMapIntensity: mat.envMapIntensity,
      });

      mat.color.set('#05070a');
      mat.metalness = 0.0;
      mat.roughness = 0.02;
      mat.transmission = 0.0;
      mat.transparent = true;
      mat.opacity = Math.min(mat.opacity, 0.045);
      mat.ior = 1.52;
      mat.clearcoat = 1.0;
      mat.clearcoatRoughness = 0.02;
      mat.envMapIntensity = 1.55;
      mat.needsUpdate = true;
    }

    if (meshIsGlass) {
      glassMeshes.push(obj);
    }
  });
}

/**
 * Temporarily dequantizes Meshopt-compressed attributes (position, normal, uv, tangent, color)
 * into Float32 BufferAttributes so StaticGeometryGenerator merges all geometries consistently (H2).
 */
function dequantizeVisibleGeometries(scene: THREE.Scene, restored: SavedAttrEntry[]): void {
  const seen = new Set<THREE.BufferGeometry>();
  const attrNames = ['position', 'normal', 'uv', 'tangent', 'color'] as const;

  scene.traverseVisible((obj) => {
    if (!(obj instanceof THREE.Mesh) || !obj.geometry) return;
    const geom = obj.geometry as THREE.BufferGeometry;
    if (seen.has(geom)) return;
    seen.add(geom);

    for (const name of attrNames) {
      const attr = geom.getAttribute(name);
      if (!attr) continue;
      const isFloat32Buffer =
        attr instanceof THREE.BufferAttribute &&
        !attr.normalized &&
        attr.array instanceof Float32Array;
      if (isFloat32Buffer) continue;

      const count = attr.count;
      const itemSize = attr.itemSize;
      const f32 = new Float32Array(count * itemSize);
      for (let i = 0; i < count; i++) {
        const base = i * itemSize;
        for (let c = 0; c < itemSize; c++) {
          f32[base + c] = attr.getComponent(i, c);
        }
      }
      restored.push({ geom, name, orig: attr });
      geom.setAttribute(name, new THREE.BufferAttribute(f32, itemSize, false));
    }
  });
}

/**
 * Fully disposes a WebGLPathTracer v0.0.23 instance and ALL internal GPU textures/materials (H1).
 */
function disposePathTracerCompletely(tracer: WebGLPathTracer): void {
  const disposeUniformTex = (val: unknown) => {
    if (!val || typeof val !== 'object') return;
    const obj = val as Record<string, unknown>;
    if (typeof obj.dispose === 'function') {
      try {
        (obj.dispose as () => void)();
      } catch {
        // ignore
      }
      return;
    }
    for (const k of [
      'tex',
      'map',
      'marginalWeights',
      'conditionalWeights',
      'index',
      'position',
      'bvhBounds',
      'bvhContents',
    ]) {
      const nested = obj[k] as { dispose?: () => void } | undefined;
      if (nested && typeof nested.dispose === 'function') {
        try {
          nested.dispose();
        } catch {
          // ignore
        }
      }
    }
  };

  const disposeRendererInternal = (ptRenderer: unknown) => {
    if (!ptRenderer || typeof ptRenderer !== 'object') return;
    const r = ptRenderer as {
      _fsQuad?: { material?: THREE.ShaderMaterial; dispose?: () => void };
      _blendQuad?: { material?: THREE.Material; dispose?: () => void };
      dispose?: () => void;
    };
    const ptMat = r._fsQuad?.material;
    if (ptMat?.uniforms) {
      for (const u of Object.values(ptMat.uniforms)) {
        disposeUniformTex(u?.value);
      }
      try {
        ptMat.dispose();
      } catch {
        // ignore
      }
    }
    try {
      r._blendQuad?.material?.dispose();
    } catch {
      // ignore
    }
    try {
      r.dispose?.();
    } catch {
      // ignore
    }
  };

  const internal = tracer as unknown as {
    _quad?: { dispose?: () => void; material?: THREE.Material };
    _pathTracer?: unknown;
    _lowResPathTracer?: unknown;
    _internalBackground?: { dispose?: () => void } | null;
    _colorBackground?: { dispose?: () => void } | null;
  };

  try {
    internal._quad?.material?.dispose();
    internal._quad?.dispose?.();
  } catch {
    // ignore
  }
  disposeRendererInternal(internal._pathTracer);
  disposeRendererInternal(internal._lowResPathTracer);
  try {
    internal._internalBackground?.dispose?.();
    internal._colorBackground?.dispose?.();
  } catch {
    // ignore
  }
}

/** Disposes and removes the cached WebGLPathTracer for a renderer (called on engine dispose/context loss) */
export function disposeCachedPathTracer(renderer: THREE.WebGLRenderer): void {
  const cached = tracerCache.get(renderer);
  if (!cached) return;
  tracerCache.delete(renderer);
  disposePathTracerCompletely(cached);
}

/**
 * 1-frame G-Buffer material outputting view-space normal (RGB) and linear camera depth (A).
 * Supports alpha-tested perforated panels (e.g., FormD T1 side/top mesh) when `alphaOpts` is supplied
 * so interior GPU/cooler normals shine cleanly through perforation holes (audit M3).
 */
function createGBufferMaterial(alphaOpts?: {
  alphaMap: THREE.Texture;
  alphaTest: number;
  uvTransform: THREE.Matrix3;
}): THREE.ShaderMaterial {
  if (!alphaOpts) {
    return new THREE.ShaderMaterial({
      side: THREE.DoubleSide,
      depthWrite: true,
      depthTest: true,
      vertexShader: /* glsl */ `
        varying vec3 vViewNormal;
        varying float vLinearDepth;
        void main() {
          vec4 mvPosition = modelViewMatrix * vec4(position, 1.0);
          vViewNormal = normalize(normalMatrix * normal);
          vLinearDepth = -mvPosition.z;
          gl_Position = projectionMatrix * mvPosition;
        }
      `,
      fragmentShader: /* glsl */ `
        varying vec3 vViewNormal;
        varying float vLinearDepth;
        void main() {
          vec3 n = normalize(vViewNormal);
          if (!gl_FrontFacing) n = -n;
          gl_FragColor = vec4(n, max(vLinearDepth, 0.001));
        }
      `,
    });
  }

  return new THREE.ShaderMaterial({
    side: THREE.DoubleSide,
    depthWrite: true,
    depthTest: true,
    uniforms: {
      tAlphaMap: { value: alphaOpts.alphaMap },
      uAlphaTest: { value: alphaOpts.alphaTest },
      uUvTransform: { value: alphaOpts.uvTransform.clone() },
    },
    vertexShader: /* glsl */ `
      uniform mat3 uUvTransform;
      varying vec3 vViewNormal;
      varying float vLinearDepth;
      varying vec2 vAlphaUv;
      void main() {
        vec4 mvPosition = modelViewMatrix * vec4(position, 1.0);
        vViewNormal = normalize(normalMatrix * normal);
        vLinearDepth = -mvPosition.z;
        vAlphaUv = (uUvTransform * vec3(uv, 1.0)).xy;
        gl_Position = projectionMatrix * mvPosition;
      }
    `,
    fragmentShader: /* glsl */ `
      uniform sampler2D tAlphaMap;
      uniform float uAlphaTest;
      varying vec3 vViewNormal;
      varying float vLinearDepth;
      varying vec2 vAlphaUv;
      void main() {
        float mask = texture2D(tAlphaMap, vAlphaUv).g;
        if (mask < uAlphaTest) discard;
        vec3 n = normalize(vViewNormal);
        if (!gl_FrontFacing) n = -n;
        gl_FragColor = vec4(n, max(vLinearDepth, 0.001));
      }
    `,
  });
}

/**
 * SVGF / Unity 6 HDRP style A-Trous Wavelet Joint Bilateral Denoiser pass:
 * - Guided by View Normal (pow(dot, 36)) + Linear Depth + Perceptual Reinhard Color distance
 * - Pass 0 heals isolated firefly spikes & 0/NaN dropouts relative to same-G-buffer neighbors
 *   WITHOUT clamping legitimate wide HDR highlights (audit M5)
 * - Sanitizes both RGB and Alpha against NaN/Inf (audit L3)
 * - Final pass applies unpremultiplied AgX tone mapping -> sRGB -> premultiplied alpha output
 */
function createATrousDenoiseMaterial(params: {
  finalOutput: boolean;
  transparent: boolean;
}): THREE.ShaderMaterial {
  return new THREE.ShaderMaterial({
    blending: THREE.NoBlending,
    transparent: params.finalOutput ? params.transparent : false,
    premultipliedAlpha: params.finalOutput ? params.transparent : false,
    depthWrite: false,
    depthTest: false,
    uniforms: {
      tColor: { value: null as THREE.Texture | null },
      tGBuffer: { value: null as THREE.Texture | null },
      stepSize: { value: 1.0 },
      liftPaper: { value: false },
      sigmaColor: { value: 0.125 },
      enableFireflyFilter: { value: 0.0 },
    },
    vertexShader: /* glsl */ `
      varying vec2 vUv;
      void main() {
        vUv = uv;
        gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
      }
    `,
    fragmentShader: /* glsl */ `
      uniform sampler2D tColor;
      uniform sampler2D tGBuffer;
      uniform float stepSize;
      uniform bool liftPaper;
      uniform float sigmaColor;
      uniform float enableFireflyFilter;
      varying vec2 vUv;

      vec4 sampleColor(vec2 uv) {
        vec4 px = texture2D(tColor, uv);
        if (any(isnan(px.rgb)) || any(isinf(px.rgb))) {
          px.rgb = vec3(0.0);
        }
        if (isnan(px.a) || isinf(px.a)) {
          px.a = 0.0;
        }
        return px;
      }

      // Perceptual compression so dark anodized aluminum and bright white sweep share equal edge precision
      vec3 toPerceptual(vec3 c) {
        vec3 clamped = max(c, vec3(0.0));
        return clamped / (vec3(1.0) + clamped);
      }

      void main() {
        vec2 texel = 1.0 / vec2(textureSize(tColor, 0));
        vec4 cCol = sampleColor(vUv);
        vec4 cGeo = texture2D(tGBuffer, vUv);
        vec3 cNorm = cGeo.xyz;
        float cDepth = cGeo.w;
        bool cHasGeo = cDepth > 0.0005;
        if (stepSize > 7.0 && cHasGeo) {
          gl_FragColor = cCol;
          return;
        }

        // Pass 0: G-buffer-aware 4-neighbor relative spike/dropout filter (preserves genuine HDR highlights, M5)
        if (enableFireflyFilter > 0.5) {
          vec3 nSum = vec3(0.0);
          float nW = 0.0;
          vec2 offs[4];
          offs[0] = vec2(texel.x, 0.0);
          offs[1] = vec2(-texel.x, 0.0);
          offs[2] = vec2(0.0, texel.y);
          offs[3] = vec2(0.0, -texel.y);
          for (int i = 0; i < 4; i++) {
            vec2 nuv = clamp(vUv + offs[i], vec2(0.0), vec2(1.0));
            vec4 nGeo = texture2D(tGBuffer, nuv);
            bool nHasGeo = nGeo.w > 0.0005;
            if (cHasGeo == nHasGeo) {
              float nw = 1.0;
              if (cHasGeo) {
                float nd = max(0.0, dot(cNorm, nGeo.xyz));
                float dd = abs(cDepth - nGeo.w) / max(cDepth * 0.05, 0.005);
                nw = step(0.85, nd) * step(dd, 1.0);
              }
              if (nw > 0.0) {
                vec3 nRgb = sampleColor(nuv).rgb;
                float nl = dot(nRgb, vec3(0.2126, 0.7152, 0.0722));
                if (nl > 1e-4) {
                  nSum += nRgb * nw;
                  nW += nw;
                }
              }
            }
          }
          if (nW >= 2.0) {
            vec3 nAvg = nSum / nW;
            float cLum = dot(cCol.rgb, vec3(0.2126, 0.7152, 0.0722));
            float nLum = dot(nAvg, vec3(0.2126, 0.7152, 0.0722));
            if (cLum > nLum * 2.4 + 0.45) {
              // Relative spike clamp: suppresses isolated fireflies while leaving broad HDR reflections intact
              cCol.rgb = mix(cCol.rgb, nAvg, 0.85);
            } else if (cLum < nLum * 0.18 && nLum > 0.08) {
              cCol.rgb = nAvg;
            }
          }
        }

        vec3 cPerc = toPerceptual(cCol.rgb);
        // In RGB the squared distance counts an achromatic fluctuation three times.
        // Use a broad first pass for noisy irradiance, then tighten around contact shadows.
        float sigma = cHasGeo ? sigmaColor : (stepSize < 1.5 ? 0.48 : 0.17);
        float invTwoSigmaCSq = 0.5 / max(sigma * sigma, 1e-5);
        float depthSigma = max(cDepth * 0.028 * stepSize, 0.0035);

        // 5x5 B3-spline A-Trous wavelet kernel weights
        float k[5];
        k[0] = 0.0625;
        k[1] = 0.25;
        k[2] = 0.375;
        k[3] = 0.25;
        k[4] = 0.0625;

        vec4 acc = vec4(0.0);
        float wSum = 0.0;

        for (int dy = -2; dy <= 2; dy++) {
          float ky = k[dy + 2];
          for (int dx = -2; dx <= 2; dx++) {
            float kSpatial = k[dx + 2] * ky;
            vec2 suv = clamp(vUv + vec2(float(dx), float(dy)) * stepSize * texel, vec2(0.0), vec2(1.0));
            vec4 sCol = (dx == 0 && dy == 0) ? cCol : sampleColor(suv);
            vec4 sGeo = texture2D(tGBuffer, suv);
            float sDepth = sGeo.w;
            bool sHasGeo = sDepth > 0.0005;

            float wGeo = 1.0;
            if (cHasGeo != sHasGeo) {
              wGeo = 0.0;
            } else if (cHasGeo) {
              float wNormal = pow(max(1e-4, dot(cNorm, sGeo.xyz)), 36.0);
              float wDepth = exp(-abs(cDepth - sDepth) / depthSigma);
              wGeo = wNormal * wDepth;
            }

            // Skip dead 0-dropout neighbors on bright surfaces during Pass 0
            float sLum = dot(sCol.rgb, vec3(0.2126, 0.7152, 0.0722));
            float cLumNow = dot(cCol.rgb, vec3(0.2126, 0.7152, 0.0722));
            if (enableFireflyFilter > 0.5 && sLum < 1e-4 && cLumNow > 0.08) {
              wGeo = 0.0;
            }

            vec3 dP = toPerceptual(sCol.rgb) - cPerc;
            float wColor = exp(-dot(dP, dP) * invTwoSigmaCSq);
            if (abs(cCol.a - sCol.a) > 0.1) wColor = 0.0;
            float w = kSpatial * wGeo * wColor;

            acc += sCol * w;
            wSum += w;
          }
        }

        vec4 result = wSum > 1e-6 ? (acc / wSum) : cCol;

        ${
          params.finalOutput
            ? /* glsl */ `
        float a = clamp(result.a, 0.0, 1.0);
        vec3 straightRgb = a > 1e-4 ? (result.rgb / a) : vec3(0.0);
        // Lift the paper by half a stop while keeping the contact shadow anchored.
        if (!cHasGeo && liftPaper) straightRgb *= 1.0 + 0.414 * smoothstep(0.12, 0.85, dot(straightRgb, vec3(0.2126, 0.7152, 0.0722)));
        gl_FragColor = vec4(straightRgb, a);
        #include <tonemapping_fragment>
        #include <colorspace_fragment>
        #include <premultiplied_alpha_fragment>
        `
            : /* glsl */ `
        gl_FragColor = result;
        `
        }
      }
    `,
  });
}

// Blend the overlapping strips in premultiplied alpha. Assemble columns into
// a row first so crossing seams get the same weights in both directions.
function joinView(
  dest: CanvasRenderingContext2D, src: HTMLCanvasElement,
  x: number, y: number, overlap: number, vertical: boolean
): void {
  const w = Math.min(src.width, dest.canvas.width - x);
  const h = Math.min(src.height, dest.canvas.height - y);
  if (!overlap) {
    dest.drawImage(src, x, y);
    return;
  }
  const sw = vertical ? w : overlap;
  const sh = vertical ? overlap : h;
  const prev = dest.getImageData(x, y, sw, sh);
  dest.clearRect(x, y, w, h);
  dest.drawImage(src, x, y);
  const next = dest.getImageData(x, y, sw, sh);
  const a = prev.data;
  const b = next.data;
  for (let i = 0; i < b.length; i += 4) {
    const d = vertical ? Math.floor(i / 4 / sw) : (i / 4) % sw;
    const t = (d + 0.5) / overlap;
    const wa = (1 - t) * a[i + 3];
    const wb = t * b[i + 3];
    if (wa + wb > 0) {
      for (let c = i; c < i + 3; c++) b[c] = (wa * a[c] + wb * b[c]) / (wa + wb);
    }
    b[i + 3] = wa + wb;
  }
  dest.putImageData(next, x, y);
}

const TILE_SUBDIVISION_LADDER: ReadonlyArray<readonly [number, number]> = [
  [4, 3],
  [6, 4],
  [8, 6],
  [10, 8],
  [12, 8],
];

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

  const preset = STUDIO_PRESETS[config.preset];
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
  const prevSize = new THREE.Vector2();
  renderer.getSize(prevSize);
  const prevPixelRatio = renderer.getPixelRatio();
  const prevScissorTest = renderer.getScissorTest();
  const prevAutoClear = renderer.autoClear;
  const prevClearColor = new THREE.Color();
  renderer.getClearColor(prevClearColor);
  const prevClearAlpha = renderer.getClearAlpha();
  const prevEnv = scene.environment;
  const prevBg = scene.background;
  const prevEnvIntensity = scene.environmentIntensity;

  const savedVis = new Map<THREE.Object3D, boolean>();
  const hideObj = (obj: THREE.Object3D) => {
    if (!savedVis.has(obj)) savedVis.set(obj, obj.visible);
    obj.visible = false;
  };

  for (const obj of hideObjects) hideObj(obj);
  for (const light of rasterLights) hideObj(light);
  if (effectiveTransparent) hideObj(roomRoot);

  scene.traverse((obj) => {
    if (obj.userData?.hideInPathtrace) {
      hideObj(obj);
    }
  });

  // Build physical studio area lights + 512x256 MIS HDR environment
  const [tr, tg, tb] = kelvinToTintRgb(config.colorTempK);
  const tint = new THREE.Color(tr, tg, tb);
  const ptLightGroup = new THREE.Group();
  ptLightGroup.name = 'pathtrace_studio_lights';

  const keyColor = new THREE.Color(preset.keyLight.color).multiply(tint);
  const keyArea = new ShapedAreaLight(
    keyColor,
    isDarkPreset ? preset.keyLight.intensity * 3.8 : preset.keyLight.intensity * 2.15,
    1.45,
    1.15
  );
  keyArea.position.set(...preset.keyLight.position);
  keyArea.lookAt(target);
  ptLightGroup.add(keyArea);

  const overheadArea = new ShapedAreaLight(
    new THREE.Color('#ffffff').multiply(tint),
    isDarkPreset ? 2.6 : 1.9,
    2.3,
    1.9
  );
  overheadArea.position.set(0.0, 1.48, 0.14);
  overheadArea.lookAt(target);
  ptLightGroup.add(overheadArea);

  if (config.preset === 'white-studio') {
    // A narrow rear strip defines the lip of the machined panels. Keep the
    // ceiling diffusion weaker than the key so adjacent faces stay distinct.
    const strip = new ShapedAreaLight(new THREE.Color('#fff6e9').multiply(tint), 8, 0.18, 0.84);
    strip.position.set(0.48, 0.46, -0.31);
    strip.lookAt(target);
    ptLightGroup.add(strip);
    keyArea.width = 0.92;
    keyArea.height = 1.18;
    keyArea.intensity = 6.4;
    overheadArea.intensity = 0.85;
  }
  scene.add(ptLightGroup);

  const studioHdr = createStudioHdrEquirect(config.preset, config.colorTempK);
  scene.environment = studioHdr;
  scene.environmentIntensity = preset.envIntensity * (config.preset === 'white-studio' ? 0.72 : 1.16);
  scene.background = effectiveTransparent ? null : studioHdr;

  const ptCam = options.enableDof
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
    ptCam.bokehSize = config.focalLengthMm / 8.0;
    ptCam.apertureBlades = 7;
  }

  const dequantizedAttrs: SavedAttrEntry[] = [];
  const restoreDequantizedAttrs = () => {
    while (dequantizedAttrs.length > 0) {
      const item = dequantizedAttrs.pop()!;
      item.geom.setAttribute(item.name, item.orig);
    }
  };

  const savedGlassMats: SavedGlassMatEntry[] = [];
  const glassMeshes: THREE.Mesh[] = [];
  const out = document.createElement('canvas');
  out.width = width;
  out.height = height;

  try {
    if (signal?.aborted) throw new DOMException('스냅샷 촬영을 취소했습니다.', 'AbortError');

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

    let tracer = tracerCache.get(renderer);
    if (!tracer) {
      tracer = new WebGLPathTracer(renderer);
      tracerCache.set(renderer, tracer);
    }

    const gen = (tracer as unknown as { _generator?: { bvhOptions?: Record<string, unknown> } })
      ._generator;
    if (gen) {
      gen.bvhOptions = { strategy: CENTER, maxLeafTris: 12 };
    }

    overrideGlassMaterialsForPathtrace(scene, savedGlassMats, glassMeshes);

    let tileLadderIdx = TILE_SUBDIVISION_LADDER.findIndex(
      ([c, r]) => c === gpuProfile.initialPtTiles[0] && r === gpuProfile.initialPtTiles[1]
    );
    if (tileLadderIdx < 0) tileLadderIdx = 1;
    let [tileCols, tileRows] = TILE_SUBDIVISION_LADDER[tileLadderIdx];

    // Reset the stratified sequence on camera changes (missing in upstream typings).
    (tracer as WebGLPathTracer & { stableNoise: boolean }).stableNoise = true;
    tracer.pausePathTracing = false;
    tracer.bounces = isMobile ? 2 : 3;
    tracer.transmissiveBounces = 6;
    tracer.multipleImportanceSampling = true;
    tracer.filterGlossyFactor = 0.5;
    tracer.renderDelay = 0;
    tracer.minSamples = 1;
    tracer.fadeDuration = 0;
    tracer.rasterizeScene = false;
    tracer.dynamicLowRes = false;
    tracer.renderToCanvas = false;
    tracer.synchronizeRenderSize = true;
    tracer.textureSize.set(isMobile ? 512 : 1024, isMobile ? 512 : 1024);
    tracer.tiles.set(tileCols, tileRows);

    onProgress?.({
      phase: 'preparing',
      percent: 10,
      detail: `Meshopt 정점 디코딩 및 BVH 가속 구조 생성 중 (${ptW}×${ptH})…`,
    });
    await nextFrame();

    dequantizeVisibleGeometries(scene, dequantizedAttrs);
    tracer.setScene(scene, ptCam);
    // Restore original compressed Meshopt BufferAttributes immediately after BVH CPU build
    // so the subsequent G-Buffer raster pass never uploads temporary Float32 VBOs to VRAM (audit M4).
    restoreDequantizedAttrs();

    onProgress?.({
      phase: 'rendering',
      percent: 22,
      detail: 'GPU 패스트레이싱 셰이더 준비 중…',
    });
    await nextFrame();

    if (signal?.aborted) throw new DOMException('스냅샷 촬영을 취소했습니다.', 'AbortError');

    const outCtx = out.getContext('2d', { willReadFrequently: true });
    if (!outCtx) throw new Error('Could not create 2D output canvas');
    const row = document.createElement('canvas');
    row.width = width;
    row.height = coreH + (padY ? 2 * feather : 0);
    const rowCtx = row.getContext('2d', { willReadFrequently: true });
    if (!rowCtx) throw new Error('Could not create snapshot row');
    let lastProgress = performance.now();
    const checkCapture = () => {
      if (signal?.aborted) throw new DOMException('스냅샷 촬영을 취소했습니다.', 'AbortError');
      if (gl.isContextLost()) throw new PathTraceContextLostError();
      if (performance.now() - lastProgress > 120_000) {
        throw new Error('패스트레이싱이 120초 동안 진행되지 않아 중단되었습니다.');
      }
    };

    for (let view = 0; view < viewCount; view++) {
      const x = (view % cols) * coreW;
      const y = Math.floor(view / cols) * coreH;
      ptCam.setViewOffset(width, height, x - padX, y - padY, ptW, ptH);
      tracer.updateCamera();
      // Adaptive GPU Pacing state (always start at 1 tile/batch until real GPU speed is measured, L1)
      const targetUtil = gpuMode === 'fast' ? 0.90 : 0.70;
      let tilesPerBatch = 1;
      let emaTileMs = 0;
      let completedDispatches = 0;
      let tdrSubdivisions = 0;
      let reported = 0;
      const modeLabel = gpuMode === 'fast' ? '빠른 모드' : '쾌적 모드';

      while (tracer.samples < targetSamples) {
        checkCapture();
        const before = tracer.samples;
        const totalTilesPerSample = tileCols * tileRows;
        const remainingSamples = Math.max(0, targetSamples - tracer.samples);
        const remainingTiles = Math.max(1, Math.ceil(remainingSamples * totalTilesPerSample));
        const dispatchCount = Math.min(tilesPerBatch, remainingTiles);

        const batchStart = performance.now();
        for (let b = 0; b < dispatchCount; b++) {
          tracer.renderSample();
        }
        const fence = gl.fenceSync(gl.SYNC_GPU_COMMANDS_COMPLETE, 0);
        if (!fence) {
          checkCapture();
          throw new Error('GPU 동기화를 시작할 수 없습니다.');
        }
        try {
          gl.flush();
          const pollMs = emaTileMs > 0 && emaTileMs < 12 ? 1 : 3;
          let status: number;
          do {
            await new Promise<void>((resolve) => setTimeout(resolve, pollMs));
            checkCapture();
            status = gl.clientWaitSync(fence, 0, 0);
          } while (status === gl.TIMEOUT_EXPIRED);
          if (status === gl.WAIT_FAILED) throw new Error('GPU 작업 완료 확인에 실패했습니다.');
        } finally {
          gl.deleteSync(fence);
        }

        const batchGpuMs = Math.max(1, performance.now() - batchStart);
        const measuredTileMs = batchGpuMs / dispatchCount;
        completedDispatches++;
        if (completedDispatches > 2) {
          emaTileMs = emaTileMs === 0 ? measuredTileMs : emaTileMs * 0.65 + measuredTileMs * 0.35;
        }

        if (
          completedDispatches >= 4 &&
          tracer.samples < 1.5 &&
          emaTileMs > 180 &&
          tdrSubdivisions < 2 &&
          tileLadderIdx < TILE_SUBDIVISION_LADDER.length - 1
        ) {
          tileLadderIdx++;
          [tileCols, tileRows] = TILE_SUBDIVISION_LADDER[tileLadderIdx];
          tilesPerBatch = 1;
          tdrSubdivisions++;
          tracer.tiles.set(tileCols, tileRows);
          tracer.reset();
          emaTileMs = 0;
          completedDispatches = 0;
          lastProgress = performance.now();
          onProgress?.({
            phase: 'rendering',
            percent: Math.round(24 + (view / viewCount) * 66),
            detail: `GPU 부하 보호: 타일 자동 세분화 (${tileCols}×${tileRows})…`,
          });
          await new Promise<void>((resolve) => setTimeout(resolve, 16));
          continue;
        }

        if (emaTileMs > 0 && emaTileMs < 12) {
          const targetBurstMs = gpuMode === 'fast' ? 36 : 22;
          tilesPerBatch = Math.max(1, Math.min(6, Math.floor(targetBurstMs / Math.max(2, emaTileMs))));
        } else if (emaTileMs > 40) {
          tilesPerBatch = 1;
        } else if (emaTileMs > 0) {
          tilesPerBatch = gpuMode === 'fast' ? 2 : 1;
        }

        if (tracer.samples > before) lastProgress = performance.now();
        const doneSamples = Math.floor(tracer.samples);
        if (doneSamples !== reported) {
          reported = doneSamples;
          onProgress?.({
            phase: 'rendering',
            percent: Math.round(24 + ((view + doneSamples / targetSamples) / viewCount) * 66),
            detail: `GPU 패스트레이싱 누적 중 (${view + 1}/${viewCount} 구역 · ${doneSamples} / ${targetSamples} 샘플 · ${ptW}×${ptH} · ${modeLabel})`,
          });
        }

        const desiredRestMs = batchGpuMs * ((1 - targetUtil) / targetUtil);
        const cooldownMs =
          gpuMode === 'fast'
            ? Math.round(Math.min(10, Math.max(2, desiredRestMs)))
            : Math.round(Math.min(28, Math.max(6, desiredRestMs)));
        await new Promise<void>((resolve) => setTimeout(resolve, cooldownMs));
      }
      checkCapture();

      onProgress?.({
        phase: 'finishing',
        percent: Math.round(24 + ((view + 1) / viewCount) * 66),
        detail: 'G-Buffer 기반 A-Trous 노이즈 제거 및 AgX 톤매핑 중…',
      });
      await nextFrame();

      // -------------------------------------------------------------------------
      // 1-frame Alpha-Aware Raster G-Buffer (View Normal + Linear Depth) +
      // 3-Pass A-Trous Wavelet Joint Bilateral Denoiser (Unity 6 HDRP / SVGF-style)
      // -------------------------------------------------------------------------
      const gBufferRT = new THREE.WebGLRenderTarget(ptW, ptH, {
        type: THREE.HalfFloatType,
        format: THREE.RGBAFormat,
        minFilter: THREE.NearestFilter,
        magFilter: THREE.NearestFilter,
        depthBuffer: true,
        stencilBuffer: false,
      });
      const pingRT = new THREE.WebGLRenderTarget(ptW, ptH, {
        type: THREE.HalfFloatType,
        format: THREE.RGBAFormat,
        minFilter: THREE.LinearFilter,
        magFilter: THREE.LinearFilter,
        depthBuffer: false,
        stencilBuffer: false,
      });
      const pongRT = new THREE.WebGLRenderTarget(ptW, ptH, {
        type: THREE.HalfFloatType,
        format: THREE.RGBAFormat,
        minFilter: THREE.LinearFilter,
        magFilter: THREE.LinearFilter,
        depthBuffer: false,
        stencilBuffer: false,
      });

      const opaqueGBufferMat = createGBufferMaterial();
      const alphaGBufferMatCache = new Map<string, THREE.ShaderMaterial>();
      const hdrPassMat = createATrousDenoiseMaterial({
        finalOutput: false,
        transparent: false,
      });
      const finalPassMat = createATrousDenoiseMaterial({
        finalOutput: true,
        transparent: effectiveTransparent,
      });
      const hdrQuad = new FullScreenQuad(hdrPassMat);
      const finalQuad = new FullScreenQuad(finalPassMat);

      const getGBufferMatForSource = (srcMat: THREE.Material): THREE.ShaderMaterial => {
        if (
          (srcMat instanceof THREE.MeshStandardMaterial ||
            srcMat instanceof THREE.MeshPhysicalMaterial) &&
          srcMat.alphaMap &&
          srcMat.alphaTest > 0
        ) {
          srcMat.alphaMap.updateMatrix();
          const cacheKey = `${srcMat.alphaMap.uuid}:${srcMat.alphaTest.toFixed(3)}`;
          let mat = alphaGBufferMatCache.get(cacheKey);
          if (!mat) {
            mat = createGBufferMaterial({
              alphaMap: srcMat.alphaMap,
              alphaTest: srcMat.alphaTest,
              uvTransform: srcMat.alphaMap.matrix,
            });
            alphaGBufferMatCache.set(cacheKey, mat);
          }
          return mat;
        }
        return opaqueGBufferMat;
      };

      // Swap materials per regular Mesh (supporting alpha-tested perforations) and temporarily hide
      // glass meshes, InstancedMesh, Lines, and Points during the 1-frame G-Buffer pass (audit M3).
      const gBufHiddenObjs: Array<{ obj: THREE.Object3D; vis: boolean }> = [];
      const gBufSwappedMats: Array<{ mesh: THREE.Mesh; mat: THREE.Material | THREE.Material[] }> = [];
      const glassSet = new Set<THREE.Object3D>(glassMeshes);

      try {
        // Leave the seamless sweep at depth zero so it can be filtered independently.
        if (whiteSweep) {
          gBufHiddenObjs.push({ obj: roomRoot, vis: roomRoot.visible });
          roomRoot.visible = false;
        }
        scene.traverseVisible((obj) => {
          if (
            glassSet.has(obj) ||
            obj instanceof THREE.InstancedMesh ||
            obj instanceof THREE.Line ||
            obj instanceof THREE.Points
          ) {
            gBufHiddenObjs.push({ obj, vis: obj.visible });
            obj.visible = false;
            return;
          }
          if (obj instanceof THREE.Mesh) {
            gBufSwappedMats.push({ mesh: obj, mat: obj.material });
            obj.material = Array.isArray(obj.material)
              ? obj.material.map((m) => getGBufferMatForSource(m))
              : getGBufferMatForSource(obj.material);
          }
        });

        const prevSceneBgForGBuf: THREE.Scene["background"] = scene.background;
        scene.background = null;
        try {
          renderer.setRenderTarget(gBufferRT);
          renderer.setScissorTest(false);
          renderer.setViewport(0, 0, ptW, ptH);
          renderer.autoClear = true;
          renderer.setClearColor(0x000000, 0);
          renderer.clear(true, true, true);
          renderer.render(scene, ptCam);
        } finally {
          scene.background = prevSceneBgForGBuf;
        }
      } finally {
        for (const item of gBufSwappedMats) {
          item.mesh.material = item.mat;
        }
        for (const item of gBufHiddenObjs) {
          item.obj.visible = item.vis;
        }
      }

      try {
        // Tighter perceptual sigma prevents coplanar two-tone seam bleed while keeping studio sweep smooth (M2)
        const baseSigmaC = targetSamples >= 96 ? 0.095 : targetSamples >= 48 ? 0.125 : 0.145;
        const step2 = targetSamples <= 24 ? 3.0 : 4.0;

        // Pass 0 (stepSize = 1) + Relative firefly & 0-dropout filter -> pingRT
        hdrPassMat.uniforms.tColor.value = tracer.target.texture;
        hdrPassMat.uniforms.tGBuffer.value = gBufferRT.texture;
        hdrPassMat.uniforms.stepSize.value = 1.0;
        hdrPassMat.uniforms.sigmaColor.value = baseSigmaC;
        hdrPassMat.uniforms.enableFireflyFilter.value = 1.0;
        renderer.setRenderTarget(pingRT);
        renderer.setScissorTest(false);
        renderer.setViewport(0, 0, ptW, ptH);
        hdrQuad.render(renderer);

        // Pass 1 (stepSize = 2) -> pongRT
        hdrPassMat.uniforms.tColor.value = pingRT.texture;
        hdrPassMat.uniforms.stepSize.value = 2.0;
        hdrPassMat.uniforms.sigmaColor.value = baseSigmaC * 0.88;
        hdrPassMat.uniforms.enableFireflyFilter.value = 0.0;
        renderer.setRenderTarget(pongRT);
        renderer.setScissorTest(false);
        renderer.setViewport(0, 0, ptW, ptH);
        hdrQuad.render(renderer);

        // One extra wide pass for the sweep only. Never diffuse through the case silhouette.
        if (whiteSweep) {
          hdrPassMat.uniforms.tColor.value = pongRT.texture;
          hdrPassMat.uniforms.stepSize.value = 8;
          renderer.setRenderTarget(pingRT);
          hdrQuad.render(renderer);
        }
        // Final detail pass and tone mapping.
        finalPassMat.uniforms.liftPaper.value = whiteSweep;
        finalPassMat.uniforms.tColor.value = whiteSweep ? pingRT.texture : pongRT.texture;
        finalPassMat.uniforms.tGBuffer.value = gBufferRT.texture;
        finalPassMat.uniforms.stepSize.value = step2;
        finalPassMat.uniforms.sigmaColor.value = baseSigmaC * 0.78;
        finalPassMat.uniforms.enableFireflyFilter.value = 0.0;
        renderer.setRenderTarget(null);
        renderer.setScissorTest(false);
        renderer.setViewport(0, 0, ptW, ptH);
        renderer.autoClear = true;
        if (effectiveTransparent) {
          renderer.setClearColor(0x000000, 0);
        }
        renderer.clear(true, true, true);
        finalQuad.render(renderer);
      } finally {
        renderer.setRenderTarget(null);
        hdrQuad.dispose();
        finalQuad.dispose();
        hdrPassMat.dispose();
        finalPassMat.dispose();
        opaqueGBufferMat.dispose();
        for (const m of alphaGBufferMatCache.values()) {
          m.dispose();
        }
        gBufferRT.dispose();
        pingRT.dispose();
        pongRT.dispose();
      }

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
    // Always unbind any temporary render target before restoring renderer state or falling back (M7)
    renderer.setRenderTarget(null);

    // Restore original raster glass material properties
    for (const item of savedGlassMats) {
      item.mat.color.copy(item.color);
      item.mat.metalness = item.metalness;
      item.mat.roughness = item.roughness;
      item.mat.opacity = item.opacity;
      item.mat.transparent = item.transparent;
      item.mat.transmission = item.transmission;
      item.mat.ior = item.ior;
      item.mat.clearcoat = item.clearcoat;
      item.mat.clearcoatRoughness = item.clearcoatRoughness;
      item.mat.envMapIntensity = item.envMapIntensity;
      item.mat.needsUpdate = true;
    }

    // Idempotent safety net if an error occurred before restoreDequantizedAttrs() ran
    restoreDequantizedAttrs();

    scene.remove(ptLightGroup);
    scene.environment = prevEnv;
    scene.background = prevBg;
    scene.environmentIntensity = prevEnvIntensity;
    studioHdr.dispose();

    for (const [obj, vis] of savedVis.entries()) {
      obj.visible = vis;
    }

    renderer.setScissorTest(prevScissorTest);
    renderer.autoClear = prevAutoClear;
    renderer.setClearColor(prevClearColor, prevClearAlpha);
    renderer.setPixelRatio(prevPixelRatio);
    renderer.setSize(prevSize.x, prevSize.y, false);
  }
}

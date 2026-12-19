import * as THREE from 'three';
import type { ProceduralEquirectTexture } from 'three-gpu-pathtracer';
import { STUDIO_PRESETS, kelvinToTintRgb } from '../domain/presets';
import type { StudioConfig } from '../domain/types';

/**
 * Generates a high-contrast 512x256 HDR equirectangular studio softbox environment map tailored
 * to the active preset and color temperature with a zenith pole guard to prevent MIS NaN dropouts.
 */
export function fillStudioHdrEquirect(
  tex: ProceduralEquirectTexture,
  presetId: StudioConfig['preset'],
  colorTempK: number
): void {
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
}

/**
 * 1-frame G-Buffer material outputting view-space normal (RGB) and linear camera depth (A).
 * Supports alpha-tested perforated panels (e.g., FormD T1 side/top mesh) when `alphaOpts` is supplied
 * so interior GPU/cooler normals shine cleanly through perforation holes (audit M3).
 */
export function createGBufferMaterial(alphaOpts?: {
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
export function createATrousDenoiseMaterial(params: {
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

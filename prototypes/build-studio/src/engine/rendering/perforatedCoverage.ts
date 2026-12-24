import * as THREE from 'three';

const ANISOTROPY = 8; // the renderer clamps this to what the GPU supports

/**
 * Hole test for perforated sheets. `alphaTest` alone turns a distant grid into a solid sheet: mipmaps average
 * the holes to one mid alpha that is entirely above (or below) the cutoff. three's own alphaToCoverage chunk
 * does the same, because it re-sharpens that flat alpha around `alphaTest`. Here the cutoff only applies while
 * texels are magnified; once minified, the averaged alpha is the metal fraction and is used as coverage.
 */
const HOLE_TEST = /* glsl */ `
#if defined( USE_ALPHATEST ) && defined( ALPHA_TO_COVERAGE ) && ( defined( USE_MAP ) || defined( USE_ALPHAMAP ) )
{
  #ifdef USE_ALPHAMAP
    vec2 holeTexel = vAlphaMapUv * vec2( textureSize( alphaMap, 0 ) );
  #else
    vec2 holeTexel = vMapUv * vec2( textureSize( map, 0 ) );
  #endif
  vec2 holeDx = dFdx( holeTexel );
  vec2 holeDy = dFdy( holeTexel );
  float holeLod = 0.5 * log2( max( max( dot( holeDx, holeDx ), dot( holeDy, holeDy ) ), 1e-8 ) );
  float holeMinified = clamp( holeLod + 1.0, 0.0, 1.0 );
  float holeEdge = clamp( max( fwidth( diffuseColor.a ), holeMinified ), 1e-3, 1.0 );
  if ( perfSampleCoverage > 0.5 ) {
    float holeCutoff = mix( alphaTest, 0.5, holeMinified );
    diffuseColor.a = clamp( ( diffuseColor.a - holeCutoff ) / holeEdge + 0.5, 0.0, 1.0 );
    if ( diffuseColor.a < 0.004 ) discard;
  } else {
    // No usable MSAA coverage: dither the same ratio per pixel (interleaved gradient noise).
    float holeNoise = fract( 52.9829189 * fract( dot( gl_FragCoord.xy, vec2( 0.06711056, 0.00583715 ) ) ) );
    if ( diffuseColor.a < mix( alphaTest, holeNoise, holeMinified ) ) discard;
    diffuseColor.a = 1.0;
  }
}
#elif defined( USE_ALPHATEST )
  // X-ray blends the sampled mask with opacity. A fixed cutoff would erase the whole panel.
  if ( diffuseColor.a <= 0.0 ) discard;
#endif
`;

const canvasAntialias = new WeakMap<THREE.WebGLRenderer, boolean>();

/** Sample coverage needs MSAA, and an opaque backdrop because the coverage value also lands in dst alpha. */
function canUseSampleCoverage(renderer: THREE.WebGLRenderer, scene: THREE.Scene): boolean {
  if (scene.userData.transparentCapture) return false;
  const target = renderer.getRenderTarget();
  if (target) return target.samples > 0;
  let antialias = canvasAntialias.get(renderer);
  if (antialias === undefined) {
    antialias = renderer.getContext().getContextAttributes()?.antialias === true;
    canvasAntialias.set(renderer, antialias);
  }
  return antialias;
}

/** Off for the X-ray shell, which blends normally and must not multiply opacity by coverage. */
export function setPerforatedCoverage(material: THREE.Material, enabled: boolean): void {
  material.alphaToCoverage = enabled;
  material.blending = enabled ? THREE.CustomBlending : THREE.NormalBlending;
}

/** Makes an opaque, alpha-tested material keep its open-area ratio at any distance. */
export function enablePerforatedCoverage(material: THREE.MeshStandardMaterial): void {
  const holes = material.alphaMap ?? material.map;
  if (!holes) return;
  holes.anisotropy = Math.max(holes.anisotropy, ANISOTROPY);

  // Color replaces dst; alpha adds to it, so the canvas stays opaque behind partially covered pixels.
  material.blendSrc = THREE.OneFactor;
  material.blendDst = THREE.ZeroFactor;
  material.blendSrcAlpha = THREE.OneFactor;
  material.blendDstAlpha = THREE.OneFactor;
  setPerforatedCoverage(material, true);

  const sampleCoverage = { value: 0 };
  material.userData.perforatedCoverage = true;
  material.onBeforeRender = (renderer, scene) => {
    sampleCoverage.value = canUseSampleCoverage(renderer, scene) ? 1 : 0;
  };
  material.onBeforeCompile = (shader) => {
    shader.uniforms.perfSampleCoverage = sampleCoverage;
    shader.fragmentShader = 'uniform float perfSampleCoverage;\n' +
      shader.fragmentShader.replace('#include <alphatest_fragment>', HOLE_TEST);
  };
  // meshBatcher may chain its occlusion patch onto this one.
  material.customProgramCacheKey = () => `perforated:${material.userData.bakedOcclusion === true}`;
}

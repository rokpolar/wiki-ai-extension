import * as THREE from 'three';
import { FullScreenQuad } from 'three/examples/jsm/postprocessing/Pass.js';
import type { WebGLPathTracer } from 'three-gpu-pathtracer';
import { createATrousDenoiseMaterial, createGBufferMaterial } from '../pathtracerShaders';

export interface DenoiseParams {
  renderer: THREE.WebGLRenderer;
  scene: THREE.Scene;
  ptCam: THREE.PerspectiveCamera;
  tracer: WebGLPathTracer;
  roomRoot: THREE.Object3D;
  glassMeshes: Iterable<THREE.Object3D>;
  ptW: number;
  ptH: number;
  targetSamples: number;
  whiteSweep: boolean;
  effectiveTransparent: boolean;
}

/**
 * 1-frame Alpha-Aware Raster G-Buffer (View Normal + Linear Depth) +
 * 3-Pass A-Trous Wavelet Joint Bilateral Denoiser (Unity 6 HDRP / SVGF-style).
 * Writes the tone-mapped result to the renderer's default framebuffer.
 */
export function denoiseToCanvas(p: DenoiseParams): void {
  const {
    renderer, scene, ptCam, tracer, roomRoot, glassMeshes,
    ptW, ptH, targetSamples, whiteSweep, effectiveTransparent,
  } = p;
  const resources: Array<{ dispose(): void }> = [];
  const track = <T extends { dispose(): void }>(resource: T): T => {
    resources.push(resource);
    return resource;
  };
  try {
    const gBufferRT = track(new THREE.WebGLRenderTarget(ptW, ptH, {
      type: THREE.HalfFloatType,
      format: THREE.RGBAFormat,
      minFilter: THREE.NearestFilter,
      magFilter: THREE.NearestFilter,
      depthBuffer: true,
      stencilBuffer: false,
    }));
    const pingRT = track(new THREE.WebGLRenderTarget(ptW, ptH, {
      type: THREE.HalfFloatType,
      format: THREE.RGBAFormat,
      minFilter: THREE.LinearFilter,
      magFilter: THREE.LinearFilter,
      depthBuffer: false,
      stencilBuffer: false,
    }));
    const pongRT = track(new THREE.WebGLRenderTarget(ptW, ptH, {
      type: THREE.HalfFloatType,
      format: THREE.RGBAFormat,
      minFilter: THREE.LinearFilter,
      magFilter: THREE.LinearFilter,
      depthBuffer: false,
      stencilBuffer: false,
    }));

    const opaqueGBufferMat = track(createGBufferMaterial());
    const alphaGBufferMatCache = new Map<string, THREE.ShaderMaterial>();
    const hdrPassMat = track(createATrousDenoiseMaterial({
      finalOutput: false,
      transparent: false,
    }));
    const finalPassMat = track(createATrousDenoiseMaterial({
      finalOutput: true,
      transparent: effectiveTransparent,
    }));
    const quad = track(new FullScreenQuad(hdrPassMat));

    const getGBufferMatForSource = (srcMat: THREE.Material): THREE.ShaderMaterial => {
      if (
        (srcMat instanceof THREE.MeshStandardMaterial ||
          srcMat instanceof THREE.MeshPhysicalMaterial) &&
        srcMat.alphaMap &&
        srcMat.alphaTest > 0
      ) {
        const { alphaMap } = srcMat;
        const cacheKey = `${alphaMap.uuid}:${srcMat.alphaTest.toFixed(3)}`;
        let mat = alphaGBufferMatCache.get(cacheKey);
        if (!mat) {
          const { offset, repeat, rotation, center } = alphaMap;
          const uvTransform = new THREE.Matrix3().setUvTransform(
            offset.x, offset.y, repeat.x, repeat.y, rotation, center.x, center.y
          );
          mat = track(createGBufferMaterial({ alphaMap, alphaTest: srcMat.alphaTest, uvTransform }));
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
    quad.render(renderer);

    // Pass 1 (stepSize = 2) -> pongRT
    hdrPassMat.uniforms.tColor.value = pingRT.texture;
    hdrPassMat.uniforms.stepSize.value = 2.0;
    hdrPassMat.uniforms.sigmaColor.value = baseSigmaC * 0.88;
    hdrPassMat.uniforms.enableFireflyFilter.value = 0.0;
    renderer.setRenderTarget(pongRT);
    renderer.setScissorTest(false);
    renderer.setViewport(0, 0, ptW, ptH);
    quad.render(renderer);

    // One extra wide pass for the sweep only. Never diffuse through the case silhouette.
    if (whiteSweep) {
      hdrPassMat.uniforms.tColor.value = pongRT.texture;
      hdrPassMat.uniforms.stepSize.value = 8;
      renderer.setRenderTarget(pingRT);
      quad.render(renderer);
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
    quad.material = finalPassMat;
    quad.render(renderer);
  } finally {
    try {
      renderer.setRenderTarget(null);
    } finally {
      for (const resource of resources.reverse()) resource.dispose();
    }
  }
}

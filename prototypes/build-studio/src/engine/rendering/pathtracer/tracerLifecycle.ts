import * as THREE from 'three';
import { CENTER } from 'three-mesh-bvh';
import { WebGLPathTracer } from 'three-gpu-pathtracer';

/**
 * Per-renderer singleton cache (H1):
 * Reusing one WebGLPathTracer instance per WebGLRenderer avoids ~100MB+ GPU texture leaks per
 * capture and eliminates multi-second shader recompilation on subsequent snapshots.
 */
const tracerCache = new WeakMap<THREE.WebGLRenderer, WebGLPathTracer>();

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

/** Returns the cached tracer for this renderer (creating it on first use) with BVH options applied. */
export function getOrCreatePathTracer(renderer: THREE.WebGLRenderer): WebGLPathTracer {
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
  return tracer;
}

export function configurePathTracer(
  tracer: WebGLPathTracer,
  isMobile: boolean,
  tileCols: number,
  tileRows: number
): void {
  // Reset the stratified sequence on camera changes (missing in upstream typings).
  (tracer as WebGLPathTracer & { stableNoise: boolean }).stableNoise = true;
  tracer.pausePathTracing = false;
  tracer.bounces = isMobile ? 2 : 4;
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
}

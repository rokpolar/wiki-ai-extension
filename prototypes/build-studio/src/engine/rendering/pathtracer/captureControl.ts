/** Dedicated error so StudioEngine never falls back to raster SSAA on a lost WebGL context (M1) */
export class PathTraceContextLostError extends Error {
  constructor(message = '패스트레이싱 중 WebGL 컨텍스트가 손실되었습니다.') {
    super(message);
    this.name = 'PathTraceContextLostError';
  }
}

export function createAbortError(): DOMException {
  return new DOMException('스냅샷 촬영을 취소했습니다.', 'AbortError');
}

/**
 * Yields to paint when visible, with a 60ms timeout fallback so switching to a background tab
 * never hangs capture preparation indefinitely (audit M6).
 */
export function nextFrame(): Promise<void> {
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

export function sleep(ms: number): Promise<void> {
  return new Promise<void>((resolve) => setTimeout(resolve, ms));
}

/** Builds the per-capture guard that throws on abort, context loss, or a 120s stall. */
export function createCaptureGuard(gl: WebGL2RenderingContext, signal?: AbortSignal) {
  let lastProgress = performance.now();
  return {
    markProgress(): void {
      lastProgress = performance.now();
    },
    check(): void {
      if (signal?.aborted) throw createAbortError();
      if (gl.isContextLost()) throw new PathTraceContextLostError();
      if (performance.now() - lastProgress > 120_000) {
        throw new Error('패스트레이싱이 120초 동안 진행되지 않아 중단되었습니다.');
      }
    },
  };
}

export type CaptureGuard = ReturnType<typeof createCaptureGuard>;

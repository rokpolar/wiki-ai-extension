import type { WebGLPathTracer } from 'three-gpu-pathtracer';
import type { PathtraceGpuMode, SnapshotProgress } from '../../domain/types';
import { sleep, type CaptureGuard } from './captureControl';

export const TILE_SUBDIVISION_LADDER: ReadonlyArray<readonly [number, number]> = [
  [4, 3],
  [6, 4],
  [8, 6],
  [10, 8],
  [12, 8],
];

/** Mutable tile subdivision state shared across views (TDR protection persists between views). */
export interface TileState {
  ladderIdx: number;
  cols: number;
  rows: number;
}

export function initialTileState(initialPtTiles: readonly [number, number]): TileState {
  let ladderIdx = TILE_SUBDIVISION_LADDER.findIndex(
    ([c, r]) => c === initialPtTiles[0] && r === initialPtTiles[1]
  );
  if (ladderIdx < 0) ladderIdx = 1;
  const [cols, rows] = TILE_SUBDIVISION_LADDER[ladderIdx];
  return { ladderIdx, cols, rows };
}

export interface AccumulateParams {
  tracer: WebGLPathTracer;
  gl: WebGL2RenderingContext;
  guard: CaptureGuard;
  tiles: TileState;
  targetSamples: number;
  gpuMode: PathtraceGpuMode;
  view: number;
  viewCount: number;
  ptW: number;
  ptH: number;
  onProgress?: (progress: SnapshotProgress) => void;
}

/**
 * Progressive sample accumulation for one view with adaptive GPU pacing,
 * fence-based GPU sync and TDR-protective tile subdivision.
 */
export async function accumulateView(p: AccumulateParams): Promise<void> {
  const { tracer, gl, guard, tiles, targetSamples, gpuMode, view, viewCount, ptW, ptH, onProgress } = p;
  const checkCapture = guard.check;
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
    const totalTilesPerSample = tiles.cols * tiles.rows;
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
        await sleep(pollMs);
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
      tiles.ladderIdx < TILE_SUBDIVISION_LADDER.length - 1
    ) {
      tiles.ladderIdx++;
      [tiles.cols, tiles.rows] = TILE_SUBDIVISION_LADDER[tiles.ladderIdx];
      tilesPerBatch = 1;
      tdrSubdivisions++;
      tracer.tiles.set(tiles.cols, tiles.rows);
      tracer.reset();
      emaTileMs = 0;
      completedDispatches = 0;
      guard.markProgress();
      onProgress?.({
        phase: 'rendering',
        percent: Math.round(24 + (view / viewCount) * 66),
        detail: `GPU 부하 보호: 타일 자동 세분화 (${tiles.cols}×${tiles.rows})…`,
      });
      await sleep(16);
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

    if (tracer.samples > before) guard.markProgress();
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
    await sleep(cooldownMs);
  }
  checkCapture();
}

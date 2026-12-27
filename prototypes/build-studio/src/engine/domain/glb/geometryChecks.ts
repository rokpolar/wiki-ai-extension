import type { GlbValidationCheck, TargetDimensionsMm } from './types';

/**
 * Computes the best injective axis assignment between 1..3 target dimensions and
 * the 3 measured bounding-box dimensions (so partial specs like height-only work accurately).
 */
function minAxisAssignmentError(actual3: [number, number, number], targets: number[]): number {
  const perms: [number, number, number][] = [
    [0, 1, 2],
    [0, 2, 1],
    [1, 0, 2],
    [1, 2, 0],
    [2, 0, 1],
    [2, 1, 0],
  ];
  let best = Number.POSITIVE_INFINITY;
  for (const p of perms) {
    let maxErr = 0;
    for (let i = 0; i < targets.length; i++) {
      maxErr = Math.max(maxErr, Math.abs(actual3[p[i]] - targets[i]));
    }
    if (maxErr < best) best = maxErr;
  }
  return best;
}

/** Units/bbox sanity (full size), DB dimension comparison (body only), and negative/non-unit scale checks. */
export function geometryChecks(
  dimsMm: [number, number, number],
  bodyDimsMm: [number, number, number],
  targetDims: TargetDimensionsMm | undefined,
  hasNegativeScale: boolean,
  nonUnitScaleNodes: number
): GlbValidationCheck[] {
  const checks: GlbValidationCheck[] = [];
  // 1. Scale / Unit sanity check
  const maxDim = Math.max(...dimsMm);
  const minDim = Math.min(...dimsMm);
  if (maxDim > 2000) {
    checks.push({
      id: 'units',
      label: '단위 및 바운딩 박스 (1 unit = 1m)',
      severity: 'fail',
      detail: `실측 ${dimsMm.join(' × ')} mm — Blender mm 단위를 ×0.001 변환 없이 내보낸 것으로 보입니다.`,
    });
  } else if (maxDim < 5 || minDim <= 0) {
    checks.push({
      id: 'units',
      label: '단위 및 바운딩 박스 (1 unit = 1m)',
      severity: 'fail',
      detail: `실측 ${dimsMm.join(' × ')} mm — 모델 크기가 비정상적으로 작습니다.`,
    });
  } else {
    checks.push({
      id: 'units',
      label: '단위 및 바운딩 박스 (1 unit = 1m)',
      severity: 'pass',
      detail: `실측 W ${dimsMm[0]} × H ${dimsMm[1]} × D ${dimsMm[2]} mm (glTF 미터 단위 정상)`,
    });
  }

  // 2. Target DB dimension comparison (±5mm pass, ±60mm warn, >60mm fail; same as the server)
  const expectedList = [targetDims?.widthMm, targetDims?.heightMm, targetDims?.depthMm].filter(
    (v): v is number => typeof v === 'number' && Number.isFinite(v) && v > 0
  );
  if (expectedList.length > 0 && maxDim <= 2000) {
    const diffRounded = Number(minAxisAssignmentError(bodyDimsMm, expectedList).toFixed(1));
    if (diffRounded <= 5) {
      checks.push({
        id: 'db-dims',
        label: 'SFFWiki DB 실측 치수 대조 (±5mm)',
        severity: 'pass',
        detail: `최대 오차 ${diffRounded}mm (목표 ${expectedList.join(' / ')} mm 이내 일치)`,
      });
    } else if (diffRounded <= 60) {
      checks.push({
        id: 'db-dims',
        label: 'SFFWiki DB 실측 치수 대조 (±5mm)',
        severity: 'warn',
        detail: `최대 오차 ${diffRounded}mm — 스펙(${expectedList.join(' / ')} mm)과 다소 차이가 있습니다.`,
      });
    } else {
      checks.push({
        id: 'db-dims',
        label: 'SFFWiki DB 실측 치수 대조 (±5mm)',
        severity: 'fail',
        detail: `최대 오차 ${diffRounded}mm 초과 — 목표 스펙(${expectedList.join(' / ')} mm)과 모델 치수를 확인하세요.`,
      });
    }
  }

  // 3. Negative scale & Apply Scale
  if (hasNegativeScale) {
    checks.push({
      id: 'scale',
      label: '트랜스폼 & 면 방향 (음수 스케일 금지)',
      severity: 'fail',
      detail: '음수 스케일 또는 행렬식 < 0 노드가 감지되었습니다. Blender에서 Apply Scale 후 노멀을 재계산하세요.',
    });
  } else if (nonUnitScaleNodes > 0) {
    checks.push({
      id: 'scale',
      label: '트랜스폼 & 면 방향 (Apply Scale)',
      severity: 'warn',
      detail: `스케일이 (1,1,1)이 아닌 노드 ${nonUnitScaleNodes}개 감지 — Export 전 Apply Scale 권장.`,
    });
  } else {
    checks.push({
      id: 'scale',
      label: '트랜스폼 & 면 방향 (Apply Scale)',
      severity: 'pass',
      detail: '음수 스케일 없음, 모든 노드 스케일 정상.',
    });
  }
  return checks;
}

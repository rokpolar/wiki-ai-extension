import type * as THREE from 'three';
import {
  ASSET_COMPAT_RULES, GPU_SOCKET_INTERFACES, KNOWN_SOCKET_INTERFACES, MOBO_SOCKET_INTERFACES, SANDBOX_CATEGORY_BUDGETS,
  acceptedMountInterfaces, canonicalMountInterface, validFanExtras,
} from './rules';
import { caseFinishesCheck } from './caseFinishes';
import type { SceneInspection } from './sceneInspection';
import type { DatumBoundsCheck, GlbValidationCheck, SandboxAssetCategory } from './types';

/** Mechanical Datum Contract v2: origin window, mate_primary, required nodes, fan sockets, case extras, finishes. */
export function datumChecks(
  category: SandboxAssetCategory,
  scene: Pick<SceneInspection, 'minMm' | 'maxMm' | 'mateNode' | 'socketNodes' | 'positions' | 'bbox' | 'fanSockets' | 'extraLabelCount' | 'motionWarnings'>
    & Partial<Pick<SceneInspection, 'bareSockets'>>
): GlbValidationCheck[] {
  const budget = SANDBOX_CATEGORY_BUDGETS[category];
  const { minMm, maxMm, socketNodes, positions, bbox, fanSockets, extraLabelCount } = scene;
  const mateNode: THREE.Object3D | undefined = scene.mateNode;
  const checks: GlbValidationCheck[] = [];
  // Mechanical Datum Contract v2: windows on the datum-frame AABB (millimetres, parts are already in their datum)
  const axisValue = (check: DatumBoundsCheck) => {
    const i = 'xyz'.indexOf(check.axis);
    const lo = minMm[i];
    const hi = maxMm[i];
    return check.bound === 'min' ? lo : check.bound === 'max' ? hi : check.bound === 'center' ? (lo + hi) / 2 : hi - lo;
  };
  const violated = budget.originCheck.checks.filter((check) => {
    const [lo, hi] = check.rangeMm;
    const value = axisValue(check);
    return (lo !== null && value < lo) || (hi !== null && value > hi);
  });
  checks.push({
    id: 'origin', label: '원점 및 방향', severity: violated.length === 0 ? 'pass' : 'warn',
    detail: `${budget.originSummary} / ${budget.orientationSummary} / 범위 [${minMm}] ~ [${maxMm}] mm` +
      (violated.length ? ` / 벗어남: ${violated.map((c) => `${c.axis}.${c.bound}=${Number(axisValue(c).toFixed(1))}`).join(', ')}` : ''),
  });

  // mate_primary == local origin, identity rotation, unit scale, matching mountInterface (datum v2)
  const datum = ASSET_COMPAT_RULES.datumNodes;
  const mateProblems: string[] = [];
  if (!mateNode) {
    mateProblems.push(`${datum.mate} 누락`);
  } else {
    const world = mateNode.matrixWorld.elements;
    const identity = [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1];
    if (world.some((v, i) => Math.abs(v - identity[i]) > 1e-6)) {
      mateProblems.push(`${datum.mate}가 원점/단위 회전이 아닙니다 (모델 원점이 곧 결착점이어야 합니다)`);
    }
    const accepted = acceptedMountInterfaces(category);
    if (!accepted.includes(canonicalMountInterface(mateNode.userData.mountInterface))) {
      mateProblems.push(`mountInterface ${JSON.stringify(mateNode.userData.mountInterface)} ∉ [${accepted.join(', ')}]`);
    }
    if (mateNode.userData.assetSpecVersion !== datum.assetSpecVersion) {
      mateProblems.push(`assetSpecVersion ≠ ${datum.assetSpecVersion}`);
    }
  }
  // Like the server: sockets without extras are left to the checks below, and a board socket is known by its name.
  const unknownSockets = socketNodes
    .filter((obj) => !scene.bareSockets?.has(obj)
      && !(obj.name.startsWith('socket_mobo_') && obj.userData.mountInterface === undefined))
    .filter((obj) => !KNOWN_SOCKET_INTERFACES.has(obj.userData.mountInterface))
    .map((obj) => obj.name);
  checks.push({
    id: 'datum',
    label: '메카니컬 데이텀 v2 (mate_primary)',
    severity: mateProblems.length ? 'fail' : unknownSockets.length ? 'warn' : 'pass',
    detail: mateProblems.join(' / ') || (unknownSockets.length
      ? `소켓 extras.mountInterface 누락/미등록: ${unknownSockets.join(', ')}`
      : `${datum.mate} 원점 일치 / ${mateNode?.userData.mountInterface}`),
  });

  // An exact node name, or a family such as `socket_mobo_*`. A board socket may not declare another interface.
  const hasRequiredNode = (pattern: string): boolean => {
    if (!pattern.endsWith('*')) return positions.has(pattern);
    const prefix = pattern.slice(0, -1);
    return [...positions.keys()].some((name) => {
      if (!name.startsWith(prefix) || !/^[a-z0-9_]+$/.test(name.slice(prefix.length))) return false;
      const declared = socketNodes.find((obj) => obj.name === name)?.userData.mountInterface;
      return pattern !== 'socket_mobo_*' || declared === undefined || MOBO_SOCKET_INTERFACES.has(declared);
    });
  };
  const missing = budget.requiredNodes.filter((name) => !hasRequiredNode(name));
  const expanded = bbox.clone().expandByScalar(0.08);
  const stray = [...positions].filter(([, pos]) => !expanded.containsPoint(pos)).map(([name]) => name);
  const notes: string[] = [];
  if (missing.length) notes.push(`제출 불가 - Blender에서 필수 Empty를 추가하고 다시 내보내세요 (${missing.join(', ')})`);
  if (stray.length) notes.push(`모델 범위에서 80mm 초과 이탈 - ${stray.join(', ')}`);
  const port = category === 'aio' ? 'port_tube_' : category === 'aio_rad' ? 'port_rad_' : null;
  const first = port && positions.get(port + '1');
  const second = port && positions.get(port + '2');
  if (first && second && first.distanceTo(second) < 0.002) {
    notes.push('튜브 포트 간격을 2mm 이상으로 조정하세요.');
  }
  checks.push({
    id: 'nodes', label: '결착 Empty 노드',
    severity: missing.length ? 'fail' : notes.length ? 'warn' : 'pass',
    detail: notes.join(' / ') || budget.requiredNodes.join(', ') || '필수 노드 없음',
  });

  if (category === 'case') {
    const gpuSockets = socketNodes.filter((obj) => obj.name.startsWith('socket_gpu_'));
    const badGpu = gpuSockets.filter((obj) => !GPU_SOCKET_INTERFACES.has(obj.userData.mountInterface));
    checks.push({
      id: 'gpu-sockets',
      label: 'GPU 장착 소켓 (socket_gpu_*)',
      severity: gpuSockets.length === 0 || badGpu.length > 0 ? 'fail' : 'pass',
      detail: gpuSockets.length === 0
        ? '그래픽카드 장착 소켓(socket_gpu_*, mountInterface: pcie.x16.v1) 1개 이상 필수 - 슬롯 위치와 장착 방향을 지정하세요'
        : badGpu.length > 0
          ? `GPU 소켓 extras.mountInterface 확인 필요: ${badGpu.map((o) => o.name).join(', ')}`
          : `GPU 장착 위치 ${gpuSockets.length}개 (${gpuSockets.map((o) => o.name).join(', ')})`,
    });
  }

  if (category === 'case' && fanSockets.length) {
    const invalid = fanSockets.filter(obj => !validFanExtras(obj.userData, obj.name));
    checks.push({
      id: 'fan-sockets', label: '팬 소켓 extras', severity: invalid.length ? 'warn' : 'pass',
      detail: invalid.length ? `부품 호환성 규칙의 팬 메타데이터를 확인하세요: ${invalid.map(o => o.name).join(', ')}` : `정상 (${fanSockets.length}개)`,
    });
  }

  if (category === 'case') {
    checks.push({
      id: 'case-extras',
      label: '케이스 분해도 메타데이터 (extras)',
      severity: scene.motionWarnings || !extraLabelCount ? 'fail' : 'pass',
      detail: scene.motionWarnings
        ? `독립 좌우 측판과 각 메시의 그룹, 분해 방향 확인 필요 - 오류 ${scene.motionWarnings}건 (part, label, panelRole, travelSpace, travel)`
        : extraLabelCount > 0
          ? `분해도 및 패널 개폐 정보 확인 - ${extraLabelCount}개 노드`
          : '분해도 및 패널 개폐용 part, label, panelRole, travelSpace, travel 지정 필수',
    });
  }

  // Every category may declare colorways, as on the server.
  const finishesCheck = caseFinishesCheck(mateNode?.userData as Record<string, unknown> | undefined);
  if (finishesCheck) checks.push(finishesCheck);
  return checks;
}

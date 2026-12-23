import type * as THREE from 'three';
import { fmtBytes } from './format';
import { isStandardMaterialName, SANDBOX_CATEGORY_BUDGETS } from './rules';
import type { SceneInspection } from './sceneInspection';
import type { GlbValidationCheck, SandboxAssetCategory } from './types';

/** Triangle, file size, texture resolution and PBR material checks. */
export function budgetChecks(
  category: SandboxAssetCategory,
  buffer: ArrayBuffer,
  scene: Pick<SceneInspection, 'triangles' | 'uniqueTex' | 'uniqueMats' | 'maxTexturePx' | 'pureBlackMats' | 'mirrorMats' | 'doubleSideMats'>,
  authoredMaterialCount: number | undefined
): { checks: GlbValidationCheck[]; materialNames: string[] } {
  const budget = SANDBOX_CATEGORY_BUDGETS[category];
  const { triangles, uniqueTex, maxTexturePx, pureBlackMats, mirrorMats, doubleSideMats } = scene;
  const uniqueMats: Set<THREE.Material> = scene.uniqueMats;
  const checks: GlbValidationCheck[] = [];
  // 6. Triangle count budget
  if (triangles <= budget.recTris) {
    checks.push({
      id: 'tris',
      label: '폴리곤 예산 (삼각형 수)',
      severity: 'pass',
      detail: `${triangles.toLocaleString()} tris (권장 ≤${budget.recTris.toLocaleString()})`,
    });
  } else if (triangles <= budget.maxTris) {
    checks.push({
      id: 'tris',
      label: '폴리곤 예산 (삼각형 수)',
      severity: 'warn',
      detail: `${triangles.toLocaleString()} tris — 권장(${budget.recTris.toLocaleString()}) 초과, 상한(${budget.maxTris.toLocaleString()}) 이내`,
    });
  } else {
    checks.push({
      id: 'tris',
      label: '폴리곤 예산 (삼각형 수)',
      severity: 'fail',
      detail: `${triangles.toLocaleString()} tris — 상한(${budget.maxTris.toLocaleString()}) 초과! 타공 메쉬 평면화, 베벨 1~2단 축소 필요`,
    });
  }

  // 7. File size budget
  if (buffer.byteLength <= budget.targetBytes) {
    checks.push({
      id: 'size',
      label: '파일 용량 예산',
      severity: 'pass',
      detail: `${fmtBytes(buffer.byteLength)} (목표 ≤${fmtBytes(budget.targetBytes)})`,
    });
  } else if (buffer.byteLength <= budget.warnBytes) {
    checks.push({
      id: 'size',
      label: '파일 용량 예산',
      severity: 'warn',
      detail: `${fmtBytes(buffer.byteLength)} — 승인 시 Meshopt(gltfpack) 압축으로 목표(${fmtBytes(budget.targetBytes)}) 이하 절감 권장`,
    });
  } else {
    checks.push({
      id: 'size',
      label: '파일 용량 예산',
      severity: 'fail',
      detail: `${fmtBytes(buffer.byteLength)} — 원본 용량이 과도합니다 (경고 한도 ${fmtBytes(budget.warnBytes)}). 텍스처 해상도, 폴리곤을 줄여주세요.`,
    });
  }

  // 8. Embedded texture resolution budget
  if (uniqueTex.size > 0) {
    checks.push({
      id: 'textures',
      label: '내장 텍스처 해상도',
      severity: maxTexturePx <= budget.maxTexPx ? 'pass' : 'warn',
      detail: `텍스처 ${uniqueTex.size}개, 최대 ${maxTexturePx}px (권장 ≤${budget.maxTexPx}px)`,
    });
  }

  // 9. Standard PBR material naming & forbidden parameters
  const materialNames = [...uniqueMats].map((m) => m.name || '(이름 없음)');
  const stdCount = materialNames.filter((n) => isStandardMaterialName(n)).length;
  const matIssues: string[] = [];
  if (pureBlackMats > 0) matIssues.push(`순수 검정(#000000) ${pureBlackMats}개`);
  if (mirrorMats > 0) matIssues.push(`거울 Roughness(<0.04) ${mirrorMats}개`);
  if (doubleSideMats > 0) {
    matIssues.push(`DoubleSide 사용(${doubleSideMats}/${uniqueMats.size})`);
  }

  if (matIssues.length > 0) {
    checks.push({
      id: 'materials',
      label: '표준 PBR 재질 규약',
      severity: 'warn',
      detail: `${matIssues.join(', ')} / 표준 프리픽스(SFF_*) ${stdCount}/${uniqueMats.size}개`,
    });
  } else if (stdCount === uniqueMats.size && uniqueMats.size > 0) {
    checks.push({
      id: 'materials',
      label: '표준 PBR 재질 규약',
      severity: 'pass',
      detail: `모든 재질(${stdCount}개)이 표준 SFF_* 프리픽스와 물리 파라미터를 준수합니다.`,
    });
  } else {
    checks.push({
      id: 'materials',
      label: '표준 PBR 재질 규약',
      severity: authoredMaterialCount ? 'warn' : 'info',
      detail: `재질 ${uniqueMats.size}개 중 SFF_* 표준 프리픽스 ${stdCount}개 사용 (권장: SFF_Alu_Anodized_*, SFF_Plastic_Matte_* 등)`,
    });
  }
  return { checks, materialNames };
}

import { fmtBytes, sanitizeMdToken } from './format';
import { SANDBOX_CATEGORY_BUDGETS, STANDARD_MAT_PREFIXES } from './rules';
import type { GlbValidationReport, SandboxAssetCategory } from './types';

export function formatReportMarkdown(report: GlbValidationReport): string {
  const m = report.metrics;
  const budget = SANDBOX_CATEGORY_BUDGETS[report.category];
  const badge = report.verdict === 'pass' ? 'PASS' : report.verdict === 'warn' ? 'WARN' : 'FAIL';
  const safeFileName = sanitizeMdToken(m.fileName);
  const safeNodes = m.detectedNodes.map((n) => sanitizeMdToken(n));
  const lines = [
    `### SFFWiki 3D 에셋 자동 검수 리포트 — **${badge}**`,
    `- **파일**: \`${safeFileName}\` (${fmtBytes(m.fileBytes)})`,
    `- **카테고리**: ${budget.label} (\`${report.category}\`)`,
    `- **실측 치수**: ${m.dimensionsMm[0]} × ${m.dimensionsMm[1]} × ${m.dimensionsMm[2]} mm`,
    `- **폴리곤 / 메시 / 재질**: ${m.triangles.toLocaleString()} tris / ${m.meshes} meshes / ${m.materialCount} materials`,
    ...(safeNodes.length > 0 ? [`- **감지된 소켓/포트**: \`${safeNodes.join('`, `')}\``] : []),
    '',
    '| 항목 | 결과 | 상세 |',
    '|---|---|---|',
    ...report.checks.map(
      (c) => `| ${c.label} | **${c.severity.toUpperCase()}** | ${c.detail.replace(/\|/g, '/')} |`
    ),
  ];
  return lines.join('\n');
}

export function getAiPromptTemplate(category: SandboxAssetCategory): string {
  const budget = SANDBOX_CATEGORY_BUDGETS[category];
  const common = `너는 SFFWiki 3D Build Studio용 Blender 4.x Python 모델링 엔지니어다.
실제 제품 스펙(mm 단위)에 기반한 포토리얼리스틱 로우~미드폴리 3D 모델을 생성하는 단일 build.py 스크립트를 작성하라.

[공통 필수 규약]
1. 단위: Blender mm 치수를 미터(×0.001)로 변환해 정확한 실제 크기로 모델링한다.
2. Export: bpy.ops.export_scene.gltf(filepath=..., export_format='GLB', export_yup=True, export_extras=True, export_apply=True)로 .glb 저장 (조명, 카메라 제외).
3. 음수 스케일 금지, 모든 메시 노멀 바깥쪽(CCW) 유지.
4. 재질명 프리픽스 ${STANDARD_MAT_PREFIXES.join(', ')} 사용 (순수 검정 금지).
5. 미세 타공, 그릴은 2트라이 평면(SFF_Perf_Mesh)으로 두고 베벨은 1~2단 이하로 제한.`;

  return `${common}

[${budget.label} 규약]
- 원점 (0,0,0) = ${budget.originSummary}, ${budget.orientationSummary}
- 필수 Empty ${budget.requiredNodes.join(', ') || '없음'}
- 선택 Empty ${budget.optionalNodes.join(', ') || '없음'}
- 삼각형 총합 ${budget.recTris.toLocaleString()} 이하.
${category === 'case' ? '패널별 label, 고유 part, panelRole, travelSpace=gltf, travel(mm) 지정. 좌우는 -X/+X, 앞뒤는 +Z/-Z, 상하는 +Y/-Y.' : ''}
${category === 'aio' ? '워터블록만 모델링하고 피팅 2곳에 2mm 이상 간격으로 포트를 배치.' : ''}${
    category === 'aio_rad' ? '라디에이터와 팬만 모델링하고 호스 피팅 2곳에 2mm 이상 간격으로 포트를 배치.' : ''}`.trim();
}

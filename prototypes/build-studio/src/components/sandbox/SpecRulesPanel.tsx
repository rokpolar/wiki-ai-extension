import { ASSET_COMPAT_RULES, SANDBOX_CATEGORY_BUDGETS, type SandboxAssetCategory } from '../../engine/domain/glbValidator';
import { fmtBytes } from './sandboxUtils';

export function SpecRulesPanel({ category, showAll, toggle }: {
  category: SandboxAssetCategory; showAll: boolean; toggle: () => void;
}) {
  const { coordinateSystem: axes, matingRelationships, standardMaterialPrefixes, socketFanExtrasSchema: fan } = ASSET_COMPAT_RULES;
  const rule = SANDBOX_CATEGORY_BUDGETS[category];
  const relationships = matingRelationships.filter(r =>
    showAll || r.childCategory === category || r.parentCategory === category);
  return <>
    <h3>공통 좌표계 규약 · v{ASSET_COMPAT_RULES.specVersion}</h3>
    <div>{axes.upAxis} Up · {axes.frontAxis} 전면 · {axes.windowSideAxis} 창 · {axes.unit} · {axes.handedness} · {axes.winding} · 음수 스케일 금지</div>
    <h3>{rule.label} 원점 (0, 0, 0) 및 방향축</h3>
    <div>{rule.originSummary} · {rule.orientationSummary} · 장착 회전 없음 (원점 = mate_primary)</div>
    <div>mountInterface · {(rule.mountInterfaces ?? [rule.mountInterface]).join(' / ')}</div>
    <div className={rule.requiredNodes.length ? 'sandbox-message failure' : ''}>
      <strong>필수 Empty 노드{rule.requiredNodes.length > 0 && ' · 누락 시 업로드 불가'}</strong>
      {' '}{rule.requiredNodes.join(', ') || '없음'}
    </div>
    <div>선택 포트 노드 · {rule.optionalNodes.join(', ') || '없음'}</div>
    <div className="sandbox-row">
      <h3>부품 간 결착 관계</h3>
      <button className="top-btn" onClick={toggle}>{showAll ? '선택 카테고리만' : '전체 관계 보기'}</button>
    </div>
    <table>
      <thead><tr><th>부품</th><th>기준점 (mate_primary)</th><th>장착 대상 (socket_*)</th><th>인터페이스</th></tr></thead>
      <tbody>{relationships.map(r =>
        <tr key={r.childCategory + r.parentNode}>
          <td>{r.childCategory}</td><td>{r.childOrigin}</td><td>{r.parentCategory} / {r.parentNode}</td><td>{r.mountInterface}</td>
        </tr>)}</tbody>
    </table>
    {category === 'case' && <div className="sandbox-prompt-content">
      <strong>socket_* extras 예시 (6-DoF Empty: translation + rotation)</strong>
      <pre>{JSON.stringify({ role: 'socket', mountInterface: ASSET_COMPAT_RULES.mountInterfaces.fan,
        exclusiveGroup: 'optional', followPartPrefix: 'S04', spineFactor: 0, extraTravel: [0, 0.025, 0] }, null, 2)}</pre>
      팬 소켓의 선택 메타데이터 · zone {fan.zones.join(' / ')} · default_dir {fan.defaultDirs.join(' / ')} ·
      max_thickness_mm &gt; 0 · rad_support_mm {fan.radSupportMm.join(' / ')}
    </div>}
    <h3>표준 SFF_* PBR 재질 프리픽스</h3>
    <div>{standardMaterialPrefixes.join(' · ')}</div>
    <div className="sandbox-metrics-grid">
      <div className="sandbox-metric-card"><span>삼각형 권장 / 상한</span><strong>{rule.recTris} / {rule.maxTris}</strong></div>
      <div className="sandbox-metric-card"><span>용량 목표 / 검수 상한</span><strong>{fmtBytes(rule.targetBytes)} / {fmtBytes(rule.warnBytes)}</strong></div>
      <div className="sandbox-metric-card"><span>텍스처 권장</span><strong>≤ {rule.maxTexPx}px</strong></div>
    </div>
  </>;
}
export { SpecRulesPanel as Rules };

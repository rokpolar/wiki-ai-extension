import { ASSET_COMPAT_RULES, SANDBOX_CATEGORY_BUDGETS, type SandboxAssetCategory } from '../../engine/domain/glbValidator';
import { translateSandboxCategory, useI18n } from '../../i18n';
import { SandboxCard } from './SandboxCard';
import { fmtBytes } from './sandboxUtils';

export function SpecRulesPanel({ category, showAll, toggle }: {
  category: SandboxAssetCategory; showAll: boolean; toggle: () => void;
}) {
  const { locale, t } = useI18n();
  const { coordinateSystem: axes, matingRelationships, standardMaterialPrefixes, socketFanExtrasSchema: fan } = ASSET_COMPAT_RULES;
  const rule = SANDBOX_CATEGORY_BUDGETS[category];
  const relationships = matingRelationships.filter(r =>
    showAll || r.childCategory === category || r.parentCategory === category);
  return <>
    <SandboxCard title={t('sandbox.rules.coordHeading', { version: ASSET_COMPAT_RULES.specVersion })}>
    <div>{t('sandbox.rules.coordDesc', {
      up: axes.upAxis,
      front: axes.frontAxis,
      win: axes.windowSideAxis,
      unit: axes.unit,
      hand: axes.handedness,
      wind: axes.winding,
    })}</div>
    </SandboxCard>
    <SandboxCard title={t('sandbox.rules.originHeading', { label: translateSandboxCategory(category, locale) })}>
    <div>{t('sandbox.rules.originDesc', { origin: rule.originSummary, orientation: rule.orientationSummary })}</div>
    <div>mountInterface: {(rule.mountInterfaces ?? [rule.mountInterface]).join(' / ')}</div>
    <div className={rule.requiredNodes.length ? 'sandbox-message failure' : ''}>
      <strong>{t('sandbox.rules.requiredNodes')}{rule.requiredNodes.length > 0 && t('sandbox.rules.requiredBlock')}</strong>
      {' '}{rule.requiredNodes.join(', ') || t('sandbox.rules.none')}
    </div>
    <div>{t('sandbox.rules.optionalNodes', { nodes: rule.optionalNodes.join(', ') || t('sandbox.rules.none') })}</div>
    </SandboxCard>
    <SandboxCard title={t('sandbox.rules.matingHeading')} aside={
      <button type="button" className="top-btn sm" onClick={toggle}>{showAll ? t('sandbox.rules.onlySelected') : t('sandbox.rules.showAll')}</button>}>
    <div className="sandbox-table"><table>
      <thead><tr>
        <th>{t('sandbox.rules.thPart')}</th>
        <th>{t('sandbox.rules.thOrigin')}</th>
        <th>{t('sandbox.rules.thTarget')}</th>
        <th>{t('sandbox.rules.thIface')}</th>
      </tr></thead>
      <tbody>{relationships.map(r =>
        <tr key={r.childCategory + r.parentNode}>
          <td>{r.childCategory}</td><td>{r.childOrigin}</td><td>{r.parentCategory} / {r.parentNode}</td><td>{r.mountInterface}</td>
        </tr>)}</tbody>
    </table></div>
    {category === 'case' && <div className="sandbox-prompt-content">
      <strong>{t('sandbox.rules.extrasTitle')}</strong>
      <pre>{JSON.stringify({ role: 'socket', mountInterface: ASSET_COMPAT_RULES.mountInterfaces.fan,
        exclusiveGroup: 'optional', followPartPrefix: 'S04', spineFactor: 0, extraTravel: [0, 0.025, 0] }, null, 2)}</pre>
      {t('sandbox.rules.fanExtrasDesc', {
        zones: fan.zones.join(' / '),
        dirs: fan.defaultDirs.join(' / '),
        rads: fan.radSupportMm.join(' / '),
      })}
    </div>}
    </SandboxCard>
    <SandboxCard title={t('sandbox.rules.materialsHeading')}>
    <div>{standardMaterialPrefixes.join(', ')}</div>
    <div className="sandbox-metrics-grid">
      <div className="sandbox-metric-card"><span>{t('sandbox.rules.metricTris')}</span><strong>{rule.recTris} / {rule.maxTris}</strong></div>
      <div className="sandbox-metric-card"><span>{t('sandbox.rules.metricSize')}</span><strong>{fmtBytes(rule.targetBytes)} / {fmtBytes(rule.warnBytes)}</strong></div>
      <div className="sandbox-metric-card"><span>{t('sandbox.rules.metricTex')}</span><strong>≤ {rule.maxTexPx}px</strong></div>
    </div>
    </SandboxCard>
  </>;
}
export { SpecRulesPanel as Rules };

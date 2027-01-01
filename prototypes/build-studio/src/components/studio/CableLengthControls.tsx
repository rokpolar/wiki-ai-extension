import { useState } from 'react';
import { isCableLength, MAX_CABLE_MM, sameCableLengths } from '../../engine/domain/cableLengths';
import { getCatalogItem } from '../../engine/domain/hardwareCatalog';
import { POWER_CONNECTORS, type PowerCableLengths, type PowerCableResult, type PowerConnector } from '../../engine/domain/types';
import { useI18n, type Translator } from '../../i18n';

const LABELS: Record<PowerConnector, string> = {
  atx24: 'ATX 24-pin',
  eps8: 'CPU EPS 8-pin',
  '12v2x6': 'GPU 12V-2×6',
  pcie8: 'GPU PCIe 8-pin',
};

interface CableLengthProps {
  psu: string | null;
  overrides?: PowerCableLengths;
  report: PowerCableResult[] | null;
  comparing: boolean;
  full: boolean;
  onApply: (lengths: PowerCableLengths) => void;
}

function describe(result: PowerCableResult, t: Translator) {
  if (result.status === 'omitted') return t('studio.cable.omitted');
  if (result.status === 'unknown') return t('studio.cable.unknown', { mm: result.routedMm });
  const measured = `${result.routedMm} / ${result.targetMm} mm`;
  if (result.status === 'matched') return measured;
  const diff = Math.round(Math.abs(result.routedMm - result.targetMm));
  return `${measured} · ${t(`studio.cable.${result.status}`, { mm: diff })}`;
}

/** Keep the measurements on the committed build until the user applies the whole draft. */
function LengthForm({ psu, overrides, full, onApply }: Pick<CableLengthProps, 'psu' | 'overrides' | 'full' | 'onApply'>) {
  const { t } = useI18n();
  const stock = getCatalogItem(psu)?.specs.cableLengthsMm;
  const [draft, setDraft] = useState<Partial<Record<PowerConnector, string>>>(() =>
    Object.fromEntries(Object.entries(overrides ?? {}).map(([connector, value]) => [connector, String(value)])));
  const next: PowerCableLengths = {};
  const invalid = new Set<PowerConnector>();
  for (const connector of POWER_CONNECTORS) {
    const raw = draft[connector]?.trim();
    if (!raw) continue;
    const mm = Number(raw);
    if (!/^\d+$/.test(raw) || !isCableLength(mm)) invalid.add(connector);
    else next[connector] = mm;
  }
  return (
    <form onSubmit={event => {
      event.preventDefault();
      if (!invalid.size && !sameCableLengths(next, overrides)) onApply(next);
    }}>
      <p>{t('studio.cable.edit')}</p>
      {POWER_CONNECTORS.map(key => (
        <label key={key}>
          <span>{LABELS[key]}</span>
          <input
            inputMode="numeric" type="text" name={key} autoComplete="off"
            value={draft[key] ?? ''} placeholder={String(stock?.[key] ?? '—')}
            aria-invalid={invalid.has(key)}
            onChange={event => setDraft({ ...draft, [key]: event.target.value })}
          />
        </label>
      ))}
      {!full && <p>{t('studio.cable.full')}</p>}
      {!!invalid.size && <p className="cable-warning" role="alert">{t('studio.cable.invalid', { max: MAX_CABLE_MM })}</p>}
      <div className="cable-actions">
        <button type="button" className="top-btn" disabled={!Object.keys(overrides ?? {}).length && !Object.values(draft).some(Boolean)}
          onClick={() => {
            setDraft({});
            if (!sameCableLengths(overrides, {})) onApply({});
          }}>{t('studio.cable.reset')}</button>
        <button type="submit" className="top-btn primary" disabled={!!invalid.size || sameCableLengths(next, overrides)}>
          {t('studio.cable.apply')}
        </button>
      </div>
    </form>
  );
}

export function CableLengthControls({ psu, overrides, report, comparing, full, onApply }: CableLengthProps) {
  const { t } = useI18n();
  const matched = report?.filter(result => result.status === 'matched').length ?? 0;
  const count = report?.length ?? 0;
  const seen: Partial<Record<PowerConnector, number>> = {};
  return (
    <details className="disclosure cable-lengths">
      <summary>
        {t('studio.cable.lengths')}
        {!comparing && count > 0 && <span className={matched < count ? 'cable-warning' : ''}>
          {t('studio.cable.count', { matched, count })}
        </span>}
      </summary>
      <div className="disclosure-body">
        {comparing ? <p>{t('studio.cable.comparing')}</p> : (
          <>
            <div aria-live="polite">
              {!report ? <p>{t('studio.cable.wait')}</p> : count === 0 ? <p>{t('studio.cable.empty')}</p> : (
                <>
                  <p>{t('studio.cable.measured')}</p>
                  <dl>
                    {report.map(result => {
                      const key = result.connector;
                      const index = seen[key] = (seen[key] ?? 0) + 1;
                      const multiple = report.some(item => item.connector === key && item.name !== result.name);
                      return (
                        <div key={result.name} data-status={result.status}>
                          <dt>{LABELS[key]}{multiple && ` #${index}`}</dt>
                          <dd className={result.status === 'matched' ? '' : 'cable-warning'}>{describe(result, t)}</dd>
                        </div>
                      );
                    })}
                  </dl>
                </>
              )}
            </div>
            <LengthForm key={JSON.stringify([psu, overrides])} psu={psu} overrides={overrides} full={full} onApply={onApply} />
            <p>{t('studio.cable.hint')}</p>
          </>
        )}
      </div>
    </details>
  );
}

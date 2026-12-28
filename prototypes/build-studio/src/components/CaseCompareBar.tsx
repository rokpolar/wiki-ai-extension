import { useEffect, useMemo, useRef, useState } from 'react';
import { Copy, Plus, Search, SlidersHorizontal, X } from 'lucide-react';
import { getCaseDefinition, getCaseSpineLimits } from '../engine/domain/caseRegistry';
import { compareIds, compareSize, dimensions, type CompareSlot } from '../engine/domain/multiCaseCompare';
import { translateEngineWarning, useI18n } from '../i18n';
import type { CaseId, HardwareCatalogItem } from '../engine/domain/types';

interface Props {
  slots: CompareSlot[];
  active: number;
  catalog: HardwareCatalogItem[];
  warnings: (index: number) => readonly string[] | undefined;
  focus: (index: number) => void;
  addCase: (caseId: CaseId) => void;
  duplicate: () => void;
  changeCase: (index: number, caseId: CaseId) => void;
  remove: (index: number) => void;
  close: () => void;
}

const signed = (n: number, digits = 0) => (n > 0 ? '+' : '') + n.toFixed(digits);

interface CaseChoice {
  id: CaseId;
  name: string;
  brand: string;
  volume: number;
  mm: [number, number, number];
  category: 'SFF' | 'ATX';
}

export function CaseCompareBar({
  slots,
  active,
  catalog,
  warnings,
  focus,
  addCase,
  duplicate,
  changeCase,
  remove,
  close,
}: Props) {
  const { locale, t } = useI18n();
  const [showDetails, setShowDetails] = useState(false);
  const [pickerOpen, setPickerOpen] = useState(slots.length < 2);
  const [query, setQuery] = useState('');
  const searchRef = useRef<HTMLInputElement>(null);

  // Auto-open picker if user drops down to 1 slot so they can immediately choose a case to compare
  useEffect(() => {
    if (slots.length < 2) setPickerOpen(true);
  }, [slots.length]);

  useEffect(() => {
    if (pickerOpen) {
      window.setTimeout(() => searchRef.current?.focus(), 0);
    } else {
      setQuery('');
    }
  }, [pickerOpen]);

  const caseChoices = useMemo<CaseChoice[]>(() => {
    return compareIds
      .map((id) => {
        const def = getCaseDefinition(id);
        const mm = dimensions(id);
        const volume = (mm[0] * mm[1] * mm[2]) / 1e6;
        return {
          id,
          name: def.name,
          brand: def.id,
          volume,
          mm,
          category: volume >= 30 ? ('ATX' as const) : ('SFF' as const),
        };
      })
      .sort((a, b) => a.volume - b.volume);
  }, []);

  const filteredChoices = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return caseChoices;
    return caseChoices.filter(
      (c) => c.name.toLowerCase().includes(q) || c.brand.toLowerCase().includes(q) || c.category.toLowerCase().includes(q)
    );
  }, [caseChoices, query]);

  const handlePickCase = (caseId: CaseId) => {
    addCase(caseId);
    setPickerOpen(false);
  };

  const handleDuplicate = () => {
    duplicate();
    setPickerOpen(false);
  };

  return (
    <section className="compare-bar" aria-label={t('compare.aria')}>
      <div className="compare-row">
        {slots.map(({ caseId, selection, spineSlotMode }, i) => {
          const def = getCaseDefinition(caseId);
          const size = compareSize(caseId, slots[0].caseId);
          const limits = getCaseSpineLimits(caseId, spineSlotMode);
          const rawIssues = warnings(i);
          const issues = rawIssues?.map((m) => translateEngineWarning(m, locale));
          const isEditing = active === i;
          return (
            <article
              key={i}
              className={`compare-card ${isEditing ? 'editing' : ''}`}
              onClick={() => focus(i)}
            >
              <header className="compare-card-head">
                <button
                  type="button"
                  className="compare-slot-badge"
                  aria-pressed={isEditing}
                  onClick={(e) => {
                    e.stopPropagation();
                    focus(i);
                  }}
                >
                  {i === 0 ? t('compare.baseSlot') : t('compare.slotLabel', { num: i + 1 })}
                </button>
                <select
                  className="compare-case-select"
                  aria-label={t('compare.selectCaseAria', { num: i + 1 })}
                  value={caseId}
                  onClick={(e) => e.stopPropagation()}
                  onChange={(e) => changeCase(i, e.target.value as CaseId)}
                >
                  {caseChoices.map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.name} ({c.volume.toFixed(1)}L)
                    </option>
                  ))}
                </select>
                {slots.length > 1 && (
                  <button
                    type="button"
                    className="icon-close-btn ghost compare-remove-btn"
                    aria-label={t('compare.removeSlotAria', { num: i + 1 })}
                    title={t('compare.removeSlotTitle')}
                    onClick={(e) => {
                      e.stopPropagation();
                      remove(i);
                    }}
                  >
                    <X size={13} />
                  </button>
                )}
              </header>

              <div className="compare-card-metrics">
                <strong>{size.volume.toFixed(2)} L</strong>
                {i > 0 && (
                  <span className={`compare-delta ${size.delta > 0.01 ? 'larger' : size.delta < -0.01 ? 'smaller' : ''}`}>
                    {signed(size.delta, 2)}L ({signed(size.percent, 0)}%)
                  </span>
                )}
                <small className="compare-dims">
                  {size.mm.join('×')} mm
                </small>
                {issues && issues.length > 0 && (
                  <span className="compare-warn-pill" title={issues.join('\n')}>
                    ⚠ {issues.length}
                  </span>
                )}
              </div>

              {showDetails && (
                <div className="compare-card-details">
                  <div>
                    <small>{t('compare.maxCompat')}</small> GPU {def.summary.maxGpuLengthMm} / {t('compare.coolerShort')} {limits.maxCoolerHeightMm} mm
                    {i > 0 && ` (${size.diff.map((n) => signed(n)).join('/')} mm)`}
                  </div>
                  {(['gpu', 'cooler', 'psu'] as const).map((key, j) => {
                    const id = selection[key];
                    const rawName = catalog.find((p) => p.id === id)?.name ?? id ?? t('common.none');
                    const name = rawName.replace(/^★\s*|\s*★$/g, '');
                    return (
                      <div key={key} title={name}>
                        <small>{['GPU', t('compare.coolerShort'), 'PSU'][j]}</small> {name}
                      </div>
                    );
                  })}
                  <div title={issues?.join('\n')} className={issues?.length ? 'issues' : ''}>
                    {!issues
                      ? t('compare.checking')
                      : issues.length
                        ? t('compare.warningsCount', { count: issues.length })
                        : t('compare.noWarnings')}
                  </div>
                </div>
              )}
            </article>
          );
        })}

        {slots.length < 4 && (
          <button
            type="button"
            className={`compare-add-card ${pickerOpen ? 'open' : ''}`}
            aria-expanded={pickerOpen}
            onClick={() => setPickerOpen((v) => !v)}
          >
            <Plus size={15} />
            <span>{slots.length < 2 ? t('compare.pickCase') : t('compare.addCase', { count: slots.length })}</span>
          </button>
        )}

        <div className="compare-bar-actions">
          <button
            type="button"
            className={`top-btn compare-util-btn ${showDetails ? 'active' : ''}`}
            aria-expanded={showDetails}
            onClick={() => setShowDetails((v) => !v)}
            title={t('compare.detailsTitle')}
          >
            <SlidersHorizontal size={13} />
            <span>{showDetails ? t('compare.compact') : t('compare.details')}</span>
          </button>
          <button
            type="button"
            className="top-btn compare-util-btn"
            onClick={close}
            title={t('compare.exitTitle')}
          >
            <X size={13} />
            <span>{t('compare.exit')}</span>
          </button>
        </div>
      </div>

      {pickerOpen && slots.length < 4 && (
        <div className="compare-picker" role="region" aria-label={t('compare.pickerAria')}>
          <div className="compare-picker-head">
            <label className="search-box compare-picker-search">
              <Search size={13} />
              <input
                ref={searchRef}
                type="text"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder={t('compare.pickerPlaceholder')}
              />
            </label>
            <button
              type="button"
              className="top-btn compare-clone-btn"
              onClick={handleDuplicate}
              title={t('compare.cloneTitle')}
            >
              <Copy size={13} />
              <span>{t('compare.clone')}</span>
            </button>
            {slots.length >= 2 && (
              <button
                type="button"
                className="icon-close-btn"
                aria-label={t('compare.closePickerAria')}
                onClick={() => setPickerOpen(false)}
              >
                <X size={14} />
              </button>
            )}
          </div>

          <div className="compare-picker-grid">
            {filteredChoices.map((c) => {
              const alreadyAdded = slots.some((s) => s.caseId === c.id);
              const size = compareSize(c.id, slots[0].caseId);
              return (
                <button
                  key={c.id}
                  type="button"
                  className={`compare-choice-btn ${alreadyAdded ? 'added' : ''}`}
                  onClick={() => handlePickCase(c.id)}
                >
                  <div className="compare-choice-top">
                    <span className="compare-choice-name">{c.name}</span>
                    <span className={`compare-choice-tag ${c.category.toLowerCase()}`}>{c.category}</span>
                  </div>
                  <div className="compare-choice-sub">
                    <strong>{c.volume.toFixed(1)} L</strong>
                    <span>{c.mm.join('×')} mm</span>
                    {c.id !== slots[0].caseId && (
                      <em className={size.delta > 0 ? 'larger' : 'smaller'}>
                        {signed(size.percent, 0)}%
                      </em>
                    )}
                    {alreadyAdded && <em className="in-list">{t('compare.added')}</em>}
                  </div>
                </button>
              );
            })}
            {filteredChoices.length === 0 && (
              <div className="compare-picker-empty">{t('compare.pickerEmpty')}</div>
            )}
          </div>
        </div>
      )}
    </section>
  );
}

import { useEffect, useMemo, useRef, useState } from 'react';
import { Copy, Plus, Search, SlidersHorizontal, X } from 'lucide-react';
import { getCaseDefinition, getCaseSpineLimits } from '../engine/domain/caseRegistry';
import { compareIds, compareSize, dimensions, type CompareSlot } from '../engine/domain/multiCaseCompare';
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
    <section className="compare-bar" aria-label="케이스 비교">
      <div className="compare-row">
        {slots.map(({ caseId, selection, spineSlotMode }, i) => {
          const def = getCaseDefinition(caseId);
          const size = compareSize(caseId, slots[0].caseId);
          const limits = getCaseSpineLimits(caseId, spineSlotMode);
          const issues = warnings(i);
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
                  {i === 0 ? '기준 1' : `비교 ${i + 1}`}
                </button>
                <select
                  className="compare-case-select"
                  aria-label={`빌드 ${i + 1} 케이스 선택`}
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
                    className="compare-remove-btn"
                    aria-label={`빌드 ${i + 1} 제거`}
                    title="비교에서 제거"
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
                    <small>최대 호환</small> GPU {def.summary.maxGpuLengthMm} · 쿨러 {limits.maxCoolerHeightMm} mm
                    {i > 0 && ` (${size.diff.map((n) => signed(n)).join('/')} mm)`}
                  </div>
                  {(['gpu', 'cooler', 'psu'] as const).map((key, j) => {
                    const id = selection[key];
                    const rawName = catalog.find((p) => p.id === id)?.name ?? id ?? '미장착';
                    const name = rawName.replace(/^★\s*|\s*★$/g, '');
                    return (
                      <div key={key} title={name}>
                        <small>{['GPU', '쿨러', 'PSU'][j]}</small> {name}
                      </div>
                    );
                  })}
                  <div title={issues?.join('\n')} className={issues?.length ? 'issues' : ''}>
                    {!issues ? '확인 중…' : issues.length ? `⚠ 호환성 경고 ${issues.length}건` : '호환성 경고 없음'}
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
            <span>{slots.length < 2 ? '비교할 케이스 선택' : `케이스 추가 (${slots.length}/4)`}</span>
          </button>
        )}

        <div className="compare-bar-actions">
          <button
            type="button"
            className={`compare-util-btn ${showDetails ? 'active' : ''}`}
            aria-expanded={showDetails}
            onClick={() => setShowDetails((v) => !v)}
            title="부품 및 호환성 상세 보기"
          >
            <SlidersHorizontal size={13} />
            <span>{showDetails ? '간단히' : '부품 상세'}</span>
          </button>
          <button
            type="button"
            className="compare-util-btn"
            onClick={close}
            title="케이스 비교 종료"
          >
            <X size={13} />
            <span>종료</span>
          </button>
        </div>
      </div>

      {pickerOpen && slots.length < 4 && (
        <div className="compare-picker" role="region" aria-label="비교 대상 케이스 선택">
          <div className="compare-picker-head">
            <label className="compare-picker-search">
              <Search size={13} />
              <input
                ref={searchRef}
                type="text"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="비교할 케이스 검색 (예: T1, Terra, Meshify, North…)"
              />
            </label>
            <button
              type="button"
              className="compare-clone-btn"
              onClick={handleDuplicate}
              title="현재 선택된 케이스와 부품을 그대로 복제해 부품 조합 비교"
            >
              <Copy size={13} />
              <span>현재 빌드 복제</span>
            </button>
            {slots.length >= 2 && (
              <button
                type="button"
                className="compare-picker-close"
                aria-label="선택창 닫기"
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
                    {alreadyAdded && <em className="in-list">추가됨</em>}
                  </div>
                </button>
              );
            })}
            {filteredChoices.length === 0 && (
              <div className="compare-picker-empty">검색 결과가 없습니다.</div>
            )}
          </div>
        </div>
      )}
    </section>
  );
}

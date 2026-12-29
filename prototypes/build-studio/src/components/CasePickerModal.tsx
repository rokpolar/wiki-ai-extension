import { useEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { Box, Check, RotateCcw, Search, X } from 'lucide-react';
import { useI18n } from '../i18n';
import type { CaseId } from '../engine/domain/types';

export interface CaseOption {
  value: string;
  label: string;
  brand?: string;
  subtitle?: string;
  searchText?: string;
  previewUrl?: string | null;
  volumeL?: number;
  dimensionsMm?: number[];
  layout?: 'direct' | 'sandwich';
  maxGpuLengthMm?: number;
  maxCoolerHeightMm?: number;
  supportedMotherboards?: string[];
  finishSwatches?: string[];
}

type SizeFilter = 'all' | 'sff' | 'compact' | 'tower';
type LayoutFilter = 'all' | 'sandwich' | 'direct';
type SortKey = 'volume' | 'name' | 'gpu';

export interface CasePickerModalProps {
  open: boolean;
  selectedCaseId: CaseId;
  options: readonly CaseOption[];
  onClose: () => void;
  onSelect: (caseId: CaseId) => void;
}

function formatVolume(vol?: number): string | null {
  if (typeof vol !== 'number' || !Number.isFinite(vol) || vol <= 0) return null;
  return `${vol >= 100 ? vol.toFixed(0) : vol.toFixed(1)}L`;
}

function formFactorTag(option: CaseOption): { label: string; kind: 'sff' | 'matx' | 'atx' } {
  const mobos = option.supportedMotherboards ?? [];
  if (mobos.some((m) => m === 'ATX' || m === 'E-ATX')) return { label: 'ATX', kind: 'atx' };
  if (mobos.includes('Micro-ATX')) return { label: 'mATX', kind: 'matx' };
  if (typeof option.volumeL === 'number' && option.volumeL > 22) return { label: 'mATX', kind: 'matx' };
  return { label: 'SFF', kind: 'sff' };
}

function matchesSize(option: CaseOption, filter: SizeFilter): boolean {
  if (filter === 'all') return true;
  const vol = option.volumeL ?? 0;
  if (filter === 'sff') return vol > 0 && vol <= 20;
  if (filter === 'compact') return vol > 20 && vol <= 35;
  return vol > 35;
}

export function CasePickerModal({
  open,
  selectedCaseId,
  options,
  onClose,
  onSelect,
}: CasePickerModalProps) {
  const { t } = useI18n();
  const [query, setQuery] = useState('');
  const [brandFilter, setBrandFilter] = useState('all');
  const [sizeFilter, setSizeFilter] = useState<SizeFilter>('all');
  const [layoutFilter, setLayoutFilter] = useState<LayoutFilter>('all');
  const [sortBy, setSortBy] = useState<SortKey>('volume');
  const [brokenImages, setBrokenImages] = useState<Record<string, true>>({});
  const searchInputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    window.addEventListener('keydown', onKey);
    const frame = window.requestAnimationFrame(() => searchInputRef.current?.focus());
    return () => {
      window.removeEventListener('keydown', onKey);
      window.cancelAnimationFrame(frame);
    };
  }, [open, onClose]);

  const brands = useMemo(() => {
    const map = new Map<string, string>();
    for (const opt of options) {
      const raw = opt.brand?.trim();
      if (!raw) continue;
      const key = raw.toLowerCase();
      if (!map.has(key)) map.set(key, raw);
    }
    return Array.from(map.entries()).sort((a, b) => a[1].localeCompare(b[1]));
  }, [options]);

  const filtered = useMemo(() => {
    const tokens = query.trim().toLowerCase().split(/\s+/).filter(Boolean);
    const list = options.filter((opt) => {
      if (brandFilter !== 'all' && (opt.brand?.trim().toLowerCase() ?? '') !== brandFilter) return false;
      if (!matchesSize(opt, sizeFilter)) return false;
      if (layoutFilter !== 'all' && opt.layout !== layoutFilter) return false;
      if (tokens.length > 0) {
        const hay = [
          opt.label,
          opt.brand,
          opt.subtitle,
          opt.searchText,
          opt.layout,
          opt.layout === 'sandwich' ? '샌드위치' : opt.layout === 'direct' ? '다이렉트' : '',
          ...(opt.supportedMotherboards ?? []),
        ]
          .filter(Boolean)
          .join(' ')
          .toLowerCase();
        if (!tokens.every((tok) => hay.includes(tok))) return false;
      }
      return true;
    });

    return [...list].sort((a, b) => {
      if (sortBy === 'name') return a.label.localeCompare(b.label);
      if (sortBy === 'gpu') return (b.maxGpuLengthMm ?? 0) - (a.maxGpuLengthMm ?? 0);
      return (a.volumeL ?? 999) - (b.volumeL ?? 999);
    });
  }, [options, query, brandFilter, sizeFilter, layoutFilter, sortBy]);

  const hasActiveFilters = Boolean(query.trim()) || brandFilter !== 'all' || sizeFilter !== 'all' || layoutFilter !== 'all';

  const resetFilters = () => {
    setQuery('');
    setBrandFilter('all');
    setSizeFilter('all');
    setLayoutFilter('all');
  };

  if (!open) return null;

  const modal = (
    <div
      className="modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label={t('parts.casePickerTitle')}
      onClick={onClose}
    >
      <div className="modal-card case-picker-modal" onClick={(e) => e.stopPropagation()}>
        <div className="modal-header">
          <div className="modal-title-row">
            <Box size={16} />
            <h2>{t('parts.casePickerTitle')}</h2>
            <span className="gallery-count">
              {hasActiveFilters
                ? t('parts.casePickerFilteredCount', { shown: filtered.length, total: options.length })
                : t('parts.casePickerCount', { shown: options.length })}
            </span>
          </div>
          <button
            type="button"
            className="icon-close-btn"
            onClick={onClose}
            aria-label={t('common.close')}
          >
            <X size={16} />
          </button>
        </div>

        <div className="case-picker-toolbar">
          <div className="case-picker-toolbar-row">
            <label className="search-box case-picker-search">
              <Search size={13} />
              <input
                ref={searchInputRef}
                type="search"
                value={query}
                placeholder={t('parts.casePickerSearchPlaceholder')}
                onChange={(e) => setQuery(e.target.value)}
              />
              {query && (
                <button
                  type="button"
                  className="search-clear"
                  onClick={() => setQuery('')}
                  aria-label={t('gallery.clearSearchAria')}
                >
                  <X size={12} />
                </button>
              )}
            </label>

            <select
              className="case-picker-brand-select"
              aria-label={t('parts.casePickerAllBrands')}
              value={brandFilter}
              onChange={(e) => setBrandFilter(e.target.value)}
            >
              <option value="all">{t('parts.casePickerAllBrands')}</option>
              {brands.map(([key, label]) => (
                <option key={key} value={key}>
                  {label}
                </option>
              ))}
            </select>

            <div className="segmented inline" role="group">
              <button
                type="button"
                className={sortBy === 'volume' ? 'active' : ''}
                onClick={() => setSortBy('volume')}
              >
                {t('parts.casePickerSortVolume')}
              </button>
              <button
                type="button"
                className={sortBy === 'name' ? 'active' : ''}
                onClick={() => setSortBy('name')}
              >
                {t('parts.casePickerSortName')}
              </button>
              <button
                type="button"
                className={sortBy === 'gpu' ? 'active' : ''}
                onClick={() => setSortBy('gpu')}
              >
                {t('parts.casePickerSortGpu')}
              </button>
            </div>
          </div>

          <div className="case-picker-filters">
            <div className="case-picker-pill-group">
              {([
                ['all', t('parts.casePickerSizeAll')],
                ['sff', t('parts.casePickerSizeSff')],
                ['compact', t('parts.casePickerSizeCompact')],
                ['tower', t('parts.casePickerSizeTower')],
              ] as const).map(([id, label]) => (
                <button
                  key={id}
                  type="button"
                  className={`filter-pill ${sizeFilter === id ? 'active' : ''}`}
                  aria-pressed={sizeFilter === id}
                  onClick={() => setSizeFilter(id)}
                >
                  {label}
                </button>
              ))}
            </div>

            <span className="case-picker-filter-sep" aria-hidden="true" />

            <div className="case-picker-pill-group">
              {([
                ['all', t('parts.casePickerLayoutAll')],
                ['sandwich', t('parts.casePickerLayoutSandwich')],
                ['direct', t('parts.casePickerLayoutDirect')],
              ] as const).map(([id, label]) => (
                <button
                  key={id}
                  type="button"
                  className={`filter-pill ${layoutFilter === id ? 'active' : ''}`}
                  aria-pressed={layoutFilter === id}
                  onClick={() => setLayoutFilter(id)}
                >
                  {label}
                </button>
              ))}
            </div>

            {hasActiveFilters && (
              <button type="button" className="top-btn sm case-picker-reset" onClick={resetFilters}>
                <RotateCcw size={12} /> {t('common.reset')}
              </button>
            )}
          </div>
        </div>

        <div className="case-picker-body">
          {filtered.length === 0 ? (
            <div className="gallery-empty">
              <p>{t('parts.casePickerEmpty')}</p>
              {hasActiveFilters && (
                <button type="button" className="top-btn" onClick={resetFilters}>
                  <RotateCcw size={13} /> {t('common.reset')}
                </button>
              )}
            </div>
          ) : (
            <div className="case-picker-grid">
              {filtered.map((opt) => {
                const isSelected = opt.value === selectedCaseId;
                const vol = formatVolume(opt.volumeL);
                const ff = formFactorTag(opt);
                const dims =
                  opt.dimensionsMm && opt.dimensionsMm.length === 3
                    ? opt.dimensionsMm.map((n) => Math.round(n)).join(' × ') + ' mm'
                    : null;
                const showImg = Boolean(opt.previewUrl) && !brokenImages[opt.value];
                const layoutLabel =
                  opt.layout === 'sandwich'
                    ? t('parts.casePickerLayoutSandwich')
                    : opt.layout === 'direct'
                      ? t('parts.casePickerLayoutDirect')
                      : null;

                return (
                  <button
                    key={opt.value}
                    type="button"
                    className={`case-picker-card ${isSelected ? 'selected' : ''}`}
                    aria-pressed={isSelected}
                    onClick={() => {
                      onSelect(opt.value as CaseId);
                      onClose();
                    }}
                  >
                    <div className="case-picker-thumb">
                      {showImg ? (
                        <img
                          src={opt.previewUrl!}
                          alt={opt.label}
                          loading="lazy"
                          onError={() =>
                            setBrokenImages((prev) => ({ ...prev, [opt.value]: true }))
                          }
                        />
                      ) : (
                        <div className="case-picker-thumb-fallback">
                          <Box size={22} />
                          <span>{opt.label}</span>
                        </div>
                      )}
                      <div className="case-picker-badges-top">
                        {vol && <span className="case-vol-badge">{vol}</span>}
                        <span className={`case-ff-badge ${ff.kind}`}>{ff.label}</span>
                      </div>
                      {isSelected && (
                        <span className="case-selected-badge">
                          <Check size={11} /> {t('parts.casePickerSelected')}
                        </span>
                      )}
                    </div>

                    <div className="case-picker-card-body">
                      <div className="case-picker-card-head">
                        {opt.brand && <span className="case-picker-brand">{opt.brand}</span>}
                        {opt.finishSwatches && opt.finishSwatches.length > 0 && (
                          <span className="case-picker-swatches" aria-hidden="true">
                            {opt.finishSwatches.slice(0, 4).map((hex, idx) => (
                              <span key={idx} style={{ background: hex }} />
                            ))}
                          </span>
                        )}
                      </div>
                      <div className="case-picker-name" title={opt.label}>
                        {opt.label}
                      </div>
                      <div className="case-picker-specs">
                        {typeof opt.maxGpuLengthMm === 'number' && opt.maxGpuLengthMm > 0 && (
                          <span>{t('parts.casePickerGpuLimit', { mm: Math.round(opt.maxGpuLengthMm) })}</span>
                        )}
                        {typeof opt.maxCoolerHeightMm === 'number' && opt.maxCoolerHeightMm > 0 && (
                          <span>{t('parts.casePickerCoolerLimit', { mm: Math.round(opt.maxCoolerHeightMm) })}</span>
                        )}
                        {layoutLabel && <span>{layoutLabel}</span>}
                      </div>
                      {dims && <div className="case-picker-dims">{dims}</div>}
                    </div>
                  </button>
                );
              })}
            </div>
          )}
        </div>
      </div>
    </div>
  );

  return createPortal(modal, document.body);
}

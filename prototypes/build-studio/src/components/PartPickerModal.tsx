import { useEffect, useMemo, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import {
  Check,
  CircuitBoard,
  Cpu,
  Fan,
  MemoryStick,
  Monitor,
  RotateCcw,
  Search,
  Trash2,
  X,
  Zap,
} from 'lucide-react';
import { assetUrl } from '../engine/core/assetUrl';
import { useI18n } from '../i18n';
import type { HardwareCatalogItem, PartCategory } from '../engine/domain/types';

export interface PartPickerModalProps {
  open: boolean;
  title: string;
  category: PartCategory;
  selectedPartId: string;
  items: readonly HardwareCatalogItem[];
  allowEmpty?: boolean;
  emptyStateText?: string;
  onClose: () => void;
  onSelect: (partId: string) => void;
}

type SortKey = 'spec' | 'name' | 'brand';

export function cleanPartName(name: string): string {
  return name.replace(/^★\s*|\s*★$/g, '');
}

/** Resolves a part's pre-rendered WebP thumbnail from explicit API `previewUrl` or its `/models/<stem>.glb` path. */
export function resolvePartPreviewUrl(item: HardwareCatalogItem | null | undefined): string | null {
  if (!item) return null;
  if (item.previewUrl) {
    try {
      return assetUrl(item.previewUrl);
    } catch {
      return null;
    }
  }
  const glb = item.glbUrl;
  if (glb && glb.startsWith('/models/') && glb.toLowerCase().endsWith('.glb')) {
    const stem = glb.slice('/models/'.length, -4);
    try {
      return assetUrl(`/previews/${stem}.webp`);
    } catch {
      return null;
    }
  }
  return null;
}

export function PartCategoryIcon({ category, size = 15 }: { category: PartCategory; size?: number }) {
  switch (category) {
    case 'mobo':
      return <CircuitBoard size={size} />;
    case 'ram':
      return <MemoryStick size={size} />;
    case 'gpu':
      return <Monitor size={size} />;
    case 'psu':
      return <Zap size={size} />;
    case 'cooler':
      return <Cpu size={size} />;
    case 'fan_top':
    case 'fan_rear':
      return <Fan size={size} />;
  }
}

function effectiveCoolerStyle(item: HardwareCatalogItem): 'low-profile' | 'tower' | 'aio' | undefined {
  const s = item.specs ?? {};
  const style = item.coolerStyle ?? s.coolerStyle;
  if (style) return style;
  if (item.radiatorGlbUrl || s.radiatorSizeMm) return 'aio';
  return undefined;
}

function effectiveFormFactor(item: HardwareCatalogItem): string {
  return (item.formFactor ?? item.specs?.formFactor ?? '').trim();
}

function primaryBadge(item: HardwareCatalogItem, locale: 'ko' | 'en'): string | null {
  const s = item.specs ?? {};
  if (item.category === 'gpu') {
    return typeof s.lengthMm === 'number' && s.lengthMm > 0 ? `${Math.round(s.lengthMm)}mm` : null;
  }
  if (item.category === 'cooler') {
    const style = effectiveCoolerStyle(item);
    if (style === 'aio') {
      return s.radiatorSizeMm ? `AIO ${Math.round(s.radiatorSizeMm)}` : 'AIO';
    }
    return typeof s.heightMm === 'number' && s.heightMm > 0 ? `${Math.round(s.heightMm)}mm` : null;
  }
  if (item.category === 'fan_top' || item.category === 'fan_rear') {
    const sz = s.fanSizeMm ?? s.widthMm;
    if (typeof sz === 'number' && sz > 0) {
      return typeof s.fanThicknessMm === 'number' && s.fanThicknessMm > 0
        ? `${Math.round(sz)}×${Math.round(s.fanThicknessMm)}mm`
        : `${Math.round(sz)}mm`;
    }
    return null;
  }
  if (item.category === 'psu') {
    return typeof s.wattage === 'number' && s.wattage > 0 ? `${Math.round(s.wattage)}W` : null;
  }
  if (item.category === 'ram') {
    return typeof s.heightMm === 'number' && s.heightMm > 0 ? `${Math.round(s.heightMm)}mm` : null;
  }
  if (item.category === 'mobo') {
    return effectiveFormFactor(item) || (s.socket ? s.socket : null);
  }
  return locale === 'en' ? null : null;
}

function secondaryBadge(
  item: HardwareCatalogItem,
  locale: 'ko' | 'en',
): { label: string; kind: 'sff' | 'matx' | 'atx' } | null {
  const s = item.specs ?? {};
  if (item.category === 'gpu' && typeof s.slots === 'number' && s.slots > 0) {
    const slots = Number.isInteger(s.slots) ? `${s.slots}` : s.slots.toFixed(1);
    return { label: locale === 'en' ? `${slots}-slot` : `${slots}슬롯`, kind: s.slots <= 2.2 ? 'sff' : s.slots <= 3 ? 'matx' : 'atx' };
  }
  if (item.category === 'cooler') {
    const style = effectiveCoolerStyle(item);
    if (style === 'aio') return { label: locale === 'en' ? 'Liquid' : '수랭', kind: 'matx' };
    if (style === 'low-profile') return { label: 'LP', kind: 'sff' };
    if (style === 'tower') return { label: locale === 'en' ? 'Tower' : '타워', kind: 'atx' };
  }
  if (item.category === 'psu') {
    const ff = effectiveFormFactor(item);
    if (ff) {
      const lower = ff.toLowerCase();
      return { label: ff, kind: lower.includes('sfx') || lower.includes('flex') ? 'sff' : 'atx' };
    }
  }
  if (item.category === 'mobo' && s.socket) {
    return { label: s.socket, kind: 'sff' };
  }
  return null;
}

function specChips(item: HardwareCatalogItem, locale: 'ko' | 'en'): string[] {
  const s = item.specs ?? {};
  const chips: string[] = [];
  if (item.category === 'gpu') {
    if (typeof s.lengthMm === 'number' && s.lengthMm > 0) chips.push(`${Math.round(s.lengthMm)}mm`);
    if (typeof s.slots === 'number' && s.slots > 0) {
      const slots = Number.isInteger(s.slots) ? `${s.slots}` : s.slots.toFixed(1);
      chips.push(locale === 'en' ? `${slots} slots` : `${slots}슬롯`);
    }
    if (typeof s.wattage === 'number' && s.wattage > 0) chips.push(`${Math.round(s.wattage)}W`);
  } else if (item.category === 'cooler') {
    const style = effectiveCoolerStyle(item);
    if (style === 'aio' && s.radiatorSizeMm) chips.push(`${Math.round(s.radiatorSizeMm)}mm`);
    if (typeof s.heightMm === 'number' && s.heightMm > 0) {
      chips.push(locale === 'en' ? `H ${Math.round(s.heightMm)}mm` : `높이 ${Math.round(s.heightMm)}mm`);
    }
    const tdp = item.tdpW ?? s.tdpW;
    if (typeof tdp === 'number' && tdp > 0) chips.push(`TDP ${Math.round(tdp)}W`);
  } else if (item.category === 'fan_top' || item.category === 'fan_rear') {
    const sz = s.fanSizeMm ?? s.widthMm;
    if (typeof sz === 'number' && sz > 0) chips.push(`${Math.round(sz)}mm`);
    if (typeof s.fanThicknessMm === 'number' && s.fanThicknessMm > 0) chips.push(`${Math.round(s.fanThicknessMm)}T`);
    if (typeof s.airflowCfm === 'number' && s.airflowCfm > 0) chips.push(`${s.airflowCfm} CFM`);
  } else if (item.category === 'psu') {
    const ff = effectiveFormFactor(item);
    if (ff) chips.push(ff);
    if (typeof s.wattage === 'number' && s.wattage > 0) chips.push(`${Math.round(s.wattage)}W`);
    if (typeof s.lengthMm === 'number' && s.lengthMm > 0) chips.push(`${Math.round(s.lengthMm)}mm`);
  } else if (item.category === 'mobo') {
    const ff = effectiveFormFactor(item);
    if (ff) chips.push(ff);
    if (s.socket) chips.push(s.socket);
  } else if (item.category === 'ram') {
    if (typeof s.heightMm === 'number' && s.heightMm > 0) {
      chips.push(locale === 'en' ? `H ${Math.round(s.heightMm)}mm` : `높이 ${Math.round(s.heightMm)}mm`);
    }
  }
  return chips;
}

/** Concise one-line metadata shown below the part name on the sidebar trigger button. */
export function formatPartSummaryMeta(item: HardwareCatalogItem, locale: 'ko' | 'en'): string {
  const chips = specChips(item, locale);
  const parts = [item.brand?.trim(), ...chips.slice(0, 2)].filter(Boolean);
  if (parts.length > 0) return parts.join(' · ');
  return item.subtitle || '';
}

interface SubFilterOption {
  id: string;
  label: string;
  matches: (item: HardwareCatalogItem) => boolean;
}

function subFiltersForCategory(category: PartCategory, locale: 'ko' | 'en'): SubFilterOption[] {
  const all = { id: 'all', label: locale === 'en' ? 'All' : '전체', matches: () => true };
  if (category === 'cooler') {
    return [
      all,
      { id: 'low-profile', label: locale === 'en' ? 'Low-Profile' : '로우프로파일', matches: (i) => effectiveCoolerStyle(i) === 'low-profile' },
      { id: 'tower', label: locale === 'en' ? 'Tower' : '타워', matches: (i) => effectiveCoolerStyle(i) === 'tower' },
      { id: 'aio', label: locale === 'en' ? 'AIO Liquid' : 'AIO 수랭', matches: (i) => effectiveCoolerStyle(i) === 'aio' },
    ];
  }
  if (category === 'fan_top' || category === 'fan_rear') {
    return [
      all,
      { id: 'small', label: '≤92mm', matches: (i) => { const s = i.specs?.fanSizeMm ?? i.specs?.widthMm ?? 0; return s > 0 && s <= 96; } },
      { id: '120', label: '120mm', matches: (i) => { const s = i.specs?.fanSizeMm ?? i.specs?.widthMm ?? 120; return s > 96 && s < 135; } },
      { id: '140', label: '140mm+', matches: (i) => { const s = i.specs?.fanSizeMm ?? i.specs?.widthMm ?? 0; return s >= 135; } },
    ];
  }
  if (category === 'mobo') {
    return [
      all,
      { id: 'itx', label: 'Mini-ITX', matches: (i) => /mini[\s-]?itx|^itx$/i.test(effectiveFormFactor(i)) },
      { id: 'matx', label: 'Micro-ATX', matches: (i) => /micro[\s-]?atx|matx/i.test(effectiveFormFactor(i)) },
      { id: 'atx', label: 'ATX', matches: (i) => /^e?-?atx$/i.test(effectiveFormFactor(i)) },
    ];
  }
  if (category === 'psu') {
    return [
      all,
      { id: 'sfx', label: 'SFX', matches: (i) => /^sfx$/i.test(effectiveFormFactor(i)) },
      { id: 'sfx-l', label: 'SFX-L', matches: (i) => /^sfx-l$/i.test(effectiveFormFactor(i)) },
      { id: 'atx', label: 'ATX', matches: (i) => /^atx$/i.test(effectiveFormFactor(i)) },
      { id: 'flex', label: 'Flex', matches: (i) => /flex/i.test(effectiveFormFactor(i)) },
    ];
  }
  if (category === 'gpu') {
    return [
      all,
      { id: 'short', label: '≤220mm', matches: (i) => { const l = i.specs?.lengthMm ?? 0; return l > 0 && l <= 220; } },
      { id: 'mid', label: '221–305mm', matches: (i) => { const l = i.specs?.lengthMm ?? 0; return l > 220 && l <= 305; } },
      { id: 'long', label: '305mm+', matches: (i) => (i.specs?.lengthMm ?? 0) > 305 },
    ];
  }
  return [];
}

function specSortValue(item: HardwareCatalogItem): number {
  const s = item.specs ?? {};
  if (item.category === 'gpu') return s.lengthMm ?? 9999;
  if (item.category === 'cooler') return s.heightMm ?? (s.radiatorSizeMm ? 1000 + s.radiatorSizeMm : 9999);
  if (item.category === 'fan_top' || item.category === 'fan_rear') return s.fanSizeMm ?? s.widthMm ?? 9999;
  if (item.category === 'psu') return -(s.wattage ?? 0);
  if (item.category === 'ram') return s.heightMm ?? 9999;
  return 0;
}

function specSortLabel(category: PartCategory, locale: 'ko' | 'en'): string | null {
  if (category === 'gpu') return locale === 'en' ? 'Length' : '길이순';
  if (category === 'cooler' || category === 'ram') return locale === 'en' ? 'Height' : '높이순';
  if (category === 'fan_top' || category === 'fan_rear') return locale === 'en' ? 'Size' : '크기순';
  if (category === 'psu') return locale === 'en' ? 'Wattage' : '출력순';
  return null;
}

export function PartPickerModal({
  open,
  title,
  category,
  selectedPartId,
  items,
  allowEmpty = true,
  emptyStateText,
  onClose,
  onSelect,
}: PartPickerModalProps) {
  const { locale, t } = useI18n();
  const [query, setQuery] = useState('');
  const [brandFilter, setBrandFilter] = useState('all');
  const [subFilter, setSubFilter] = useState('all');
  const hasSpecSort = specSortLabel(category, locale) !== null;
  const [sortBy, setSortBy] = useState<SortKey>(hasSpecSort ? 'spec' : 'name');
  const [brokenImages, setBrokenImages] = useState<Record<string, true>>({});
  const searchInputRef = useRef<HTMLInputElement | null>(null);

  // Reset filters cleanly whenever the modal opens for a slot/category.
  useEffect(() => {
    if (!open) return;
    setQuery('');
    setBrandFilter('all');
    setSubFilter('all');
    setSortBy(specSortLabel(category, locale) !== null ? 'spec' : 'name');
  }, [open, category, title, locale]);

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
    for (const item of items) {
      const raw = item.brand?.trim();
      if (!raw) continue;
      const key = raw.toLowerCase();
      if (!map.has(key)) map.set(key, raw);
    }
    return Array.from(map.entries()).sort((a, b) => a[1].localeCompare(b[1]));
  }, [items]);

  const subFilters = useMemo(() => {
    const allOpts = subFiltersForCategory(category, locale);
    if (allOpts.length <= 1) return [];
    // Hide sub-filter pills that have zero matching items in the current slot's list.
    const available = allOpts.filter((opt) => opt.id === 'all' || items.some((item) => opt.matches(item)));
    return available.length > 2 ? available : [];
  }, [category, locale, items]);

  const activeSubFilter = subFilters.find((f) => f.id === subFilter) ?? null;

  const filtered = useMemo(() => {
    const tokens = query.trim().toLowerCase().split(/\s+/).filter(Boolean);
    const list = items.filter((item) => {
      if (brandFilter !== 'all' && (item.brand?.trim().toLowerCase() ?? '') !== brandFilter) return false;
      if (activeSubFilter && !activeSubFilter.matches(item)) return false;
      if (tokens.length > 0) {
        const hay = [
          cleanPartName(item.name),
          item.brand,
          item.subtitle,
          item.wikiTitle,
          ...(item.wikiAliases ?? []),
          effectiveFormFactor(item),
          effectiveCoolerStyle(item),
          item.specs?.socket,
          ...specChips(item, locale),
        ]
          .filter(Boolean)
          .join(' ')
          .toLowerCase();
        if (!tokens.every((tok) => hay.includes(tok))) return false;
      }
      return true;
    });

    return [...list].sort((a, b) => {
      if (sortBy === 'brand') {
        const bc = (a.brand ?? '').localeCompare(b.brand ?? '');
        return bc !== 0 ? bc : cleanPartName(a.name).localeCompare(cleanPartName(b.name));
      }
      if (sortBy === 'spec' && hasSpecSort) {
        const diff = specSortValue(a) - specSortValue(b);
        if (diff !== 0) return diff;
      }
      return cleanPartName(a.name).localeCompare(cleanPartName(b.name));
    });
  }, [items, query, brandFilter, activeSubFilter, sortBy, hasSpecSort, locale]);

  const hasActiveFilters = Boolean(query.trim()) || brandFilter !== 'all' || subFilter !== 'all';

  const resetFilters = () => {
    setQuery('');
    setBrandFilter('all');
    setSubFilter('all');
  };

  if (!open) return null;

  const specSortText = specSortLabel(category, locale);

  const modal = (
    <div
      className="modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label={t('parts.partPickerTitle', { category: title })}
      onClick={onClose}
    >
      <div className="modal-card case-picker-modal part-picker-modal" onClick={(e) => e.stopPropagation()}>
        <div className="modal-header">
          <div className="modal-title-row">
            <PartCategoryIcon category={category} size={16} />
            <h2>{t('parts.partPickerTitle', { category: title })}</h2>
            <span className="gallery-count">
              {hasActiveFilters
                ? t('parts.casePickerFilteredCount', { shown: filtered.length, total: items.length })
                : t('parts.casePickerCount', { shown: items.length })}
            </span>
          </div>
          <div className="part-picker-header-actions">
            {allowEmpty && selectedPartId && (
              <button
                type="button"
                className="top-btn sm part-picker-detach-btn"
                onClick={() => {
                  onSelect('');
                  onClose();
                }}
              >
                <Trash2 size={12} /> {t('parts.partPickerRemove')}
              </button>
            )}
            <button
              type="button"
              className="icon-close-btn"
              onClick={onClose}
              aria-label={t('common.close')}
            >
              <X size={16} />
            </button>
          </div>
        </div>

        <div className="case-picker-toolbar">
          <div className="case-picker-toolbar-row">
            <label className="search-box case-picker-search">
              <Search size={13} />
              <input
                ref={searchInputRef}
                type="search"
                value={query}
                placeholder={t('parts.partPickerSearchPlaceholder', { category: title })}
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

            {brands.length > 1 && (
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
            )}

            <div className="segmented inline" role="group">
              {specSortText && (
                <button
                  type="button"
                  className={sortBy === 'spec' ? 'active' : ''}
                  onClick={() => setSortBy('spec')}
                >
                  {specSortText}
                </button>
              )}
              <button
                type="button"
                className={sortBy === 'name' ? 'active' : ''}
                onClick={() => setSortBy('name')}
              >
                {t('parts.casePickerSortName')}
              </button>
              <button
                type="button"
                className={sortBy === 'brand' ? 'active' : ''}
                onClick={() => setSortBy('brand')}
              >
                {t('parts.partPickerSortBrand')}
              </button>
            </div>
          </div>

          {(subFilters.length > 0 || hasActiveFilters) && (
            <div className="case-picker-filters">
              {subFilters.length > 0 && (
                <div className="case-picker-pill-group">
                  {subFilters.map((opt) => (
                    <button
                      key={opt.id}
                      type="button"
                      className={`filter-pill ${subFilter === opt.id ? 'active' : ''}`}
                      aria-pressed={subFilter === opt.id}
                      onClick={() => setSubFilter(opt.id)}
                    >
                      {opt.label}
                    </button>
                  ))}
                </div>
              )}

              {hasActiveFilters && (
                <button type="button" className="top-btn sm case-picker-reset" onClick={resetFilters}>
                  <RotateCcw size={12} /> {t('common.reset')}
                </button>
              )}
            </div>
          )}
        </div>

        <div className="case-picker-body">
          {items.length === 0 ? (
            <div className="gallery-empty">
              <p>{emptyStateText ?? t('parts.partPickerEmpty')}</p>
            </div>
          ) : filtered.length === 0 ? (
            <div className="gallery-empty">
              <p>{t('parts.partPickerEmpty')}</p>
              {hasActiveFilters && (
                <button type="button" className="top-btn" onClick={resetFilters}>
                  <RotateCcw size={13} /> {t('common.reset')}
                </button>
              )}
            </div>
          ) : (
            <div className="case-picker-grid">
              {filtered.map((item) => {
                const isSelected = item.id === selectedPartId;
                const displayName = cleanPartName(item.name);
                const previewUrl = resolvePartPreviewUrl(item);
                const showImg = Boolean(previewUrl) && !brokenImages[item.id];
                const badge1 = primaryBadge(item, locale);
                const badge2 = secondaryBadge(item, locale);
                const chips = specChips(item, locale);
                const finishes = item.finishes && item.finishes.length >= 2 ? item.finishes : [];

                return (
                  <button
                    key={item.id}
                    type="button"
                    className={`case-picker-card ${isSelected ? 'selected' : ''}`}
                    aria-pressed={isSelected}
                    onClick={() => {
                      onSelect(item.id);
                      onClose();
                    }}
                  >
                    <div className="case-picker-thumb">
                      {showImg ? (
                        <img
                          src={previewUrl!}
                          alt={displayName}
                          loading="lazy"
                          onError={() =>
                            setBrokenImages((prev) => ({ ...prev, [item.id]: true }))
                          }
                        />
                      ) : (
                        <div className="case-picker-thumb-fallback">
                          <PartCategoryIcon category={category} size={22} />
                          <span>{displayName}</span>
                        </div>
                      )}
                      {(badge1 || badge2) && (
                        <div className="case-picker-badges-top">
                          {badge1 && <span className="case-vol-badge">{badge1}</span>}
                          {badge2 && <span className={`case-ff-badge ${badge2.kind}`}>{badge2.label}</span>}
                        </div>
                      )}
                      {isSelected && (
                        <span className="case-selected-badge">
                          <Check size={11} /> {t('parts.casePickerSelected')}
                        </span>
                      )}
                    </div>

                    <div className="case-picker-card-body">
                      <div className="case-picker-card-head">
                        {item.brand && <span className="case-picker-brand">{item.brand}</span>}
                        {finishes.length > 0 && (
                          <span className="case-picker-swatches" aria-hidden="true">
                            {finishes.slice(0, 4).map((f) => (
                              <span
                                key={f.id}
                                style={{
                                  background: f.isTwoTone && f.secondaryHex
                                    ? `linear-gradient(135deg, ${f.albedoHex} 50%, ${f.secondaryHex} 50%)`
                                    : f.swatchHex,
                                }}
                              />
                            ))}
                          </span>
                        )}
                      </div>
                      <div className="case-picker-name" title={displayName}>
                        {displayName}
                      </div>
                      {chips.length > 0 && (
                        <div className="case-picker-specs">
                          {chips.map((chip, idx) => (
                            <span key={idx}>{chip}</span>
                          ))}
                        </div>
                      )}
                      {item.subtitle && <div className="case-picker-dims">{item.subtitle}</div>}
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

import { useEffect, useId, useRef, useState, type KeyboardEvent } from 'react';
import { ChevronDown, Search } from 'lucide-react';
import { useI18n } from '../i18n';

interface SelectOption {
  value: string;
  label: string;
  brand?: string;
  subtitle?: string;
  badge?: string;
  searchText?: string;
}

interface SearchableSelectProps {
  id?: string;
  ariaLabel: string;
  value: string;
  options: SelectOption[];
  placeholder?: string;
  searchPlaceholder?: string;
  allowEmpty?: boolean;
  emptyLabel?: string;
  emptyStateText?: string;
  disabled?: boolean;
  onOpen?: () => void;
  onChange: (value: string) => void;
}

export function SearchableSelect({
  id,
  ariaLabel,
  value,
  options,
  placeholder,
  searchPlaceholder,
  allowEmpty = false,
  emptyLabel,
  emptyStateText,
  disabled = false,
  onOpen,
  onChange,
}: SearchableSelectProps) {
  const { t } = useI18n();
  const resolvedPlaceholder = placeholder ?? t('common.select');
  const resolvedSearchPlaceholder = searchPlaceholder ?? t('common.search');
  const resolvedEmptyLabel = emptyLabel ?? t('common.none');
  const resolvedEmptyStateText = emptyStateText ?? t('common.noResults');
  const listId = useId();
  const valueId = useId();
  const rootRef = useRef<HTMLDivElement>(null);
  const triggerRef = useRef<HTMLButtonElement>(null);
  const popoverRef = useRef<HTMLDivElement>(null);
  const searchRef = useRef<HTMLInputElement>(null);
  const activeRef = useRef<HTMLDivElement>(null);
  const [open, setOpen] = useState(false);
  const [query, setQuery] = useState('');
  const [activeIndex, setActiveIndex] = useState(-1);
  const expanded = open && !disabled;

  const selected = options.find((option) => option.value === value);
  const tokens = query.trim().toLowerCase().split(/\s+/).filter(Boolean);
  const matches = (option: SelectOption) => {
    const searchable = [option.label, option.brand, option.subtitle, option.searchText]
      .join(' ').toLowerCase();
    return tokens.every((token) => searchable.includes(token));
  };
  const filtered = expanded ? options.filter(matches) : [];
  const emptyOption: SelectOption = { value: '', label: resolvedEmptyLabel };
  const choices = allowEmpty && matches(emptyOption) ? [emptyOption, ...filtered] : filtered;
  const activeOption = choices[activeIndex];

  useEffect(() => {
    if (!expanded) return;
    searchRef.current?.focus();
    popoverRef.current?.scrollIntoView?.({ block: 'nearest' });

    const closeOutside = (event: Event) => {
      if (!rootRef.current?.contains(event.target as Node)) setOpen(false);
    };
    document.addEventListener('pointerdown', closeOutside);
    document.addEventListener('focusin', closeOutside);
    return () => {
      document.removeEventListener('pointerdown', closeOutside);
      document.removeEventListener('focusin', closeOutside);
    };
  }, [expanded]);

  useEffect(() => {
    activeRef.current?.scrollIntoView?.({ block: 'nearest' });
  }, [activeIndex]);

  const openList = () => {
    setQuery('');
    setActiveIndex(-1);
    setOpen(true);
    onOpen?.();
  };

  const closeList = () => {
    setOpen(false);
    triggerRef.current?.focus();
  };

  const select = (option: SelectOption) => {
    onChange(option.value);
    closeList();
  };

  const handleSearchKey = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.nativeEvent.isComposing) return;
    switch (event.key) {
      case 'ArrowDown':
      case 'ArrowUp': {
        event.preventDefault();
        if (!choices.length) return;
        const direction = event.key === 'ArrowDown' ? 1 : -1;
        const next = activeOption ? activeIndex + direction : direction === 1 ? 0 : choices.length - 1;
        setActiveIndex((next + choices.length) % choices.length);
        break;
      }
      case 'Enter':
        event.preventDefault();
        if (activeOption) select(activeOption);
        break;
      case 'Escape':
        event.preventDefault();
        closeList();
        break;
    }
  };

  return (
    <div className="searchable-select" ref={rootRef}>
      <button
        id={id}
        ref={triggerRef}
        type="button"
        className="searchable-select-trigger"
        aria-label={ariaLabel}
        aria-describedby={valueId}
        aria-expanded={expanded}
        aria-haspopup="listbox"
        aria-controls={expanded ? listId : undefined}
        disabled={disabled}
        onClick={expanded ? closeList : openList}
        onKeyDown={(event) => {
          if (event.key !== 'ArrowDown' && event.key !== 'ArrowUp') return;
          event.preventDefault();
          openList();
          const count = options.length + Number(allowEmpty);
          setActiveIndex(count ? (event.key === 'ArrowUp' ? count - 1 : 0) : -1);
        }}
      >
        <span id={valueId} className="searchable-select-value">
          {selected?.label ?? (allowEmpty ? resolvedEmptyLabel : resolvedPlaceholder)}
        </span>
        <span className="searchable-select-count" aria-hidden="true">{options.length}</span>
        <ChevronDown size={14} aria-hidden="true" />
      </button>
      {expanded && (
        <div className="searchable-select-popover" ref={popoverRef}>
          <div className="searchable-select-search">
            <Search size={14} aria-hidden="true" />
            <input
              ref={searchRef}
              type="search"
              role="combobox"
              aria-label={t('select.searchAriaLabel', { label: ariaLabel })}
              aria-autocomplete="list"
              aria-expanded="true"
              aria-controls={listId}
              aria-activedescendant={activeOption ? `${listId}-${activeIndex}` : undefined}
              placeholder={resolvedSearchPlaceholder}
              value={query}
              onChange={(event) => {
                setQuery(event.target.value);
                setActiveIndex(-1);
              }}
              onKeyDown={handleSearchKey}
            />
          </div>
          <div className="searchable-select-options" id={listId} role="listbox" aria-label={ariaLabel}>
            {choices.map((option, index) => (
              <div
                key={option.value}
                id={`${listId}-${index}`}
                ref={index === activeIndex ? activeRef : undefined}
                className="searchable-select-option"
                data-active={index === activeIndex}
                role="option"
                aria-selected={option.value === value}
                onMouseDown={(event) => event.preventDefault()}
                onClick={() => select(option)}
              >
                <span className="searchable-select-option-copy">
                  <span>{option.label}</span>
                  {(option.brand || option.subtitle) && (
                    <small>{[option.brand, option.subtitle].filter(Boolean).join(' / ')}</small>
                  )}
                </span>
                {option.badge && <small className="searchable-select-badge">{option.badge}</small>}
              </div>
            ))}
          </div>
          {filtered.length === 0 && (
            <div className="searchable-select-empty" role="status">
              {options.length === 0 ? resolvedEmptyStateText : t('common.noResults')}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

// @vitest-environment jsdom
import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  I18nProvider,
  LOCALE_STORAGE_KEY,
  createTranslator,
  detectInitialLocale,
  en,
  interpolate,
  ko,
  translateEngineWarning,
  useI18n,
} from '../../src/i18n';
import { LegalNoticeModal } from '../../src/components/studio/LegalNoticeModal';
import { StudioTopBar } from '../../src/components/studio/StudioTopBar';
import { StudioProvider, createStudioState } from '../../src/state/studioStore';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

function extractPlaceholders(text: string): string[] {
  return Array.from(text.matchAll(/\{([a-zA-Z0-9_]+)\}/g), (m) => m[1]).sort();
}

describe('i18n dictionaries', () => {
  it('has 1:1 key parity between ko and en with no empty strings', () => {
    const koKeys = Object.keys(ko).sort();
    const enKeys = Object.keys(en).sort();
    expect(enKeys).toEqual(koKeys);
    for (const key of koKeys as Array<keyof typeof ko>) {
      expect(ko[key].trim().length, `ko[${key}] should be non-empty`).toBeGreaterThan(0);
      expect(en[key].trim().length, `en[${key}] should be non-empty`).toBeGreaterThan(0);
    }
  });

  it('keeps matching interpolation placeholders across ko and en', () => {
    for (const key of Object.keys(ko) as Array<keyof typeof ko>) {
      expect(extractPlaceholders(en[key]), `placeholder mismatch for ${key}`).toEqual(
        extractPlaceholders(ko[key]),
      );
    }
  });
});

describe('interpolate & createTranslator', () => {
  it('interpolates multiple variables and preserves unmatched placeholders', () => {
    expect(interpolate('Hello {name}, {count} items ({missing})', { name: 'T1', count: 3 }))
      .toBe('Hello T1, 3 items ({missing})');
    const tEn = createTranslator('en');
    const tKo = createTranslator('ko');
    expect(tEn('compare.warningsCount', { count: 2 })).toBe('⚠ 2 compatibility warnings');
    expect(tKo('compare.warningsCount', { count: 2 })).toBe('⚠ 호환성 경고 2건');
  });
});

describe('detectInitialLocale', () => {
  const makeStorage = (value: string | null) => ({
    getItem: (key: string) => (key === LOCALE_STORAGE_KEY ? value : null),
  });

  it('prioritizes ?lang= query over localStorage and navigator.language', () => {
    expect(
      detectInitialLocale({
        search: '?case=formd-t1&lang=en',
        storage: makeStorage('ko'),
        navigatorLanguage: 'ko-KR',
        userAgent: 'Mozilla/5.0 Chrome/120',
      }),
    ).toBe('en');

    expect(
      detectInitialLocale({
        search: '?lang=ko&build=123',
        storage: makeStorage('en'),
        navigatorLanguage: 'en-US',
        userAgent: 'Mozilla/5.0 Chrome/120',
      }),
    ).toBe('ko');
  });

  it('falls back to localStorage when ?lang= is absent', () => {
    expect(
      detectInitialLocale({
        search: '?case=lp-p8',
        storage: makeStorage('en'),
        navigatorLanguage: 'ko-KR',
        userAgent: 'Mozilla/5.0 Chrome/120',
      }),
    ).toBe('en');

    expect(
      detectInitialLocale({
        search: '',
        storage: makeStorage('ko'),
        navigatorLanguage: 'en-US',
        userAgent: 'Mozilla/5.0 Chrome/120',
      }),
    ).toBe('ko');
  });

  it('detects browser language in real browsers and defaults to ko in jsdom', () => {
    expect(
      detectInitialLocale({
        search: '',
        storage: makeStorage(null),
        navigatorLanguage: 'en-US',
        userAgent: 'Mozilla/5.0 (Macintosh; Intel Mac OS X) AppleWebKit/537.36 Chrome/130.0',
      }),
    ).toBe('en');

    expect(
      detectInitialLocale({
        search: '',
        storage: makeStorage(null),
        navigatorLanguage: 'ko-KR',
        userAgent: 'Mozilla/5.0 (Macintosh; Intel Mac OS X) AppleWebKit/537.36 Chrome/130.0',
      }),
    ).toBe('ko');

    expect(
      detectInitialLocale({
        search: '',
        storage: makeStorage(null),
        navigatorLanguage: 'en-US',
        userAgent: 'Mozilla/5.0 (darwin) AppleWebKit/537.36 jsdom/26.0.0',
      }),
    ).toBe('ko');

    expect(
      detectInitialLocale({
        search: '',
        storage: makeStorage(null),
        navigatorLanguage: null,
        userAgent: null,
      }),
    ).toBe('ko');
  });
});

describe('I18nProvider, URL/localStorage sync & UI toggle', () => {
  let host: HTMLDivElement;
  let root: ReturnType<typeof createRoot>;
  const prevUrl = window.location.href;
  const prevTitle = document.title;
  const prevLang = document.documentElement.lang;

  beforeEach(() => {
    window.localStorage.clear();
    host = document.createElement('div');
    document.body.appendChild(host);
    root = createRoot(host);
  });

  afterEach(() => {
    act(() => root.unmount());
    host.remove();
    window.history.replaceState(null, '', prevUrl);
    document.title = prevTitle;
    document.documentElement.lang = prevLang;
    window.localStorage.clear();
  });

  it('toggles language, persists to localStorage, updates html lang/title, and preserves query params', () => {
    window.history.replaceState(null, '', '/?build=abc123&case=formd-t1&compare=formd-t1,lp-p8');
    const state = createStudioState();

    act(() => {
      root.render(
        <I18nProvider>
          <StudioProvider initialState={state}>
            <StudioTopBar
              comparing={false}
              sandboxPreviewActive={false}
              apiConnected={true}
              savingBuild={false}
              savedBuildId={null}
              shareUrl={null}
              onToggleComparison={vi.fn()}
              onCopyShareUrl={vi.fn()}
              onOpenSaveModal={vi.fn()}
            />
          </StudioProvider>
        </I18nProvider>,
      );
    });

    expect(document.documentElement.lang).toBe('ko');
    expect(document.title).toBe(ko['doc.title']);
    expect(host.textContent).toContain('케이스 비교');

    const enBtn = Array.from(host.querySelectorAll<HTMLButtonElement>('.lang-toggle-btn')).find(
      (b) => b.textContent === 'EN',
    )!;
    act(() => enBtn.click());

    expect(document.documentElement.lang).toBe('en');
    expect(document.title).toBe(en['doc.title']);
    expect(window.localStorage.getItem(LOCALE_STORAGE_KEY)).toBe('en');
    expect(host.textContent).toContain('Compare Cases');

    const params = new URLSearchParams(window.location.search);
    expect(params.get('lang')).toBe('en');
    expect(params.get('build')).toBe('abc123');
    expect(params.get('case')).toBe('formd-t1');
    expect(params.get('compare')).toBe('formd-t1,lp-p8');

    const koBtn = Array.from(host.querySelectorAll<HTMLButtonElement>('.lang-toggle-btn')).find(
      (b) => b.textContent === 'KO',
    )!;
    act(() => koBtn.click());
    expect(document.documentElement.lang).toBe('ko');
    expect(window.localStorage.getItem(LOCALE_STORAGE_KEY)).toBe('ko');
    expect(new URLSearchParams(window.location.search).get('lang')).toBe('ko');
  });

  it('renders LegalNoticeModal completely in English when ?lang=en is set', () => {
    window.history.replaceState(null, '', '/?lang=en');
    act(() => {
      root.render(
        <I18nProvider>
          <LegalNoticeModal open={true} onClose={vi.fn()} />
        </I18nProvider>,
      );
    });
    const text = host.textContent ?? '';
    expect(text).toContain('Unofficial Reference Models · Legal Notice');
    expect(text).toContain('Rights Holder Correction & Removal Requests');
    expect(text).not.toMatch(/[가-힣]/);
  });

  it('restores saved locale from localStorage via toggleLocale hook', () => {
    window.localStorage.setItem(LOCALE_STORAGE_KEY, 'en');
    window.history.replaceState(null, '', '/');

    function Probe() {
      const { locale, toggleLocale } = useI18n();
      return (
        <button type="button" data-testid="probe" onClick={toggleLocale}>
          {locale}
        </button>
      );
    }

    act(() => {
      root.render(
        <I18nProvider>
          <Probe />
        </I18nProvider>,
      );
    });

    const btn = host.querySelector<HTMLButtonElement>('[data-testid="probe"]')!;
    expect(btn.textContent).toBe('en');
    act(() => btn.click());
    expect(btn.textContent).toBe('ko');
  });
});

describe('translateEngineWarning', () => {
  it('translates Korean compatibility warnings in en mode and preserves ko mode', () => {
    const warn = 'GPU 길이 12mm 초과 (지원 325mm / 선택 337mm)';
    expect(translateEngineWarning(warn, 'ko')).toBe(warn);
    expect(translateEngineWarning(warn, 'en')).toBe(
      'GPU length exceeds limit by 12mm (max 325mm / selected 337mm)',
    );

    const psuWarn = '파워 750W < RTX 5090 FE 권장 1000W';
    expect(translateEngineWarning(psuWarn, 'en')).toBe(
      'PSU 750W is below recommended 1000W for RTX 5090 FE',
    );
  });
});

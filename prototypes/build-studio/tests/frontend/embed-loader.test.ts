import { readFileSync } from 'node:fs';
import { JSDOM } from 'jsdom';
import { afterEach, expect, it, vi } from 'vitest';
import { isAllowedParentOrigin } from '../../src/components/EmbedViewer';

const loader = readFileSync(new URL('../../public/embed-loader.js', import.meta.url), 'utf8');
const windows: Array<{ close(): void }> = [];
afterEach(() => {
  for (const window of windows.splice(0)) window.close();
});

function mountLoader(
  previewUrl = '/previews/T1.webp',
  embedUrl = '/build-studio/?embed=case&case=formd-t1',
  saveData = false,
) {
  const { window } = new JSDOM('<div id="mw-content-text"><div class="mw-parser-output"></div></div>', {
    url: 'https://sffwiki.org/wiki/FormD_T1',
    runScripts: 'outside-only',
  });
  windows.push(window);
  Object.defineProperty(window.navigator, 'connection', { value: { saveData } });
  const content = () => window.document.querySelector('.mw-parser-output')!;
  const card = () => window.document.querySelector('[data-sff-3d-mounted]')!;
  const callback = new Map<string, (entries: Array<{ isIntersecting: boolean }>) => void>();
  const disconnect = vi.fn();
  const config = { wgNamespaceNumber: 0, wgAction: 'view', wgTitle: 'FormD T1' };
  let refresh: (scope: Array<Element>) => void = () => {};
  const fetch = vi.fn(async () => ({
    ok: true,
    json: async () => ({ found: true, glbUrl: '/models/T1.glb', kind: 'case', name: 'FormD T1', previewUrl, embedUrl }),
  }));
  Object.assign(window, {
    fetch,
    mw: {
      config: { get: (key: keyof typeof config) => config[key] },
      hook: (name: string) => {
        expect(name).toBe('wikipage.content');
        return { add: (fn: typeof refresh) => { refresh = fn; } };
      },
    },
    IntersectionObserver: class {
      constructor(fn: (entries: Array<{ isIntersecting: boolean }>) => void, options: { rootMargin?: string }) {
        callback.set(options.rootMargin ? 'mount' : 'visibility', fn);
      }
      observe() {}
      disconnect() { disconnect(); }
    },
  });
  window.eval(loader);
  return {
    window, content, card, callback, fetch, disconnect,
    refresh: () => refresh([content()]),
  };
}

it('accepts only web parent origins under the same-origin, referrer, wiki, or local rules', () => {
  const viewer = 'https://models.sffwiki.org';
  expect(isAllowedParentOrigin(viewer, undefined, viewer)).toBe(true);
  expect(isAllowedParentOrigin('https://sandbox.example', 'https://sandbox.example', viewer)).toBe(true);
  expect(isAllowedParentOrigin('https://wiki.sffwiki.org', undefined, viewer)).toBe(true);
  expect(isAllowedParentOrigin('http://localhost:5178', undefined, viewer)).toBe(true);
  expect(isAllowedParentOrigin('http://127.0.0.1:5178', undefined, viewer)).toBe(true);
  expect(isAllowedParentOrigin('null', undefined, viewer)).toBe(false);
  expect(isAllowedParentOrigin('file://sffwiki.org', undefined, viewer)).toBe(false);
  expect(isAllowedParentOrigin('https://sffwiki.org.evil.example', undefined, viewer)).toBe(false);
});

it('deduplicates pending hooks, replays initial hidden state and syncs root and body theme changes', async () => {
  const h = mountLoader();
  h.refresh();
  h.refresh();
  await vi.waitFor(() => expect(h.card()).not.toBeNull());
  h.refresh();
  expect(h.fetch).toHaveBeenCalledOnce();
  expect(h.window.document.querySelectorAll('[data-sff-3d-mounted]')).toHaveLength(1);

  h.callback.get('visibility')!([{ isIntersecting: false }]);
  h.callback.get('mount')!([{ isIntersecting: true }]);
  const iframe = h.card().querySelector('iframe')!;
  expect(iframe.src).toContain('theme=light');
  const post = vi.spyOn(iframe.contentWindow!, 'postMessage').mockImplementation(() => {});
  iframe.dispatchEvent(new h.window.Event('load'));
  expect(post).toHaveBeenCalledWith({ type: 'sff-embed-visibility', visible: false }, 'https://sffwiki.org');
  post.mockClear();
  h.window.dispatchEvent(new h.window.MessageEvent('message', {
    origin: 'https://evil.example', source: iframe.contentWindow, data: { type: 'sff-embed-visibility-ready' },
  }));
  expect(post).not.toHaveBeenCalled();
  h.window.dispatchEvent(new h.window.MessageEvent('message', {
    origin: 'https://sffwiki.org', source: iframe.contentWindow, data: { type: 'sff-embed-visibility-ready' },
  }));
  expect(post).toHaveBeenCalledWith({ type: 'sff-embed-visibility', visible: false }, 'https://sffwiki.org');

  const previousBackground = (h.card() as HTMLElement).style.background;
  h.window.document.body.classList.add('skin-theme-clientpref-night');
  await vi.waitFor(() => expect(post).toHaveBeenCalledWith({ type: 'sff-embed-theme', theme: 'dark' }, 'https://sffwiki.org'));
  expect((h.card() as HTMLElement).style.background).not.toBe(previousBackground);
  h.window.document.documentElement.classList.add('skin-theme-clientpref-day');
  await vi.waitFor(() => expect(post).toHaveBeenLastCalledWith({ type: 'sff-embed-theme', theme: 'light' }, 'https://sffwiki.org'));
  expect(h.card().querySelector('iframe')).toBe(iframe);

  h.content().replaceWith(h.window.document.createElement('div'));
  h.window.document.querySelector('#mw-content-text > div')!.className = 'mw-parser-output';
  h.refresh();
  await vi.waitFor(() => expect(h.window.document.querySelectorAll('[data-sff-3d-mounted]')).toHaveLength(1));
  expect(h.fetch).toHaveBeenCalledTimes(2);
  expect(h.disconnect).toHaveBeenCalled();
});

it.each([
  '/previews/a").webp',
  '/previews/a%22.webp',
  '/previews/%2e%2e/a.webp',
  '/previews/a\\x.webp',
  '/previews/a\nb.webp',
  '//evil.example/a.webp',
  'https://evil.example/a.webp',
  'javascript:alert(1)',
])('drops unsafe preview %s and does not navigate the iframe to an untrusted host', async (preview) => {
  const h = mountLoader(preview, 'https://evil.example/frame');
  h.refresh();
  await vi.waitFor(() => expect(h.card()).not.toBeNull());
  expect((h.card().firstElementChild as HTMLElement).style.background).toBe('');
  h.callback.get('mount')!([{ isIntersecting: true }]);
  const frame = h.card().querySelector('iframe')!;
  expect(new URL(frame.src).origin).toBe('https://sffwiki.org');
});

it.each([
  ['/previews/T1.webp', 'https://sffwiki.org/build-studio/previews/T1.webp'],
  ['https://models.sffwiki.org/previews/T1.webp', 'https://models.sffwiki.org/previews/T1.webp'],
])('uses a validated preview URL %s', async (preview, expected) => {
  const h = mountLoader(preview);
  h.refresh();
  await vi.waitFor(() => expect(h.card()).not.toBeNull());
  expect((h.card().firstElementChild as HTMLElement).style.background).toContain(expected);
});

it('keeps Save-Data embeds unmounted until the visitor clicks', async () => {
  const h = mountLoader(undefined, undefined, true);
  h.refresh();
  await vi.waitFor(() => expect(h.card()).not.toBeNull());
  expect(h.callback.has('mount')).toBe(false);
  expect(h.card().querySelector('iframe')).toBeNull();
  h.card().querySelector('button')!.click();
  const frame = h.card().querySelector('iframe')!;
  expect(new URL(frame.src).searchParams.get('autoload')).toBe('1');
});

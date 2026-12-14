// @vitest-environment jsdom
import React, { act } from 'react';
import { createRoot } from 'react-dom/client';
import { expect, it, vi } from 'vitest';
import EmbedViewer from '../../src/components/EmbedViewer';

const engine = vi.hoisted(() => ({
  constructed: vi.fn(),
  loadAsset: vi.fn(async () => {}),
  setTheme: vi.fn(),
  setPaused: vi.fn(),
  dispose: vi.fn(),
}));

vi.mock('../../src/engine/EmbedEngine', () => ({
  EmbedEngine: class {
    constructor(host: HTMLElement, options: object) { engine.constructed(host, options); }
    loadAsset = engine.loadAsset;
    setTheme = engine.setTheme;
    setPaused = engine.setPaused;
    dispose = engine.dispose;
  },
}));

vi.mock('../../src/api/studioApi', () => ({
  lookupAssetByPage: vi.fn(async () => ({
    found: true, kind: 'case', id: 'formd-t1', name: 'FormD T1', glbUrl: '/models/T1.glb',
  })),
}));

it('applies an allowed parent theme on the current engine and ignores messages from other windows', async () => {
  const host = document.createElement('div');
  const parentFrame = document.createElement('iframe');
  document.body.append(host, parentFrame);
  const root = createRoot(host);
  const previousUrl = window.location.href;
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
  vi.stubGlobal('parent', parentFrame.contentWindow);
  const docHidden = vi.spyOn(document, 'hidden', 'get').mockReturnValue(false);
  window.history.replaceState(null, '', '/?embed=case&case=formd-t1&theme=dark&autoload=1');

  const send = async (source: MessageEventSource | null, origin: string, data: object) => {
    await act(async () => {
      window.dispatchEvent(new MessageEvent('message', { source, origin, data }));
    });
  };

  try {
    await act(async () => root.render(<EmbedViewer />));
    expect(engine.constructed).toHaveBeenCalledOnce();
    expect(engine.loadAsset).toHaveBeenCalledOnce();
    expect(engine.constructed).toHaveBeenCalledWith(expect.any(HTMLElement), expect.objectContaining({ theme: 'dark' }));

    await send(window, 'https://sffwiki.org', { type: 'sff-embed-theme', theme: 'light' });
    await send(parentFrame.contentWindow, 'https://evil.example', { type: 'sff-embed-theme', theme: 'light' });
    await send(parentFrame.contentWindow, 'https://sffwiki.org', { type: 'sff-embed-theme', theme: 'sepia' });
    expect(engine.setTheme).not.toHaveBeenCalled();

    await send(parentFrame.contentWindow, 'https://sffwiki.org', { type: 'sff-embed-theme', theme: 'light' });
    expect(engine.setTheme).toHaveBeenCalledExactlyOnceWith('light');
    await send(parentFrame.contentWindow, 'https://sffwiki.org', { type: 'sff-embed-visibility', visible: false });
    expect(engine.setPaused).toHaveBeenLastCalledWith(true);
    expect(engine.constructed).toHaveBeenCalledOnce();
    expect(engine.loadAsset).toHaveBeenCalledOnce();
    expect(engine.dispose).not.toHaveBeenCalled();
  } finally {
    await act(async () => root.unmount());
    window.history.replaceState(null, '', previousUrl);
    docHidden.mockRestore();
    vi.unstubAllGlobals();
    host.remove();
    parentFrame.remove();
  }
});

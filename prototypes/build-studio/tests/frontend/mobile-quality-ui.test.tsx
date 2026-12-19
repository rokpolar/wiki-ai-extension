// @vitest-environment jsdom
import { act } from 'react';
import { createRoot } from 'react-dom/client';
import { describe, expect, it, vi } from 'vitest';
import App from '../../src/App';
import { detectRecommendedQualityTier as recommend } from '../../src/engine/core/gpuProfile';

vi.mock('../../src/engine/StudioEngine', () => ({
  StudioEngine: class {
    getGpuProfile() {
      const isMobile = window.innerWidth <= 768;
      return { recommendedQualityTier: isMobile ? 'mobile' : 'high', pathtraceSupported: !isMobile };
    }
    updateConfig() {}
    setAirflowConfig() {}
    clearSandboxPreview() {}
    dispose() {}
  },
}));

describe('device quality', () => {
  it.each([
    { isMobileViewport: true },
    { rendererString: 'Adreno (TM) 740' },
    { rendererString: 'Mali-G715' },
    { rendererString: 'PowerVR Rogue' },
  ])('uses mobile tier for mobile devices %o', hints => {
    expect(recommend({ rendererString: 'RTX 4080', ...hints })).toMatchObject({
      tier: 'mobile', shadowMapSize: 512, dprCap: 1.25, maxInteriorLights: 1, glassTransmission: false,
    });
  });
  it.each([
    { rendererString: 'NVIDIA GeForce RTX 4090', maxTextureSize: 16384 },
    { rendererString: 'AMD Radeon RX 7900 XT', maxTextureSize: 16384 },
    { rendererString: 'Intel Iris Xe', hardwareConcurrency: 8 },
    { rendererString: 'Apple M3' },
    { rendererString: '' },
    { rendererString: 'ANGLE SwiftShader', hardwareConcurrency: 4, deviceMemoryGb: 4, maxTextureSize: 4096 },
  ])('defaults all desktop devices to high tier %o', hints => {
    expect(recommend(hints)).toMatchObject({
      tier: 'high', dprCap: 2, shadowMapSize: 2048, maxInteriorLights: 3, glassTransmission: true,
    });
  });
});

it('opens and dismisses the mobile sheets and allows manual quality and RT overrides', () => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
  vi.stubGlobal('innerWidth', 390);
  vi.stubGlobal('fetch', () => new Promise(() => {}));
  const host = document.createElement('div');
  document.body.append(host);
  const root = createRoot(host);
  const click = (selector: string) => act(() => host.querySelector<HTMLElement>(selector)!.click());
  try {
    act(() => root.render(<App />));
    const parts = host.querySelector('[aria-controls="parts-sheet"]')!;
    expect(parts.getAttribute('aria-expanded')).toBe('false');
    expect(parts.querySelector('.case-chip')?.textContent).toBeTruthy();
    click('[aria-label="조립 · 설정 열기"]');
    expect(parts.getAttribute('aria-expanded')).toBe('true');
    expect(host.querySelector('#parts-sheet.mobile-open')).toBeTruthy();
    click('.mobile-drawer-backdrop');
    expect(host.querySelector('.mobile-open')).toBeNull();
    click('[aria-label="스튜디오 열기"]');
    expect(host.querySelector('#studio-sheet.mobile-open')).toBeTruthy();
    const tierButtons = host.querySelectorAll<HTMLElement>('#studio-sheet .segmented')[0].querySelectorAll('button');
    expect(tierButtons[2].getAttribute('aria-pressed')).toBe('true');
    act(() => tierButtons[0].click());
    expect(tierButtons[0].getAttribute('aria-pressed')).toBe('true');
    expect(window.location.search).toContain('tier=high');
    const rt = Array.from(host.querySelectorAll('label')).find(l => l.textContent?.includes('내부 조명'))!;
    act(() => rt.click());
    expect(rt.querySelector('input')?.checked).toBe(false);
    click('#studio-sheet .icon-close-btn');
    expect(host.querySelector('.mobile-open')).toBeNull();
  } finally {
    act(() => root.unmount());
    host.remove();
    window.history.replaceState(null, '', '/');
    vi.unstubAllGlobals();
  }
});

it('collapses and expands both desktop sidebars independently', () => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true);
  vi.stubGlobal('innerWidth', 1440);
  vi.stubGlobal('fetch', () => new Promise(() => {}));
  const host = document.createElement('div');
  document.body.append(host);
  const root = createRoot(host);
  const click = (selector: string) => act(() => host.querySelector<HTMLElement>(selector)!.click());
  try {
    act(() => root.render(<App />));
    const tierButtons = host.querySelectorAll<HTMLElement>('#studio-sheet .segmented')[0].querySelectorAll('button');
    expect(tierButtons[0].getAttribute('aria-pressed')).toBe('true');
    const leftEdge = host.querySelector('.sidebar-edge-toggle.left')!;
    const rightEdge = host.querySelector('.sidebar-edge-toggle.right')!;
    expect(leftEdge.getAttribute('aria-expanded')).toBe('true');
    expect(rightEdge.getAttribute('aria-expanded')).toBe('true');
    expect(host.querySelector('#parts-sheet.collapsed')).toBeNull();
    expect(host.querySelector('#studio-sheet.collapsed')).toBeNull();

    click('#parts-sheet .sidebar-collapse-btn');
    expect(host.querySelector('#parts-sheet.collapsed')).toBeTruthy();
    expect(leftEdge.getAttribute('aria-expanded')).toBe('false');
    expect(leftEdge.textContent).toContain('케이스 & 마감');

    click('.sidebar-edge-toggle.left');
    expect(host.querySelector('#parts-sheet.collapsed')).toBeNull();
    expect(leftEdge.getAttribute('aria-expanded')).toBe('true');

    click('#studio-sheet .sidebar-collapse-btn');
    expect(host.querySelector('#studio-sheet.collapsed')).toBeTruthy();
    expect(rightEdge.getAttribute('aria-expanded')).toBe('false');
    expect(rightEdge.textContent).toContain('스튜디오 환경 & 광원');

    click('.sidebar-edge-toggle.right');
    expect(host.querySelector('#studio-sheet.collapsed')).toBeNull();
    expect(rightEdge.getAttribute('aria-expanded')).toBe('true');
  } finally {
    act(() => root.unmount());
    host.remove();
    window.history.replaceState(null, '', '/');
    vi.unstubAllGlobals();
  }
});

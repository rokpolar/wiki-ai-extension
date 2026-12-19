// @vitest-environment jsdom
import { act, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { CustomPaintControls } from '../../src/components/CustomPaintControls';
import { CUSTOM_COLOR_SWATCHES, CUSTOM_TEXTURE_PRESETS } from '../../src/engine/rendering/caseMaterials';
import type { CustomCaseFinish } from '../../src/engine/domain/types';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const initial: CustomCaseFinish = { enabled: false, primaryHex: '#101010', secondaryHex: '#202020', railHex: '#303030', metalness: 0.5, roughness: 0.5 };

describe('CustomPaintControls', () => {
  let host: HTMLDivElement;
  let root: ReturnType<typeof createRoot>;
  let latest: CustomCaseFinish;
  const onImport = vi.fn();

  function Harness() {
    const [custom, setCustom] = useState(initial);
    latest = custom;
    return <CustomPaintControls custom={custom} onChange={setCustom} onImportFromOfficial={onImport} />;
  }
  const setValue = (el: HTMLInputElement, value: string) => act(() => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(el, value);
    el.dispatchEvent(new Event('input', { bubbles: true }));
    el.dispatchEvent(new Event('change', { bubbles: true }));
  });

  beforeEach(() => {
    host = document.createElement('div');
    document.body.appendChild(host);
    root = createRoot(host);
    act(() => root.render(<Harness />));
  });
  afterEach(() => { act(() => root.unmount()); host.remove(); onImport.mockReset(); });

  it('toggles enabled and shows the active dot', () => {
    expect(host.querySelector('[data-testid="custom-paint-active-dot"]')).toBeNull();
    act(() => host.querySelector<HTMLInputElement>('input[type="checkbox"]')!.click());
    expect(latest.enabled).toBe(true);
    expect(host.querySelector('[data-testid="custom-paint-active-dot"]')).not.toBeNull();
  });

  it('palette swatch enables and applies colors + texture', () => {
    const sw = CUSTOM_COLOR_SWATCHES[3];
    act(() => host.querySelector<HTMLButtonElement>(`[data-swatch="${sw.id}"]`)!.click());
    expect(latest).toMatchObject({ enabled: true, primaryHex: sw.primaryHex, secondaryHex: sw.secondaryHex, railHex: sw.railHex, texturePreset: sw.texturePreset });
  });

  it('color input updates the matching field', () => {
    setValue(host.querySelector<HTMLInputElement>('input[aria-label="서브·메쉬"]')!, '#abcdef');
    expect(latest).toMatchObject({ enabled: true, secondaryHex: '#abcdef' });
  });

  it('texture preset applies PBR values', () => {
    const preset = CUSTOM_TEXTURE_PRESETS[3];
    const btn = Array.from(host.querySelectorAll<HTMLButtonElement>('.custom-paint-textures button')).find((b) => b.title === preset.label)!;
    act(() => btn.click());
    expect(latest).toMatchObject({ enabled: true, texturePreset: preset.id, metalness: preset.metalness, roughness: preset.roughness });
  });

  it('sliders update metalness and roughness', () => {
    setValue(host.querySelector<HTMLInputElement>('input[aria-label="금속감"]')!, '80');
    expect(latest.metalness).toBeCloseTo(0.8);
    setValue(host.querySelector<HTMLInputElement>('input[aria-label="거칠기"]')!, '20');
    expect(latest.roughness).toBeCloseTo(0.2);
  });

  it('import/reset button calls back', () => {
    act(() => host.querySelector<HTMLButtonElement>('.custom-paint-reset')!.click());
    expect(onImport).toHaveBeenCalledTimes(1);
  });
});

// @vitest-environment jsdom
import { act, useState } from 'react';
import { createRoot } from 'react-dom/client';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { CustomPaintControls } from '../../src/components/CustomPaintControls';
import { CUSTOM_COLOR_SWATCHES, CUSTOM_TEXTURE_PRESETS, TWO_TONE_SWATCHES } from '../../src/engine/rendering/caseMaterials';
import { parseInitialStateFromUrl, serializeCustomFinishParam } from '../../src/utils/studioConfig';
import type { CustomCaseFinish } from '../../src/engine/domain/types';

(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true;

const initial: CustomCaseFinish = { enabled: false, primaryHex: '#101010', secondaryHex: '#202020', railHex: '#303030', metalness: 0.5, roughness: 0.5 };

describe('CustomPaintControls', () => {
  let host: HTMLDivElement;
  let root: ReturnType<typeof createRoot>;
  let latest: CustomCaseFinish;
  const onImport = vi.fn();

  function Harness({ twoTone = false }: { twoTone?: boolean }) {
    const [custom, setCustom] = useState(initial);
    latest = custom;
    return (
      <CustomPaintControls custom={custom} onChange={setCustom} onImportFromOfficial={onImport} supportsTwoTone={twoTone} />
    );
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
    setValue(host.querySelector<HTMLInputElement>('input[aria-label="서브/메쉬"]')!, '#abcdef');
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

  it('hides every two-tone control on single-tone cases', () => {
    expect(host.querySelector('[data-testid="custom-paint-two-tone"]')).toBeNull();
    expect(host.querySelector('[data-testid="custom-paint-secondary"]')).toBeNull();
  });

  describe('two-tone cases', () => {
    beforeEach(() => act(() => root.render(<Harness twoTone />)));
    /** What is in memory equals what a shared link of it restores, with no secondary leftovers. */
    const expectSameAsLink = () => {
      expect(Object.keys(latest).filter((key) => /^(twoTone|secondary(?!Hex))/.test(key))).toEqual([]);
      const url = new URLSearchParams({ paint: serializeCustomFinishParam(latest)! });
      expect(parseInitialStateFromUrl(url.toString(), () => false).config.customFinish).toEqual(latest);
    };
    const separate = () => host.querySelector<HTMLInputElement>('input[aria-label="서브 영역 질감 따로 지정"]')!;

    it('applies a curated combo to both zones and leaves two-tone mode with a single-tone swatch', () => {
      const combo = TWO_TONE_SWATCHES[0];
      act(() => host.querySelector<HTMLButtonElement>(`[data-two-tone-swatch="${combo.id}"]`)!.click());
      const secondary = CUSTOM_TEXTURE_PRESETS.find((p) => p.id === combo.secondaryTexturePreset)!;
      expect(latest).toMatchObject({
        enabled: true, twoToneEnabled: true, primaryHex: combo.primaryHex, secondaryHex: combo.secondaryHex,
        secondaryTexturePreset: secondary.id, secondaryMetalness: secondary.metalness, secondaryRoughness: secondary.roughness,
      });
      act(() => host.querySelector<HTMLButtonElement>('[data-swatch="arctic-white"]')!.click());
      expectSameAsLink();
    });

    it('forgets the secondary surface when it is switched off, so swapping and re-enabling start clean', () => {
      act(() => host.querySelector<HTMLButtonElement>(`[data-two-tone-swatch="${TWO_TONE_SWATCHES[0].id}"]`)!.click());
      const { metalness, roughness, texturePreset } = latest;
      act(() => separate().click());
      expectSameAsLink();
      expect(latest).toMatchObject({ metalness, roughness, texturePreset });
      act(() => host.querySelector<HTMLButtonElement>('.custom-paint-swap')!.click());
      expect(latest).toMatchObject({ metalness, roughness, texturePreset });
      expectSameAsLink();
      act(() => separate().click());
      expect(latest).toMatchObject({
        twoToneEnabled: true, secondaryMetalness: metalness, secondaryRoughness: roughness, secondaryTexturePreset: texturePreset,
      });
    });

    it('swaps the primary and secondary colors', () => {
      act(() => host.querySelector<HTMLButtonElement>('.custom-paint-swap')!.click());
      expect(latest).toMatchObject({ enabled: true, primaryHex: '#202020', secondaryHex: '#101010' });
    });

    it('edits the secondary surface without touching the primary one', () => {
      expect(host.querySelector('input[aria-label="서브 금속감"]')).toBeNull();
      act(() => separate().click());
      expect(latest).toMatchObject({ twoToneEnabled: true, secondaryMetalness: 0.5, secondaryRoughness: 0.5 });
      setValue(host.querySelector<HTMLInputElement>('input[aria-label="서브 금속감"]')!, '90');
      setValue(host.querySelector<HTMLInputElement>('input[aria-label="서브 거칠기"]')!, '15');
      expect(latest).toMatchObject({ metalness: 0.5, roughness: 0.5, secondaryMetalness: 0.9, secondaryRoughness: 0.15 });
      act(() => separate().click());
      expectSameAsLink();
    });
  });
});

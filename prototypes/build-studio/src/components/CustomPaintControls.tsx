import { ArrowLeftRight } from 'lucide-react';
import {
  CUSTOM_COLOR_SWATCHES, CUSTOM_TEXTURE_PRESETS, swapCustomFinishZones, TWO_TONE_SWATCHES,
} from '../engine/rendering/caseMaterials';
import type { CustomCaseFinish, CustomFinishTextureId } from '../engine/domain/types';
import { translatePaintSwatch, translateTexturePreset, useI18n, type TranslationKey } from '../i18n';

const COLOR_FIELDS: ReadonlyArray<{ key: 'primaryHex' | 'secondaryHex' | 'railHex'; labelKey: TranslationKey }> = [
  { key: 'primaryHex', labelKey: 'paint.field.primaryHex' },
  { key: 'secondaryHex', labelKey: 'paint.field.secondaryHex' },
  { key: 'railHex', labelKey: 'paint.field.railHex' },
];

const texturePresetOf = (id?: CustomFinishTextureId) => CUSTOM_TEXTURE_PRESETS.find((preset) => preset.id === id);

const splitGradient = ({ primaryHex, secondaryHex }: { primaryHex: string; secondaryHex: string }) =>
  `linear-gradient(135deg, ${primaryHex} 50%, ${secondaryHex} 50%)`;

/**
 * Drops every separate-secondary setting, as `?paint=` links do: a value left behind would silently come back
 * (or be swapped onto the primary zone) the next time the option is switched on.
 */
function withoutSecondarySurface(custom: CustomCaseFinish): CustomCaseFinish {
  const {
    twoToneEnabled: _enabled, secondaryTexturePreset: _preset, secondaryMetalness: _metalness,
    secondaryRoughness: _roughness, ...single
  } = custom;
  return single;
}

interface Surface {
  texturePreset?: CustomFinishTextureId;
  metalness?: number;
  roughness?: number;
}

/** Texture preset buttons plus metalness / roughness sliders for one paint zone. */
function SurfaceControls({
  ariaLabel, texturePreset, metalness, roughness, metalnessLabel, roughnessLabel, metalnessAria, roughnessAria, onChange,
}: {
  ariaLabel: string;
  texturePreset?: CustomFinishTextureId;
  metalness: number;
  roughness: number;
  metalnessLabel: string;
  roughnessLabel: string;
  metalnessAria: string;
  roughnessAria: string;
  onChange: (surface: Surface) => void;
}) {
  const { locale } = useI18n();
  return (
    <>
      <div className="segmented cols-3 custom-paint-textures" role="group" aria-label={ariaLabel}>
        {CUSTOM_TEXTURE_PRESETS.map((preset) => {
          const label = translateTexturePreset(preset.id, locale);
          return (
            <button
              key={preset.id}
              type="button"
              title={label.label}
              className={texturePreset === preset.id ? 'active' : ''}
              onClick={() => onChange({
                texturePreset: preset.id, metalness: preset.metalness, roughness: preset.roughness,
              })}
            >
              {label.shortLabel}
            </button>
          );
        })}
      </div>
      <label className="slider-row">
        <span>{metalnessLabel}</span>
        <input
          aria-label={metalnessAria}
          type="range"
          min={0}
          max={100}
          step={1}
          value={Math.round(metalness * 100)}
          onChange={(event) => onChange({ metalness: Number(event.target.value) / 100 })}
        />
      </label>
      <label className="slider-row">
        <span>{roughnessLabel}</span>
        <input
          aria-label={roughnessAria}
          type="range"
          min={5}
          max={95}
          step={1}
          value={Math.round(roughness * 100)}
          onChange={(event) => onChange({ roughness: Number(event.target.value) / 100 })}
        />
      </label>
    </>
  );
}

export function CustomPaintControls({
  custom,
  onChange,
  onImportFromOfficial,
  supportsTwoTone = false,
}: {
  custom: CustomCaseFinish;
  onChange: (next: CustomCaseFinish) => void;
  /** Returns a disabled-or-enabled copy seeded from the currently selected official finish. */
  onImportFromOfficial: () => void;
  /** The active case has two paintable zones: offer combos, swapping and a separate secondary surface. */
  supportsTwoTone?: boolean;
}) {
  const { locale, t } = useI18n();
  const patch = (next: Partial<CustomCaseFinish>) => onChange({ ...custom, ...next });
  const secondaryMetalness = custom.secondaryMetalness ?? custom.metalness;
  const secondaryRoughness = custom.secondaryRoughness ?? custom.roughness;

  return (
    <details className="disclosure">
      <summary>
        {t('paint.summary')}
        {custom.enabled && (
          <span
            className="custom-paint-dot"
            data-testid="custom-paint-active-dot"
            style={{ background: supportsTwoTone ? splitGradient(custom) : custom.primaryHex }}
          />
        )}
      </summary>
      <div className="disclosure-body">
        <label className="toggle-row">
          <span>{t('paint.enable')}</span>
          <input
            type="checkbox"
            checked={custom.enabled}
            onChange={(event) => patch({ enabled: event.target.checked })}
          />
        </label>
        <button type="button" className="top-btn custom-paint-reset" onClick={onImportFromOfficial}>
          {t('paint.importOfficial')}
        </button>

        <div className="custom-paint-swatches" role="list" aria-label={t('paint.paletteAria')}>
          {CUSTOM_COLOR_SWATCHES.map((swatch) => {
            const swatchLabel = translatePaintSwatch(swatch.id, locale);
            return (
              <button
                key={swatch.id}
                type="button"
                role="listitem"
                className="custom-paint-swatch"
                data-swatch={swatch.id}
                title={swatchLabel}
                aria-label={swatchLabel}
                style={{ background: splitGradient(swatch) }}
                onClick={() => {
                  const texture = texturePresetOf(swatch.texturePreset);
                  onChange({
                    ...withoutSecondarySurface(custom),
                    enabled: true,
                    primaryHex: swatch.primaryHex,
                    secondaryHex: swatch.secondaryHex,
                    railHex: swatch.railHex,
                    texturePreset: swatch.texturePreset,
                    ...(texture ? { metalness: texture.metalness, roughness: texture.roughness } : {}),
                  });
                }}
              />
            );
          })}
        </div>

        {supportsTwoTone && (
          <div className="custom-paint-two-tone" data-testid="custom-paint-two-tone">
            <span className="custom-paint-subtitle">{t('paint.twoTone.title')}</span>
            <div className="custom-paint-combos" role="list" aria-label={t('paint.twoTone.paletteAria')}>
              {TWO_TONE_SWATCHES.map((swatch) => {
                const label = translatePaintSwatch(swatch.id, locale);
                const primary = texturePresetOf(swatch.texturePreset);
                const secondary = texturePresetOf(swatch.secondaryTexturePreset);
                return (
                  <button
                    key={swatch.id}
                    type="button"
                    role="listitem"
                    className="custom-paint-combo"
                    data-two-tone-swatch={swatch.id}
                    title={label}
                    onClick={() => patch({
                      enabled: true,
                      twoToneEnabled: true,
                      primaryHex: swatch.primaryHex,
                      secondaryHex: swatch.secondaryHex,
                      railHex: swatch.railHex,
                      texturePreset: swatch.texturePreset,
                      secondaryTexturePreset: swatch.secondaryTexturePreset,
                      ...(primary ? { metalness: primary.metalness, roughness: primary.roughness } : {}),
                      ...(secondary
                        ? { secondaryMetalness: secondary.metalness, secondaryRoughness: secondary.roughness }
                        : {}),
                    })}
                  >
                    <span className="custom-paint-combo-chip" style={{ background: splitGradient(swatch) }} />
                    <span>{label}</span>
                  </button>
                );
              })}
            </div>
            <button
              type="button"
              className="top-btn custom-paint-reset custom-paint-swap"
              onClick={() => onChange({ ...swapCustomFinishZones(custom), enabled: true })}
            >
              <ArrowLeftRight size={12} aria-hidden="true" />
              {t('paint.twoTone.swap')}
            </button>
          </div>
        )}

        <div className="custom-paint-colors">
          {COLOR_FIELDS.map(({ key, labelKey }) => {
            const label = t(labelKey);
            return (
              <label key={key} className="custom-paint-color">
                <span>{label}</span>
                <input
                  type="color"
                  aria-label={label}
                  value={custom[key]}
                  onChange={(event) => patch({ enabled: true, [key]: event.target.value })}
                />
                <code>{custom[key]}</code>
              </label>
            );
          })}
        </div>

        <SurfaceControls
          ariaLabel={t('paint.textureAria')}
          texturePreset={custom.texturePreset}
          metalness={custom.metalness}
          roughness={custom.roughness}
          metalnessLabel={t('paint.metalness', { value: Math.round(custom.metalness * 100) })}
          roughnessLabel={t('paint.roughness', { value: Math.round(custom.roughness * 100) })}
          metalnessAria={t('paint.metalnessAria')}
          roughnessAria={t('paint.roughnessAria')}
          onChange={(surface) => patch({ enabled: true, ...surface })}
        />

        {supportsTwoTone && (
          <div className="custom-paint-secondary" data-testid="custom-paint-secondary">
            <label className="toggle-row">
              <span>{t('paint.twoTone.separate')}</span>
              <input
                type="checkbox"
                aria-label={t('paint.twoTone.separate')}
                checked={custom.twoToneEnabled === true}
                onChange={(event) => onChange(event.target.checked
                  ? {
                      ...custom,
                      enabled: true,
                      twoToneEnabled: true,
                      secondaryMetalness,
                      secondaryRoughness,
                      secondaryTexturePreset: custom.secondaryTexturePreset ?? custom.texturePreset,
                    }
                  : withoutSecondarySurface(custom))}
              />
            </label>
            {custom.twoToneEnabled && (
              <SurfaceControls
                ariaLabel={t('paint.twoTone.textureAria')}
                texturePreset={custom.secondaryTexturePreset}
                metalness={secondaryMetalness}
                roughness={secondaryRoughness}
                metalnessLabel={t('paint.twoTone.metalness', { value: Math.round(secondaryMetalness * 100) })}
                roughnessLabel={t('paint.twoTone.roughness', { value: Math.round(secondaryRoughness * 100) })}
                metalnessAria={t('paint.twoTone.metalnessAria')}
                roughnessAria={t('paint.twoTone.roughnessAria')}
                onChange={({ metalness, roughness, texturePreset }) => patch({
                  enabled: true,
                  ...(metalness !== undefined ? { secondaryMetalness: metalness } : {}),
                  ...(roughness !== undefined ? { secondaryRoughness: roughness } : {}),
                  ...(texturePreset !== undefined ? { secondaryTexturePreset: texturePreset } : {}),
                })}
              />
            )}
          </div>
        )}
      </div>
    </details>
  );
}

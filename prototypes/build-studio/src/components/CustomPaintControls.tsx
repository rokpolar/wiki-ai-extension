import { CUSTOM_COLOR_SWATCHES, CUSTOM_TEXTURE_PRESETS } from '../engine/rendering/caseMaterials';
import type { CustomCaseFinish, CustomFinishTextureId } from '../engine/domain/types';
import { translatePaintSwatch, translateTexturePreset, useI18n, type TranslationKey } from '../i18n';

const COLOR_FIELDS: ReadonlyArray<{ key: 'primaryHex' | 'secondaryHex' | 'railHex'; labelKey: TranslationKey }> = [
  { key: 'primaryHex', labelKey: 'paint.field.primaryHex' },
  { key: 'secondaryHex', labelKey: 'paint.field.secondaryHex' },
  { key: 'railHex', labelKey: 'paint.field.railHex' },
];

export function CustomPaintControls({
  custom,
  onChange,
  onImportFromOfficial,
}: {
  custom: CustomCaseFinish;
  onChange: (next: CustomCaseFinish) => void;
  /** Returns a disabled-or-enabled copy seeded from the currently selected official finish. */
  onImportFromOfficial: () => void;
}) {
  const { locale, t } = useI18n();
  const patch = (next: Partial<CustomCaseFinish>) => onChange({ ...custom, ...next });
  const applyTexture = (id: CustomFinishTextureId) => {
    const preset = CUSTOM_TEXTURE_PRESETS.find((p) => p.id === id);
    if (!preset) return;
    patch({ enabled: true, texturePreset: id, metalness: preset.metalness, roughness: preset.roughness });
  };

  return (
    <details className="power-rgb-panel custom-paint-panel">
      <summary>
        {t('paint.summary')}
        {custom.enabled && (
          <span
            className="custom-paint-dot"
            data-testid="custom-paint-active-dot"
            style={{ background: custom.primaryHex }}
          />
        )}
      </summary>
      <div className="power-rgb-body">
        <label className="toggle-row">
          <span>{t('paint.enable')}</span>
          <input
            type="checkbox"
            checked={custom.enabled}
            onChange={(event) => patch({ enabled: event.target.checked })}
          />
        </label>
        <button type="button" className="custom-paint-reset" onClick={onImportFromOfficial}>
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
                style={{ background: `linear-gradient(135deg, ${swatch.primaryHex} 50%, ${swatch.secondaryHex} 50%)` }}
                onClick={() => {
                  const texture = CUSTOM_TEXTURE_PRESETS.find((p) => p.id === swatch.texturePreset);
                  patch({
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

        <div className="segmented custom-paint-textures" role="group" aria-label={t('paint.textureAria')}>
          {CUSTOM_TEXTURE_PRESETS.map((preset) => {
            const tx = translateTexturePreset(preset.id, locale);
            return (
              <button
                key={preset.id}
                type="button"
                title={tx.label}
                className={custom.texturePreset === preset.id ? 'active' : ''}
                onClick={() => applyTexture(preset.id)}
              >
                {tx.shortLabel}
              </button>
            );
          })}
        </div>

        <label className="slider-row">
          <span>{t('paint.metalness', { value: Math.round(custom.metalness * 100) })}</span>
          <input
            aria-label={t('paint.metalnessAria')}
            type="range"
            min={0}
            max={100}
            step={1}
            value={Math.round(custom.metalness * 100)}
            onChange={(event) => patch({ enabled: true, metalness: Number(event.target.value) / 100 })}
          />
        </label>
        <label className="slider-row">
          <span>{t('paint.roughness', { value: Math.round(custom.roughness * 100) })}</span>
          <input
            aria-label={t('paint.roughnessAria')}
            type="range"
            min={5}
            max={95}
            step={1}
            value={Math.round(custom.roughness * 100)}
            onChange={(event) => patch({ enabled: true, roughness: Number(event.target.value) / 100 })}
          />
        </label>
      </div>
    </details>
  );
}

import { CUSTOM_COLOR_SWATCHES, CUSTOM_TEXTURE_PRESETS } from '../engine/rendering/caseMaterials';
import type { CustomCaseFinish, CustomFinishTextureId } from '../engine/domain/types';

const COLOR_FIELDS: ReadonlyArray<{ key: 'primaryHex' | 'secondaryHex' | 'railHex'; label: string }> = [
  { key: 'primaryHex', label: '외장' },
  { key: 'secondaryHex', label: '서브·메쉬' },
  { key: 'railHex', label: '프레임·레일' },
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
  const patch = (next: Partial<CustomCaseFinish>) => onChange({ ...custom, ...next });
  const applyTexture = (id: CustomFinishTextureId) => {
    const preset = CUSTOM_TEXTURE_PRESETS.find((p) => p.id === id);
    if (!preset) return;
    patch({ enabled: true, texturePreset: id, metalness: preset.metalness, roughness: preset.roughness });
  };

  return (
    <details className="power-rgb-panel custom-paint-panel">
      <summary>
        커스텀 도색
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
          <span>커스텀 도색 적용</span>
          <input
            type="checkbox"
            checked={custom.enabled}
            onChange={(event) => patch({ enabled: event.target.checked })}
          />
        </label>
        <button type="button" className="custom-paint-reset" onClick={onImportFromOfficial}>
          공식 마감에서 가져오기 / 초기화
        </button>

        <div className="custom-paint-swatches" role="list" aria-label="커스텀 팔레트">
          {CUSTOM_COLOR_SWATCHES.map((swatch) => (
            <button
              key={swatch.id}
              type="button"
              role="listitem"
              className="custom-paint-swatch"
              data-swatch={swatch.id}
              title={swatch.label}
              aria-label={swatch.label}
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
          ))}
        </div>

        <div className="custom-paint-colors">
          {COLOR_FIELDS.map(({ key, label }) => (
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
          ))}
        </div>

        <div className="segmented custom-paint-textures" role="group" aria-label="표면 질감">
          {CUSTOM_TEXTURE_PRESETS.map((preset) => (
            <button
              key={preset.id}
              type="button"
              title={preset.label}
              className={custom.texturePreset === preset.id ? 'active' : ''}
              onClick={() => applyTexture(preset.id)}
            >
              {preset.shortLabel}
            </button>
          ))}
        </div>

        <label className="slider-row">
          <span>금속감 ({Math.round(custom.metalness * 100)}%)</span>
          <input
            aria-label="금속감"
            type="range"
            min={0}
            max={100}
            step={1}
            value={Math.round(custom.metalness * 100)}
            onChange={(event) => patch({ enabled: true, metalness: Number(event.target.value) / 100 })}
          />
        </label>
        <label className="slider-row">
          <span>거칠기 ({Math.round(custom.roughness * 100)}%)</span>
          <input
            aria-label="거칠기"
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

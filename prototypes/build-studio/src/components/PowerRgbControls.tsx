import { cloneRgbConfig } from '../engine/domain/presets';
import type { RgbConfig, RgbEffectId, RgbZoneId, StudioConfig } from '../engine/domain/types';
import { RGB_ZONE_IDS } from '../engine/domain/types';
import { useI18n, type TranslationKey } from '../i18n';

export const RGB_SWATCHES: ReadonlyArray<{ id: string; label: string; hex: string }> = [
  { id: 'ice', label: 'Ice Cyan', hex: '#7ee7ff' },
  { id: 'arctic', label: 'Arctic White', hex: '#f4f7fb' },
  { id: 'amber', label: 'Warm Amber', hex: '#ffb15a' },
  { id: 'crimson', label: 'Crimson Red', hex: '#ff3355' },
  { id: 'violet', label: 'Neon Violet', hex: '#b26bff' },
  { id: 'emerald', label: 'Emerald', hex: '#2ee6a6' },
  { id: 'sunset', label: 'Sunset Orange', hex: '#ff7a3c' },
];

const ZONE_LABEL_KEYS: Record<RgbZoneId, TranslationKey> = {
  case_exterior: 'rgb.zone.case_exterior',
  case_interior: 'rgb.zone.case_interior',
  ram: 'rgb.zone.ram',
  cooler: 'rgb.zone.cooler',
  gpu: 'rgb.zone.gpu',
  fans: 'rgb.zone.fans',
};

const EFFECTS: ReadonlyArray<{ id: RgbEffectId; labelKey: TranslationKey }> = [
  { id: 'static', labelKey: 'rgb.effect.static' },
  { id: 'breathing', labelKey: 'rgb.effect.breathing' },
  { id: 'rainbow', labelKey: 'rgb.effect.rainbow' },
  { id: 'off', labelKey: 'rgb.effect.off' },
];

function withRgb(current: RgbConfig, patch: Partial<RgbConfig>): RgbConfig {
  return cloneRgbConfig({ ...current, ...patch, zones: patch.zones ?? current.zones });
}

export function PowerRgbControls({
  powerOn,
  rgbEnabled,
  rgb,
  onPower,
  onRgbEnabled,
  interiorLighting,
  onInteriorLighting,
  onRgb,
}: {
  powerOn: boolean;
  rgbEnabled: boolean;
  rgb: RgbConfig;
  onPower: (powerOn: boolean) => void;
  onRgbEnabled: (enabled: boolean) => void;
  interiorLighting: boolean;
  onInteriorLighting: (enabled: boolean) => void;
  onRgb: (rgb: RgbConfig) => void;
}) {
  const { t } = useI18n();
  const setSyncColor = (hex: string) => onRgb(withRgb(rgb, { syncColor: hex }));
  const setZone = (zone: RgbZoneId, patch: Partial<RgbConfig['zones'][RgbZoneId]>) => {
    const next = cloneRgbConfig(rgb);
    next.zones[zone] = { ...next.zones[zone], ...patch };
    onRgb(next);
  };

  return (
    <details className="power-rgb-panel">
      <summary>{t('rgb.summary')}</summary>
      <div className="power-rgb-body">
        <button
          type="button"
          className={`power-toggle-btn ${powerOn ? 'on' : 'off'}`}
          aria-pressed={powerOn}
          onClick={() => onPower(!powerOn)}
        >
          <span className={`power-led-dot ${powerOn ? 'on' : ''}`} />
          {t('rgb.systemPower', { state: powerOn ? 'ON' : 'OFF' })}
        </button>

        <label className="toggle-row">
          <span>{t('rgb.internalRgb')}</span>
          <input
            type="checkbox"
            checked={rgbEnabled}
            onChange={(event) => onRgbEnabled(event.target.checked)}
          />
        </label>

        <label className="toggle-row">
          <span>{t('rgb.interiorLighting')}</span>
          <input
            type="checkbox"
            checked={interiorLighting}
            onChange={(event) => onInteriorLighting(event.target.checked)}
          />
        </label>

        <div className="segmented" role="group" aria-label={t('rgb.modeAria')}>
          <button
            type="button"
            className={rgb.mode === 'sync' ? 'active' : ''}
            onClick={() => onRgb(withRgb(rgb, { mode: 'sync' }))}
          >
            {t('rgb.mode.sync')}
          </button>
          <button
            type="button"
            className={rgb.mode === 'individual' ? 'active' : ''}
            onClick={() => onRgb(withRgb(rgb, { mode: 'individual' }))}
          >
            {t('rgb.mode.individual')}
          </button>
        </div>

        <div className="segmented rgb-effects" role="group" aria-label={t('rgb.effectAria')}>
          {EFFECTS.map((effect) => (
            <button
              key={effect.id}
              type="button"
              className={rgb.effect === effect.id ? 'active' : ''}
              onClick={() => onRgb(withRgb(rgb, { effect: effect.id }))}
            >
              {t(effect.labelKey)}
            </button>
          ))}
        </div>

        <label className="slider-row">
          <span>{t('rgb.brightness', { value: rgb.brightness.toFixed(2) })}</span>
          <input
            aria-label={t('rgb.brightnessAria')}
            type="range"
            min={0.2}
            max={2}
            step={0.05}
            value={rgb.brightness}
            onChange={(event) => onRgb(withRgb(rgb, { brightness: Number(event.target.value) }))}
          />
        </label>

        <div className="rgb-swatches" role="list" aria-label={t('rgb.colorsAria')}>
          {RGB_SWATCHES.map((swatch) => (
            <button
              key={swatch.id}
              type="button"
              role="listitem"
              className={`rgb-swatch ${rgb.syncColor.toLowerCase() === swatch.hex.toLowerCase() ? 'active' : ''}`}
              title={swatch.label}
              aria-label={swatch.label}
              style={{ background: swatch.hex }}
              onClick={() => setSyncColor(swatch.hex)}
            />
          ))}
          <input
            aria-label={t('rgb.colorPickerAria')}
            type="color"
            value={toColorInput(rgb.syncColor)}
            onChange={(event) => setSyncColor(event.target.value)}
          />
        </div>

        {rgb.mode === 'individual' && (
          <div className="rgb-zones">
            {RGB_ZONE_IDS.map((zone) => {
              const zoneLabel = t(ZONE_LABEL_KEYS[zone]);
              return (
                <label key={zone} className="rgb-zone-row">
                  <input
                    type="checkbox"
                    checked={rgb.zones[zone].enabled}
                    aria-label={t('rgb.zoneEnableAria', { zone: zoneLabel })}
                    onChange={(event) => setZone(zone, { enabled: event.target.checked })}
                  />
                  <span>{zoneLabel}</span>
                  <input
                    type="color"
                    aria-label={t('rgb.zoneColorAria', { zone: zoneLabel })}
                    value={toColorInput(rgb.zones[zone].color)}
                    onChange={(event) => setZone(zone, { color: event.target.value })}
                  />
                </label>
              );
            })}
          </div>
        )}
      </div>
    </details>
  );
}

function toColorInput(hex: string): string {
  const match = /^#?([0-9a-f]{6})$/i.exec(hex.trim());
  return match ? `#${match[1].toLowerCase()}` : '#7ee7ff';
}

export type PowerRgbPatch = Partial<Pick<StudioConfig, 'systemPowerOn' | 'rgbEnabled' | 'rgbConfig'>>;

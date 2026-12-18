import { cloneRgbConfig } from '../engine/domain/presets';
import type { RgbConfig, RgbEffectId, RgbZoneId, StudioConfig } from '../engine/domain/types';
import { RGB_ZONE_IDS } from '../engine/domain/types';

export const RGB_SWATCHES: ReadonlyArray<{ id: string; label: string; hex: string }> = [
  { id: 'ice', label: 'Ice Cyan', hex: '#7ee7ff' },
  { id: 'arctic', label: 'Arctic White', hex: '#f4f7fb' },
  { id: 'amber', label: 'Warm Amber', hex: '#ffb15a' },
  { id: 'crimson', label: 'Crimson Red', hex: '#ff3355' },
  { id: 'violet', label: 'Neon Violet', hex: '#b26bff' },
  { id: 'emerald', label: 'Emerald', hex: '#2ee6a6' },
  { id: 'sunset', label: 'Sunset Orange', hex: '#ff7a3c' },
];

const ZONE_LABELS: Record<RgbZoneId, string> = {
  case_exterior: '케이스 외부',
  case_interior: '케이스 내부',
  ram: 'RAM',
  cooler: '쿨러/AIO',
  gpu: 'GPU',
  fans: '시스템 팬',
};

const EFFECTS: ReadonlyArray<{ id: RgbEffectId; label: string }> = [
  { id: 'static', label: '고정' },
  { id: 'breathing', label: '숨쉬기' },
  { id: 'rainbow', label: '레인보우' },
  { id: 'off', label: '꺼짐' },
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
  const setSyncColor = (hex: string) => onRgb(withRgb(rgb, { syncColor: hex }));
  const setZone = (zone: RgbZoneId, patch: Partial<RgbConfig['zones'][RgbZoneId]>) => {
    const next = cloneRgbConfig(rgb);
    next.zones[zone] = { ...next.zones[zone], ...patch };
    onRgb(next);
  };

  return (
    <details className="power-rgb-panel">
      <summary>전원 · RGB 조명</summary>
      <div className="power-rgb-body">
        <button
          type="button"
          className={`power-toggle-btn ${powerOn ? 'on' : 'off'}`}
          aria-pressed={powerOn}
          onClick={() => onPower(!powerOn)}
        >
          <span className={`power-led-dot ${powerOn ? 'on' : ''}`} />
          시스템 전원 {powerOn ? 'ON' : 'OFF'}
        </button>

        <label className="toggle-row">
          <span>내부 RGB / LED</span>
          <input
            type="checkbox"
            checked={rgbEnabled}
            onChange={(event) => onRgbEnabled(event.target.checked)}
          />
        </label>

        <label className="toggle-row">
          <span>내부 조명</span>
          <input
            type="checkbox"
            checked={interiorLighting}
            onChange={(event) => onInteriorLighting(event.target.checked)}
          />
        </label>

        <div className="segmented" role="group" aria-label="RGB 모드">
          <button
            type="button"
            className={rgb.mode === 'sync' ? 'active' : ''}
            onClick={() => onRgb(withRgb(rgb, { mode: 'sync' }))}
          >
            통합 동기화
          </button>
          <button
            type="button"
            className={rgb.mode === 'individual' ? 'active' : ''}
            onClick={() => onRgb(withRgb(rgb, { mode: 'individual' }))}
          >
            부품별 개별 제어
          </button>
        </div>

        <div className="segmented rgb-effects" role="group" aria-label="RGB 효과">
          {EFFECTS.map((effect) => (
            <button
              key={effect.id}
              type="button"
              className={rgb.effect === effect.id ? 'active' : ''}
              onClick={() => onRgb(withRgb(rgb, { effect: effect.id }))}
            >
              {effect.label}
            </button>
          ))}
        </div>

        <label className="slider-row">
          <span>밝기 ({rgb.brightness.toFixed(2)})</span>
          <input
            aria-label="RGB 밝기"
            type="range"
            min={0.2}
            max={2}
            step={0.05}
            value={rgb.brightness}
            onChange={(event) => onRgb(withRgb(rgb, { brightness: Number(event.target.value) }))}
          />
        </label>

        <div className="rgb-swatches" role="list" aria-label="RGB 색상">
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
            aria-label="RGB 색상 선택"
            type="color"
            value={toColorInput(rgb.syncColor)}
            onChange={(event) => setSyncColor(event.target.value)}
          />
        </div>

        {rgb.mode === 'individual' && (
          <div className="rgb-zones">
            {RGB_ZONE_IDS.map((zone) => (
              <label key={zone} className="rgb-zone-row">
                <input
                  type="checkbox"
                  checked={rgb.zones[zone].enabled}
                  aria-label={`${ZONE_LABELS[zone]} 사용`}
                  onChange={(event) => setZone(zone, { enabled: event.target.checked })}
                />
                <span>{ZONE_LABELS[zone]}</span>
                <input
                  type="color"
                  aria-label={`${ZONE_LABELS[zone]} 색`}
                  value={toColorInput(rgb.zones[zone].color)}
                  onChange={(event) => setZone(zone, { color: event.target.value })}
                />
              </label>
            ))}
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

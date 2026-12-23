import { Crosshair, Flame, Hand } from 'lucide-react';
import { CAMERA_PRESETS } from '../../engine/domain/presets';
import { translateCameraPreset, useI18n } from '../../i18n';
import type { CameraAngleId } from '../../engine/domain/types';

export interface CameraBarProps {
  socketMarkersOpen: boolean;
  socketToggleDisabled: boolean;
  onCameraAngle: (id: CameraAngleId) => void;
  onToggleSocketMarkers: () => void;
  thermalOpen?: boolean;
  thermalToggleDisabled?: boolean;
  onToggleThermal?: () => void;
  interactiveMode?: boolean;
  interactiveToggleDisabled?: boolean;
  onToggleInteractiveMode?: () => void;
}

export function CameraBar({
  socketMarkersOpen, socketToggleDisabled, onCameraAngle, onToggleSocketMarkers,
  thermalOpen, thermalToggleDisabled, onToggleThermal,
  interactiveMode, interactiveToggleDisabled, onToggleInteractiveMode,
}: CameraBarProps) {
  const { locale, t } = useI18n();
  return (
    <div className="camera-bar">
      {(Object.keys(CAMERA_PRESETS) as CameraAngleId[]).map((id) => (
        <button
          key={id}
          className="chip-btn"
          onClick={() => onCameraAngle(id)}
        >
          {translateCameraPreset(id, locale)}
        </button>
      ))}
      <span className="camera-bar-divider" aria-hidden="true" />
      <button
        type="button"
        className={`chip-btn socket-toggle-btn ${socketMarkersOpen ? 'active' : ''}`}
        aria-pressed={socketMarkersOpen}
        title={t('camera.socketsTitle')}
        disabled={socketToggleDisabled}
        onClick={onToggleSocketMarkers}
      >
        <Crosshair size={13} /> {t('camera.sockets')}
      </button>
      {onToggleInteractiveMode && (
        <button
          type="button"
          className={`chip-btn interactive-toggle-btn ${interactiveMode ? 'active' : ''}`}
          aria-pressed={Boolean(interactiveMode)}
          title={t('camera.interactiveTitle')}
          disabled={interactiveToggleDisabled}
          onClick={onToggleInteractiveMode}
        >
          <Hand size={13} /> {t('camera.interactive')}
        </button>
      )}
      {onToggleThermal && (
        <button type="button" className={`chip-btn thermal-toggle-btn ${thermalOpen ? 'active' : ''}`}
          aria-pressed={Boolean(thermalOpen)} title={t('camera.thermalTitle')}
          disabled={thermalToggleDisabled} onClick={onToggleThermal}>
          <Flame size={13} /> {t('camera.thermal')}
        </button>
      )}
    </div>
  );
}

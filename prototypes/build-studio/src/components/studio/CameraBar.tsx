import { Crosshair } from 'lucide-react';
import { CAMERA_PRESETS } from '../../engine/domain/presets';
import type { CameraAngleId } from '../../engine/domain/types';

export interface CameraBarProps {
  socketMarkersOpen: boolean;
  socketToggleDisabled: boolean;
  onCameraAngle: (id: CameraAngleId) => void;
  onToggleSocketMarkers: () => void;
}

export function CameraBar({ socketMarkersOpen, socketToggleDisabled, onCameraAngle, onToggleSocketMarkers }: CameraBarProps) {
  return (
    <div className="camera-bar">
      {(Object.keys(CAMERA_PRESETS) as CameraAngleId[]).map((id) => (
        <button
          key={id}
          className="chip-btn"
          onClick={() => onCameraAngle(id)}
        >
          {CAMERA_PRESETS[id].label}
        </button>
      ))}
      <span className="camera-bar-divider" aria-hidden="true" />
      <button
        type="button"
        className={`chip-btn socket-toggle-btn ${socketMarkersOpen ? 'active' : ''}`}
        aria-pressed={socketMarkersOpen}
        title="3D 결착점을 클릭해 부품을 추가 · 교체"
        disabled={socketToggleDisabled}
        onClick={onToggleSocketMarkers}
      >
        <Crosshair size={13} /> 결착점
      </button>
    </div>
  );
}

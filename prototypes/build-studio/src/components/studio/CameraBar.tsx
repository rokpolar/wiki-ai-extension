import { Crosshair, Hand } from 'lucide-react';
import { CAMERA_PRESETS } from '../../engine/domain/presets';
import type { CameraAngleId } from '../../engine/domain/types';

export interface CameraBarProps {
  socketMarkersOpen: boolean;
  socketToggleDisabled: boolean;
  onCameraAngle: (id: CameraAngleId) => void;
  onToggleSocketMarkers: () => void;
  interactiveMode?: boolean;
  interactiveToggleDisabled?: boolean;
  onToggleInteractiveMode?: () => void;
}

export function CameraBar({
  socketMarkersOpen, socketToggleDisabled, onCameraAngle, onToggleSocketMarkers,
  interactiveMode, interactiveToggleDisabled, onToggleInteractiveMode,
}: CameraBarProps) {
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
      {onToggleInteractiveMode && (
        <button
          type="button"
          className={`chip-btn interactive-toggle-btn ${interactiveMode ? 'active' : ''}`}
          aria-pressed={Boolean(interactiveMode)}
          title="케이스 패널을 클릭해 열고 내부 부품을 직접 선택 · 드래그"
          disabled={interactiveToggleDisabled}
          onClick={onToggleInteractiveMode}
        >
          <Hand size={13} /> 직접 조작
        </button>
      )}
    </div>
  );
}

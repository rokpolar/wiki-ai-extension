import { Layers, PanelRightOpen, X } from 'lucide-react';
import type { DetachedPanelInfo } from '../../engine/domain/interactionTypes';

export interface DetachedPanelsChipProps {
  panels: readonly DetachedPanelInfo[];
  onRestorePanel: (uuid: string) => void;
  onRestoreAll: () => void;
}

export function DetachedPanelsChip({ panels, onRestorePanel, onRestoreAll }: DetachedPanelsChipProps) {
  if (panels.length === 0) return null;
  return (
    <div className="detached-panels-chip" data-testid="detached-panels-chip" role="group" aria-label="탈거된 패널">
      <span className="dpc-label">
        <Layers size={12} aria-hidden="true" /> 탈거 {panels.length}
      </span>
      {panels.map(panel => (
        <button
          key={panel.uuid}
          type="button"
          className="dpc-panel"
          title="클릭해 다시 장착"
          onClick={() => onRestorePanel(panel.uuid)}
        >
          <PanelRightOpen size={11} aria-hidden="true" /> {panel.label}
        </button>
      ))}
      <button type="button" className="dpc-restore-all" title="탈거한 패널을 모두 다시 장착" onClick={onRestoreAll}>
        <X size={11} aria-hidden="true" /> 모두 닫기
      </button>
    </div>
  );
}

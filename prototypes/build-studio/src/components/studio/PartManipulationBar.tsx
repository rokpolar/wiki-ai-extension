import { ArrowDownToLine, ArrowUpFromLine, Hand, Move, RefreshCw, RotateCcw, RotateCw, X } from 'lucide-react';
import type { ActiveDragInfo, InteractiveSnapshot } from '../../engine/domain/interactionTypes';
import type { SocketId } from '../../engine/domain/types';

export interface PartManipulationBarProps {
  snapshot: InteractiveSnapshot;
  onTogglePullOut: () => void;
  onRotate: () => void;
  onOpenReplace?: (socketId: SocketId) => void;
  onClearSelection: () => void;
  onResetAll: () => void;
}

const stripStars = (name: string) => name.replace(/^★\s*|\s*★$/g, '');

function dragBadgeText(drag: ActiveDragInfo): string {
  const name = stripStars(drag.partName);
  switch (drag.kind) {
    case 'rail':
      return `${name} · 레일 이동 ${drag.railOffsetMm ?? 0} mm`;
    case 'snap':
      return drag.snappedLabel ? `${name} → ${drag.snappedLabel} 스냅 준비` : `${name} · 호환 결착점으로 드래그`;
    case 'pullout':
      return `${name} · 당겨서 꺼내기 (${Math.round((drag.pullOutRatio ?? 0) * 100)}%)`;
    default:
      return name;
  }
}

export function PartManipulationBar({
  snapshot,
  onTogglePullOut,
  onRotate,
  onOpenReplace,
  onClearSelection,
  onResetAll,
}: PartManipulationBarProps) {
  const { activeDrag, selectedPart, hovered, enabled } = snapshot;

  if (activeDrag) {
    return (
      <div className="interactive-drag-badge" data-testid="interactive-drag-badge" role="status" aria-live="polite">
        <Move size={12} aria-hidden="true" />
        <span>{dragBadgeText(activeDrag)}</span>
      </div>
    );
  }

  if (selectedPart) {
    const { pulledOut, canRotate, rotateLabel, hasRail, railOffsetMm, snapTargets, socketId, socketLabel } = selectedPart;
    return (
      <div className="part-manipulation-bar" data-testid="part-manipulation-bar" role="toolbar" aria-label="선택 부품 조작">
        <div className="pmb-title">
          <strong title={stripStars(selectedPart.partName)}>{stripStars(selectedPart.partName)}</strong>
          <span className="pmb-socket">{socketLabel}</span>
        </div>
        <span className="pmb-divider" aria-hidden="true" />
        <button
          type="button"
          className={`chip-btn pmb-btn ${pulledOut ? 'active' : ''}`}
          aria-pressed={pulledOut}
          title={pulledOut ? '원래 자리로 되돌리기 (단축키 I)' : '부품을 앞으로 꺼내기 (단축키 I)'}
          onClick={onTogglePullOut}
        >
          {pulledOut ? <ArrowDownToLine size={13} /> : <ArrowUpFromLine size={13} />}
          {pulledOut ? '원위치' : '꺼내기'}
        </button>
        {canRotate && rotateLabel && (
          <button type="button" className="chip-btn pmb-btn" title={`${rotateLabel} (단축키 R)`} onClick={onRotate}>
            <RotateCw size={13} /> {rotateLabel}
          </button>
        )}
        {hasRail && (
          <span className="pmb-badge" title="부품을 드래그해 레일을 따라 이동">
            <Move size={11} aria-hidden="true" /> {railOffsetMm ?? 0}mm · 드래그 이동
          </span>
        )}
        {snapTargets.length > 0 && (
          <span className="pmb-badge hint" title={`호환 결착점 ${snapTargets.length}곳`}>
            <Hand size={11} aria-hidden="true" /> 드래그로 위치 이동
          </span>
        )}
        {onOpenReplace && (
          <button type="button" className="chip-btn pmb-btn" title="이 결착점의 부품 교체" onClick={() => onOpenReplace(socketId)}>
            <RefreshCw size={13} /> 교체
          </button>
        )}
        <button type="button" className="chip-btn pmb-btn" title="탈거한 패널과 꺼낸 부품을 원위치로 복귀" onClick={onResetAll}>
          <RotateCcw size={13} /> 초기화
        </button>
        <button type="button" className="chip-btn pmb-close" aria-label="선택 해제" title="선택 해제 (Esc)" onClick={onClearSelection}>
          <X size={13} />
        </button>
      </div>
    );
  }

  if (!enabled) return null;

  if (hovered) {
    const text = hovered.kind === 'panel'
      ? `${hovered.label} · 클릭해 탈거`
      : `${stripStars(hovered.partName || hovered.label)} · 클릭 선택 · 드래그 이동`;
    return (
      <div className="interactive-hint-pill hover" data-testid="interactive-hover-hint">
        {text}
      </div>
    );
  }

  return (
    <div className="interactive-hint-pill" data-testid="interactive-mode-hint">
      <Hand size={12} aria-hidden="true" />
      직접 조작 · 패널 클릭 탈거 · 부품 클릭/드래그
    </div>
  );
}

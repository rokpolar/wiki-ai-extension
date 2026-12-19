import { ArrowDownToLine, ArrowUpFromLine, Hand, Move, RefreshCw, RotateCcw, RotateCw, Trash2, X } from 'lucide-react';
import type { ActiveDragInfo, InteractiveSnapshot } from '../../engine/domain/interactionTypes';
import type { SocketId } from '../../engine/domain/types';
import {
  translateRotateLabel,
  translateSidePanelLabel,
  translateSocketLabel,
  useI18n,
  type Locale,
  type Translator,
} from '../../i18n';

export interface PartManipulationBarProps {
  snapshot: InteractiveSnapshot;
  onTogglePullOut: () => void;
  onRotate: () => void;
  onOpenReplace?: (socketId: SocketId) => void;
  onClearSelection: () => void;
  onResetAll: () => void;
  onSetFanOffsetMm?: (offsetMm: number) => void;
  onDetachSelected?: () => void;
}

const stripStars = (name: string) => name.replace(/^★\s*|\s*★$/g, '');

function dragBadgeText(drag: ActiveDragInfo, locale: Locale, t: Translator): string {
  const name = stripStars(drag.partName);
  switch (drag.kind) {
    case 'rail':
      return t('manip.dragRail', { name, mm: drag.railOffsetMm ?? 0 });
    case 'snap':
      return drag.snappedLabel
        ? t('manip.dragSnapReady', { name, target: translateSocketLabel(drag.snappedLabel, locale) })
        : t('manip.dragSnapHint', { name });
    case 'pullout':
      return t('manip.dragPullout', { name, pct: Math.round((drag.pullOutRatio ?? 0) * 100) });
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
  onSetFanOffsetMm,
  onDetachSelected,
}: PartManipulationBarProps) {
  const { locale, t } = useI18n();
  const { activeDrag, selectedPart, hovered, enabled } = snapshot;

  if (activeDrag) {
    return (
      <div className="interactive-drag-badge" data-testid="interactive-drag-badge" role="status" aria-live="polite">
        <Move size={12} aria-hidden="true" />
        <span>{dragBadgeText(activeDrag, locale, t)}</span>
      </div>
    );
  }

  if (selectedPart) {
    const { pulledOut, canRotate, rotateLabel, hasRail, railOffsetMm, snapTargets, socketId, socketLabel } = selectedPart;
    const displayRotate = rotateLabel ? translateRotateLabel(rotateLabel, locale) : undefined;
    const renderRail = () => {
      const range = selectedPart.railSafeRange ?? selectedPart.railRange;
      const offset = railOffsetMm ?? 0;
      // Non-fan rail parts (`canSlideRail === false`) get the read-only badge: no slider that would do nothing.
      if (onSetFanOffsetMm && (selectedPart.canSlideRail ?? true) && range && range[0] < range[1]) {
        return (
          <label className="pmb-rail-slider">
            <span>{t('manip.railOffsetLabel', { mm: offset })}</span>
            <input
              type="range"
              aria-label={t('manip.railOffsetAria')}
              min={range[0]}
              max={range[1]}
              value={Math.min(range[1], Math.max(range[0], offset))}
              onChange={(e) => onSetFanOffsetMm(e.target.valueAsNumber)}
            />
            {offset !== 0 && range[0] <= 0 && range[1] >= 0 && (
              <button type="button" className="pmb-rail-zero" title={t('manip.railResetZeroTitle')} onClick={() => onSetFanOffsetMm(0)}>
                0
              </button>
            )}
          </label>
        );
      }
      const locked = Boolean(range && range[0] >= range[1]);
      return (
        <span className="pmb-badge" title={locked ? t('manip.railLockedTitle') : t('manip.railTitle')}>
          <Move size={11} aria-hidden="true" /> {t('manip.railBadge', { mm: offset })}
        </span>
      );
    };
    return (
      <div className="part-manipulation-bar" data-testid="part-manipulation-bar" role="toolbar" aria-label={t('manip.toolbarAria')}>
        <div className="pmb-title">
          <strong title={stripStars(selectedPart.partName)}>{stripStars(selectedPart.partName)}</strong>
          <span className="pmb-socket">{translateSocketLabel(socketLabel, locale)}</span>
        </div>
        <span className="pmb-divider" aria-hidden="true" />
        <button
          type="button"
          className={`chip-btn pmb-btn ${pulledOut ? 'active' : ''}`}
          aria-pressed={pulledOut}
          title={pulledOut ? t('manip.pushInTitle') : t('manip.pullOutTitle')}
          onClick={onTogglePullOut}
        >
          {pulledOut ? <ArrowDownToLine size={13} /> : <ArrowUpFromLine size={13} />}
          {pulledOut ? t('manip.pushIn') : t('manip.pullOut')}
        </button>
        {canRotate && displayRotate && (
          <button type="button" className="chip-btn pmb-btn" title={t('manip.rotateTitle', { label: displayRotate })} onClick={onRotate}>
            <RotateCw size={13} /> {displayRotate}
          </button>
        )}
        {hasRail && renderRail()}
        {snapTargets.length > 0 && (
          <span className="pmb-badge hint" title={t('manip.snapTitle', { count: snapTargets.length })}>
            <Hand size={11} aria-hidden="true" /> {t('manip.snapBadge')}
          </span>
        )}
        {onOpenReplace && (
          <button type="button" className="chip-btn pmb-btn" title={t('manip.replaceTitle')} onClick={() => onOpenReplace(socketId)}>
            <RefreshCw size={13} /> {t('manip.replace')}
          </button>
        )}
        {selectedPart.canDetach && onDetachSelected && (
          <button type="button" className="chip-btn pmb-btn danger" title={t('manip.detachTitle')} onClick={onDetachSelected}>
            <Trash2 size={13} /> {t('manip.detach')}
          </button>
        )}
        <button type="button" className="chip-btn pmb-btn" title={t('manip.resetTitle')} onClick={onResetAll}>
          <RotateCcw size={13} /> {t('common.reset')}
        </button>
        <button type="button" className="chip-btn pmb-close" aria-label={t('manip.clearAria')} title={t('manip.clearTitle')} onClick={onClearSelection}>
          <X size={13} />
        </button>
      </div>
    );
  }

  if (!enabled) return null;

  if (hovered) {
    const text = hovered.kind === 'panel'
      ? t('manip.hoverPanel', { label: translateSidePanelLabel(hovered.label, locale) })
      : t('manip.hoverPart', { name: stripStars(hovered.partName || hovered.label) });
    return (
      <div className="interactive-hint-pill hover" data-testid="interactive-hover-hint">
        {text}
      </div>
    );
  }

  return (
    <div className="interactive-hint-pill" data-testid="interactive-mode-hint">
      <Hand size={12} aria-hidden="true" />
      {t('manip.modeHint')}
    </div>
  );
}

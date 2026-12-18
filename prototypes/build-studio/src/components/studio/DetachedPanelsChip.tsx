import { Layers, PanelRightOpen, X } from 'lucide-react';
import type { DetachedPanelInfo } from '../../engine/domain/interactionTypes';
import { translateSidePanelLabel, useI18n } from '../../i18n';

export interface DetachedPanelsChipProps {
  panels: readonly DetachedPanelInfo[];
  onRestorePanel: (uuid: string) => void;
  onRestoreAll: () => void;
}

export function DetachedPanelsChip({ panels, onRestorePanel, onRestoreAll }: DetachedPanelsChipProps) {
  const { locale, t } = useI18n();
  if (panels.length === 0) return null;
  return (
    <div className="detached-panels-chip" data-testid="detached-panels-chip" role="group" aria-label={t('detached.aria')}>
      <span className="dpc-label">
        <Layers size={12} aria-hidden="true" /> {t('detached.count', { count: panels.length })}
      </span>
      {panels.map(panel => (
        <button
          key={panel.uuid}
          type="button"
          className="dpc-panel"
          title={t('detached.restoreOneTitle')}
          onClick={() => onRestorePanel(panel.uuid)}
        >
          <PanelRightOpen size={11} aria-hidden="true" /> {translateSidePanelLabel(panel.label, locale)}
        </button>
      ))}
      <button type="button" className="dpc-restore-all" title={t('detached.restoreAllTitle')} onClick={onRestoreAll}>
        <X size={11} aria-hidden="true" /> {t('detached.restoreAll')}
      </button>
    </div>
  );
}

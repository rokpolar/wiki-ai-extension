import { LayoutGrid } from 'lucide-react';
import { useStudioActions, useStudioState } from '../../state/studioStore';
import { useI18n } from '../../i18n';

export type MobileDrawer = 'none' | 'parts' | 'studio';

export interface MobileDrawerBarProps {
  caseName: string;
  warningCount: number;
  galleryDisabled: boolean;
  onToggle: (drawer: Exclude<MobileDrawer, 'none'>) => void;
}

export function MobileDrawerBar({
  caseName,
  warningCount,
  galleryDisabled,
  onToggle,
}: MobileDrawerBarProps) {
  const { mobileDrawer } = useStudioState();
  const { closeMobileDrawer, openGallery } = useStudioActions();
  const { t } = useI18n();
  const onOpenGallery = () => {
    closeMobileDrawer();
    openGallery();
  };
  const partsLabel = t('mobile.parts');
  const studioLabel = t('mobile.studio');
  return (
    <div className="mobile-drawer-bar">
      <button
        type="button"
        aria-controls="parts-sheet"
        aria-expanded={mobileDrawer === 'parts'}
        aria-label={mobileDrawer === 'parts'
          ? t('mobile.collapseLabel', { label: partsLabel })
          : t('mobile.expandLabel', { label: partsLabel })}
        className={mobileDrawer === 'parts' ? 'active' : ''}
        onClick={() => onToggle('parts')}
      >
        {partsLabel}
        <span className="case-chip">{caseName}</span>
        {warningCount > 0 && (
          <span className="warning-count" aria-label={t('mobile.warningCount', { count: warningCount })}>⚠ {warningCount}</span>
        )}
      </button>
      <button
        type="button"
        aria-controls="studio-sheet"
        aria-expanded={mobileDrawer === 'studio'}
        aria-label={mobileDrawer === 'studio'
          ? t('mobile.collapseLabel', { label: studioLabel })
          : t('mobile.expandLabel', { label: studioLabel })}
        className={mobileDrawer === 'studio' ? 'active' : ''}
        onClick={() => onToggle('studio')}
      >
        {studioLabel}
      </button>
      <button
        type="button"
        disabled={galleryDisabled}
        onClick={onOpenGallery}
      >
        <LayoutGrid size={14} /> {t('mobile.gallery')}
      </button>
    </div>
  );
}

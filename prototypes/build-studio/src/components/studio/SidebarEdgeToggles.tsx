import { ChevronLeft, ChevronRight } from 'lucide-react';
import { useStudioActions, useStudioState } from '../../state/studioStore';
import { useI18n } from '../../i18n';

export function SidebarEdgeToggles() {
  const { leftSidebarCollapsed: leftCollapsed, rightSidebarCollapsed: rightCollapsed } = useStudioState();
  const { toggleSidebar } = useStudioActions();
  const { t } = useI18n();
  const onToggleLeft = () => toggleSidebar('left');
  const onToggleRight = () => toggleSidebar('right');
  return (
    <>
      <button
        type="button"
        className={`sidebar-edge-toggle left ${leftCollapsed ? 'is-collapsed' : ''}`}
        aria-controls="parts-sheet"
        aria-expanded={!leftCollapsed}
        aria-label={leftCollapsed ? t('sidebar.expandLeft') : t('sidebar.collapseLeft')}
        title={leftCollapsed ? t('sidebar.expandLeftShort') : t('sidebar.collapseLeftShort')}
        onClick={onToggleLeft}
      >
        {leftCollapsed ? (
          <>
            <ChevronRight size={15} />
            <span className="sidebar-edge-label">{t('sidebar.leftTitle')}</span>
          </>
        ) : (
          <ChevronLeft size={15} />
        )}
      </button>
      <button
        type="button"
        className={`sidebar-edge-toggle right ${rightCollapsed ? 'is-collapsed' : ''}`}
        aria-controls="studio-sheet"
        aria-expanded={!rightCollapsed}
        aria-label={rightCollapsed ? t('sidebar.expandRight') : t('sidebar.collapseRight')}
        title={rightCollapsed ? t('sidebar.expandRightShort') : t('sidebar.collapseRightShort')}
        onClick={onToggleRight}
      >
        {rightCollapsed ? (
          <>
            <ChevronLeft size={15} />
            <span className="sidebar-edge-label">{t('sidebar.rightTitle')}</span>
          </>
        ) : (
          <ChevronRight size={15} />
        )}
      </button>
    </>
  );
}

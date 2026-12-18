import { ChevronLeft, ChevronRight } from 'lucide-react';
import { useStudioActions, useStudioState } from '../../state/studioStore';

export function SidebarEdgeToggles() {
  const { leftSidebarCollapsed: leftCollapsed, rightSidebarCollapsed: rightCollapsed } = useStudioState();
  const { toggleSidebar } = useStudioActions();
  const onToggleLeft = () => toggleSidebar('left');
  const onToggleRight = () => toggleSidebar('right');
  return (
    <>
      <button
        type="button"
        className={`sidebar-edge-toggle left ${leftCollapsed ? 'is-collapsed' : ''}`}
        aria-controls="parts-sheet"
        aria-expanded={!leftCollapsed}
        aria-label={leftCollapsed ? '케이스 & 마감 사이드바 펼치기' : '케이스 & 마감 사이드바 접기'}
        title={leftCollapsed ? '케이스 & 마감 펼치기' : '케이스 & 마감 접기'}
        onClick={onToggleLeft}
      >
        {leftCollapsed ? (
          <>
            <ChevronRight size={15} />
            <span className="sidebar-edge-label">케이스 & 마감</span>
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
        aria-label={rightCollapsed ? '스튜디오 환경 & 광원 사이드바 펼치기' : '스튜디오 환경 & 광원 사이드바 접기'}
        title={rightCollapsed ? '스튜디오 환경 & 광원 펼치기' : '스튜디오 환경 & 광원 접기'}
        onClick={onToggleRight}
      >
        {rightCollapsed ? (
          <>
            <ChevronLeft size={15} />
            <span className="sidebar-edge-label">스튜디오 환경 & 광원</span>
          </>
        ) : (
          <ChevronRight size={15} />
        )}
      </button>
    </>
  );
}

import { LayoutGrid } from 'lucide-react';
import { useStudioActions, useStudioState } from '../../state/studioStore';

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
  const onOpenGallery = () => {
    closeMobileDrawer();
    openGallery();
  };
  return (
    <div className="mobile-drawer-bar">
      <button
        type="button"
        aria-controls="parts-sheet"
        aria-expanded={mobileDrawer === 'parts'}
        aria-label={mobileDrawer === 'parts' ? '조립 · 설정 접기' : '조립 · 설정 열기'}
        className={mobileDrawer === 'parts' ? 'active' : ''}
        onClick={() => onToggle('parts')}
      >
        조립 · 설정
        <span className="case-chip">{caseName}</span>
        {warningCount > 0 && (
          <span className="warning-count" aria-label={`경고 ${warningCount}개`}>⚠ {warningCount}</span>
        )}
      </button>
      <button
        type="button"
        aria-controls="studio-sheet"
        aria-expanded={mobileDrawer === 'studio'}
        aria-label={mobileDrawer === 'studio' ? '스튜디오 접기' : '스튜디오 열기'}
        className={mobileDrawer === 'studio' ? 'active' : ''}
        onClick={() => onToggle('studio')}
      >
        스튜디오
      </button>
      <button
        type="button"
        disabled={galleryDisabled}
        onClick={onOpenGallery}
      >
        <LayoutGrid size={14} /> 갤러리
      </button>
    </div>
  );
}

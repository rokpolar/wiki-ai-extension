import { Box, Copy, ExternalLink, LayoutGrid, Save, Sparkles } from 'lucide-react';
import { filterReturnHref } from '../../utils/filterDeepLink';
import { useStudioActions, useStudioState } from '../../state/studioStore';

export interface StudioTopBarProps {
  comparing: boolean;
  sandboxPreviewActive: boolean;
  apiConnected: boolean;
  savingBuild: boolean;
  savedBuildId: string | null;
  shareUrl: string | null;
  onToggleComparison: () => void;
  onCopyShareUrl: () => void;
  onOpenSaveModal: () => void;
}

export function StudioTopBar({
  comparing,
  sandboxPreviewActive,
  apiConnected,
  savingBuild,
  savedBuildId,
  shareUrl,
  onToggleComparison,
  onCopyShareUrl,
  onOpenSaveModal,
}: StudioTopBarProps) {
  const { loading, filterTemplate } = useStudioState();
  const { openSandbox: onOpenSandbox, openGallery: onOpenGallery } = useStudioActions();
  return (
    <header className="studio-topbar">
      <div className="brand">
        <a
          href="https://sffwiki.org/"
          className="wiki-home-link"
          title="SFFWiki 홈"
        >
          SFFWiki
        </a>
        <span className="brand-sep">/</span>
        <Sparkles size={15} />
        <span className="brand-title">BUILD STUDIO</span>
      </div>

      <div className="topbar-actions">
        <button className={`top-btn ${comparing ? 'primary' : ''}`} aria-pressed={comparing}
          disabled={loading || sandboxPreviewActive} onClick={onToggleComparison}>케이스 비교</button>
        {filterTemplate && (
          <a
            href={filterReturnHref(filterTemplate) ?? '/filter-extension/'}
            className="top-btn wiki-nav-btn"
            target="_blank"
            rel="noopener noreferrer"
          >
            <span>필터 ↗</span>
          </a>
        )}
        <a
          href="https://sffwiki.org/filter-extension/"
          className="top-btn wiki-nav-btn"
          target="_blank"
          rel="noopener noreferrer"
        >
          <ExternalLink size={13} /> <span>제품 비교</span>
        </a>
        <button
          className={`top-btn ${sandboxPreviewActive ? 'locked' : ''}`}
          disabled={comparing} onClick={onOpenSandbox}
        >
          <Box size={14} /> <span>3D 모델 올리기</span>
        </button>
        <button
          className="top-btn"
          disabled={!apiConnected || comparing}
          onClick={onOpenGallery}
        >
          <LayoutGrid size={14} /> <span>갤러리</span>
        </button>
        {savedBuildId && (
          <button
            className="top-btn share-chip"
            title={shareUrl ?? ''}
            onClick={onCopyShareUrl}
          >
            <Copy size={13} /> #{savedBuildId}
          </button>
        )}
        <button
          className="top-btn"
          disabled={loading || savingBuild || !apiConnected || comparing}
          onClick={onOpenSaveModal}
        >
          <Save size={14} /> <span>{savingBuild ? '저장 중...' : '저장 · 공유'}</span>
        </button>
      </div>
    </header>
  );
}

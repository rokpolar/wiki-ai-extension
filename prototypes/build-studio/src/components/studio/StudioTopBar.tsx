import { Box, Columns2, Copy, ExternalLink, LayoutGrid, Save } from 'lucide-react';
import { filterReturnHref } from '../../utils/filterDeepLink';
import { useStudioActions, useStudioState } from '../../state/studioStore';
import { useI18n } from '../../i18n';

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
  const { locale, setLocale, t } = useI18n();
  return (
    <header className="studio-topbar">
      <div className="brand">
        <a
          href="https://sffwiki.org/"
          className="wiki-home-link"
          title={t('topbar.wikiHome')}
        >
          SFFWiki
        </a>
        <span className="brand-title">BUILD STUDIO</span>
      </div>

      <div className="topbar-actions">
        <button
          className={`top-btn ${comparing ? 'active' : 'subtle'}`}
          aria-pressed={comparing}
          disabled={loading || sandboxPreviewActive}
          aria-label={t('topbar.caseCompare')}
          onClick={onToggleComparison}
        >
          <Columns2 size={14} /> <span>{t('topbar.caseCompare')}</span>
        </button>
        {filterTemplate && (
          <a
            href={filterReturnHref(filterTemplate) ?? '/filter-extension/'}
            className="top-btn subtle wiki-nav-btn"
            target="_blank"
            rel="noopener noreferrer"
          >
            <span>{t('topbar.filterReturn')}</span>
          </a>
        )}
        <a
          href="https://sffwiki.org/filter-extension/"
          className="top-btn subtle wiki-nav-btn"
          target="_blank"
          rel="noopener noreferrer"
        >
          <ExternalLink size={14} /> <span>{t('topbar.productCompare')}</span>
        </a>
        <button
          className={`top-btn ${sandboxPreviewActive ? 'locked' : 'subtle'}`}
          aria-label={t('topbar.uploadModel')}
          disabled={comparing}
          onClick={onOpenSandbox}
        >
          <Box size={14} /> <span>{t('topbar.uploadModel')}</span>
        </button>
        <button
          className="top-btn subtle"
          disabled={!apiConnected || comparing}
          aria-label={t('topbar.gallery')}
          onClick={onOpenGallery}
        >
          <LayoutGrid size={14} /> <span>{t('topbar.gallery')}</span>
        </button>
        {savedBuildId && (
          <button
            className="top-btn share-chip"
            title={shareUrl ?? ''}
            onClick={onCopyShareUrl}
          >
            <Copy size={14} /> #{savedBuildId}
          </button>
        )}
        <span className="topbar-divider" aria-hidden="true" />
        <button
          className="top-btn primary"
          disabled={loading || savingBuild || !apiConnected || comparing}
          aria-label={savingBuild ? t('topbar.saving') : t('topbar.saveShare')}
          onClick={onOpenSaveModal}
        >
          <Save size={14} /> <span>{savingBuild ? t('topbar.saving') : t('topbar.saveShare')}</span>
        </button>
        <div className="segmented inline lang-toggle" role="group" aria-label={t('common.langToggleLabel')}>
          <button
            type="button"
            className={`lang-toggle-btn ${locale === 'ko' ? 'active' : ''}`}
            aria-pressed={locale === 'ko'}
            onClick={() => setLocale('ko')}
          >
            KO
          </button>
          <button
            type="button"
            className={`lang-toggle-btn ${locale === 'en' ? 'active' : ''}`}
            aria-pressed={locale === 'en'}
            onClick={() => setLocale('en')}
          >
            EN
          </button>
        </div>
      </div>
    </header>
  );
}

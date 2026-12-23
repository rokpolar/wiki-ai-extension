import { SubmissionStatusPill } from '../sandbox/SubmissionStatusPill';
import { Trash2, UploadCloud, X } from 'lucide-react';
import type { ModelSubmission } from '../../api/studioApi';
import { translateSandboxCategory, useI18n } from '../../i18n';

export interface DraftPreviewBannerProps {
  submission: ModelSubmission | null;
  loading: boolean;
  busy: boolean;
  error: string | null;
  onPublish: () => void;
  onDiscard: () => void;
  onClose: () => void;
  /** Present once the model has a validation report to open. */
  onOpenReport?: () => void;
  /** Present when the model can be mounted but currently is not (e.g. after a case switch). */
  onRemount?: () => void;
}

/** Floating bar for `?preview=<submission id>`. */
export function DraftPreviewBanner({
  submission, loading, busy, error, onPublish, onDiscard, onClose, onOpenReport, onRemount,
}: DraftPreviewBannerProps) {
  const { locale, t } = useI18n();
  return (
    <section className="draft-preview-banner" aria-label={t('draftPreview.aria')} aria-busy={loading || busy}>
      {submission && (
        <div className="draft-preview-info">
          <SubmissionStatusPill status={submission.status} />
          <strong title={submission.wikiTitle}>{submission.wikiTitle}</strong>
          <span>{translateSandboxCategory(submission.category, locale)}</span>
          <span className={`verdict-pill ${submission.validation.verdict}`}>
            {submission.validation.verdict.toUpperCase()}
          </span>
        </div>
      )}
      {loading && <div className="draft-preview-note" role="status">{t('draftPreview.loading')}</div>}
      {error && <div className="draft-preview-note error" role="alert">{error}</div>}
      <div className="draft-preview-actions">
        {!loading && submission?.status === 'draft' && (
          <>
            <button type="button" className="top-btn primary" disabled={busy} onClick={onPublish}>
              <UploadCloud size={13} /> {t('draftPreview.publish')}
            </button>
            <button type="button" className="top-btn danger" disabled={busy} onClick={onDiscard}>
              <Trash2 size={13} /> {t('draftPreview.discard')}
            </button>
          </>
        )}
        {!loading && onRemount && (
          <button type="button" className="top-btn" disabled={busy} onClick={onRemount}>{t('draftPreview.remount')}</button>
        )}
        {!loading && onOpenReport && (
          <button type="button" className="top-btn" disabled={busy} onClick={onOpenReport}>{t('sandboxHud.report')}</button>
        )}
        <button type="button" className="top-btn" disabled={busy} onClick={onClose}>
          <X size={13} /> {t('common.close')}
        </button>
      </div>
    </section>
  );
}

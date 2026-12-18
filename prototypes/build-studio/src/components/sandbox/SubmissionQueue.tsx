import { useEffect, useState } from 'react';
import {
  listModelSubmissions, reviewModelSubmission, type ModelSubmission, type SubmissionStatus,
} from '../../api/studioApi';
import { translateSandboxCategory, useI18n } from '../../i18n';
import { WikiLink } from './ExistingModelSection';
import { fmtBytes } from './sandboxUtils';

export function SubmissionQueue({ connected, refresh }: {
  connected: boolean; refresh: () => void | Promise<void>;
}) {
  const { locale, t } = useI18n();
  const statuses = {
    pending: t('sandbox.queue.status.pending'),
    approved: t('sandbox.queue.status.approved'),
    rejected: t('sandbox.queue.status.rejected'),
  } as const;
  const [filter, setFilter] = useState<SubmissionStatus | ''>('approved');
  const [offset, setOffset] = useState(0);
  const [revision, setRevision] = useState(0);
  const [items, setItems] = useState<ModelSubmission[]>([]);
  const [total, setTotal] = useState(0);
  const isAdminUrl = typeof window !== 'undefined' && new URLSearchParams(window.location.search).get('admin') === '1';
  const [admin, setAdmin] = useState(isAdminUrl);
  const [token, setToken] = useState('');
  const [note, setNote] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const limit = 20;
  const reload = () => setRevision(n => n + 1);

  useEffect(() => {
    if (!connected) return;
    if ((filter === 'pending' || filter === 'rejected') && !token.trim()) {
      setItems([]);
      setTotal(0);
      setError(t('sandbox.queue.adminTokenRequired'));
      return;
    }
    const controller = new AbortController();
    setError('');
    setItems([]);
    listModelSubmissions(
      { status: filter || undefined, offset, limit },
      controller.signal,
      token.trim() || undefined
    )
      .then(result => {
        if (controller.signal.aborted) return;
        setItems(result.items);
        setTotal(result.total);
        if (offset && !result.items.length) setOffset(0);
      })
      .catch(err => { if (!controller.signal.aborted) setError(String(err)); });
    return () => controller.abort();
  }, [connected, filter, revision, offset, token, t]);

  async function review(id: string, action: 'approve' | 'reject') {
    setBusy(true);
    try {
      await reviewModelSubmission(id, action, token, note);
      setNote('');
      reload();
      if (action === 'approve') await refresh();
    } catch (err) {
      setError(String(err));
    } finally {
      setBusy(false);
    }
  }

  if (!connected) return <div className="gallery-empty">{t('sandbox.queue.apiRequired')}</div>;
  return <div className="sandbox-col sandbox-panel">
    <div className="sandbox-row">
      <select className="text-input" aria-label={t('sandbox.queue.statusAria')} value={filter} onChange={e => {
        setFilter(e.target.value as SubmissionStatus | '');
        setOffset(0);
      }}>
        <option value="approved">{t('sandbox.queue.status.approved')}</option>
        {isAdminUrl && <option value="pending">{t('sandbox.queue.filterPending')}</option>}
        {isAdminUrl && <option value="rejected">{t('sandbox.queue.status.rejected')}</option>}
        {isAdminUrl && <option value="">{t('sandbox.queue.filterAll')}</option>}
      </select>
      <button className="top-btn" onClick={reload}>{t('common.refresh')}</button>
      <span>{t('sandbox.queue.totalCount', { total })}</span>
    </div>
    {isAdminUrl && <details open={admin} onToggle={e => setAdmin(e.currentTarget.open)}>
      <summary>{t('sandbox.queue.adminReview')}</summary>
      <div className="sandbox-row">
        <input className="text-input" type="password" autoComplete="off" placeholder={t('sandbox.queue.adminTokenPlaceholder')}
          value={token} onChange={e => setToken(e.target.value)} />
        <input className="text-input" placeholder={t('sandbox.queue.reviewNotePlaceholder')} maxLength={1000}
          value={note} onChange={e => setNote(e.target.value)} />
      </div>
    </details>}
    {error && <div className="sandbox-message failure" role="alert">{error}</div>}
    {items.map(item => <article key={item.id}>
      <div className="sandbox-row">
        <strong>{item.fileName}</strong>
        <span>{translateSandboxCategory(item.category, locale)}</span>
        <span className={'verdict-pill ' + (item.status === 'pending' ? 'warn' : item.status === 'approved' ? 'pass' : 'fail')}>
          {statuses[item.status]}
        </span>
        <span className={'verdict-pill ' + item.validation.verdict}>{item.validation.verdict.toUpperCase()}</span>
      </div>
      <WikiLink title={item.wikiTitle} url={item.wikiUrl} />
      <div className="gallery-parts-chips" data-testid="submission-badges">
        <span>{item.submissionType === 'update' ? t('sandbox.queue.typeUpdate') : t('sandbox.queue.typeNew')}</span>
        <span>{item.sourceChannel === 'gpt_plugin' ? t('sandbox.queue.channelGpt') : t('sandbox.queue.channelWeb')}</span>
        {item.wikiPageMissing && <span className="warn">{t('sandbox.queue.pageMissing')}</span>}
      </div>
      <div>{item.author || t('sandbox.queue.anonymous')}{item.verifiedAuthor && t('sandbox.queue.verifiedSuffix')} · {new Date(item.createdAt).toLocaleString(locale === 'en' ? 'en-US' : 'ko-KR')} · {item.validation.metrics.triangles.toLocaleString()} tris · {fmtBytes(item.fileSizeBytes)}</div>
      {item.reviewNote && <div>{t('sandbox.queue.reviewNote', { note: item.reviewNote })}</div>}
      {admin && item.status === 'pending' && <div className="sandbox-row">
        <button className="top-btn primary" disabled={!token || busy} onClick={() => review(item.id, 'approve')}>{t('sandbox.queue.approve')}</button>
        <button className="top-btn" disabled={!token || busy} onClick={() => review(item.id, 'reject')}>{t('sandbox.queue.reject')}</button>
      </div>}
    </article>)}
    {total > limit && <div className="sandbox-row">
      <button className="top-btn" disabled={!offset} onClick={() => setOffset(offset - limit)}>{t('common.previous')}</button>
      <button className="top-btn" disabled={offset + limit >= total} onClick={() => setOffset(offset + limit)}>{t('common.next')}</button>
    </div>}
  </div>;
}

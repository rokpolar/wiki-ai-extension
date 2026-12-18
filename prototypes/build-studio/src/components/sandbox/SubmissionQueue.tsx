import { useEffect, useState } from 'react';
import {
  listModelSubmissions, reviewModelSubmission, type ModelSubmission, type SubmissionStatus,
} from '../../api/studioApi';
import { SANDBOX_CATEGORY_BUDGETS } from '../../engine/domain/glbValidator';
import { WikiLink } from './ExistingModelSection';
import { fmtBytes } from './sandboxUtils';

const statuses = { pending: '대기 중', approved: '승인됨', rejected: '반려됨' } as const;

export function SubmissionQueue({ connected, refresh }: {
  connected: boolean; refresh: () => void | Promise<void>;
}) {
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
      setError('대기/반려 목록 조회에는 관리자 토큰이 필요합니다.');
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
  }, [connected, filter, revision, offset, token]);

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

  if (!connected) return <div className="gallery-empty">API 연결 필요</div>;
  return <div className="sandbox-col sandbox-panel">
    <div className="sandbox-row">
      <select className="text-input" aria-label="제출 상태" value={filter} onChange={e => {
        setFilter(e.target.value as SubmissionStatus | '');
        setOffset(0);
      }}>
        <option value="approved">승인됨</option>
        {isAdminUrl && <option value="pending">검수 대기</option>}
        {isAdminUrl && <option value="rejected">반려됨</option>}
        {isAdminUrl && <option value="">전체</option>}
      </select>
      <button className="top-btn" onClick={reload}>새로고침</button>
      <span>총 {total}건</span>
    </div>
    {isAdminUrl && <details open={admin} onToggle={e => setAdmin(e.currentTarget.open)}>
      <summary>관리자 검수</summary>
      <div className="sandbox-row">
        <input className="text-input" type="password" autoComplete="off" placeholder="관리자 토큰"
          value={token} onChange={e => setToken(e.target.value)} />
        <input className="text-input" placeholder="검수 메모 (선택)" maxLength={1000}
          value={note} onChange={e => setNote(e.target.value)} />
      </div>
    </details>}
    {error && <div className="sandbox-message failure" role="alert">{error}</div>}
    {items.map(item => <article key={item.id}>
      <div className="sandbox-row">
        <strong>{item.fileName}</strong>
        <span>{SANDBOX_CATEGORY_BUDGETS[item.category].label}</span>
        <span className={'verdict-pill ' + (item.status === 'pending' ? 'warn' : item.status === 'approved' ? 'pass' : 'fail')}>
          {statuses[item.status]}
        </span>
        <span className={'verdict-pill ' + item.validation.verdict}>{item.validation.verdict.toUpperCase()}</span>
      </div>
      <WikiLink title={item.wikiTitle} url={item.wikiUrl} />
      <div className="gallery-parts-chips" data-testid="submission-badges">
        <span>{item.submissionType === 'update' ? '기존 모델 수정' : '신규'}</span>
        <span>{item.sourceChannel === 'gpt_plugin' ? 'GPT 플러그인' : '직접 업로드'}</span>
        {item.wikiPageMissing && <span className="warn">문서 미생성</span>}
      </div>
      <div>{item.author || '익명'}{item.verifiedAuthor && ' (인증 계정)'} · {new Date(item.createdAt).toLocaleString('ko-KR')} · {item.validation.metrics.triangles.toLocaleString()} tris · {fmtBytes(item.fileSizeBytes)}</div>
      {item.reviewNote && <div>검수 메모 · {item.reviewNote}</div>}
      {admin && item.status === 'pending' && <div className="sandbox-row">
        <button className="top-btn primary" disabled={!token || busy} onClick={() => review(item.id, 'approve')}>승인</button>
        <button className="top-btn" disabled={!token || busy} onClick={() => review(item.id, 'reject')}>반려</button>
      </div>}
    </article>)}
    {total > limit && <div className="sandbox-row">
      <button className="top-btn" disabled={!offset} onClick={() => setOffset(offset - limit)}>이전</button>
      <button className="top-btn" disabled={offset + limit >= total} onClick={() => setOffset(offset + limit)}>다음</button>
    </div>}
  </div>;
}

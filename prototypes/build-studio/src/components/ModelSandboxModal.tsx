import { isSafeHttpUrl } from '../utils/studioConfig';
import { AlertTriangle, Box, Copy, Upload, X } from 'lucide-react';
import { ACCEPTED_MODEL_EXTENSIONS } from '../api/studioApi';
import { SANDBOX_CATEGORY_BUDGETS, getAiPromptTemplate, type SandboxAssetCategory } from '../engine/domain/glbValidator';
import { buildGptPluginPrompt } from '../engine/domain/modelingPrompts';
import { AuthBanner } from './sandbox/AuthBanner';
import { DatumGuideViewport } from './sandbox/DatumGuideViewport';
import { ExistingModelCard, ExistingModelPicker, WikiLink } from './sandbox/ExistingModelSection';
import { ModelingPromptPanel } from './sandbox/ModelingPromptPanel';
import { CATEGORIES, MAX_CONVERT_BYTES, fmtBytes } from './sandbox/sandboxUtils';
import { SpecRulesPanel } from './sandbox/SpecRulesPanel';
import { SubmissionQueue } from './sandbox/SubmissionQueue';
import type { ModelSandboxModalProps } from './sandbox/types';
import { UploadMethods } from './sandbox/UploadMethods';
import { useModelSandbox, type SandboxTab } from './sandbox/useModelSandbox';
import { ValidationReportPanel } from './sandbox/ValidationReportPanel';

export type { ModelSandboxModalProps } from './sandbox/types';

const TABS: SandboxTab[] = ['검수 · 직접 업로드', '표준 모델링 프롬프트', '부품 호환성 규칙', '제출 현황'];

export function ModelSandboxModal(props: ModelSandboxModalProps) {
  const {
    open, apiConnected, onRefreshCatalog, caseName, report, previewActive,
    onMountPreview, onClearPreview, onCopyToast, onClose,
  } = props;
  const s = useModelSandbox(props);
  const {
    category, setCategory, tab, setTab, title, suggestions, page, wikiError, verifying,
    author, setAuthor, license, setLicense, mode, setMode, converting, convertInfo,
    submitting, submitted, setSubmitted, submitError, setSubmitError,
    auth, authLoading, authError, showAll, setShowAll,
    manualW, setManualW, manualH, setManualH, manualD, setManualD,
    dragOver, setDragOver, validating, error,
    fileInputRef, budget, targetTitle, promptDims, promptIfaceValue, modelingPrompt, localItems,
    authRequired, verifiedUploader, canPublish, pendingUploader, pageUnavailable, hint, submitLabel,
    resetPage, verify, refreshAuth, handleFile, submit, handleCopyReport, handleCopyPrompt,
  } = s;

  if (!open) return null;

  const selector = <label className="field-group">
    <span>에셋 카테고리</span>
    <select aria-label="카테고리 선택" value={category} disabled={submitting} onChange={e => {
      setCategory(e.target.value as SandboxAssetCategory);
      resetPage('');
    }}>
      {CATEGORIES.map(c => <option key={c} value={c}>{SANDBOX_CATEGORY_BUDGETS[c].label}</option>)}
    </select>
  </label>;

  return (
    <div
      className="modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label="3D 모델 올리기"
      onClick={onClose}
    >
      <div className="modal-card sandbox-modal" onClick={(e) => e.stopPropagation()}>
        <div className="modal-header">
          <div className="modal-title-row">
            <Box size={16} />
            <h2>3D 모델 올리기</h2>
            <span className="gallery-count">{apiConnected ? 'SFFWiki 연결됨' : '오프라인 · 로컬 검수'}</span>
          </div>
          <button type="button" className="icon-close-btn" onClick={onClose} aria-label="닫기">
            <X size={16} />
          </button>
        </div>

        <nav className="sandbox-tabs">
          {TABS.map(name =>
            <button className="top-btn" aria-pressed={tab === name} key={name}
              onClick={() => setTab(name)}>{name}</button>)}
        </nav>
        {tab === '표준 모델링 프롬프트' ? (
          <ModelingPromptPanel
            selector={selector}
            category={category}
            prompt={modelingPrompt}
            name={s.promptName}
            onName={s.setPromptName}
            width={s.promptW}
            depth={s.promptD}
            height={s.promptH}
            onWidth={s.setPromptW}
            onDepth={s.setPromptD}
            onHeight={s.setPromptH}
            notes={s.promptNotes}
            onNotes={s.setPromptNotes}
            iface={s.promptIface}
            onIface={s.setPromptIface}
            copied={s.promptCopied}
            onCopy={s.copyModelingPrompt}
          />
        ) : tab === '제출 현황' ? <SubmissionQueue connected={apiConnected} refresh={onRefreshCatalog} />
          : tab === '부품 호환성 규칙' ? (
          <div className="sandbox-col sandbox-panel">
            {selector}
            <SpecRulesPanel category={category} showAll={showAll} toggle={() => setShowAll(!showAll)} />
            <div className="sandbox-prompt-content">
              <strong>Blender AI 프롬프트 템플릿</strong>
              <pre>{getAiPromptTemplate(category)}</pre>
              <button className="top-btn" onClick={handleCopyPrompt}><Copy size={13} /> 프롬프트 복사</button>
            </div>
          </div>
        ) : (
        <div className="sandbox-upload">
        <div className="sandbox-mode-bar" role="group" aria-label="작업 유형">
          {([['new', '신규 모델 제출'], ['update', '기존 모델 수정']] as const).map(([value, label]) =>
            <button key={value} type="button" className="top-btn" aria-pressed={mode === value}
              disabled={submitting} onClick={() => { setMode(value); setSubmitError(''); setSubmitted(null); }}>
              {label}
            </button>)}
          <span className="sandbox-mode-hint">
            {mode === 'new'
              ? '아직 3D 모델이 없는 제품에 새 모델을 등록합니다.'
              : '이미 3D 모델이 등록된 제품의 모델을 개선·교체합니다.'}
          </span>
        </div>
        <UploadMethods
          mode={mode}
          canPublish={Boolean(auth?.canPublishImmediately)}
          gptPrompt={buildGptPluginPrompt({
            category, wikiTitle: targetTitle || undefined, mode, dimensionsMm: promptDims,
            mountInterface: promptIfaceValue, canPublish: canPublish || !pendingUploader,
          })}
          codexPrompt={modelingPrompt}
          onCopyToast={onCopyToast}
          onOpenPromptTab={() => setTab('표준 모델링 프롬프트')}
        />
        <div className="sandbox-body" inert={submitting}>
          <div className="sandbox-col left">
            <h3>1 · SFFWiki 문서 연동 (필수)</h3>
            {selector}
            {mode === 'update' && <ExistingModelPicker
              items={localItems.filter(item => item.hasExistingModel)}
              onPick={wikiTitle => void verify(wikiTitle)}
            />}
            <input className="text-input" aria-label="SFFWiki 문서 제목"
              placeholder={mode === 'update' ? '3D 모델이 등록된 제품 검색' : 'SFFWiki 문서 검색 또는 새 제품명 입력'}
              maxLength={160} value={title} onChange={e => resetPage(e.target.value)}
              onKeyDown={e => { if (e.key === 'Enter' && title.trim()) void verify(title); }} />
            {!!suggestions.length && <div className="sandbox-suggestions">
              {suggestions.map(item => <button className="top-btn" key={item.wikiTitle + item.matchedId}
                onClick={() => verify(item.wikiTitle)}>{item.wikiTitle}</button>)}
            </div>}
            <button className="top-btn" disabled={!title.trim() || verifying} onClick={() => verify(title)}>
              {verifying ? '확인 중…' : '문서 존재 확인'}
            </button>
            {wikiError && <span role="alert">{wikiError}</span>}
            {page && (page.exists ? <div className="sandbox-message success">
              <span className="verdict-pill pass">{apiConnected ? '확인 완료' : '로컬 일치'}</span>
              <WikiLink url={page.wikiUrl} title={page.wikiTitle} />
              {page.hasExistingModel && <span className="verdict-pill warn">3D 모델 등록됨</span>}
            </div> : !apiConnected || pageUnavailable || !authRequired ? <div className="sandbox-message failure" role="alert">
              {pageUnavailable ? page.reason : '모델링이 존재하는 제품은 반드시 SFFWiki 문서가 먼저 존재해야 합니다.'}
              {!apiConnected && <span>로컬 목록에 없습니다. 연결 후 다시 확인하세요.</span>}
              {isSafeHttpUrl(page.createUrl) && <a className="top-btn" target="_blank" rel="noopener noreferrer"
                href={page.createUrl}>SFFWiki에 새 문서 만들기 ↗</a>}
            </div> : <div className="sandbox-message warn" role="status" data-testid="missing-page-notice">
              <strong>{page.wikiTitle}</strong> 문서가 아직 SFFWiki에 없습니다.{' '}
              {canPublish
                ? '즉시 게시할 때 내 계정으로 최소 초안 문서가 자동 생성됩니다.'
                : pendingUploader
                  ? '검수 대기열로 접수되며, 관리자 승인 시 문서 생성이 안내됩니다.'
                  : '로그인하면 문서 자동 생성(승인 회원) 또는 검수 제출(승인 대기)로 진행할 수 있습니다.'}
              {isSafeHttpUrl(page.createUrl) && <a className="top-btn" target="_blank" rel="noopener noreferrer"
                href={page.createUrl}>직접 문서 만들기 ↗</a>}
            </div>)}
            {page && mode === 'new' && page.hasExistingModel && <div className="sandbox-message warn" role="alert"
              data-testid="mode-conflict">
              이미 3D 모델이 등록된 제품입니다. 신규 제출 대신 기존 모델을 수정해 주세요.
              <button type="button" className="top-btn" onClick={() => setMode('update')}>기존 모델 수정으로 전환</button>
            </div>}
            {page && mode === 'update' && !page.hasExistingModel && <div className="sandbox-message warn" role="alert"
              data-testid="mode-conflict">
              아직 3D 모델이 등록되지 않은 제품입니다.
              <button type="button" className="top-btn" onClick={() => setMode('new')}>신규 모델 제출로 전환</button>
            </div>}
            {page && mode === 'update' && page.hasExistingModel && <ExistingModelCard page={page}
              dims={[manualW, manualH, manualD]} />}
            <h3>2 · 모델 파일 선택 & 자동 호환성 검수</h3>
            <div className="field-group">
              <span>목표 치수 (mm · ±5mm · 로컬 수정 가능)</span>
              <div className="sandbox-dim-row">
                <input
                  type="number"
                  className="text-input"
                  placeholder="W"
                  min={1}
                  max={1000}
                  value={manualW}
                  onChange={(e) => setManualW(e.target.value)}
                />
                <input
                  type="number"
                  className="text-input"
                  placeholder="H"
                  min={1}
                  max={1000}
                  value={manualH}
                  onChange={(e) => setManualH(e.target.value)}
                />
                <input
                  type="number"
                  className="text-input"
                  placeholder="D"
                  min={1}
                  max={1000}
                  value={manualD}
                  onChange={(e) => setManualD(e.target.value)}
                />
              </div>
            </div>

            <div
              className={`sandbox-dropzone ${dragOver ? 'drag-over' : ''}`}
              onDragOver={(e) => {
                e.preventDefault();
                setDragOver(true);
              }}
              onDragLeave={() => setDragOver(false)}
              onDrop={(e) => {
                e.preventDefault();
                setDragOver(false);
                const f = e.dataTransfer.files?.[0];
                if (f) void handleFile(f);
              }}
              onClick={() => fileInputRef.current?.click()}
            >
              <Upload size={22} />
              <strong>{converting ? '.glb로 자동 변환 중…' : '모델 파일을 드래그하거나 클릭해 선택'}</strong>
              <span>
                {ACCEPTED_MODEL_EXTENSIONS.join(' · ')} · 변환용 파일 최대 {MAX_CONVERT_BYTES / 1024 ** 2} MiB · .glb가 아니면 서버에서 .glb로 자동 변환 ·
                권장 ≤{budget.recTris.toLocaleString()} tris · 목표 ≤{fmtBytes(budget.targetBytes)}
              </span>
              <input
                ref={fileInputRef}
                type="file"
                accept={ACCEPTED_MODEL_EXTENSIONS.join(',')}
                style={{ display: 'none' }}
                onChange={(e) => {
                  const f = e.target.files?.[0];
                  if (f) void handleFile(f);
                  e.target.value = '';
                }}
              />
            </div>

            {convertInfo && (
              <div className="sandbox-message success" role="status" data-testid="convert-info">
                {convertInfo.from} → .glb 자동 변환 완료
                {convertInfo.autoMate ? ' · mate_primary Empty를 원점에 자동 추가했습니다 (원점·방향을 확인하세요)' : ''}
              </div>
            )}
            {error && (
              <div className="notice-item warn">
                <AlertTriangle size={14} />
                <span>{error}</span>
              </div>
            )}

          </div>

          {/* RIGHT COLUMN: Automated Checklist & Live Mount Preview */}
          <div className="sandbox-col right">
            <DatumGuideViewport
              category={category}
              modelRoot={previewActive ? null : report?.sceneRoot ?? null}
            />
            <ValidationReportPanel validating={validating} report={report} budget={budget} caseName={caseName}
              previewActive={previewActive} onMountPreview={onMountPreview} onClearPreview={onClearPreview}
              onClose={onClose} handleCopyReport={handleCopyReport} />
            <h3>3 · {canPublish ? 'SFFWiki 즉시 게시' : 'SFFWiki 서버 제출'}</h3>
            {apiConnected && <AuthBanner auth={auth} loading={authLoading} error={authError}
              onRefresh={() => void refreshAuth()} />}
            <div className="sandbox-row">
              {verifiedUploader ? <div className="field-group">작성자
                <output className="text-input" aria-label="작성자" data-testid="verified-author">
                  {auth?.username} (SFFWiki 인증 계정)
                </output>
              </div> : !authRequired ? <label className="field-group">작성자 (선택)
                <input className="text-input" value={author} maxLength={80} onChange={e => setAuthor(e.target.value)} />
              </label> : null}
              <label className="field-group">라이선스
                <select value={license} onChange={e => setLicense(e.target.value)}>
                  {['CC-BY-4.0', 'CC0-1.0', 'SFFWIKI-COMMUNITY'].map(l => <option key={l}>{l}</option>)}
                </select>
              </label>
            </div>
            <div className="sandbox-row">
              <button className="top-btn primary" disabled={!!hint} onClick={submit}>{submitLabel}</button>
              <span aria-live="polite">{hint}</span>
            </div>
            {submitError && <div className="sandbox-message failure" role="alert">{submitError}</div>}
            {submitted && <div className="sandbox-message success" role="status">
              {submitted.status === 'approved'
                ? <>게시 완료 · {submitted.id} · Studio 카탈로그와 위키 3D 턴테이블에 반영되었습니다</>
                : <>제출 완료 · {submitted.id} · 검수 대기</>}
              <button className="top-btn" onClick={() => setTab('제출 현황')}>제출 현황 보기</button>
            </div>}
          </div>
        </div>
        </div>)}
      </div>
    </div>
  );
}

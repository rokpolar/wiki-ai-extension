import { isSafeHttpUrl } from '../utils/studioConfig';
import {
  AlertTriangle, BookOpen, Box, CheckCircle2, Copy, FileBox, Info, KeyRound, ListChecks, LoaderCircle, Search,
  ShieldCheck, Sparkles, Upload, X, type LucideIcon,
} from 'lucide-react';
import { ACCEPTED_MODEL_EXTENSIONS } from '../api/studioApi';
import { getAiPromptTemplate, type SandboxAssetCategory } from '../engine/domain/glbValidator';
import { buildGptPluginPrompt } from '../engine/domain/modelingPrompts';
import { ApiTokensPanel } from './sandbox/ApiTokensPanel';
import { AuthBanner } from './sandbox/AuthBanner';
import { DatumGuideViewport } from './sandbox/DatumGuideViewport';
import { ExistingModelCard, ExistingModelPicker, WikiLink } from './sandbox/ExistingModelSection';
import { ModelingPromptPanel } from './sandbox/ModelingPromptPanel';
import { DimField, SandboxCard } from './sandbox/SandboxCard';
import { CATEGORIES, MAX_CONVERT_BYTES, fmtBytes, isAdminUrl } from './sandbox/sandboxUtils';
import { SpecRulesPanel } from './sandbox/SpecRulesPanel';
import { SubmissionQueue } from './sandbox/SubmissionQueue';
import type { ModelSandboxModalProps } from './sandbox/types';
import { UploadMethods } from './sandbox/UploadMethods';
import { useModelSandbox, type SandboxTab } from './sandbox/useModelSandbox';
import { ValidationReportPanel } from './sandbox/ValidationReportPanel';
import { translateSandboxCategory, useI18n, type TranslationKey } from '../i18n';

export type { ModelSandboxModalProps } from './sandbox/types';

const TABS: ReadonlyArray<{ id: SandboxTab; labelKey: TranslationKey; Icon: LucideIcon }> = [
  { id: 'upload', labelKey: 'sandbox.tab.upload', Icon: Upload },
  { id: 'queue', labelKey: 'sandbox.tab.queue', Icon: ListChecks },
  { id: 'prompt', labelKey: 'sandbox.tab.prompt', Icon: Sparkles },
  { id: 'rules', labelKey: 'sandbox.tab.rules', Icon: BookOpen },
  { id: 'tokens', labelKey: 'sandbox.tab.tokens', Icon: KeyRound },
];

export function ModelSandboxModal(props: ModelSandboxModalProps) {
  const { locale, t } = useI18n();
  const {
    open, apiConnected, onRefreshCatalog, caseName, report, previewActive,
    onMountPreview, onClearPreview, onCopyToast, onClose,
  } = props;
  const s = useModelSandbox(props);
  const {
    category, setCategory, tab, setTab, title, suggestions, page, wikiError, verifying,
    author, setAuthor, license, setLicense, mode, setMode, selectMode, converting, convertInfo,
    submitting, submitted, submitError,
    auth, authLoading, authRefreshing, authError, showAll, setShowAll, selectedFile,
    manualW, setManualW, manualH, setManualH, manualD, setManualD,
    dragOver, setDragOver, validating, error,
    fileInputRef, budget, targetTitle, promptDims, promptIfaceValue, modelingPrompt, localItems,
    authRequired, verifiedUploader, canPublish, accountState, anonymousUploader, queueUploader,
    pageUnavailable, hint, submitLabel,
    resetPage, verify, refreshAuth, handleFile, submit, handleCopyReport, handleCopyPrompt,
  } = s;

  if (!open) return null;

  const canReview = apiConnected && (!!auth?.isAdmin || isAdminUrl());

  const selector = <label className="field-group">
    <span>{t('sandbox.categoryLabel')}</span>
    <select aria-label={t('sandbox.categoryAria')} value={category} disabled={submitting} onChange={e => {
      setCategory(e.target.value as SandboxAssetCategory);
      resetPage('');
    }}>
      {CATEGORIES.map(c => <option key={c} value={c}>{translateSandboxCategory(c, locale)}</option>)}
    </select>
  </label>;

  return (
    <div
      className="modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label={t('sandbox.title')}
      onClick={onClose}
    >
      <div className="modal-card sandbox-modal" onClick={(e) => e.stopPropagation()}>
        <div className="modal-header">
          <div className="modal-title-row">
            <Box size={16} />
            <h2>{t('sandbox.title')}</h2>
            <span className="gallery-count">{apiConnected ? t('sandbox.connected') : t('sandbox.offline')}</span>
          </div>
          <button type="button" className="icon-close-btn" onClick={onClose} aria-label={t('common.close')}>
            <X size={16} />
          </button>
        </div>

        <AuthBanner connected={apiConnected} auth={auth} loading={authLoading} refreshing={authRefreshing}
          error={authError} onRefresh={() => void refreshAuth()} onReconnect={onRefreshCatalog} />

        <nav className="sandbox-tabs">
          {TABS.map(({ id, labelKey, Icon }) =>
            <button type="button" className={tab === id ? 'active' : ''} aria-pressed={tab === id} key={id}
              onClick={() => setTab(id)}>
              <Icon size={14} aria-hidden="true" />{t(labelKey)}
              {id === 'queue' && canReview && <span className="sandbox-tab-admin" role="img"
                title={t('sandbox.tab.adminHint')} aria-label={t('sandbox.tab.adminHint')}><ShieldCheck size={12} /></span>}
            </button>)}
        </nav>
        {tab === 'prompt' ? (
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
        ) : tab === 'queue' ? <SubmissionQueue connected={apiConnected}
          refresh={onRefreshCatalog} auth={auth} onRefreshAuth={refreshAuth} />
          : tab === 'tokens' ? (
          <ApiTokensPanel connected={apiConnected} auth={auth} authLoading={authLoading}
            onRefreshAuth={() => void refreshAuth()} />
        )
          : tab === 'rules' ? (
          <div className="sandbox-col sandbox-panel">
            {selector}
            <SpecRulesPanel category={category} showAll={showAll} toggle={() => setShowAll(!showAll)} />
            <SandboxCard title={t('sandbox.blenderTemplate')} aside={
              <button type="button" className="top-btn sm" onClick={handleCopyPrompt}><Copy size={13} /> {t('sandbox.copyPrompt')}</button>}>
              <pre>{getAiPromptTemplate(category)}</pre>
            </SandboxCard>
          </div>
        ) : (
        <div className="sandbox-upload">
        <div className="sandbox-mode-bar">
          <div className="segmented inline" role="group" aria-label={t('sandbox.modeGroupAria')}>
          {([['new', t('sandbox.mode.new')], ['update', t('sandbox.mode.update')]] as const).map(([value, label]) =>
            <button key={value} type="button" className={mode === value ? 'active' : ''} aria-pressed={mode === value}
              disabled={submitting} onClick={() => selectMode(value)}>
              {label}
            </button>)}
          </div>
          <span className="save-hint">
            {mode === 'new' ? t('sandbox.modeHint.new') : t('sandbox.modeHint.update')}
          </span>
        <UploadMethods
          mode={mode}
          canPublish={canPublish}
          gptPrompt={buildGptPluginPrompt({
            category, wikiTitle: targetTitle || undefined, mode, dimensionsMm: promptDims,
            mountInterface: promptIfaceValue, canPublish,
            accountState,
          })}
          codexPrompt={modelingPrompt}
          onCopyToast={onCopyToast}
          onOpenPromptTab={() => setTab('prompt')}
        />
        </div>
        <div className="sandbox-body" inert={submitting}>
          <div className="sandbox-col left">
            <SandboxCard step={1} title={t('sandbox.step1')}>
            {selector}
            {mode === 'update' && <ExistingModelPicker
              items={localItems.filter(item => item.hasExistingModel)}
              onPick={wikiTitle => void verify(wikiTitle)}
            />}
            <div className="field-group">
              <span>{t('sandbox.productLabel')}</span>
              <div className="sandbox-search">
                <div className="search-box">
                  <Search size={14} aria-hidden="true" />
                  <input aria-label={t('sandbox.wikiTitleAria')}
                    placeholder={mode === 'update' ? t('sandbox.wikiPlaceholderUpdate') : t('sandbox.wikiPlaceholderNew')}
                    maxLength={160} value={title} onChange={e => resetPage(e.target.value)}
                    onKeyDown={e => { if (e.key === 'Enter' && title.trim()) void verify(title); }} />
                </div>
                <button type="button" className="top-btn" disabled={!title.trim() || verifying} onClick={() => verify(title)}>
                  {verifying ? t('sandbox.verifying') : t('sandbox.verifyPage')}
                </button>
              </div>
              {!!suggestions.length && <div className="sandbox-suggestions">
                {suggestions.map(item => <button type="button" className="top-btn" key={item.wikiTitle + item.matchedId}
                  onClick={() => verify(item.wikiTitle)}>{item.wikiTitle}</button>)}
              </div>}
            </div>
            {wikiError && <div className="sandbox-message failure" role="alert">{wikiError}</div>}
            {page && (page.exists ? <div className="sandbox-message success">
              <span className="verdict-pill pass">{apiConnected ? t('sandbox.verified') : t('sandbox.localMatch')}</span>
              <WikiLink url={page.wikiUrl} title={page.wikiTitle} />
              {page.hasExistingModel && <span className="verdict-pill warn">{t('sandbox.modelRegistered')}</span>}
            </div> : !apiConnected || pageUnavailable || !authRequired ? <div className="sandbox-message failure" role="alert">
              {pageUnavailable ? page.reason : t('sandbox.wikiRequired')}
              {!apiConnected && <span>{t('sandbox.notInLocal')}</span>}
              {isSafeHttpUrl(page.createUrl) && <a className="top-btn" target="_blank" rel="noopener noreferrer"
                href={page.createUrl}>{t('sandbox.createWikiPage')}</a>}
            </div> : <div className="sandbox-message warn" role="status" data-testid="missing-page-notice">
              <strong>{page.wikiTitle}</strong>{t('sandbox.missingPagePrefix')}
              {canPublish
                ? t('sandbox.missingPageAutoCreate')
                : queueUploader
                  ? t('sandbox.missingPagePending')
                  : t('sandbox.missingPageLogin')}
              {isSafeHttpUrl(page.createUrl) && <a className="top-btn" target="_blank" rel="noopener noreferrer"
                href={page.createUrl}>{t('sandbox.createPageDirect')}</a>}
            </div>)}
            {page && mode === 'new' && page.hasExistingModel && <div className="sandbox-message warn" role="alert"
              data-testid="mode-conflict">
              {t('sandbox.conflictExists')}
              <button type="button" className="top-btn" onClick={() => setMode('update')}>{t('sandbox.switchToUpdate')}</button>
            </div>}
            {page && mode === 'update' && !page.hasExistingModel && <div className="sandbox-message warn" role="alert"
              data-testid="mode-conflict">
              {t('sandbox.conflictMissing')}
              <button type="button" className="top-btn" onClick={() => setMode('new')}>{t('sandbox.switchToNew')}</button>
            </div>}
            {page && mode === 'update' && page.hasExistingModel && <ExistingModelCard page={page}
              dims={[manualW, manualH, manualD]} />}
            </SandboxCard>
            <SandboxCard step={2} title={t('sandbox.step2')}>
            <div className="field-group">
              <span>{t('sandbox.targetDims')}</span>
              <div className="sandbox-dim-row">
                <DimField label={t('sandbox.dimWidth')} placeholder="W" max={1000} value={manualW} onChange={setManualW} />
                <DimField label={t('sandbox.dimHeight')} placeholder="H" max={1000} value={manualH} onChange={setManualH} />
                <DimField label={t('sandbox.dimDepth')} placeholder="D" max={1000} value={manualD} onChange={setManualD} />
              </div>
            </div>

            <div
              className={`sandbox-dropzone ${dragOver ? 'drag-over' : ''} ${selectedFile ? 'loaded' : ''}`}
              role="button"
              tabIndex={0}
              onKeyDown={(e) => {
                if (e.key !== 'Enter' && e.key !== ' ') return;
                e.preventDefault();
                fileInputRef.current?.click();
              }}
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
              <span className="sandbox-dropzone-icon" aria-hidden="true">
                {converting ? <LoaderCircle size={20} className="sandbox-spin" /> : selectedFile ? <FileBox size={20} /> : <Upload size={20} />}
              </span>
              {!converting && selectedFile ? <>
                <strong>{selectedFile.name}</strong>
                <span>{fmtBytes(selectedFile.size)} / {t('sandbox.dropzoneReplace')}</span>
              </> : <>
                <strong>{converting ? t('sandbox.converting') : t('sandbox.dropzoneTitle')}</strong>
                <span>{t('sandbox.dropzoneFormats', { exts: ACCEPTED_MODEL_EXTENSIONS.join(', ') })}</span>
                <span>
                  {t('sandbox.dropzoneDesc', {
                    maxMb: MAX_CONVERT_BYTES / 1024 ** 2,
                    recTris: budget.recTris.toLocaleString(),
                    targetBytes: fmtBytes(budget.targetBytes),
                  })}
                </span>
              </>}
            </div>
            <input
              ref={fileInputRef}
              type="file"
              accept={ACCEPTED_MODEL_EXTENSIONS.join(',')}
              hidden
              onChange={(e) => {
                const f = e.target.files?.[0];
                if (f) void handleFile(f);
                e.target.value = '';
              }}
            />

            {convertInfo && (
              <div className="sandbox-message success" role="status" data-testid="convert-info">
                {t('sandbox.convertDone', { from: convertInfo.from })}
                {convertInfo.autoMate ? t('sandbox.convertAutoMate') : ''}
              </div>
            )}
            {error && (
              <div className="notice-item warn" role="alert">
                <AlertTriangle size={14} />
                <span>{error}</span>
              </div>
            )}
            </SandboxCard>
          </div>

          {/* RIGHT COLUMN: Automated Checklist & Live Mount Preview */}
          <div className="sandbox-col right">
            <SandboxCard title={t('sandbox.previewTitle')}>
            <DatumGuideViewport
              category={category}
              modelRoot={previewActive ? null : report?.sceneRoot ?? null}
            />
            <ValidationReportPanel validating={validating} report={report} budget={budget} caseName={caseName}
              previewActive={previewActive} onMountPreview={onMountPreview} onClearPreview={onClearPreview}
              onClose={onClose} handleCopyReport={handleCopyReport} />
            </SandboxCard>
            <SandboxCard step={3} title={canPublish ? t('sandbox.step3Publish') : t('sandbox.step3Submit')}>
            <div className="sandbox-row">
              {verifiedUploader ? <div className="field-group">{t('sandbox.author')}
                <output className="text-input" aria-label={t('sandbox.author')} data-testid="verified-author">
                  {t('sandbox.authorVerified', { username: auth?.username ?? '' })}
                </output>
              </div> : anonymousUploader || !authRequired ? <label className="field-group">
                {t(anonymousUploader ? 'sandbox.authorAnonymous' : 'sandbox.authorOptional')}
                <input className="text-input" value={author} maxLength={80} onChange={e => setAuthor(e.target.value)}
                  data-testid={anonymousUploader ? 'anonymous-author' : undefined}
                  placeholder={anonymousUploader ? t('sandbox.authorAnonymousPlaceholder') : undefined} />
              </label> : null}
              <label className="field-group">{t('sandbox.license')}
                <select value={license} onChange={e => setLicense(e.target.value)}>
                  {['CC-BY-4.0', 'CC0-1.0', 'SFFWIKI-COMMUNITY'].map(l => <option key={l}>{l}</option>)}
                </select>
              </label>
            </div>
            <button type="button" className="top-btn primary sandbox-submit" disabled={!!hint} onClick={submit}>
              {submitting && <LoaderCircle size={14} className="sandbox-spin" />}{submitLabel}</button>
            <div className="sandbox-submit-hint" aria-live="polite">{hint && <><Info size={13} aria-hidden="true" />{hint}</>}</div>
            {submitError && <div className="sandbox-message failure" role="alert">{submitError}</div>}
            {submitted && <div className="sandbox-message success sandbox-submitted" role="status">
              <CheckCircle2 size={18} aria-hidden="true" />
              <span>{submitted.status === 'approved'
                ? t('sandbox.publishedDone', { id: submitted.id })
                : t('sandbox.submittedDone', { id: submitted.id })}</span>
              <button type="button" className="top-btn" onClick={() => setTab('queue')}>{t('sandbox.viewQueue')}</button>
            </div>}
            </SandboxCard>
          </div>
        </div>
        </div>)}
      </div>
    </div>
  );
}

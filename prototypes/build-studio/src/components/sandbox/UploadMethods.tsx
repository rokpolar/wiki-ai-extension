import { ChevronDown, Copy, Sparkles } from 'lucide-react';
import { useState } from 'react';
import type { SubmissionType } from '../../api/studioApi';
import { useI18n } from '../../i18n';

export function copyText(text: string, onCopyToast: (msg: string) => void, done: string, failedMsg = '클립보드 복사에 실패했습니다.') {
  navigator.clipboard.writeText(text).then(
    () => onCopyToast(done),
    () => onCopyToast(failedMsg),
  );
}

export function UploadMethods({ mode, canPublish, gptPrompt, codexPrompt, onCopyToast, onOpenPromptTab }: {
  mode: SubmissionType;
  canPublish: boolean;
  gptPrompt: string;
  codexPrompt: string;
  onCopyToast: (msg: string) => void;
  onOpenPromptTab: () => void;
}) {
  const { t } = useI18n();
  const [open, setOpen] = useState(false);
  const action = mode === 'update' ? t('sandbox.methods.actionUpdate') : t('sandbox.methods.actionNew');
  return <>
    <button type="button" className="top-btn sandbox-methods-toggle" aria-expanded={open} aria-controls="sandbox-methods"
      onClick={() => setOpen(value => !value)}>
      <Sparkles size={13} />{t('sandbox.methods.toggle')}<ChevronDown size={13} className="chevron" />
    </button>
    <div className="sandbox-methods" id="sandbox-methods" data-testid="upload-methods" hidden={!open}>
    <section className="sandbox-method">
      <strong>{canPublish ? t('sandbox.methods.m1TitlePublish') : t('sandbox.methods.m1TitleSubmit')}</strong>
      <ol>
        <li>{t('sandbox.methods.m1Step1')}</li>
        <li>{t('sandbox.methods.m1Step2', { action })}</li>
        <li>{canPublish ? t('sandbox.methods.m1Step3Publish') : t('sandbox.methods.m1Step3Submit')}</li>
      </ol>
      <button type="button" className="top-btn" onClick={() => copyText(gptPrompt, onCopyToast,
        t('sandbox.methods.copyGptToast'), t('common.clipboardFailed'))}>
        <Copy size={13} /> {t('sandbox.methods.copyGptBtn')}
      </button>
    </section>
    <section className="sandbox-method">
      <strong>{t('sandbox.methods.m2Title')}</strong>
      <ol>
        <li>{t('sandbox.methods.m2Step1', { extra: mode === 'update' ? t('sandbox.methods.m2Step1Extra') : '' })}</li>
        <li>{t('sandbox.methods.m2Step2')}</li>
        <li>{t('sandbox.methods.m2Step3')}</li>
      </ol>
      <div className="sandbox-row">
        <button type="button" className="top-btn" onClick={() => copyText(codexPrompt, onCopyToast,
          t('sandbox.methods.copyCodexToast'), t('common.clipboardFailed'))}>
          <Copy size={13} /> {t('sandbox.methods.copyCodexBtn')}
        </button>
        <button type="button" className="top-btn" onClick={onOpenPromptTab}>{t('sandbox.methods.editPromptBtn')}</button>
      </div>
    </section>
    </div>
  </>;
}

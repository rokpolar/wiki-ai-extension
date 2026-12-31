import type { ReactNode } from 'react';
import { Copy } from 'lucide-react';
import { acceptedMountInterfaces } from '../../engine/domain/glb/rules';
import type { SandboxAssetCategory } from '../../engine/domain/glbValidator';
import { useI18n } from '../../i18n';
import { DimField, SandboxCard } from './SandboxCard';

export function ModelingPromptPanel({
  selector, category, prompt, name, onName, width, depth, height, onWidth, onDepth, onHeight,
  notes, onNotes, iface, onIface, copied, onCopy,
}: {
  selector: ReactNode;
  category: SandboxAssetCategory;
  prompt: string;
  name: string;
  onName: (value: string) => void;
  width: string;
  depth: string;
  height: string;
  onWidth: (value: string) => void;
  onDepth: (value: string) => void;
  onHeight: (value: string) => void;
  notes: string;
  onNotes: (value: string) => void;
  iface: string;
  onIface: (value: string) => void;
  copied: boolean;
  onCopy: () => void;
}) {
  const { t } = useI18n();
  return (
    <div className="sandbox-col sandbox-panel">
      <SandboxCard title={t('sandbox.prompt.inputsTitle')}>
      <div className="sandbox-row">
      {selector}
      <label className="field-group">{t('sandbox.prompt.productName')}
        <input className="text-input" aria-label={t('sandbox.prompt.productNameAria')} maxLength={160} value={name}
          onChange={(e) => onName(e.target.value)} />
      </label>
      </div>
      <div className="field-group">
        <span>{t('sandbox.prompt.dimsLabel')}</span>
        <div className="sandbox-dim-row">
          <DimField label={t('sandbox.dimWidth')} ariaLabel={t('sandbox.prompt.widthAria')} placeholder="W" value={width}
            onChange={onWidth} />
          <DimField label={t('sandbox.dimDepth')} ariaLabel={t('sandbox.prompt.depthAria')} placeholder="D" value={depth}
            onChange={onDepth} />
          <DimField label={t('sandbox.dimHeight')} ariaLabel={t('sandbox.prompt.heightAria')} placeholder="H" value={height}
            onChange={onHeight} />
        </div>
      </div>
      {category === 'psu' && (
        <label className="field-group">mountInterface
          <select aria-label="PSU mountInterface" value={iface} onChange={(e) => onIface(e.target.value)}>
            {acceptedMountInterfaces('psu').map((id) => <option key={id} value={id}>{id}</option>)}
          </select>
        </label>
      )}
      <label className="field-group">{t('sandbox.prompt.notes')}
        <textarea className="text-input" aria-label={t('sandbox.prompt.notesAria')} maxLength={2000} value={notes}
          onChange={(e) => onNotes(e.target.value)} />
      </label>
      </SandboxCard>
      <SandboxCard title={t('sandbox.prompt.editorAria')} aside={
        <button type="button" className={copied ? 'top-btn copied' : 'top-btn primary'} aria-pressed={copied} onClick={onCopy}>
          <Copy size={13} /> {copied ? t('common.copied') : t('sandbox.copyPrompt')}
        </button>}>
        <pre aria-label={t('sandbox.prompt.previewAria')}>{prompt}</pre>
        <textarea readOnly className="text-input sandbox-prompt-editor" aria-label={t('sandbox.prompt.editorAria')} value={prompt} />
      </SandboxCard>
    </div>
  );
}

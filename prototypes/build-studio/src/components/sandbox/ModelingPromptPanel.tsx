import type { ReactNode } from 'react';
import { Copy } from 'lucide-react';
import type { SandboxAssetCategory } from '../../engine/domain/glbValidator';
import { useI18n } from '../../i18n';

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
      {selector}
      <label className="field-group">{t('sandbox.prompt.productName')}
        <input className="text-input" aria-label={t('sandbox.prompt.productNameAria')} maxLength={160} value={name}
          onChange={(e) => onName(e.target.value)} />
      </label>
      <div className="field-group">
        <span>{t('sandbox.prompt.dimsLabel')}</span>
        <div className="sandbox-dim-row">
          <input className="text-input" aria-label={t('sandbox.prompt.widthAria')} placeholder="W" type="number" min={1} value={width}
            onChange={(e) => onWidth(e.target.value)} />
          <input className="text-input" aria-label={t('sandbox.prompt.depthAria')} placeholder="D" type="number" min={1} value={depth}
            onChange={(e) => onDepth(e.target.value)} />
          <input className="text-input" aria-label={t('sandbox.prompt.heightAria')} placeholder="H" type="number" min={1} value={height}
            onChange={(e) => onHeight(e.target.value)} />
        </div>
      </div>
      {category === 'psu' && (
        <label className="field-group">mountInterface
          <select aria-label="PSU mountInterface" value={iface} onChange={(e) => onIface(e.target.value)}>
            <option value="psu.sfx.v1">psu.sfx.v1</option>
            <option value="psu.atx.v1">psu.atx.v1</option>
            <option value="psu.flex_atx.v1">psu.flex_atx.v1</option>
          </select>
        </label>
      )}
      <label className="field-group">{t('sandbox.prompt.notes')}
        <textarea className="text-input" aria-label={t('sandbox.prompt.notesAria')} maxLength={2000} value={notes}
          onChange={(e) => onNotes(e.target.value)} />
      </label>
      <pre aria-label={t('sandbox.prompt.previewAria')}>{prompt}</pre>
      <textarea readOnly className="text-input sandbox-prompt-editor" aria-label={t('sandbox.prompt.editorAria')} value={prompt} />
      <button type="button" className={copied ? 'top-btn copied' : 'top-btn'} aria-pressed={copied} onClick={onCopy}>
        <Copy size={13} /> {copied ? t('common.copied') : t('sandbox.copyPrompt')}
      </button>
    </div>
  );
}

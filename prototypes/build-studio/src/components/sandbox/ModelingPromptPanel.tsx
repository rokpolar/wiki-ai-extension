import type { ReactNode } from 'react';
import { Copy } from 'lucide-react';
import type { SandboxAssetCategory } from '../../engine/domain/glbValidator';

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
  return (
    <div className="sandbox-col sandbox-panel">
      {selector}
      <label className="field-group">제품명 (선택)
        <input className="text-input" aria-label="제품명" maxLength={160} value={name}
          onChange={(e) => onName(e.target.value)} />
      </label>
      <div className="field-group">
        <span>치수 W × D × H (mm, 선택)</span>
        <div className="sandbox-dim-row">
          <input className="text-input" aria-label="프롬프트 폭 mm" placeholder="W" type="number" min={1} value={width}
            onChange={(e) => onWidth(e.target.value)} />
          <input className="text-input" aria-label="프롬프트 깊이 mm" placeholder="D" type="number" min={1} value={depth}
            onChange={(e) => onDepth(e.target.value)} />
          <input className="text-input" aria-label="프롬프트 높이 mm" placeholder="H" type="number" min={1} value={height}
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
      <label className="field-group">메모 (선택)
        <textarea className="text-input" aria-label="모델링 메모" maxLength={2000} value={notes}
          onChange={(e) => onNotes(e.target.value)} />
      </label>
      <pre aria-label="표준 모델링 프롬프트 미리보기">{prompt}</pre>
      <textarea readOnly className="text-input sandbox-prompt-editor" aria-label="표준 모델링 프롬프트" value={prompt} />
      <button type="button" className={copied ? 'top-btn copied' : 'top-btn'} aria-pressed={copied} onClick={onCopy}>
        <Copy size={13} /> {copied ? '복사됨' : '프롬프트 복사'}
      </button>
    </div>
  );
}

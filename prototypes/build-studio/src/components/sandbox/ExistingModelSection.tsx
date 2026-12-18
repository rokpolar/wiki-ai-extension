import { Box, Download } from 'lucide-react';
import type { WikiPageVerification, WikiSearchItem } from '../../api/studioApi';
import { assetUrl } from '../../engine/core/assetUrl';
import { isSafeHttpUrl } from '../../utils/studioConfig';

export function ExistingModelPicker({ items, onPick }: { items: WikiSearchItem[]; onPick: (title: string) => void }) {
  if (!items.length) return <span className="sandbox-submeta">이 카테고리에 등록된 3D 모델이 없습니다. 위키 검색으로 찾아 주세요.</span>;
  return <div className="field-group" data-testid="existing-model-picker">
    <span>3D 모델이 등록된 제품 빠른 선택</span>
    <div className="sandbox-suggestions">
      {items.slice(0, 24).map(item => <button type="button" className="top-btn" key={item.wikiTitle + item.matchedId}
        onClick={() => onPick(item.wikiTitle)}>{item.wikiTitle}</button>)}
    </div>
  </div>;
}

export function safeAsset(url?: string | null): string | null {
  if (!url) return null;
  try {
    return assetUrl(url);
  } catch {
    return null;
  }
}

export function ExistingModelCard({ page, dims }: { page: WikiPageVerification; dims: string[] }) {
  const glb = safeAsset(page.existingGlbUrl);
  const preview = safeAsset(page.existingPreviewUrl);
  const size = dims.filter(Boolean).length ? `${dims.map(v => v || '?').join(' × ')} mm (W×H×D)` : '치수 정보 없음';
  return <div className="sandbox-existing-model" data-testid="existing-model">
    {preview ? <img src={preview} alt={`${page.wikiTitle} 현재 3D 모델 프리뷰`} loading="lazy" />
      : <div className="sandbox-existing-placeholder"><Box size={22} /></div>}
    <div>
      <strong>현재 등록된 3D 모델</strong>
      <span>{size}</span>
      {glb && <a className="top-btn" href={glb} download target="_blank" rel="noopener noreferrer">
        <Download size={13} /> 현재 .glb 다운로드
      </a>}
      <span className="sandbox-submeta">Codex 수정 작업에 현재 .glb를 함께 첨부하면 원점·소켓을 유지한 채 개선할 수 있습니다.</span>
    </div>
  </div>;
}

export function WikiLink({ url, title }: { url?: string | null; title: string }) {
  return isSafeHttpUrl(url)
    ? <a href={url} target="_blank" rel="noopener noreferrer">{title} ↗</a>
    : <span>{title}</span>;
}

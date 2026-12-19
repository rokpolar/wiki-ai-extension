import { Box, Download } from 'lucide-react';
import type { WikiPageVerification, WikiSearchItem } from '../../api/studioApi';
import { assetUrl } from '../../engine/core/assetUrl';
import { isSafeHttpUrl } from '../../utils/studioConfig';
import { useI18n } from '../../i18n';

export function ExistingModelPicker({ items, onPick }: { items: WikiSearchItem[]; onPick: (title: string) => void }) {
  const { t } = useI18n();
  if (!items.length) return <span className="sandbox-submeta">{t('sandbox.existing.none')}</span>;
  return <div className="field-group" data-testid="existing-model-picker">
    <span>{t('sandbox.existing.quickPick')}</span>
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
  const { t } = useI18n();
  const glb = safeAsset(page.existingGlbUrl);
  const preview = safeAsset(page.existingPreviewUrl);
  const size = dims.filter(Boolean).length ? `${dims.map(v => v || '?').join(' × ')} mm (W×H×D)` : t('sandbox.existing.noDims');
  return <div className="sandbox-existing-model" data-testid="existing-model">
    {preview ? <img src={preview} alt={t('sandbox.existing.previewAlt', { title: page.wikiTitle })} loading="lazy" />
      : <div className="sandbox-existing-placeholder"><Box size={22} /></div>}
    <div>
      <strong>{t('sandbox.existing.currentTitle')}</strong>
      <span>{size}</span>
      {glb && <a className="top-btn" href={glb} download target="_blank" rel="noopener noreferrer">
        <Download size={13} /> {t('sandbox.existing.downloadGlb')}
      </a>}
      <span className="sandbox-submeta">{t('sandbox.existing.codexHint')}</span>
    </div>
  </div>;
}

export function WikiLink({ url, title }: { url?: string | null; title: string }) {
  return isSafeHttpUrl(url)
    ? <a href={url} target="_blank" rel="noopener noreferrer">{title} ↗</a>
    : <span>{title}</span>;
}

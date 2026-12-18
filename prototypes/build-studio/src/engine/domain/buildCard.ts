import { assertSnapshotVisible } from '../rendering/snapshotPostProcess';
import { CASE_FINISHES } from './presets';
import { getCaseFinishes } from './caseRegistry';
import { CATEGORY_LABELS, getCatalogItem } from './hardwareCatalog';
import type {
  BuildSelection,
  CaseFinishId,
  CaseId,
  CompatibilityNotice,
  PartCategory,
  SnapshotAspect,
  SnapshotOptions,
  SnapshotResolution,
  SpineSlotMode,
} from './types';

export function resolveSnapshotDimensions(
  resolution: SnapshotResolution,
  aspect: SnapshotAspect
): { width: number; height: number } {
  const longEdge = resolution === '4k' ? 3840 : resolution === 'qhd' ? 2560 : 1920;
  if (aspect === '1:1') {
    const side = resolution === '4k' ? 2160 : resolution === 'qhd' ? 1440 : 1080;
    return { width: side, height: side };
  }
  if (aspect === '4:3') {
    return { width: longEdge, height: Math.round((longEdge * 3) / 4) };
  }
  return { width: longEdge, height: Math.round((longEdge * 9) / 16) };
}

/** Truncates `text` with '…' so it fits `maxWidth` using the context's current font */
function fitText(ctx: CanvasRenderingContext2D, text: string, maxWidth: number): string {
  if (ctx.measureText(text).width <= maxWidth) return text;
  let lo = 0;
  let hi = text.length;
  while (lo < hi) {
    const mid = Math.ceil((lo + hi) / 2);
    if (ctx.measureText(`${text.slice(0, mid).trimEnd()}…`).width <= maxWidth) lo = mid;
    else hi = mid - 1;
  }
  return lo <= 0 ? '…' : `${text.slice(0, lo).trimEnd()}…`;
}

function canvasToBlob(canvas: HTMLCanvasElement, type = 'image/png'): Promise<Blob> {
  return new Promise((resolve, reject) => {
    canvas.toBlob((blob) => {
      if (blob) resolve(blob);
      else reject(new Error('Failed to encode snapshot PNG'));
    }, type);
  });
}

function releaseCanvas(canvas: HTMLCanvasElement): void {
  canvas.width = 0;
  canvas.height = 0;
}

/**
 * Composes an SFFWiki Build Card PNG (or exports the raw snapshot PNG)
 * and releases all intermediate 2D canvases immediately after blob encoding.
 */
export async function exportSnapshotBlob(
  renderCanvas: HTMLCanvasElement,
  options: SnapshotOptions,
  context: {
    caseId?: CaseId;
    caseName: string;
    caseFinish: CaseFinishId;
    selection: BuildSelection;
    notices: CompatibilityNotice[];
    /** Shown as a Spine badge/title suffix when provided (FormD T1) */
    spineSlotMode?: SpineSlotMode;
    /** Replaces the default sffwiki.org watermark when provided */
    shareUrl?: string;
  }
): Promise<Blob> {
  try {
    assertSnapshotVisible(renderCanvas);
    if (!options.includeBuildCard) {
      return await canvasToBlob(renderCanvas);
    }

    if (document.fonts?.ready) {
      await document.fonts.ready;
    }

    const scale = renderCanvas.width / 1920;
    const footerH = Math.round(210 * scale);
    const cardW = renderCanvas.width;
    const cardH = renderCanvas.height + footerH;

    const card = document.createElement('canvas');
    card.width = cardW;
    card.height = cardH;
    const ctx = card.getContext('2d');
    if (!ctx) {
      throw new Error('Could not acquire 2D context for Build Card');
    }

    try {
      // Background
      ctx.fillStyle = '#11151d';
      ctx.fillRect(0, 0, cardW, cardH);

      // Draw 3D snapshot render
      ctx.drawImage(renderCanvas, 0, 0, renderCanvas.width, renderCanvas.height);

      // Subtle top-left SFFWiki Studio badge
      const pad = Math.round(28 * scale);
      ctx.fillStyle = 'rgba(15, 19, 27, 0.78)';
      ctx.beginPath();
      ctx.roundRect(pad, pad, Math.round(310 * scale), Math.round(46 * scale), Math.round(10 * scale));
      ctx.fill();

      ctx.fillStyle = '#f1f5f9';
      ctx.font = `700 ${Math.round(18 * scale)}px -apple-system, BlinkMacSystemFont, sans-serif`;
      ctx.fillText('SFFWiki BUILD STUDIO', pad + Math.round(16 * scale), pad + Math.round(30 * scale));

      // Case + Spine badge (right of the studio badge)
      const spineText =
        context.spineSlotMode !== undefined ? ` · Spine ${context.spineSlotMode.toFixed(2).replace(/0$/, '')}` : '';
      const badgeFont = `600 ${Math.round(16 * scale)}px -apple-system, BlinkMacSystemFont, sans-serif`;
      ctx.font = badgeFont;
      const caseBadgeText = fitText(ctx, `${context.caseName}${spineText}`, Math.round(360 * scale));
      const caseBadgeW = Math.round(ctx.measureText(caseBadgeText).width + 32 * scale);
      const caseBadgeX = pad + Math.round(310 * scale) + Math.round(10 * scale);
      ctx.fillStyle = 'rgba(56, 189, 248, 0.2)';
      ctx.beginPath();
      ctx.roundRect(caseBadgeX, pad, caseBadgeW, Math.round(46 * scale), Math.round(10 * scale));
      ctx.fill();
      ctx.fillStyle = '#bae6fd';
      ctx.fillText(caseBadgeText, caseBadgeX + Math.round(16 * scale), pad + Math.round(30 * scale));

      // Footer bar
      const footerY = renderCanvas.height;
      ctx.fillStyle = '#141923';
      ctx.fillRect(0, footerY, cardW, footerH);

      ctx.strokeStyle = 'rgba(255,255,255,0.08)';
      ctx.lineWidth = Math.max(1, Math.round(2 * scale));
      ctx.beginPath();
      ctx.moveTo(0, footerY);
      ctx.lineTo(cardW, footerY);
      ctx.stroke();

      // Case title + finish
      const finishLabel =
        (context.caseId
          ? getCaseFinishes(context.caseId).find((f) => f.id === context.caseFinish)?.label
          : undefined) ??
        CASE_FINISHES[context.caseFinish]?.label ??
        context.caseFinish;
      ctx.fillStyle = '#ffffff';
      ctx.font = `700 ${Math.round(26 * scale)}px -apple-system, BlinkMacSystemFont, sans-serif`;
      ctx.fillText(
        fitText(ctx, `${context.caseName}${spineText} · ${finishLabel}`, cardW * 0.58 - pad),
        pad,
        footerY + Math.round(44 * scale)
      );

      // Parts grid (4 columns x 2 rows to fit Case + Mobo + RAM + GPU + PSU + Cooler + Fans)
      const categories: PartCategory[] = ['mobo', 'ram', 'gpu', 'psu', 'cooler', 'fan_top', 'fan_rear'];
      const cols = 4;
      const colW = (cardW - pad * 2) / cols;
      const startY = footerY + Math.round(82 * scale);

      categories.forEach((cat, idx) => {
        const col = idx % cols;
        const row = Math.floor(idx / cols);
        const x = pad + col * colW;
        const y = startY + row * Math.round(54 * scale);

        const item = getCatalogItem(context.selection[cat]);
        ctx.fillStyle = '#8b99b0';
        ctx.font = `600 ${Math.round(13 * scale)}px -apple-system, BlinkMacSystemFont, sans-serif`;
        ctx.fillText(CATEGORY_LABELS[cat], x, y);

        ctx.fillStyle = item ? '#edf2f7' : '#566275';
        ctx.font = `500 ${Math.round(15 * scale)}px -apple-system, BlinkMacSystemFont, sans-serif`;
        const label = item ? item.name.replace(' ★', '') : '미장착';
        ctx.fillText(
          fitText(ctx, label, colW - Math.round(18 * scale)),
          x,
          y + Math.round(22 * scale)
        );
      });

      // Right-aligned compatibility summary / watermark
      const warnCount = context.notices.filter((n) => n.level === 'warn').length;
      ctx.textAlign = 'right';
      ctx.fillStyle = warnCount > 0 ? '#fbbf24' : '#4ade80';
      ctx.font = `600 ${Math.round(15 * scale)}px -apple-system, BlinkMacSystemFont, sans-serif`;
      ctx.fillText(
        warnCount > 0 ? `⚠ 스펙 참고 경고 ${warnCount}건` : '✓ 위키 스펙 기준 호환 양호',
        cardW - pad,
        footerY + Math.round(40 * scale)
      );

      ctx.fillStyle = '#64748b';
      ctx.font = `500 ${Math.round(13 * scale)}px -apple-system, BlinkMacSystemFont, sans-serif`;
      ctx.fillText(
        context.shareUrl
          ? fitText(ctx, context.shareUrl, cardW * 0.5)
          : '시각적 참고용 프리뷰 · sffwiki.org',
        cardW - pad,
        footerY + footerH - Math.round(18 * scale)
      );

      assertSnapshotVisible(card);
      return await canvasToBlob(card);
    } finally {
      releaseCanvas(card);
    }
  } finally {
    releaseCanvas(renderCanvas);
  }
}

export function triggerBlobDownload(blob: Blob, filename: string): void {
  const url = URL.createObjectURL(blob);
  const link = document.createElement('a');
  link.href = url;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

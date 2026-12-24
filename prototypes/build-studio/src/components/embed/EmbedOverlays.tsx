import { ExternalLink, Pause, Play, RotateCcw, Box } from 'lucide-react';
import type { AssetLookupResponse } from '../../api/studioApi';
import type { CaseFinishSpec } from '../../engine/domain/types';
import { useI18n } from '../../i18n';

/** Top-left minimal metadata HUD. */
export function EmbedInfoHud({ asset, isLight, sizeText, dimsText }: {
  asset: AssetLookupResponse; isLight: boolean; sizeText: string | null; dimsText: string | null;
}) {
  return (
    <div
      style={{
        position: 'absolute',
        top: 12,
        left: 12,
        zIndex: 10,
        pointerEvents: 'none',
        display: 'flex',
        flexDirection: 'column',
        gap: 3,
        padding: '7px 11px',
        borderRadius: 10,
        background: isLight ? 'rgba(255,255,255,0.78)' : 'rgba(15,19,26,0.72)',
        backdropFilter: 'blur(10px)',
        border: isLight
          ? '1px solid rgba(15,23,42,0.1)'
          : '1px solid rgba(255,255,255,0.1)',
        maxWidth: 'calc(100% - 110px)',
      }}
    >
      <div style={{ display: 'flex', alignItems: 'center', gap: 6, flexWrap: 'wrap' }}>
        <span
          style={{
            fontSize: 10,
            fontWeight: 700,
            letterSpacing: '0.06em',
            textTransform: 'uppercase',
            padding: '1px 5px',
            borderRadius: 4,
            background: isLight ? 'rgba(37,99,235,0.12)' : 'rgba(96,165,250,0.18)',
            color: isLight ? '#1d4ed8' : '#93c5fd',
          }}
        >
          3D VIEW
        </span>
        {asset.brand && (
          <span style={{ fontSize: 11, opacity: 0.72, fontWeight: 500 }}>{asset.brand}</span>
        )}
        {sizeText && (
          <span style={{ fontSize: 10, opacity: 0.52 }}>/ {sizeText}</span>
        )}
      </div>
      <div
        style={{
          fontSize: 13,
          fontWeight: 650,
          lineHeight: 1.25,
          whiteSpace: 'nowrap',
          overflow: 'hidden',
          textOverflow: 'ellipsis',
        }}
      >
        {asset.wikiTitle || asset.name}
      </div>
      {dimsText && (
        <div style={{ fontSize: 11, opacity: 0.68, fontVariantNumeric: 'tabular-nums' }}>
          {dimsText}
        </div>
      )}
    </div>
  );
}

/** Top-right lightweight camera controls. */
export function EmbedCameraControls({ isLight, autoRotate, onToggleRotate, onResetCamera }: {
  isLight: boolean; autoRotate: boolean; onToggleRotate: () => void; onResetCamera: () => void;
}) {
  const { t } = useI18n();
  return (
    <div
      style={{
        position: 'absolute',
        top: 12,
        right: 12,
        zIndex: 10,
        display: 'flex',
        gap: 6,
      }}
    >
      <button
        type="button"
        onClick={onToggleRotate}
        title={autoRotate ? t('embed.pauseRotate') : t('embed.playRotate')}
        style={{
          width: 32,
          height: 32,
          borderRadius: 8,
          border: isLight
            ? '1px solid rgba(15,23,42,0.12)'
            : '1px solid rgba(255,255,255,0.14)',
          background: isLight ? 'rgba(255,255,255,0.82)' : 'rgba(15,19,26,0.74)',
          color: 'inherit',
          display: 'inline-flex',
          alignItems: 'center',
          justifyContent: 'center',
          cursor: 'pointer',
          backdropFilter: 'blur(8px)',
        }}
      >
        {autoRotate ? <Pause size={14} /> : <Play size={14} />}
      </button>
      <button
        type="button"
        onClick={onResetCamera}
        title={t('embed.resetCamera')}
        style={{
          width: 32,
          height: 32,
          borderRadius: 8,
          border: isLight
            ? '1px solid rgba(15,23,42,0.12)'
            : '1px solid rgba(255,255,255,0.14)',
          background: isLight ? 'rgba(255,255,255,0.82)' : 'rgba(15,19,26,0.74)',
          color: 'inherit',
          display: 'inline-flex',
          alignItems: 'center',
          justifyContent: 'center',
          cursor: 'pointer',
          backdropFilter: 'blur(8px)',
        }}
      >
        <RotateCcw size={14} />
      </button>
    </div>
  );
}

/** Bottom-left official case finish switcher. */
export function EmbedFinishSwitcher({ finishes, selectedFinishId, isLight, onSelect }: {
  finishes: CaseFinishSpec[]; selectedFinishId: string | null; isLight: boolean; onSelect: (finish: CaseFinishSpec) => void;
}) {
  return (
    <div
      style={{
        position: 'absolute',
        bottom: 12,
        left: 12,
        zIndex: 10,
        display: 'flex',
        alignItems: 'center',
        gap: 6,
        padding: '6px 9px',
        borderRadius: 10,
        background: isLight ? 'rgba(255,255,255,0.82)' : 'rgba(15,19,26,0.76)',
        backdropFilter: 'blur(10px)',
        border: isLight
          ? '1px solid rgba(15,23,42,0.1)'
          : '1px solid rgba(255,255,255,0.12)',
      }}
    >
      {finishes.map((f) => {
        const active = selectedFinishId === f.id;
        return (
          <button
            key={f.id}
            type="button"
            onClick={() => onSelect(f)}
            title={f.label}
            style={{
              width: 20,
              height: 20,
              borderRadius: '50%',
              padding: 0,
              cursor: 'pointer',
              border: active
                ? `2px solid ${isLight ? '#2563eb' : '#60a5fa'}`
                : '1px solid rgba(148,163,184,0.45)',
              background: f.isTwoTone
                ? `linear-gradient(135deg, ${f.swatchHex} 50%, ${f.secondaryHex} 50%)`
                : f.swatchHex,
              boxShadow: active ? '0 0 0 2px rgba(96,165,250,0.35)' : 'none',
            }}
          />
        );
      })}
    </div>
  );
}

/** Bottom-right Build Studio deep-link CTA. */
export function EmbedStudioLink({ href, isLight }: { href: string; isLight: boolean }) {
  const { t } = useI18n();
  return (
    <a
      href={href}
      target="_blank"
      rel="noopener noreferrer"
      style={{
        position: 'absolute',
        bottom: 12,
        right: 12,
        zIndex: 10,
        display: 'inline-flex',
        alignItems: 'center',
        gap: 6,
        padding: '7px 12px',
        borderRadius: 9,
        fontSize: 12,
        fontWeight: 600,
        textDecoration: 'none',
        background: isLight ? '#111827' : 'rgba(37, 99, 235, 0.92)',
        color: '#ffffff',
        boxShadow: '0 4px 14px rgba(0,0,0,0.28)',
      }}
    >
      <span>{t('embed.openStudio')}</span>
      <ExternalLink size={13} />
    </a>
  );
}

/** Data-saver / mobile >2.5MB click-to-load gate. */
export function EmbedLoadGate({ reason, previewUrl, isLight, sizeText, onApprove }: {
  reason: 'save-data' | 'mobile-large' | null; previewUrl: string | null; isLight: boolean;
  sizeText: string | null; onApprove: () => void;
}) {
  const { t } = useI18n();
  return (
    <div
      style={{
        position: 'absolute',
        inset: 0,
        zIndex: 20,
        display: 'flex',
        flexDirection: 'column',
        alignItems: 'center',
        justifyContent: 'center',
        gap: 12,
        padding: 20,
        textAlign: 'center',
        background: previewUrl
          ? `linear-gradient(rgba(15,19,26,0.58), rgba(15,19,26,0.72)), url(${JSON.stringify(previewUrl)}) center/contain no-repeat`
          : isLight
            ? 'rgba(238,241,246,0.92)'
            : 'rgba(15,19,26,0.88)',
      }}
    >
      <Box size={28} style={{ opacity: 0.85 }} />
      <div style={{ fontSize: 13, fontWeight: 600 }}>
        {reason === 'save-data'
          ? t('embed.saveDataGate')
          : t('embed.mobileLargeGate')}
      </div>
      <button
        type="button"
        onClick={onApprove}
        style={{
          padding: '9px 18px',
          borderRadius: 999,
          border: 'none',
          background: '#2563eb',
          color: '#ffffff',
          fontSize: 13,
          fontWeight: 650,
          cursor: 'pointer',
          boxShadow: '0 6px 18px rgba(37,99,235,0.35)',
        }}
      >
        {t('embed.viewModel')}{sizeText ? ` (${sizeText})` : ''}
      </button>
    </div>
  );
}

/** Loading progress overlay (with static WebP preview fallback when available). */
export function EmbedLoadingOverlay({ previewUrl, isLight, loadProgress }: {
  previewUrl: string | null; isLight: boolean; loadProgress: number;
}) {
  const { t } = useI18n();
  return (
    <div
      aria-busy="true"
      style={{
        position: 'absolute',
        inset: 0,
        zIndex: 15,
        display: 'flex',
        flexDirection: 'column',
        alignItems: 'center',
        justifyContent: 'center',
        gap: 10,
        pointerEvents: 'none',
        background: previewUrl
          ? `linear-gradient(rgba(15,19,26,0.35), rgba(15,19,26,0.5)), url(${JSON.stringify(previewUrl)}) center/contain no-repeat`
          : 'transparent',
      }}
    >
      <div
        style={{
          width: 140,
          height: 4,
          borderRadius: 999,
          background: isLight ? 'rgba(15,23,42,0.14)' : 'rgba(255,255,255,0.14)',
          overflow: 'hidden',
        }}
      >
        <div
          style={{
            width: `${Math.max(8, Math.round(loadProgress * 100))}%`,
            height: '100%',
            background: '#3b82f6',
            transition: 'width 120ms ease-out',
          }}
        />
      </div>
      <span style={{ fontSize: 11, opacity: 0.75 }}>
        {t('embed.loadingProgress', { pct: Math.round(loadProgress * 100) })}
      </span>
    </div>
  );
}

/** Error / not-found state. */
export function EmbedErrorState({ message }: { message: string }) {
  return (
    <div
      role="alert"
      style={{
        position: 'absolute',
        inset: 0,
        zIndex: 25,
        display: 'flex',
        flexDirection: 'column',
        alignItems: 'center',
        justifyContent: 'center',
        gap: 8,
        padding: 20,
        textAlign: 'center',
        fontSize: 13,
        opacity: 0.85,
      }}
    >
      <Box size={24} style={{ opacity: 0.6 }} />
      <div>{message}</div>
    </div>
  );
}

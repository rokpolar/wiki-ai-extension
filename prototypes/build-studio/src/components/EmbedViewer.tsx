import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { ExternalLink, Pause, Play, RotateCcw, Box } from 'lucide-react';
import { lookupAssetByPage, type AssetLookupResponse } from '../api/studioApi';
import { assetUrl } from '../engine/assetUrl';
import { EmbedEngine, type EmbedTheme } from '../engine/EmbedEngine';
import type { CaseFinishSpec } from '../engine/types';

const MOBILE_SIZE_GUARD_BYTES = 2.5 * 1024 * 1024; // 2.5 MB

function formatBytes(bytes?: number | null): string | null {
  if (!bytes || bytes <= 0) return null;
  if (bytes < 1024 * 1024) return `${Math.round(bytes / 1024)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function formatDimensions(dims?: number[] | null): string | null {
  if (!dims || dims.length < 3) return null;
  const [a, b, c] = dims.map((v) => Math.round(v));
  if (!a && !b && !c) return null;
  return `${a} × ${b} × ${c} mm`;
}

function isDataSaverOrLargeMobile(fileSizeBytes?: number | null): {
  gated: boolean;
  reason: 'save-data' | 'mobile-large' | null;
} {
  const nav = navigator as Navigator & {
    connection?: { saveData?: boolean; effectiveType?: string };
  };
  if (nav.connection?.saveData) {
    return { gated: true, reason: 'save-data' };
  }
  const isMobile =
    window.matchMedia?.('(max-width: 768px)').matches ||
    window.matchMedia?.('(pointer: coarse)').matches;
  if (isMobile && fileSizeBytes && fileSizeBytes > MOBILE_SIZE_GUARD_BYTES) {
    return { gated: true, reason: 'mobile-large' };
  }
  return { gated: false, reason: null };
}

function getReferrerOrigin(): string | undefined {
  try {
    return new URL(document.referrer).origin;
  } catch {
    return undefined;
  }
}

export function isAllowedParentOrigin(
  origin: string,
  referrerOrigin?: string,
  viewerOrigin = window.location.origin
): boolean {
  try {
    const { protocol, hostname, origin: canonicalOrigin } = new URL(origin);
    if (origin !== canonicalOrigin || (protocol !== 'https:' && protocol !== 'http:')) return false;
    return origin === viewerOrigin ||
      origin === referrerOrigin ||
      hostname === 'sffwiki.org' ||
      hostname.endsWith('.sffwiki.org') ||
      hostname === 'localhost' ||
      hostname === '127.0.0.1';
  } catch {
    return false;
  }
}

function getPreviewUrl(path?: string | null): string | null {
  if (!path) return null;
  try {
    return assetUrl(path);
  } catch {
    return null;
  }
}

export default function EmbedViewer() {
  const params = useMemo(() => new URLSearchParams(window.location.search), []);
  const embedKind = params.get('embed'); // 'part' | 'case'
  // `?embed=part&part=<SKU ID>` (backend embedUrl) must resolve that exact colour SKU, so an explicit
  // part id wins over a title; other embeds keep title → case → part precedence.
  const partParam = params.get('part')?.trim() || '';
  const queryKey =
    (embedKind === 'part' && partParam) ||
    params.get('title')?.trim() ||
    params.get('case')?.trim() ||
    partParam ||
    '';
  const finishParam = params.get('finish')?.trim() || null;
  const initialAutoRotate = params.get('autorotate') !== '0';
  const [theme, setTheme] = useState<EmbedTheme>(() => params.get('theme') === 'light' ? 'light' : 'dark');
  const forceLoadParam = params.get('autoload') === '1';

  const rootRef = useRef<HTMLDivElement | null>(null);
  const canvasHostRef = useRef<HTMLDivElement | null>(null);
  const engineRef = useRef<EmbedEngine | null>(null);

  const [asset, setAsset] = useState<AssetLookupResponse | null>(null);
  const [lookupError, setLookupError] = useState<string | null>(null);
  const [inViewport, setInViewport] = useState<boolean>(true);
  const [parentVisible, setParentVisible] = useState<boolean>(true);
  const [docVisible, setDocVisible] = useState<boolean>(!document.hidden);
  const [userApprovedLoad, setUserApprovedLoad] = useState<boolean>(forceLoadParam);
  const [loadProgress, setLoadProgress] = useState<number>(0);
  const [modelReady, setModelReady] = useState<boolean>(false);
  const [modelError, setModelError] = useState<string | null>(null);
  const [autoRotate, setAutoRotate] = useState<boolean>(initialAutoRotate);
  const [selectedFinishId, setSelectedFinishId] = useState<string | null>(finishParam);

  // 1. Fetch asset metadata by wikiTitle / caseId / partId
  useEffect(() => {
    if (!queryKey) {
      setLookupError('표시할 3D 모델 식별자(title 또는 case)가 지정되지 않았습니다.');
      return;
    }
    const ctrl = new AbortController();
    setLookupError(null);
    lookupAssetByPage(queryKey, ctrl.signal)
      .then((res) => {
        if (!res.found || !res.glbUrl) {
          setLookupError(`'${queryKey}'에 연결된 3D 모델이 아직 등록되지 않았습니다.`);
          return;
        }
        setAsset(res);
        if (res.kind === 'case' && res.finishes && res.finishes.length > 0) {
          const valid = res.finishes.find((f) => f.id === finishParam);
          setSelectedFinishId(valid ? valid.id : res.finishes[0].id);
        }
      })
      .catch((err) => {
        if (ctrl.signal.aborted) return;
        setLookupError(err instanceof Error ? err.message : '3D 모델 정보를 불러오지 못했습니다.');
      });
    return () => ctrl.abort();
  }, [queryKey, finishParam]);

  // 2. Track IntersectionObserver + document.visibilitychange + parent iframe postMessage
  useEffect(() => {
    const el = rootRef.current;
    if (!el || typeof IntersectionObserver === 'undefined') return;
    const obs = new IntersectionObserver(
      (entries) => {
        const entry = entries[0];
        if (entry) setInViewport(entry.isIntersecting);
      },
      { threshold: 0.05 }
    );
    obs.observe(el);
    return () => obs.disconnect();
  }, []);

  useLayoutEffect(() => {
    const referrerOrigin = getReferrerOrigin();
    const onVis = () => setDocVisible(!document.hidden);
    document.addEventListener('visibilitychange', onVis);

    const onMessage = (evt: MessageEvent) => {
      if (window.parent === window || evt.source !== window.parent ||
          !isAllowedParentOrigin(evt.origin, referrerOrigin)) return;
      const data = evt.data as { type?: string; visible?: boolean; theme?: EmbedTheme } | null;
      if (data && data.type === 'sff-embed-visibility' && typeof data.visible === 'boolean') {
        setParentVisible(data.visible);
      } else if (data?.type === 'sff-embed-theme' && (data.theme === 'light' || data.theme === 'dark')) {
        setTheme(data.theme);
      }
    };
    window.addEventListener('message', onMessage);
    // The lazy-loaded viewer may subscribe after the iframe load event.
    if (window.parent !== window) {
      window.parent.postMessage({ type: 'sff-embed-visibility-ready' }, referrerOrigin ?? '*');
    }
    return () => {
      document.removeEventListener('visibilitychange', onVis);
      window.removeEventListener('message', onMessage);
    };
  }, []);

  const guard = useMemo(
    () => isDataSaverOrLargeMobile(asset?.fileSizeBytes),
    [asset?.fileSizeBytes]
  );
  const [hasStartedLoad, setHasStartedLoad] = useState(false);
  const shouldLoadModel = hasStartedLoad || Boolean(
    asset?.found &&
      asset.glbUrl &&
      (inViewport || userApprovedLoad) &&
      (!guard.gated || userApprovedLoad)
  );

  const active = inViewport && parentVisible && docVisible;
  const previewUrl = getPreviewUrl(asset?.previewUrl);

  // Once loaded, keep the engine mounted and pause it when visibility changes.
  useEffect(() => {
    if (!shouldLoadModel || !asset?.glbUrl || !canvasHostRef.current) return;
    setHasStartedLoad(true);
    let cancelled = false;
    setModelError(null);
    setModelReady(false);
    setLoadProgress(0.05);

    let engine: EmbedEngine;
    try {
      engine = new EmbedEngine(
        canvasHostRef.current,
        { theme, autoRotate, paused: !active },
        {
          onProgress: (r) => {
            if (!cancelled) setLoadProgress(r);
          },
          onAutoRotateChange: (enabled) => {
            if (!cancelled) setAutoRotate(enabled);
          },
        }
      );
    } catch (err) {
      setModelError(
        err instanceof Error ? `WebGL 초기화 실패: ${err.message}` : 'WebGL을 사용할 수 없습니다.'
      );
      return;
    }

    engineRef.current = engine;
    const resolvedKind: 'case' | 'part' =
      asset.kind === 'case' || embedKind === 'case' ? 'case' : 'part';

    engine
      .loadAsset({
        kind: resolvedKind,
        id: asset.id || queryKey,
        glbUrl: asset.glbUrl,
        radiatorGlbUrl: asset.radiatorGlbUrl,
        finishes: asset.finishes,
        fixedParts: asset.fixedParts,
        initialFinishId: selectedFinishId,
      })
      .then(() => {
        if (!cancelled) setModelReady(true);
      })
      .catch((err) => {
        if (!cancelled) {
          setModelError(
            err instanceof Error ? err.message : '3D 모델을 불러오는 중 오류가 발생했습니다.'
          );
        }
      });

    return () => {
      cancelled = true;
      engine.dispose();
      engineRef.current = null;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [shouldLoadModel, asset?.glbUrl, asset?.radiatorGlbUrl]);

  useEffect(() => {
    engineRef.current?.setTheme(theme);
  }, [theme]);

  // 4. Pause GPU render loop (0% GPU) whenever offscreen or hidden
  useEffect(() => {
    engineRef.current?.setPaused(!active);
  }, [active]);

  const handleFinishSelect = (finish: CaseFinishSpec) => {
    setSelectedFinishId(finish.id);
    engineRef.current?.applyCaseFinish(finish);
  };

  const handleToggleRotate = () => {
    const next = !autoRotate;
    setAutoRotate(next);
    engineRef.current?.setAutoRotate(next);
  };

  const handleResetCamera = () => {
    engineRef.current?.resetCamera();
  };

  const isLight = theme === 'light';
  const dimsText = formatDimensions(asset?.dimensionsMm);
  const sizeText = formatBytes(asset?.fileSizeBytes);
  const studioHref = asset?.studioUrl
    ? asset.studioUrl
    : asset?.kind === 'case' && asset.id
      ? `/build-studio/?case=${encodeURIComponent(asset.id)}`
      : '/build-studio/';

  return (
    <div
      ref={rootRef}
      style={{
        position: 'relative',
        width: '100vw',
        height: '100vh',
        overflow: 'hidden',
        background: isLight ? '#eef1f6' : '#0f131a',
        color: isLight ? '#141923' : '#e8edf5',
        fontFamily:
          "-apple-system, BlinkMacSystemFont, 'Pretendard', 'Segoe UI', Roboto, sans-serif",
        userSelect: 'none',
      }}
    >
      {/* 3D Canvas Host */}
      <div
        ref={canvasHostRef}
        style={{ position: 'absolute', inset: 0, width: '100%', height: '100%' }}
      />

      {/* Top-left minimal metadata HUD */}
      {asset?.found && (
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
              <span style={{ fontSize: 10, opacity: 0.52 }}>· {sizeText}</span>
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
      )}

      {/* Top-right lightweight camera controls */}
      {modelReady && (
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
            onClick={handleToggleRotate}
            title={autoRotate ? '자동 회전 일시정지' : '자동 회전 재생'}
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
            onClick={handleResetCamera}
            title="시점 초기화"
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
      )}

      {/* Bottom-left official case finish switcher */}
      {modelReady && asset?.kind === 'case' && asset.finishes && asset.finishes.length > 1 && (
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
          {asset.finishes.map((f) => {
            const active = selectedFinishId === f.id;
            return (
              <button
                key={f.id}
                type="button"
                onClick={() => handleFinishSelect(f)}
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
      )}

      {/* Bottom-right Build Studio deep-link CTA */}
      {asset?.found && (
        <a
          href={studioHref}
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
          <span>3D 빌드 스튜디오에서 조립해보기</span>
          <ExternalLink size={13} />
        </a>
      )}

      {/* Data-saver / mobile >2.5MB click-to-load gate */}
      {asset?.found && guard.gated && !userApprovedLoad && (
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
            {guard.reason === 'save-data'
              ? '데이터 절약 모드가 켜져 있습니다'
              : '모바일 데이터 보호를 위해 3D 로드가 대기 중입니다'}
          </div>
          <button
            type="button"
            onClick={() => setUserApprovedLoad(true)}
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
            3D 모델 보기{sizeText ? ` · ${sizeText}` : ''}
          </button>
        </div>
      )}

      {/* Loading progress overlay (with static WebP preview fallback when available) */}
      {shouldLoadModel && !modelReady && !modelError && (
        <div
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
            3D 모델 불러오는 중 ({Math.round(loadProgress * 100)}%)
          </span>
        </div>
      )}

      {/* Error / not-found state */}
      {(lookupError || modelError) && (
        <div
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
          <div>{lookupError || modelError}</div>
        </div>
      )}
    </div>
  );
}
